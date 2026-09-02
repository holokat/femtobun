#!/usr/bin/env python3
"""Run the controlled from-scratch code-generation benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping


PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from bench.agent.cloudflare import (  # noqa: E402
    MODEL_PRICES_PER_MILLION,
    GatewayClient,
    GatewayError,
    estimated_cost,
    maximum_call_cost,
)
from bench.synthesis.tasks import (  # noqa: E402
    LANGUAGES,
    SOURCE_RESPONSE_SCHEMA,
    TASKS,
    prompt_for,
)


DEFAULT_MODELS = tuple(MODEL_PRICES_PER_MILLION)
FEMTOBUN_MAX_TOKENS = 64
NATIVE_MAX_TOKENS = 1000
MAX_ATTEMPTS = 2
MAX_REQUESTS = 12


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[-64:]


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _git_revision() -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=PROJECT_ROOT,
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else "unknown"


def _sanitize(value: Any, replacements: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        for private, public in replacements.items():
            value = value.replace(private, public)
        return value
    if isinstance(value, list):
        return [_sanitize(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: _sanitize(item, replacements) for key, item in value.items()}
    return value


def _evaluate_response(
    task_id: str,
    language: str,
    response: Mapping[str, Any],
    trial_dir: Path,
) -> Dict[str, Any]:
    response_path = trial_dir / "response.json"
    response_path.parent.mkdir(parents=True, exist_ok=True)
    response_path.write_text(json.dumps(response), encoding="utf-8")
    sandbox_work = trial_dir / "sandbox"
    evaluation_work = sandbox_work / "evaluation"
    environment = os.environ.copy()
    environment.update(
        {
            "FBU_SANDBOX_WORK_DIR": str(sandbox_work),
            "FBU_SANDBOX_TIMEOUT": "75",
        }
    )
    completed = subprocess.run(
        [
            str(PROJECT_ROOT / "sandbox" / "run"),
            "--python",
            str(PROJECT_ROOT / "bench" / "synthesis" / "evaluate.py"),
            "--task",
            task_id,
            "--language",
            language,
            "--response",
            str(response_path),
            "--work",
            str(evaluation_work),
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        text=True,
        capture_output=True,
        timeout=90,
        check=False,
    )
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {
            "success": False,
            "error": (completed.stderr or completed.stdout or "evaluator produced no JSON")[:3000],
        }
    if not isinstance(result, dict):
        return {"success": False, "error": "evaluator returned a non-object"}
    return _sanitize(
        result,
        {
            str(PROJECT_ROOT): "$PROJECT",
            str(trial_dir): "$TRIAL",
        },
    )


def _summarize(trials: list[Mapping[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for language in LANGUAGES:
        items = [trial for trial in trials if trial["language"] == language]
        if not items:
            continue
        output_tokens = [int(item["completion_tokens"]) for item in items]
        input_tokens = [int(item["prompt_tokens"]) for item in items]
        successful_sources = [
            int(item["final_evaluation"]["source_bytes"])
            for item in items
            if item.get("success") and isinstance(item.get("final_evaluation"), dict)
        ]
        result[language] = {
            "trials": len(items),
            "successes": sum(bool(item["success"]) for item in items),
            "first_attempt_successes": sum(
                bool(item.get("attempts"))
                and item["attempts"][0].get("evaluation", {}).get("success") is True
                for item in items
            ),
            "total_completion_tokens": sum(output_tokens),
            "mean_completion_tokens": statistics.mean(output_tokens),
            "median_completion_tokens": statistics.median(output_tokens),
            "total_prompt_tokens": sum(input_tokens),
            "mean_source_bytes": (
                statistics.mean(successful_sources) if successful_sources else None
            ),
            "total_estimated_cost_usd": round(
                sum(float(item["estimated_cost_usd"]) for item in items), 6
            ),
        }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--gateway", default="femtobun-gauntlet-experiment")
    parser.add_argument("--wrangler", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--budget", type=float, default=3.0)
    parser.add_argument("--models", nargs="+", choices=DEFAULT_MODELS, default=list(DEFAULT_MODELS))
    parser.add_argument("--tasks", nargs="+", choices=sorted(TASKS), default=sorted(TASKS))
    parser.add_argument("--languages", nargs="+", choices=LANGUAGES, default=list(LANGUAGES))
    args = parser.parse_args()
    if not 0 < args.budget <= 3.0:
        parser.error("budget must be greater than zero and no more than 3 USD")

    client = GatewayClient(
        account_id=args.account_id,
        gateway_id=args.gateway,
        wrangler=args.wrangler,
    )
    run_root = args.output.resolve().parent / f"synthesis-run-{int(time.time())}"
    trials: list[Dict[str, Any]] = []
    request_count = 0
    total_cost = 0.0
    stopped = False

    for model in args.models:
        for task_id in args.tasks:
            for language in args.languages:
                system, user = prompt_for(TASKS[task_id], language)
                max_tokens = FEMTOBUN_MAX_TOKENS if language == "femtobun" else NATIVE_MAX_TOKENS
                messages: list[Mapping[str, str]] = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ]
                trial_dir = run_root / _slug(model) / task_id / language
                record: Dict[str, Any] = {
                    "model": model,
                    "task": task_id,
                    "language": language,
                    "prompt_sha256": hashlib.sha256((system + "\n" + user).encode()).hexdigest(),
                    "context_chars": len(system) + len(user),
                    "max_output_tokens": max_tokens,
                    "attempts": [],
                    "success": False,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "estimated_cost_usd": 0.0,
                }
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    if request_count >= MAX_REQUESTS:
                        record["stop_reason"] = "request_limit"
                        stopped = True
                        break
                    prompt_chars = sum(len(message["content"]) for message in messages)
                    if total_cost + maximum_call_cost(model, prompt_chars, max_tokens) > args.budget:
                        record["stop_reason"] = "local_cost_ceiling"
                        stopped = True
                        break
                    try:
                        completion = client.complete(
                            model=model,
                            messages=messages,
                            max_tokens=max_tokens,
                            metadata={
                                "experiment": "femtobun-synthesis-v0",
                                "task": task_id,
                                "language": language,
                                "attempt": str(attempt),
                                "model": _slug(model),
                            },
                            response_schema=SOURCE_RESPONSE_SCHEMA,
                            disable_thinking="moonshotai" in model,
                        )
                        request_count += 1
                        cost = estimated_cost(model, completion.usage)
                        total_cost += cost
                        if completion.content is None:
                            evaluation = {
                                "success": False,
                                "error": completion.parse_error or "model response could not be parsed",
                            }
                        else:
                            evaluation = _evaluate_response(
                                task_id,
                                language,
                                completion.content,
                                trial_dir / f"attempt-{attempt}",
                            )
                        prompt_tokens = int(completion.usage.get("prompt_tokens", 0))
                        completion_tokens = int(completion.usage.get("completion_tokens", 0))
                        record["prompt_tokens"] += prompt_tokens
                        record["completion_tokens"] += completion_tokens
                        record["estimated_cost_usd"] = round(record["estimated_cost_usd"] + cost, 8)
                        record["attempts"].append(
                            {
                                "attempt": attempt,
                                "response": completion.content,
                                "raw_response": (
                                    completion.raw_content[:32768]
                                    if isinstance(completion.raw_content, str)
                                    else completion.raw_content
                                ),
                                "usage": dict(completion.usage),
                                "latency_ms": round(completion.latency_ms, 3),
                                "estimated_cost_usd": round(cost, 8),
                                "evaluation": evaluation,
                            }
                        )
                        if evaluation.get("success") is True:
                            record["success"] = True
                            record["final_evaluation"] = evaluation
                            break
                        previous = (
                            completion.raw_content
                            if isinstance(completion.raw_content, str)
                            else json.dumps(completion.raw_content, separators=(",", ":"))
                        )
                        messages = [
                            *messages,
                            {"role": "assistant", "content": previous},
                            {
                                "role": "user",
                                "content": json.dumps(
                                    {
                                        "repair": "Return corrected complete source in the same JSON shape.",
                                        "diagnostic": evaluation,
                                    },
                                    separators=(",", ":"),
                                ),
                            },
                        ]
                    except GatewayError as error:
                        request_count += 1
                        record["attempts"].append(
                            {"attempt": attempt, "gateway_error": str(error)[:3000]}
                        )
                        break
                trials.append(record)
                _atomic_json(
                    args.output,
                    {
                        "schema": "femtobun.synthesis-eval/0",
                        "status": "running",
                        "trials": trials,
                        "requests": request_count,
                        "estimated_cost_usd": round(total_cost, 6),
                    },
                )
                print(
                    f"{model} {task_id} {language}: "
                    f"{'PASS' if record['success'] else 'FAIL'} "
                    f"({record['completion_tokens']} output tokens)",
                    flush=True,
                )
                if stopped:
                    break
            if stopped:
                break
        if stopped:
            break

    final = {
        "schema": "femtobun.synthesis-eval/0",
        "status": "budget_stop" if stopped else "complete",
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "design": {
            "git_revision": _git_revision(),
            "models": args.models,
            "tasks": args.tasks,
            "languages": args.languages,
            "primary_metric": "completion tokens including repairs",
            "prompt_tokens": "reported separately and excluded from the primary metric",
            "response_schema": SOURCE_RESPONSE_SCHEMA,
            "thinking": "disabled for Kimi in every language",
            "temperature": 0,
            "seed": 4242,
            "max_attempts": MAX_ATTEMPTS,
            "femtobun_max_output_tokens": FEMTOBUN_MAX_TOKENS,
            "native_max_output_tokens": NATIVE_MAX_TOKENS,
            "execution": "sequential; correctness evaluation inside sandbox/run",
            "gateway": args.gateway,
            "local_budget_usd": args.budget,
        },
        "requests": request_count,
        "estimated_cost_usd": round(total_cost, 6),
        "trials": trials,
        "summary": _summarize(trials),
    }
    _atomic_json(args.output, final)
    return 0 if not stopped and all(trial["success"] for trial in trials) else 1


if __name__ == "__main__":
    raise SystemExit(main())
