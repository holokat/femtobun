"""Self-describing agent capabilities for Femtobun 0.7."""

from __future__ import annotations

from typing import Any, Dict

from . import __version__
from .intent import INTENT_PRIMITIVES, INTENT_SCHEMA, PARITIES, SUM_SOURCES
from .model import (
    CHECKED_SUM_NODE_COUNT,
    CLF_NODE_COUNT,
    MAX_BUFFER_ITEMS,
    MAX_BYTE_BUFFER_BYTES,
    MAX_NODES,
    MAX_RANGE_END,
    PATCH_SCHEMA_V0,
    PATCH_SCHEMA_V1,
    SCHEMA_V0,
    SCHEMA_V1,
    SCHEMA_V2,
    SCHEMA_V3,
)


def capability_manifest() -> Dict[str, Any]:
    """Return the stable machine-readable interface advertised to agents."""

    return {
        "schema": "femtobun.capabilities/0",
        "language_version": __version__,
        "representations": {
            "agent_source": "canonical .fbi intent",
            "canonical": "binary .fbu",
            "inspection": "JSON",
            "source_of_truth": "canonical binary",
        },
        "intent_source": {
            "schema": INTENT_SCHEMA,
            "encoding": "one ASCII line; optional final semicolon and line feed normalize away",
            "primitives": {
                INTENT_PRIMITIVES[0]: "checked_sum LIMIT",
                INTENT_PRIMITIVES[1]: "clf_summary LIMIT",
                INTENT_PRIMITIVES[2]: "sum_squares SOURCE PARITY LIMIT",
            },
            "sum_sources": list(SUM_SOURCES),
            "parities": list(PARITIES),
            "compiler_generated": [
                "program_id",
                "input_type",
                "input_name",
                "stable_ids",
                "typed_graph",
                "output_id",
                "determinism_contract",
                "effect_contract",
                "heap_contract",
                "overflow_contract",
            ],
        },
        "ir_revisions": [
            {"schema": SCHEMA_V0, "input": "scalar_u64", "nodes": MAX_NODES},
            {"schema": SCHEMA_V1, "input": "buffer_u64", "nodes": MAX_NODES},
            {"schema": SCHEMA_V2, "input": "buffer_u8", "nodes": CLF_NODE_COUNT},
            {"schema": SCHEMA_V3, "input": "buffer_u64", "nodes": CHECKED_SUM_NODE_COUNT},
        ],
        "limits": {
            "scalar_range_end_exclusive_max": MAX_RANGE_END,
            "u64_buffer_items_max": MAX_BUFFER_ITEMS,
            "byte_buffer_bytes_max": MAX_BYTE_BUFFER_BYTES,
        },
        "operations": {
            "range": {"input": "scalar_u64", "output": "stream_u64"},
            "elements": {"input": "buffer_u64", "output": "stream_u64"},
            "parity": {
                "input": "stream_u64",
                "output": "predicate_u64",
                "attrs": {"value": {"type": "u64", "enum": [0, 1]}},
            },
            "square": {"input": "stream_u64", "output": "stream_u64"},
            "filter": {
                "inputs": ["stream_u64", "predicate_u64"],
                "output": "stream_u64",
            },
            "sum": {"input": "stream_u64", "output": "u64"},
            "clf_parse": {"input": "buffer_u8", "output": "clf_records_v0"},
            "clf_reduce": {"input": "clf_records_v0", "output": "clf_summary_v0"},
            "checked_sum": {"input": "stream_u64", "output": "checked_sum_v0"},
        },
        "patch_protocols": {
            PATCH_SCHEMA_V0: {
                "status": "supported",
                "operations": [
                    "set_attr",
                    "replace_arg",
                    "set_input_bound",
                    "set_output",
                    "add_node",
                    "remove_node",
                ],
            },
            PATCH_SCHEMA_V1: {
                "status": "recommended",
                "operations": [
                    "set_attr",
                    "replace_arg",
                    "set_input_bound",
                    "set_output",
                    "add_node",
                    "remove_node",
                ],
                "assertions": [
                    "result_sha256",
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
        },
        "edit_capsule": {
            "schema": "femtobun.edit/0",
            "response": {"v": "integer"},
            "expanded_patch": PATCH_SCHEMA_V1,
            "compiler_generated": [
                "base_sha256",
                "compare_and_swap",
                "touch_envelope",
                "unchanged_nodes",
                "interface_assertion",
                "resource_assertions",
                "lowering_assertion",
            ],
        },
        "patch_operation_schemas": {
            "set_attr": {
                "required": ["op", "node", "key", "expect", "value"],
                "precondition": "attrs[key] exactly equals expect",
            },
            "replace_arg": {
                "required": ["op", "node", "slot", "expect", "value"],
                "precondition": "args[slot] exactly equals expect",
            },
            "set_input_bound": {
                "required": ["op", "field", "expect", "value"],
                "fields_by_ir": {
                    SCHEMA_V0: ["min", "max"],
                    SCHEMA_V1: ["max_items"],
                    SCHEMA_V2: ["max_bytes"],
                    SCHEMA_V3: ["max_items"],
                },
            },
            "set_output": {
                "required": ["op", "expect", "value"],
                "precondition": "output exactly equals expect",
            },
            "add_node": {"required": ["op", "value"]},
            "remove_node": {
                "required": ["op", "node", "expect"],
                "precondition": "complete node exactly equals expect",
            },
        },
        "assertion_schemas": {
            "result_sha256": "exact lowercase canonical module SHA-256",
            "changed_nodes": "exact stable-ID set",
            "unchanged_nodes": "stable IDs that must not be touched",
            "interface_changed": "exact boolean",
            "schema": "exact result IR schema",
            "effects": "exact result effect list",
            "heap_bytes_max": "nonnegative integer ceiling",
            "input_passes_max": "nonnegative integer ceiling",
            "dynamic_allocations_max": "nonnegative integer ceiling",
            "lowering_rule": "exact selected lowering rule",
        },
        "queries": {
            "inspect": "complete program or transitive dependency slice",
            "query": {
                "description": "transitive context around one stable ID",
                "directions": ["dependencies", "consumers", "both"],
                "boundary_ids": "referenced arguments omitted from the returned slice",
            },
            "analyze": "resource contract and selected lowering",
            "diff": "semantic stable-ID changes",
            "apply_dry_run": "verified impact preview without writes",
            "history": "append-only reversible receipts; listings redact embedded modules and patches",
        },
        "safety": {
            "patch_preconditions": "exact JSON type and value equality",
            "stale_base_rejected": True,
            "complete_result_verified": True,
            "writes": "atomic module replacement",
            "history_opt_in": True,
        },
        "error_shape": {
            "required": ["code", "message"],
            "optional": ["node_id", "hint", "details"],
        },
        "field": {
            "schema": "femtobun.field/0",
            "source": ".fbf",
            "targets": ["analyze", "c", "metal"],
            "outputs": ["surface", "channels", "spheres"],
            "operations": ["wave", "input", "const", "add", "sub", "mul", "min", "max", "abs", "neg"],
        },
        "scene": {
            "schema": "femtobun.scene/0",
            "source": ".fbs",
            "targets": ["analyze", "c", "metal"],
            "primitives": ["sphere", "capsule", "ring", "radial"],
            "animation": ["orbit ID PERIOD PHASE UX UY UZ VX VY VZ", "follow ID RING PERIOD PHASE"],
        },
        "cli_commands": [
            "field",
            "scene",
            "capabilities",
            "build",
            "source",
            "inspect",
            "query",
            "analyze",
            "diff",
            "apply",
            "capsule",
            "capsule-view",
            "apply-capsule",
            "history",
            "revert",
            "pack",
            "unpack",
            "verify",
            "emit-c",
            "compile",
            "run",
            "run-buffer",
            "run-bytes",
        ],
    }
