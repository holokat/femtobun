"""Stable-ID inspection, semantic diffing, and atomic patch transactions."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Set, Tuple

from .codec import content_hash
from .lower import analyze
from .model import (
    FbuError,
    MAX_U32_ID,
    PATCH_SCHEMA_V0,
    PATCH_SCHEMA_V1,
    Program,
    program_from_dict,
)


PATCH_REQUIRED = {"schema", "base_sha256", "ops"}
PATCH_FIELDS_V0 = {"schema", "base_sha256", "ops", "envelope"}
PATCH_FIELDS_V1 = PATCH_FIELDS_V0 | {"assert"}
ENVELOPE_FIELDS = {"interface_unchanged", "touch_nodes"}
ASSERTION_FIELDS = {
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
}
OP_FIELDS = {
    "set_attr": {"op", "node", "key", "expect", "value"},
    "replace_arg": {"op", "node", "slot", "expect", "value"},
    "set_input_bound": {"op", "field", "expect", "value"},
    "set_output": {"op", "expect", "value"},
    "add_node": {"op", "value"},
    "remove_node": {"op", "node", "expect"},
}


def _dependency_ids(program: Program, node_id: int) -> Set[int]:
    found: Set[int] = set()
    if node_id == program.input.id:
        return found
    pending = list(program.node_map[node_id].args)
    while pending:
        value_id = pending.pop()
        if value_id in found:
            continue
        found.add(value_id)
        if value_id != program.input.id:
            pending.extend(program.node_map[value_id].args)
    return found


def _consumer_ids(program: Program, node_id: int) -> Set[int]:
    reverse: Dict[int, Set[int]] = {}
    for node in program.nodes:
        for argument in node.args:
            reverse.setdefault(argument, set()).add(node.id)
    found: Set[int] = set()
    pending = list(reverse.get(node_id, ()))
    while pending:
        consumer = pending.pop()
        if consumer in found:
            continue
        found.add(consumer)
        pending.extend(reverse.get(consumer, ()))
    return found


def usage_slice(program: Program, node_id: int, direction: str = "both") -> Dict[str, Any]:
    """Return the transitive dependencies and consumers around one stable ID."""

    if direction not in {"dependencies", "consumers", "both"}:
        raise FbuError(
            "E_QUERY_DIRECTION",
            f"unsupported query direction {direction!r}",
            hint="Use dependencies, consumers, or both.",
            details={"allowed": ["dependencies", "consumers", "both"]},
        )
    if node_id != program.input.id and node_id not in program.node_map:
        raise FbuError(
            "E_NODE_ID",
            f"unknown node ID {node_id}",
            hint="Inspect the module and choose an ID from its input or nodes.",
            details={"available": [program.input.id, *sorted(program.node_map)]},
        )

    dependencies = _dependency_ids(program, node_id) if direction != "consumers" else set()
    consumers = _consumer_ids(program, node_id) if direction != "dependencies" else set()
    related = {node_id, *dependencies, *consumers}
    boundary = {
        argument
        for item in related
        if item in program.node_map
        for argument in program.node_map[item].args
        if argument not in related
    }
    return {
        "schema": "femtobun.query/0",
        "program_id": program.program_id,
        "sha256": content_hash(program),
        "root": node_id,
        "direction": direction,
        "dependencies": sorted(dependencies),
        "consumers": sorted(consumers),
        "boundary_ids": sorted(boundary),
        "input": program.input.to_dict() if program.input.id in related else None,
        "nodes": [
            program.node_map[item].to_dict()
            for item in sorted(related)
            if item in program.node_map
        ],
        "program_output": program.output,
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

    result, _ = prepare_transaction(program, patch)
    return result


def preview_transaction(program: Program, patch: Mapping[str, Any]) -> Dict[str, Any]:
    """Verify a patch and report its exact impact without writing a module."""

    _, preview = prepare_transaction(program, patch)
    return preview


def prepare_transaction(
    program: Program,
    patch: Mapping[str, Any],
) -> Tuple[Program, Dict[str, Any]]:
    schema = patch.get("schema")
    if schema == PATCH_SCHEMA_V0:
        patch_fields = PATCH_FIELDS_V0
    elif schema == PATCH_SCHEMA_V1:
        patch_fields = PATCH_FIELDS_V1
    else:
        raise FbuError(
            "E_PATCH_SCHEMA",
            f"unsupported patch schema {schema!r}",
            hint=f"Use {PATCH_SCHEMA_V1!r} for new patches.",
            details={"supported": [PATCH_SCHEMA_V0, PATCH_SCHEMA_V1]},
        )
    _check_fields(patch, PATCH_REQUIRED, patch_fields, "patch")
    expected_hash = patch.get("base_sha256")
    if (
        not isinstance(expected_hash, str)
        or len(expected_hash) != 64
        or any(character not in "0123456789abcdef" for character in expected_hash)
    ):
        raise FbuError("E_PATCH_BASE", "base_sha256 must be 64 lowercase hexadecimal characters")
    actual_hash = content_hash(program)
    if expected_hash != actual_hash:
        raise FbuError(
            "E_PATCH_BASE",
            f"base hash mismatch: expected {expected_hash}, got {actual_hash}",
            hint="Re-read the module, rebuild the patch against its current hash, and retry.",
            details={"patch_base_sha256": expected_hash, "module_sha256": actual_hash},
        )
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
            supported_ops = sorted(OP_FIELDS)
            raise FbuError(
                "E_PATCH_OPCODE",
                f"unsupported patch operation {kind!r} at index {index}",
                hint="Choose an operation advertised by fbu capabilities.",
                details={"operation_index": index, "supported": supported_ops},
            )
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
        touched = _touched_ids(program, result)
        if not touched.issubset(set(allowed)):
            forbidden = sorted(touched - set(allowed))
            raise FbuError(
                "E_PATCH_ENVELOPE",
                f"transaction touched forbidden nodes {forbidden}",
                hint="Expand envelope.touch_nodes or reduce the patch footprint.",
                details={"forbidden_nodes": forbidden, "touched_nodes": sorted(touched)},
            )

    preview = _transaction_preview(program, result)
    if schema == PATCH_SCHEMA_V1:
        assertions = patch.get("assert", {})
        _check_assertions(result, assertions, preview)
        preview["assertions"] = {"checked": sorted(assertions), "passed": True}
    else:
        preview["assertions"] = {"checked": [], "passed": True}
    return result, preview


def _touched_ids(before: Program, after: Program) -> Set[int]:
    difference = semantic_diff(before, after)
    touched = {item["id"] for item in difference["modified"]}
    touched.update(item["id"] for item in difference["added"])
    touched.update(item["id"] for item in difference["removed"])
    if before.input != after.input:
        touched.update({before.input.id, after.input.id})
    if before.output != after.output:
        touched.update({before.output, after.output})
    return touched


def _transaction_preview(before: Program, after: Program) -> Dict[str, Any]:
    difference = semantic_diff(before, after)
    touched = _touched_ids(before, after)
    affected: Set[int] = set()
    for node_id in touched:
        if node_id == before.input.id or node_id in before.node_map:
            affected.update(_consumer_ids(before, node_id))
        if node_id == after.input.id or node_id in after.node_map:
            affected.update(_consumer_ids(after, node_id))
    affected.difference_update(touched)

    before_analysis = analyze(before)
    after_analysis = analyze(after)
    return {
        "schema": "femtobun.preview/0",
        "valid": True,
        "base_sha256": content_hash(before),
        "result_sha256": content_hash(after),
        "diff": difference,
        "impact": {
            "touched_nodes": sorted(touched),
            "affected_consumers": sorted(affected),
            "interface_changed": difference["interface_changed"],
        },
        "contract_delta": _mapping_delta(
            before.to_dict()["contract"],
            after.to_dict()["contract"],
        ),
        "resource_delta": _mapping_delta(
            before_analysis["static"],
            after_analysis["static"],
        ),
        "lowering_delta": _mapping_delta(
            before_analysis["lowering"],
            after_analysis["lowering"],
        ),
        "result_analysis": after_analysis,
    }


def _mapping_delta(before: Mapping[str, Any], after: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        key: {"before": before.get(key), "after": after.get(key)}
        for key in sorted(set(before) | set(after))
        if not _same_json_value(before.get(key), after.get(key))
    }


def _check_assertions(
    result: Program,
    assertions: Any,
    preview: Mapping[str, Any],
) -> None:
    if not isinstance(assertions, dict):
        raise FbuError("E_PATCH_ASSERT", "patch.assert must be an object")
    _check_fields(assertions, set(), ASSERTION_FIELDS, "patch.assert")
    analysis = preview["result_analysis"]
    static = analysis["static"]
    lowering = analysis["lowering"]
    touched = set(preview["impact"]["touched_nodes"])

    checks = {
        "result_sha256": content_hash(result),
        "interface_changed": preview["impact"]["interface_changed"],
        "schema": result.schema,
        "effects": result.to_dict()["contract"]["effects"],
        "lowering_rule": lowering["rule"],
    }
    for field, actual in checks.items():
        if field in assertions and not _same_json_value(actual, assertions[field]):
            _assertion_failure(field, assertions[field], actual)

    if "changed_nodes" in assertions:
        expected_changed = sorted(_id_list(assertions["changed_nodes"], "changed_nodes"))
        if expected_changed != sorted(touched):
            _assertion_failure("changed_nodes", expected_changed, sorted(touched))

    if "unchanged_nodes" in assertions:
        unchanged = _id_list(assertions["unchanged_nodes"], "unchanged_nodes")
        changed = sorted(set(unchanged) & touched)
        if changed:
            raise FbuError(
                "E_PATCH_ASSERT",
                f"assertion 'unchanged_nodes' was violated by nodes {changed}",
                hint="Inspect the dry-run preview, then reduce the patch footprint or update the assertion.",
                details={"assertion": "unchanged_nodes", "changed": changed},
            )

    limit_fields = {
        "heap_bytes_max": "heap_bytes",
        "input_passes_max": "input_passes",
        "dynamic_allocations_max": "dynamic_allocations",
    }
    for assertion_field, analysis_field in limit_fields.items():
        if assertion_field not in assertions:
            continue
        maximum = assertions[assertion_field]
        if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 0:
            raise FbuError(
                "E_PATCH_ASSERT",
                f"{assertion_field} must be a nonnegative integer",
                hint="Use an integer resource ceiling advertised by fbu capabilities.",
            )
        actual = static[analysis_field]
        if actual > maximum:
            _assertion_failure(assertion_field, maximum, actual)


def _id_list(value: Any, field: str) -> list[int]:
    if not isinstance(value, list):
        raise FbuError("E_PATCH_ASSERT", f"{field} must be a list of IDs")
    return [_patch_id(item, f"{field}[]") for item in value]


def _assertion_failure(field: str, expected: Any, actual: Any) -> None:
    raise FbuError(
        "E_PATCH_ASSERT",
        f"assertion {field!r} expected {expected!r}, found {actual!r}",
        hint="Inspect the dry-run preview, then update the patch or its assertion.",
        details={"assertion": field, "expected": expected, "actual": actual},
    )


def _find_node(document: Dict[str, Any], node_id: Any) -> Dict[str, Any]:
    for node in document["nodes"]:
        if node["id"] == node_id:
            return node
    raise FbuError(
        "E_NODE_ID",
        f"unknown node ID {node_id!r}",
        hint="Inspect or query the current module before constructing the patch.",
        details={"available": sorted(item["id"] for item in document["nodes"])},
    )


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
            hint="Re-inspect the target and rebuild this compare-and-swap operation.",
            details={"operation_index": index, "expected": expected, "actual": actual},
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
