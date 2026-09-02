#!/usr/bin/env python3
"""Run the paired Femtobun, C, and Rust agent manipulation pilot."""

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
from bench.agent.tasks import LANGUAGES, TASKS, prompt_for  # noqa: E402
from femtobun.capsule import CAPSULE_RESPONSE_SCHEMA  # noqa: E402


DEFAULT_MODELS = tuple(MODEL_PRICES_PER_MILLION)
MAX_TOKENS = 1000
CAPSULE_MAX_TOKENS = 64
MAX_ATTEMPTS = 2
MAX_REQUESTS = 32


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[-64:]


def _atomic_json(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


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


def evaluate_response(
    *,
    task_id: str,
    language: str,
    response: Mapping[str, Any],
    trial_dir: Path,
) -> Dict[str, Any]:
    response_path = trial_dir / "response.json"
    _atomic_json(response_path, response)
    sandbox_work = trial_dir / "sandbox"
    evaluation_work = sandbox_work / "evaluation"
    environment = os.environ.copy()
    environment.update(
        {
            "FBU_SANDBOX_WORK_DIR": str(sandbox_work),
            "FBU_SANDBOX_TIMEOUT": "75",
        }
    )
    command = [
        str(PROJECT_ROOT / "sandbox" / "run"),
        "--python",
        str(PROJECT_ROOT / "bench" / "agent" / "evaluate.py"),
        "--task",
        task_id,
        "--language",
        language,
        "--response",
        str(response_path),
        "--work",
        str(evaluation_work),
    ]
    completed = subprocess.run(
        command,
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
        result = {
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


def summarize(trials: list[Mapping[str, Any]]) -> Dict[str, Any]:
    groups: Dict[str, list[Mapping[str, Any]]] = {}
    for trial in trials:
        groups.setdefault(f"{trial['model']}::{trial['language']}", []).append(trial)
    result: Dict[str, Any] = {}
    for name, items in sorted(groups.items()):
        tokens = [int(item.get("total_tokens", 0)) for item in items]
        result[name] = {
            "tasks": len(items),
            "successes": sum(bool(item.get("success")) for item in items),
            "success_rate": sum(bool(item.get("success")) for item in items) / len(items),
            "total_tokens": sum(tokens),
            "median_tokens": statistics.median(tokens),
            "total_estimated_cost_usd": round(
                sum(float(item.get("estimated_cost_usd", 0.0)) for item in items), 6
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
    run_root = args.output.resolve().parent / f"run-{int(time.time())}"
    trials: list[Dict[str, Any]] = []
    request_count = 0
    total_cost = 0.0
    stopped_for_budget = False

    for model in args.models:
        for task_id in args.tasks:
            for language in args.languages:
                task = TASKS[task_id]
                system, user = prompt_for(task, language)
                max_tokens = CAPSULE_MAX_TOKENS if language == "femtobun-capsule" else MAX_TOKENS
                messages: list[Mapping[str, str]] = [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ]
                trial_dir = run_root / _slug(model) / task_id / language
                record: Dict[str, Any] = {
                    "model": model,
                    "task": task_id,
                    "language": language,
                    "context_chars": len(system) + len(user),
                    "prompt_sha256": hashlib.sha256((system + "\n" + user).encode()).hexdigest(),
                    "attempts": [],
                    "success": False,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "max_output_tokens": max_tokens,
                }
                for attempt in range(1, MAX_ATTEMPTS + 1):
                    if request_count >= MAX_REQUESTS:
                        stopped_for_budget = True
                        record["stop_reason"] = "request_limit"
                        break
                    prompt_chars = sum(len(message["content"]) for message in messages)
                    ceiling = maximum_call_cost(model, prompt_chars, max_tokens)
                    if total_cost + ceiling > args.budget:
                        stopped_for_budget = True
                        record["stop_reason"] = "local_cost_ceiling"
                        break
                    try:
                        completion = client.complete(
                            model=model,
                            messages=messages,
                            max_tokens=max_tokens,
                            metadata={
                                "experiment": "femtobun-gauntlet-v1",
                                "task": task_id,
                                "language": language,
                                "attempt": str(attempt),
                                "model": _slug(model),
                            },
                            response_schema=(
                                CAPSULE_RESPONSE_SCHEMA
                                if language == "femtobun-capsule"
                                else None
                            ),
                            disable_thinking=(
                                language == "femtobun-capsule" and "moonshotai" in model
                            ),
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
                            evaluation = evaluate_response(
                                task_id=task_id,
                                language=language,
                                response=completion.content,
                                trial_dir=trial_dir / f"attempt-{attempt}",
                            )
                        prompt_tokens = int(completion.usage.get("prompt_tokens", 0))
                        completion_tokens = int(completion.usage.get("completion_tokens", 0))
                        attempt_record = {
                            "attempt": attempt,
                            "response": completion.content,
                            "raw_response": (
                                completion.raw_content[:4096]
                                if isinstance(completion.raw_content, str)
                                else completion.raw_content
                            ),
                            "usage": dict(completion.usage),
                            "latency_ms": round(completion.latency_ms, 3),
                            "estimated_cost_usd": round(cost, 8),
                            "evaluation": evaluation,
                        }
                        record["attempts"].append(attempt_record)
                        record["total_tokens"] += prompt_tokens + completion_tokens
                        record["estimated_cost_usd"] = round(
                            record["estimated_cost_usd"] + cost, 8
                        )
                        if evaluation.get("success") is True:
                            record["success"] = True
                            record["final_evaluation"] = evaluation
                            break
                        assistant_content = (
                            completion.raw_content
                            if isinstance(completion.raw_content, str)
                            else json.dumps(completion.raw_content, separators=(",", ":"))
                        )
                        if language == "femtobun-capsule":
                            repair_content = 'Invalid. Reply only {"v":integer}.'
                        else:
                            repair_content = json.dumps(
                                {
                                    "repair": "Your previous response failed. Return a corrected JSON object only.",
                                    "diagnostic": evaluation,
                                },
                                separators=(",", ":"),
                            )
                        messages = [
                            *messages,
                            {"role": "assistant", "content": assistant_content},
                            {"role": "user", "content": repair_content},
                        ]
                    except GatewayError as error:
                        request_count += 1
                        record["attempts"].append(
                            {"attempt": attempt, "gateway_error": str(error)[:3000]}
                        )
                        break
                trials.append(record)
                partial = {
                    "schema": "femtobun.agent-eval/0",
                    "status": "running",
                    "trials": trials,
                    "requests": request_count,
                    "estimated_cost_usd": round(total_cost, 6),
                }
                _atomic_json(args.output, partial)
                print(
                    f"{model} {task_id} {language}: "
                    f"{'PASS' if record['success'] else 'FAIL'} "
                    f"({record['total_tokens']} tokens, ${record['estimated_cost_usd']:.6f})",
                    flush=True,
                )
                if stopped_for_budget:
                    break
            if stopped_for_budget:
                break
        if stopped_for_budget:
            break

    final = {
        "schema": "femtobun.agent-eval/0",
        "status": "budget_stop" if stopped_for_budget else "complete",
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "design": {
            "git_revision": _git_revision(),
            "models": args.models,
            "tasks": args.tasks,
            "languages": args.languages,
            "max_attempts": MAX_ATTEMPTS,
            "max_output_tokens_per_call": MAX_TOKENS,
            "capsule_max_output_tokens_per_call": CAPSULE_MAX_TOKENS,
            "capsule_structured_output": True,
            "capsule_thinking": "disabled for Kimi",
            "temperature": 0,
            "seed": 4242,
            "cache": False,
            "execution": "sequential",
            "gateway": args.gateway,
            "local_budget_usd": args.budget,
            "gateway_budget_usd_per_day": 3.0,
        },
        "requests": request_count,
        "estimated_cost_usd": round(total_cost, 6),
        "summary": summarize(trials),
        "trials": trials,
    }
    _atomic_json(args.output, final)
    print(json.dumps({key: final[key] for key in ("status", "requests", "estimated_cost_usd", "summary")}, indent=2, sort_keys=True))
    return 0 if final["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
