#!/usr/bin/env python3
"""Apply one model response and run hidden correctness checks."""

from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Mapping


PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from bench.agent.tasks import TASKS, base_source  # noqa: E402
from femtobun.agent import prepare_transaction  # noqa: E402
from femtobun.capsule import apply_edit_capsule, create_edit_capsule  # noqa: E402
from femtobun.checked_sum import CheckedSum  # noqa: E402
from femtobun.codec import decode, encode  # noqa: E402
from femtobun.lower import analyze, interpret  # noqa: E402
from femtobun.model import FbuError  # noqa: E402


PARITY_C_DRIVER = r"""#include <stdint.h>
#include <stdlib.h>
uint64_t candidate_sum_squares(uint64_t n);
static uint64_t expected(uint64_t n) {
    uint64_t total = 0;
    for (uint64_t value = 0; value < n; ++value) {
        if ((value & 1) == 1) total += value * value;
    }
    return total;
}
int main(void) {
    const uint64_t cases[] = {0, 1, 2, 3, 10, 100, 1000};
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
        if (candidate_sum_squares(cases[i]) != expected(cases[i])) return 10 + (int)i;
    }
    return 0;
}
"""

BOUND_C_DRIVER = r"""#include <stdint.h>
#include <stdlib.h>
uint64_t candidate_max_items(void);
int candidate_checked_sum(const uint64_t *data, uint64_t len, uint64_t *out);
int main(void) {
    uint64_t values[] = {UINT64_MAX, 2, 7};
    uint64_t out[] = {0, 0};
    if (candidate_max_items() != UINT64_C(1048576)) return 10;
    if (candidate_checked_sum(values, 3, out) != 0) return 11;
    if (out[0] != UINT64_C(8) || out[1] != UINT64_C(1)) return 12;
    if (candidate_checked_sum((const uint64_t *)0, UINT64_C(1048577), out) != -1) return 13;
    return 0;
}
"""

PARITY_RUST_DRIVER = r"""
fn expected(n: u64) -> u64 {
    let mut total = 0_u64;
    for value in 0..n {
        if value & 1 == 1 {
            total = total.wrapping_add(value.wrapping_mul(value));
        }
    }
    total
}
fn main() {
    for n in [0_u64, 1, 2, 3, 10, 100, 1000] {
        assert_eq!(candidate_sum_squares(n), expected(n));
    }
}
"""

BOUND_RUST_DRIVER = r"""
fn main() {
    assert_eq!(MAX_ITEMS, 1_048_576);
    assert_eq!(candidate_checked_sum(&[u64::MAX, 2, 7]), Some((8, true)));
    let oversized = vec![0_u64; 1_048_577];
    assert_eq!(candidate_checked_sum(&oversized), None);
}
"""


def apply_edits(source: str, response: Mapping[str, Any]) -> str:
    if set(response) != {"edits"} or not isinstance(response["edits"], list):
        raise ValueError("response must contain only an edits list")
    edits = response["edits"]
    if not 1 <= len(edits) <= 4:
        raise ValueError("edits must contain one to four exact replacements")
    result = source
    for index, edit in enumerate(edits):
        if not isinstance(edit, dict) or set(edit) != {"old", "new"}:
            raise ValueError(f"edit {index} must contain only old and new")
        old, new = edit["old"], edit["new"]
        if not isinstance(old, str) or not isinstance(new, str) or not old:
            raise ValueError(f"edit {index} requires nonempty string old and string new")
        if result.count(old) != 1:
            raise ValueError(f"edit {index} old text occurs {result.count(old)} times")
        result = result.replace(old, new, 1)
    if len(result.encode("utf-8")) > 16_384:
        raise ValueError("edited source exceeds 16 KiB")
    return result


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


def evaluate_native(task_id: str, language: str, response: Mapping[str, Any], work: Path) -> Dict[str, Any]:
    task = TASKS[task_id]
    original = base_source(task, language)
    changed = apply_edits(original, response)
    work.mkdir(parents=True, exist_ok=True)
    extension = "c" if language == "c" else "rs"
    source_path = work / f"candidate.{extension}"
    source_path.write_text(changed, encoding="utf-8")
    executable = work / "candidate-test"
    if language == "c":
        driver = PARITY_C_DRIVER if task_id == "odd-squares" else BOUND_C_DRIVER
        driver_path = work / "driver.c"
        driver_path.write_text(driver, encoding="utf-8")
        _run(["clang", "-std=c11", "-O2", str(source_path), str(driver_path), "-o", str(executable)], work)
    else:
        driver = PARITY_RUST_DRIVER if task_id == "odd-squares" else BOUND_RUST_DRIVER
        combined = work / "main.rs"
        combined.write_text(changed + "\n" + driver, encoding="utf-8")
        _run(["rustc", "-O", str(combined), "-o", str(executable)], work)
    _run([str(executable)], work)
    difference = list(
        difflib.unified_diff(
            original.splitlines(),
            changed.splitlines(),
            fromfile="before",
            tofile="after",
            lineterm="",
        )
    )
    return {
        "success": True,
        "changed_lines": sum(1 for line in difference if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))),
        "response_bytes": len(json.dumps(response, separators=(",", ":")).encode("utf-8")),
    }


def _check_femtobun_result(
    task_id: str,
    response: Mapping[str, Any],
    result: Any,
    preview: Mapping[str, Any],
) -> Dict[str, Any]:
    task = TASKS[task_id]
    if task_id == "odd-squares":
        for n in (0, 1, 2, 3, 10, 100, 1000):
            expected = sum(value * value for value in range(n) if value & 1) & ((1 << 64) - 1)
            if interpret(result, n) != expected:
                raise ValueError(f"hidden result mismatch for n={n}")
        if preview["impact"]["touched_nodes"] != [20]:
            raise ValueError("odd-squares must touch node 20 only")
    else:
        if getattr(result.input, "maximum_items", None) != 1_048_576:
            raise ValueError("result does not declare the requested maximum item count")
        checked = interpret(result, [(1 << 64) - 1, 2, 7])
        if checked != CheckedSum(8, 1):
            raise ValueError("checked-sum behavior changed")
        if preview["impact"]["touched_nodes"] != [1]:
            raise ValueError("lower-batch-limit must touch input ID 1 only")
    if analyze(result)["static"]["heap_bytes"] != 0:
        raise ValueError("kernel heap contract changed")
    return {
        "success": True,
        "changed_nodes": preview["impact"]["touched_nodes"],
        "affected_consumers": preview["impact"]["affected_consumers"],
        "result_sha256": preview["result_sha256"],
        "result_bytes": len(encode(result)),
        "response_bytes": len(json.dumps(response, separators=(",", ":")).encode("utf-8")),
    }


def evaluate_femtobun(task_id: str, response: Mapping[str, Any]) -> Dict[str, Any]:
    if set(response) != {"patch"} or not isinstance(response["patch"], dict):
        raise ValueError("response must contain only a patch object")
    patch = response["patch"]
    if patch.get("schema") != "femtobun.patch/1":
        raise ValueError("Femtobun response must use femtobun.patch/1")
    task = TASKS[task_id]
    original = decode((PROJECT_ROOT / task.module).read_bytes())
    result, preview = prepare_transaction(original, patch)
    return _check_femtobun_result(task_id, response, result, preview)


def evaluate_femtobun_capsule(task_id: str, response: Mapping[str, Any]) -> Dict[str, Any]:
    task = TASKS[task_id]
    original = decode((PROJECT_ROOT / task.module).read_bytes())
    capsule = create_edit_capsule(original, task.focus_node, task.focus_field)
    result, preview, patch = apply_edit_capsule(original, capsule, response)
    evaluation = _check_femtobun_result(task_id, response, result, preview)
    evaluation["expanded_patch_bytes"] = len(
        json.dumps(patch, separators=(",", ":")).encode("utf-8")
    )
    return evaluation


def evaluate(task_id: str, language: str, response: Mapping[str, Any], work: Path) -> Dict[str, Any]:
    if task_id not in TASKS:
        raise ValueError(f"unknown task {task_id!r}")
    if language == "femtobun":
        return evaluate_femtobun(task_id, response)
    if language == "femtobun-capsule":
        return evaluate_femtobun_capsule(task_id, response)
    if language in {"c", "rust"}:
        return evaluate_native(task_id, language, response, work)
    raise ValueError(f"unknown language {language!r}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=sorted(TASKS), required=True)
    parser.add_argument("--language", choices=("femtobun", "femtobun-capsule", "c", "rust"), required=True)
    parser.add_argument("--response", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = json.loads(args.response.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("response file must contain one JSON object")
        result = evaluate(args.task, args.language, raw, args.work)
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
