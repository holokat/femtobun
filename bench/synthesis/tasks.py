"""Practical synthesis tasks and language contracts."""

from __future__ import annotations

import json
from dataclasses import dataclass


LANGUAGES = ("femtobun", "c", "rust")
SOURCE_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {"source": {"type": "string"}},
    "required": ["source"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Task:
    task_id: str
    request: str


TASKS = {
    "folder-total": Task(
        task_id="folder-total",
        request=(
            "Create a complete folder-size aggregation kernel. It accepts up to 1,048,576 "
            "unsigned 64-bit file sizes, computes their wrapping 64-bit sum, and reports a "
            "sticky overflow flag. It must reject a larger input and allocate no kernel heap memory."
        ),
    )
}


LANGUAGE_CONTRACTS = {
    "femtobun": (
        "Write one canonical Femtobun intent line. Grammar: checked_sum LIMIT; "
        "clf_summary LIMIT; or sum_squares range|values even|odd LIMIT."
    ),
    "c": (
        "Write complete C11 source defining uint64_t candidate_max_items(void) and "
        "int candidate_checked_sum(const uint64_t *data, uint64_t len, uint64_t *out). "
        "Check the limit first and return -1 when len is above it. Otherwise return -2 "
        "when out is null or when data is null with nonzero len. Return 0 on success. "
        "Write sum and overflow to out[0] and out[1]."
    ),
    "rust": (
        "Write complete Rust source defining pub const MAX_ITEMS: usize and "
        "pub fn candidate_checked_sum(values: &[u64]) -> Option<(u64, bool)>. "
        "Return None above the limit."
    ),
}


def prompt_for(task: Task, language: str) -> tuple[str, str]:
    if language not in LANGUAGES:
        raise ValueError(f"unknown language {language!r}")
    system = "Write the complete program. Return only the required JSON object."
    user = json.dumps(
        {
            "task": task.request,
            "language": language,
            "contract": LANGUAGE_CONTRACTS[language],
            "response": {"source": "complete source text"},
        },
        separators=(",", ":"),
    )
    return system, user
