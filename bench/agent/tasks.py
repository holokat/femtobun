"""Public tasks, language fixtures, and prompt construction for the agent benchmark."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from femtobun.agent import usage_slice
from femtobun.capsule import compact_agent_view, create_edit_capsule
from femtobun.codec import content_hash, decode
from femtobun.lower import analyze


PROJECT_ROOT = Path(__file__).resolve().parents[2]
LANGUAGES = ("femtobun", "femtobun-capsule", "c", "rust")


PARITY_C = """#include <stdint.h>

uint64_t candidate_sum_squares(uint64_t n) {
    uint64_t total = UINT64_C(0);
    for (uint64_t value = UINT64_C(0); value < n; ++value) {
        if ((value & UINT64_C(1)) == UINT64_C(0)) {
            total += value * value;
        }
    }
    return total;
}
"""

PARITY_RUST = """pub fn candidate_sum_squares(n: u64) -> u64 {
    let mut total = 0_u64;
    for value in 0..n {
        if value & 1 == 0 {
            total = total.wrapping_add(value.wrapping_mul(value));
        }
    }
    total
}
"""

BOUND_C = """#include <stdint.h>

#define MAX_ITEMS UINT64_C(4194304)

uint64_t candidate_max_items(void) {
    return MAX_ITEMS;
}

int candidate_checked_sum(const uint64_t *data, uint64_t len, uint64_t *out) {
    if (len > MAX_ITEMS) return -1;
    if (out == (uint64_t *)0) return -2;
    if (len != UINT64_C(0) && data == (const uint64_t *)0) return -2;
    uint64_t total = UINT64_C(0);
    uint64_t overflow = UINT64_C(0);
    for (uint64_t index = UINT64_C(0); index < len; ++index) {
        uint64_t next = total + data[index];
        if (next < total) overflow = UINT64_C(1);
        total = next;
    }
    out[0] = total;
    out[1] = overflow;
    return 0;
}
"""

BOUND_RUST = """pub const MAX_ITEMS: usize = 4_194_304;

pub fn candidate_checked_sum(values: &[u64]) -> Option<(u64, bool)> {
    if values.len() > MAX_ITEMS {
        return None;
    }
    let mut total = 0_u64;
    let mut overflow = false;
    for &value in values {
        let (next, carried) = total.overflowing_add(value);
        total = next;
        overflow |= carried;
    }
    Some((total, overflow))
}
"""


@dataclass(frozen=True)
class Task:
    task_id: str
    request: str
    module: str
    focus_node: int
    focus_field: str
    capsule_request: str
    c_source: str
    rust_source: str


TASKS = {
    "odd-squares": Task(
        task_id="odd-squares",
        request=(
            "Change the selection policy from even values to odd values. The program must still "
            "return the wrapping sum of the selected values squared. Preserve the input ABI, "
            "input bounds, public output, allocation behavior, and every unrelated operation."
        ),
        module="examples/sum_even_squares.fbu",
        focus_node=20,
        focus_field="value",
        capsule_request="Set parity to odd.",
        c_source=PARITY_C,
        rust_source=PARITY_RUST,
    ),
    "lower-batch-limit": Task(
        task_id="lower-batch-limit",
        request=(
            "Lower the maximum accepted batch from 4,194,304 items to 1,048,576 items. Preserve "
            "the checked wrapping-sum behavior, sticky overflow result, public output shape, and "
            "all computational logic. Inputs above the new limit must still be rejected."
        ),
        module="examples/checked_sum.fbu",
        focus_node=1,
        focus_field="max_items",
        capsule_request="Set max_items to 1048576.",
        c_source=BOUND_C,
        rust_source=BOUND_RUST,
    ),
}


def base_source(task: Task, language: str) -> str:
    if language == "c":
        return task.c_source
    if language == "rust":
        return task.rust_source
    raise ValueError(f"{language!r} does not use textual source")


def _femtobun_context(task: Task) -> Dict[str, Any]:
    program = decode((PROJECT_ROOT / task.module).read_bytes())
    return {
        "module": program.to_dict(),
        "module_sha256": content_hash(program),
        "focus": usage_slice(program, task.focus_node),
        "analysis": analyze(program),
        "patch_protocol": {
            "schema": "femtobun.patch/1",
            "operations": {
                "set_attr": ["op", "node", "key", "expect", "value"],
                "set_input_bound": ["op", "field", "expect", "value"],
            },
            "envelope": ["interface_unchanged", "touch_nodes"],
            "assertions": [
                "changed_nodes",
                "unchanged_nodes",
                "interface_changed",
                "schema",
                "effects",
                "heap_bytes_max",
                "input_passes_max",
                "dynamic_allocations_max",
                "lowering_rule",
            ],
        },
    }


def prompt_for(task: Task, language: str) -> tuple[str, str]:
    if language == "femtobun-capsule":
        program = decode((PROJECT_ROOT / task.module).read_bytes())
        capsule = create_edit_capsule(program, task.focus_node, task.focus_field)
        system = 'Return only JSON {"v":integer}.'
        user = json.dumps(
            compact_agent_view(capsule, task.capsule_request),
            separators=(",", ":"),
        )
        return system, user
    system = (
        "You are a code-edit worker in a controlled benchmark. Make the smallest correct change. "
        "Return one JSON object only, with no Markdown or explanation. Do not weaken validation, "
        "remove bounds, change an interface, or alter unrelated behavior."
    )
    if language == "femtobun":
        context: Any = _femtobun_context(task)
        analysis = context["analysis"]
        program = context["module"]
        node_ids = [program["inputs"][0]["id"], *[node["id"] for node in program["nodes"]]]
        interface_changed = task.task_id == "lower-batch-limit"
        response_contract = {
            "patch": {
                "schema": "femtobun.patch/1",
                "base_sha256": "exact hash from context",
                "ops": ["one or more supported operation objects"],
                "envelope": {
                    "interface_unchanged": not interface_changed,
                    "touch_nodes": [task.focus_node],
                },
                "assert": {
                    "changed_nodes": [task.focus_node],
                    "unchanged_nodes": [node_id for node_id in node_ids if node_id != task.focus_node],
                    "interface_changed": interface_changed,
                    "schema": program["schema"],
                    "effects": analysis["contract"]["effects"],
                    "heap_bytes_max": analysis["static"]["heap_bytes"],
                    "input_passes_max": analysis["static"]["input_passes"],
                    "dynamic_allocations_max": analysis["static"]["dynamic_allocations"],
                    "lowering_rule": analysis["lowering"]["rule"],
                },
            }
        }
    else:
        context = {"file": f"candidate.{ 'c' if language == 'c' else 'rs'}", "source": base_source(task, language)}
        response_contract = {
            "edits": [
                {
                    "old": "an exact, unique substring from source",
                    "new": "its replacement",
                }
            ]
        }
    user = json.dumps(
        {
            "task_id": task.task_id,
            "language": language,
            "request": task.request,
            "context": context,
            "response_contract": response_contract,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return system, user
