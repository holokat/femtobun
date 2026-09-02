"""Stable-ID inspection, semantic diffing, and atomic patch transactions."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Set

from .codec import content_hash
from .model import FbuError, MAX_U32_ID, PATCH_SCHEMA, Program, program_from_dict


PATCH_FIELDS = {"schema", "base_sha256", "ops", "envelope"}
PATCH_REQUIRED = {"schema", "base_sha256", "ops"}
ENVELOPE_FIELDS = {"interface_unchanged", "touch_nodes"}
OP_FIELDS = {
    "set_attr": {"op", "node", "key", "expect", "value"},
    "replace_arg": {"op", "node", "slot", "expect", "value"},
    "set_input_bound": {"op", "field", "expect", "value"},
    "set_output": {"op", "expect", "value"},
    "add_node": {"op", "value"},
    "remove_node": {"op", "node", "expect"},
}


def dependency_slice(program: Program, node_id: int) -> Dict[str, Any]:
    nodes = program.node_map
    if node_id != program.input.id and node_id not in nodes:
        raise FbuError("E_NODE_ID", f"unknown node ID {node_id}")
    found: Set[int] = set()

    def visit(value_id: int) -> None:
        if value_id == program.input.id or value_id in found:
            return
        node = nodes[value_id]
        found.add(value_id)
        for arg in node.args:
            visit(arg)

    visit(node_id)
    return {
        "program_id": program.program_id,
        "sha256": content_hash(program),
        "root": node_id,
        "input": program.input.to_dict(),
        "nodes": [nodes[item].to_dict() for item in sorted(found)],
    }


def semantic_diff(before: Program, after: Program) -> Dict[str, Any]:
    before_nodes = before.node_map
    after_nodes = after.node_map
    before_ids = set(before_nodes)
    after_ids = set(after_nodes)
    modified = []
    for node_id in sorted(before_ids & after_ids):
        left = before_nodes[node_id].to_dict()
        right = after_nodes[node_id].to_dict()
        if left != right:
            modified.append({"id": node_id, "before": left, "after": right})
    return {
        "before_sha256": content_hash(before),
        "after_sha256": content_hash(after),
        "interface_changed": before.input != after.input or before.output != after.output,
        "added": [after_nodes[item].to_dict() for item in sorted(after_ids - before_ids)],
        "removed": [before_nodes[item].to_dict() for item in sorted(before_ids - after_ids)],
        "modified": modified,
    }


def apply_transaction(program: Program, patch: Mapping[str, Any]) -> Program:
    """Apply a compare-and-swap patch and verify the complete result atomically."""

    _check_fields(patch, PATCH_REQUIRED, PATCH_FIELDS, "patch")
    if patch.get("schema") != PATCH_SCHEMA:
        raise FbuError("E_PATCH_SCHEMA", f"patch schema must equal {PATCH_SCHEMA!r}")
    expected_hash = patch.get("base_sha256")
    if (
        not isinstance(expected_hash, str)
        or len(expected_hash) != 64
        or any(character not in "0123456789abcdef" for character in expected_hash)
    ):
        raise FbuError("E_PATCH_BASE", "base_sha256 must be 64 lowercase hexadecimal characters")
    actual_hash = content_hash(program)
    if expected_hash != actual_hash:
        raise FbuError("E_PATCH_BASE", f"base hash mismatch: expected {expected_hash}, got {actual_hash}")
    ops = patch.get("ops")
    if not isinstance(ops, list) or not ops:
        raise FbuError("E_PATCH_OPS", "patch.ops must be a nonempty list")

    envelope = patch.get("envelope", {})
    if not isinstance(envelope, dict):
        raise FbuError("E_PATCH_ENVELOPE", "patch.envelope must be an object")
    _check_fields(envelope, set(), ENVELOPE_FIELDS, "patch.envelope")
    interface_unchanged = envelope.get("interface_unchanged", False)
    if not isinstance(interface_unchanged, bool):
        raise FbuError("E_PATCH_ENVELOPE", "interface_unchanged must be a boolean")
    allowed = envelope.get("touch_nodes")
    if allowed is not None:
        if not isinstance(allowed, list):
            raise FbuError("E_PATCH_ENVELOPE", "touch_nodes must be a list of IDs")
        for item in allowed:
            _patch_id(item, "touch_nodes[]")

    document = program.to_dict()
    for index, operation in enumerate(ops):
        if not isinstance(operation, dict):
            raise FbuError("E_PATCH_OP", f"patch operation {index} must be an object")
        kind = operation.get("op")
        if not isinstance(kind, str):
            raise FbuError("E_PATCH_OPCODE", f"patch operation {index} requires a string opcode")
        fields = OP_FIELDS.get(kind)
        if fields is None:
            raise FbuError("E_PATCH_OPCODE", f"unsupported patch operation {kind!r} at index {index}")
        _check_fields(operation, fields, fields, f"patch operation {index}")
        if kind == "set_attr":
            node = _find_node(document, _patch_id(operation["node"], "node"))
            key = operation.get("key")
            if not isinstance(key, str) or not key:
                raise FbuError("E_PATCH_FIELD", f"attribute key must be a nonempty string in operation {index}")
            attrs = node.setdefault("attrs", {})
            _compare(attrs.get(key), operation["expect"], index)
            attrs[key] = operation["value"]
        elif kind == "replace_arg":
            node = _find_node(document, _patch_id(operation["node"], "node"))
            slot = operation["slot"]
            if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot < len(node["args"]):
                raise FbuError("E_PATCH_SLOT", f"invalid argument slot in operation {index}")
            _compare(node["args"][slot], _patch_id(operation["expect"], "expect"), index)
            node["args"][slot] = _patch_id(operation["value"], "value")
        elif kind == "set_input_bound":
            field = operation["field"]
            input_document = document["inputs"][0]
            if input_document.get("kind") == "scalar":
                allowed_fields = {"min", "max"}
            elif input_document.get("type") == "u64":
                allowed_fields = {"max_items"}
            else:
                allowed_fields = {"max_bytes"}
            if not isinstance(field, str) or field not in allowed_fields:
                raise FbuError("E_PATCH_FIELD", f"invalid input bound field in operation {index}")
            if any(
                isinstance(operation[name], bool) or not isinstance(operation[name], int)
                for name in ("expect", "value")
            ):
                raise FbuError("E_PATCH_VALUE", f"input bounds must be integers in operation {index}")
            _compare(input_document[field], operation["expect"], index)
            input_document[field] = operation["value"]
        elif kind == "set_output":
            _compare(document["output"], _patch_id(operation["expect"], "expect"), index)
            document["output"] = _patch_id(operation["value"], "value")
        elif kind == "add_node":
            value = operation["value"]
            if not isinstance(value, dict):
                raise FbuError("E_PATCH_VALUE", f"add_node value must be an object in operation {index}")
            document["nodes"].append(value)
        elif kind == "remove_node":
            node = _find_node(document, _patch_id(operation["node"], "node"))
            if not isinstance(operation["expect"], dict):
                raise FbuError("E_PATCH_VALUE", f"remove_node expect must be an object in operation {index}")
            _compare(node, operation["expect"], index)
            document["nodes"] = [item for item in document["nodes"] if item["id"] != node["id"]]

    result = program_from_dict(document)
    if interface_unchanged:
        if result.input != program.input or result.output != program.output:
            raise FbuError("E_PATCH_ENVELOPE", "transaction changed the public interface")
    if allowed is not None:
        difference = semantic_diff(program, result)
        touched = {item["id"] for item in difference["modified"]}
        touched.update(item["id"] for item in difference["added"])
        touched.update(item["id"] for item in difference["removed"])
        if program.input != result.input:
            touched.add(program.input.id)
        if program.output != result.output:
            touched.update({program.output, result.output})
        if not touched.issubset(set(allowed)):
            raise FbuError("E_PATCH_ENVELOPE", f"transaction touched forbidden nodes {sorted(touched - set(allowed))}")
    return result


def _find_node(document: Dict[str, Any], node_id: Any) -> Dict[str, Any]:
    for node in document["nodes"]:
        if node["id"] == node_id:
            return node
    raise FbuError("E_NODE_ID", f"unknown node ID {node_id!r}")


def _patch_id(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= MAX_U32_ID:
        raise FbuError("E_PATCH_VALUE", f"{field} must be a nonzero u32 ID")
    return value


def _check_fields(
    value: Mapping[str, Any],
    required: Set[str],
    allowed: Set[str],
    context: str,
) -> None:
    missing = sorted(required - set(value))
    unknown = sorted(set(value) - allowed)
    if missing or unknown:
        details = []
        if missing:
            details.append(f"missing {missing}")
        if unknown:
            details.append(f"unknown {unknown}")
        raise FbuError("E_PATCH_FIELDS", f"{context} has {', '.join(details)}")


def _compare(actual: Any, expected: Any, index: int) -> None:
    if not _same_json_value(actual, expected):
        raise FbuError(
            "E_PATCH_PRECONDITION",
            f"operation {index} expected {expected!r}, found {actual!r}",
        )


def _same_json_value(left: Any, right: Any) -> bool:
    """Compare JSON values without Python's bool/int or int/float coercions."""

    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return set(left) == set(right) and all(
            _same_json_value(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _same_json_value(left_item, right_item)
            for left_item, right_item in zip(left, right)
        )
    return left == right
