#!/usr/bin/env python3
"""Compile one from-scratch model response and run hidden checks."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Mapping


PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from bench.agent.evaluate import BOUND_C_DRIVER, BOUND_RUST_DRIVER  # noqa: E402
from bench.synthesis.tasks import LANGUAGES, TASKS  # noqa: E402
from femtobun.checked_sum import CheckedSum  # noqa: E402
from femtobun.codec import encode  # noqa: E402
from femtobun.intent import compile_intent, intent_for_program  # noqa: E402
from femtobun.lower import analyze, emit_c, interpret  # noqa: E402
from femtobun.model import FbuError  # noqa: E402


FEMTOBUN_DRIVER = r"""#include <stdint.h>
void candidate_kernel(const uint64_t *data, uint64_t len, uint64_t *out);
int main(void) {
    uint64_t values[] = {UINT64_MAX, 2, 7};
    uint64_t out[] = {0, 0};
    candidate_kernel(values, 3, out);
    return out[0] == UINT64_C(8) && out[1] == UINT64_C(1) ? 0 : 1;
}
"""


def _source(response: Mapping[str, Any]) -> str:
    if not isinstance(response, dict) or set(response) != {"source"}:
        raise ValueError("response must contain only source")
    source = response.get("source")
    if not isinstance(source, str) or not source:
        raise ValueError("source must be nonempty text")
    if len(source.encode("utf-8")) > 32_768:
        raise ValueError("source exceeds 32 KiB")
    return source


def _run(command: list[str], cwd: Path) -> None:
    completed = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    if completed.returncode:
        diagnostic = (completed.stderr or completed.stdout).strip()
        raise ValueError(f"command failed with exit {completed.returncode}: {diagnostic[:3000]}")


def _evaluate_femtobun(source: str, work: Path) -> Dict[str, Any]:
    program = compile_intent(source)
    intent = intent_for_program(program)
    if intent.primitive != "checked_sum" or intent.limit != 1_048_576:
        raise ValueError("program must be checked_sum with limit 1048576")
    if interpret(program, []) != CheckedSum(0, 0):
        raise ValueError("empty-input result mismatch")
    if interpret(program, [(1 << 64) - 1, 2, 7]) != CheckedSum(8, 1):
        raise ValueError("overflow result mismatch")
    static = analyze(program)
    if static["static"]["heap_bytes"] != 0 or static["static"]["dynamic_allocations"] != 0:
        raise ValueError("kernel must allocate no heap memory")

    work.mkdir(parents=True, exist_ok=True)
    generated = emit_c(program, symbol="candidate_kernel")
    generated_path = work / "candidate.generated.c"
    driver_path = work / "driver.c"
    executable = work / "candidate-test"
    generated_path.write_text(generated, encoding="utf-8")
    driver_path.write_text(FEMTOBUN_DRIVER, encoding="utf-8")
    _run(
        ["clang", "-std=c11", "-O2", str(generated_path), str(driver_path), "-o", str(executable)],
        work,
    )
    _run([str(executable)], work)
    module = encode(program)
    return {
        "success": True,
        "source_bytes": len(source.encode("ascii")),
        "module_bytes": len(module),
        "expanded_graph_bytes": len(
            json.dumps(program.to_dict(), separators=(",", ":")).encode("utf-8")
        ),
        "generated_c_bytes": len(generated.encode("utf-8")),
        "native_executable_bytes": executable.stat().st_size,
        "heap_bytes": static["static"]["heap_bytes"],
        "dynamic_allocations": static["static"]["dynamic_allocations"],
    }


def _evaluate_native(language: str, source: str, work: Path) -> Dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    executable = work / "candidate-test"
    if language == "c":
        source_path = work / "candidate.c"
        driver_path = work / "driver.c"
        source_path.write_text(source, encoding="utf-8")
        driver_path.write_text(BOUND_C_DRIVER, encoding="utf-8")
        _run(
            ["clang", "-std=c11", "-O2", str(source_path), str(driver_path), "-o", str(executable)],
            work,
        )
    else:
        source_path = work / "main.rs"
        source_path.write_text(source + "\n" + BOUND_RUST_DRIVER, encoding="utf-8")
        _run(["rustc", "-O", str(source_path), "-o", str(executable)], work)
    _run([str(executable)], work)
    return {
        "success": True,
        "source_bytes": len(source.encode("utf-8")),
        "native_executable_bytes": executable.stat().st_size,
    }


def evaluate(
    task_id: str,
    language: str,
    response: Mapping[str, Any],
    work: Path,
) -> Dict[str, Any]:
    if task_id not in TASKS:
        raise ValueError(f"unknown task {task_id!r}")
    if language not in LANGUAGES:
        raise ValueError(f"unknown language {language!r}")
    source = _source(response)
    return (
        _evaluate_femtobun(source, work)
        if language == "femtobun"
        else _evaluate_native(language, source, work)
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=sorted(TASKS), required=True)
    parser.add_argument("--language", choices=LANGUAGES, required=True)
    parser.add_argument("--response", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    try:
        response = json.loads(args.response.read_text(encoding="utf-8"))
        result = evaluate(args.task, args.language, response, args.work)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, FbuError, json.JSONDecodeError, subprocess.SubprocessError) as error:
        payload: Dict[str, Any] = {"success": False, "error": str(error)}
        if isinstance(error, FbuError):
            payload["diagnostic"] = error.as_dict()
        print(json.dumps(payload, sort_keys=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
