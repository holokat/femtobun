"""Compact edit capsules whose safety policy is expanded by the compiler."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Tuple

from .agent import prepare_transaction, usage_slice
from .codec import content_hash
from .lower import analyze
from .model import (
    MAX_BUFFER_ITEMS,
    MAX_BYTE_BUFFER_BYTES,
    MAX_RANGE_END,
    FbuError,
    Program,
)


CAPSULE_SCHEMA = "femtobun.edit/0"
CAPSULE_FIELDS = {"schema", "base_sha256", "target", "consumers", "reply"}
TARGET_FIELDS = {"kind", "id", "field", "current", "domain"}
REPLY_FIELDS = {"v"}
CAPSULE_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {"v": {"type": "integer"}},
    "required": ["v"],
    "additionalProperties": False,
}


def _all_ids(program: Program) -> list[int]:
    return [program.input.id, *sorted(program.node_map)]


def _domain_for_input(program: Program, field: str) -> Dict[str, Any]:
    document = program.input.to_dict()
    input_type = document.get("type")
    input_kind = document.get("kind")
    if input_kind == "scalar" and input_type == "u64" and field == "max":
        return {"min": 0, "max": min(MAX_RANGE_END, document[field])}
    if input_kind == "buffer" and input_type == "u64" and field == "max_items":
        return {"min": 0, "max": min(MAX_BUFFER_ITEMS, document[field])}
    if input_kind == "buffer" and input_type == "u8" and field == "max_bytes":
        return {"min": 0, "max": min(MAX_BYTE_BUFFER_BYTES, document[field])}
    raise FbuError(
        "E_CAPSULE_TARGET",
        f"input ID {program.input.id} has no editable field {field!r}",
        hint="Choose a bound field advertised for this input revision.",
    )


def _target(program: Program, node_id: int, field: str) -> Dict[str, Any]:
    if isinstance(node_id, bool) or not isinstance(node_id, int):
        raise FbuError("E_CAPSULE_TARGET", "capsule target ID must be an integer")
    if not isinstance(field, str) or not field:
        raise FbuError("E_CAPSULE_TARGET", "capsule field must be a nonempty string")
    if node_id == program.input.id:
        input_document = program.input.to_dict()
        if field not in input_document:
            raise FbuError("E_CAPSULE_TARGET", f"input has no field {field!r}")
        return {
            "kind": "bound",
            "id": node_id,
            "field": field,
            "current": input_document[field],
            "domain": _domain_for_input(program, field),
        }
    node = program.node_map.get(node_id)
    if node is None:
        raise FbuError(
            "E_CAPSULE_TARGET",
            f"unknown node ID {node_id}",
            details={"available": _all_ids(program)},
        )
    if node.op == "parity" and field == "value":
        return {
            "kind": "attr",
            "id": node_id,
            "field": field,
            "current": node.attrs.get(field),
            "domain": {"enum": [0, 1]},
        }
    raise FbuError(
        "E_CAPSULE_TARGET",
        f"node ID {node_id} has no capsule-editable field {field!r}",
        hint="Use a structured patch for edits outside the compact capsule vocabulary.",
    )


def create_edit_capsule(program: Program, node_id: int, field: str) -> Dict[str, Any]:
    """Bind one editable value to an exact module without exposing patch bookkeeping."""

    target = _target(program, node_id, field)
    return {
        "schema": CAPSULE_SCHEMA,
        "base_sha256": content_hash(program),
        "target": target,
        "consumers": usage_slice(program, node_id, "consumers")["consumers"],
        "reply": {"v": "integer"},
    }


def compact_agent_view(capsule: Mapping[str, Any], request: str) -> Dict[str, Any]:
    """Return only the facts an agent needs to choose the replacement value."""

    if not isinstance(request, str) or not request:
        raise FbuError("E_CAPSULE_REQUEST", "capsule request must be a nonempty string")
    if not isinstance(capsule, dict) or set(capsule) != CAPSULE_FIELDS:
        raise FbuError("E_CAPSULE_FIELDS", "edit capsule has invalid fields")
    if capsule.get("schema") != CAPSULE_SCHEMA or capsule.get("reply") != {"v": "integer"}:
        raise FbuError("E_CAPSULE_SCHEMA", "edit capsule has an invalid schema or reply contract")
    base_sha256 = capsule.get("base_sha256")
    if (
        not isinstance(base_sha256, str)
        or len(base_sha256) != 64
        or any(character not in "0123456789abcdef" for character in base_sha256)
    ):
        raise FbuError("E_CAPSULE_BASE", "edit capsule has an invalid base hash")
    target = capsule.get("target")
    consumers = capsule.get("consumers")
    if not isinstance(target, dict) or set(target) != TARGET_FIELDS:
        raise FbuError("E_CAPSULE_FIELDS", "capsule target has invalid fields")
    if not isinstance(consumers, list):
        raise FbuError("E_CAPSULE_FIELDS", "capsule consumers must be a list")
    kind = "a" if target["kind"] == "attr" else "b"
    domain = target["domain"]
    if not isinstance(domain, dict):
        raise FbuError("E_CAPSULE_FIELDS", "capsule domain must be an object")
    allowed = domain.get("enum", [domain.get("min"), domain.get("max")])
    return {
        "q": request,
        "e": [kind, target["id"], target["field"], target["current"], allowed],
        "c": consumers,
    }


def _validate_capsule(program: Program, capsule: Mapping[str, Any]) -> Dict[str, Any]:
    if not isinstance(capsule, dict) or set(capsule) != CAPSULE_FIELDS:
        raise FbuError("E_CAPSULE_FIELDS", "edit capsule has invalid fields")
    if capsule.get("schema") != CAPSULE_SCHEMA:
        raise FbuError("E_CAPSULE_SCHEMA", f"unsupported capsule schema {capsule.get('schema')!r}")
    target = capsule.get("target")
    if not isinstance(target, dict) or set(target) != TARGET_FIELDS:
        raise FbuError("E_CAPSULE_FIELDS", "capsule target has invalid fields")
    expected = create_edit_capsule(program, target.get("id"), target.get("field"))
    if capsule != expected:
        if capsule.get("base_sha256") != expected["base_sha256"]:
            raise FbuError(
                "E_CAPSULE_BASE",
                "edit capsule does not match the current module",
                hint="Generate a new capsule from the current module.",
                details={"module_sha256": expected["base_sha256"]},
            )
        raise FbuError(
            "E_CAPSULE_TAMPERED",
            "edit capsule metadata does not match the current module",
            hint="Use the exact capsule emitted by the compiler.",
        )
    return target


def _replacement(response: Mapping[str, Any], domain: Mapping[str, Any]) -> int:
    if not isinstance(response, dict) or set(response) != REPLY_FIELDS:
        raise FbuError(
            "E_CAPSULE_RESPONSE",
            'capsule response must contain only an integer field named "v"',
            hint='Return JSON in the form {"v":1}.',
        )
    value = response.get("v")
    if isinstance(value, bool) or not isinstance(value, int):
        raise FbuError("E_CAPSULE_VALUE", "capsule replacement must be an integer")
    allowed = domain.get("enum")
    if isinstance(allowed, list):
        if value not in allowed:
            raise FbuError(
                "E_CAPSULE_VALUE",
                f"capsule replacement must be one of {allowed}",
                details={"allowed": allowed},
            )
        return value
    minimum = domain.get("min")
    maximum = domain.get("max")
    if not isinstance(minimum, int) or not isinstance(maximum, int) or not minimum <= value <= maximum:
        raise FbuError(
            "E_CAPSULE_VALUE",
            f"capsule replacement must be between {minimum} and {maximum}",
            details={"minimum": minimum, "maximum": maximum},
        )
    return value


def expand_edit_capsule(
    program: Program,
    capsule: Mapping[str, Any],
    response: Mapping[str, Any],
) -> Dict[str, Any]:
    """Expand a one-value response into a complete checked patch v1 transaction."""

    target = _validate_capsule(program, capsule)
    value = _replacement(response, target["domain"])
    kind = target["kind"]
    if kind == "attr":
        operation = {
            "op": "set_attr",
            "node": target["id"],
            "key": target["field"],
            "expect": target["current"],
            "value": value,
        }
        interface_changed = False
    else:
        operation = {
            "op": "set_input_bound",
            "field": target["field"],
            "expect": target["current"],
            "value": value,
        }
        interface_changed = True
    static = analyze(program)
    target_id = target["id"]
    return {
        "schema": "femtobun.patch/1",
        "base_sha256": capsule["base_sha256"],
        "ops": [operation],
        "envelope": {
            "interface_unchanged": not interface_changed,
            "touch_nodes": [target_id],
        },
        "assert": {
            "changed_nodes": [target_id],
            "unchanged_nodes": [node_id for node_id in _all_ids(program) if node_id != target_id],
            "interface_changed": interface_changed,
            "schema": program.schema,
            "effects": static["contract"]["effects"],
            "heap_bytes_max": static["static"]["heap_bytes"],
            "input_passes_max": static["static"]["input_passes"],
            "dynamic_allocations_max": static["static"]["dynamic_allocations"],
            "lowering_rule": static["lowering"]["rule"],
        },
    }


def apply_edit_capsule(
    program: Program,
    capsule: Mapping[str, Any],
    response: Mapping[str, Any],
) -> Tuple[Program, Dict[str, Any], Dict[str, Any]]:
    """Expand and atomically verify one compact response."""

    patch = expand_edit_capsule(program, capsule, response)
    result, preview = prepare_transaction(program, patch)
    return result, preview, patch
