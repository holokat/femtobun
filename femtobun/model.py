"""Typed graph model and verifier for Femtobun programs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple, Union


SCHEMA_V0 = "femtobun.ir/0"
SCHEMA_V1 = "femtobun.ir/1"
SCHEMA_V2 = "femtobun.ir/2"
SCHEMA_V3 = "femtobun.ir/3"
SCHEMA = SCHEMA_V0
SCHEMAS = {SCHEMA_V0, SCHEMA_V1, SCHEMA_V2, SCHEMA_V3}
PATCH_SCHEMA_V0 = "femtobun.patch/0"
PATCH_SCHEMA_V1 = "femtobun.patch/1"
PATCH_SCHEMA = PATCH_SCHEMA_V0
PATCH_SCHEMAS = {PATCH_SCHEMA_V0, PATCH_SCHEMA_V1}
MAX_U32_ID = (1 << 32) - 1
MAX_RANGE_END = 1 << 32
MAX_BUFFER_ITEMS = 1 << 24
MAX_BYTE_BUFFER_BYTES = 1 << 29
MAX_NODES = 5
CLF_NODE_COUNT = 2
CHECKED_SUM_NODE_COUNT = 2
OPS = {
    "range",
    "elements",
    "parity",
    "square",
    "filter",
    "sum",
    "clf_parse",
    "clf_reduce",
    "checked_sum",
}
CLF_OPS = {"clf_parse", "clf_reduce"}
CHECKED_SUM_OPS = {"elements", "checked_sum"}
LEGACY_OPS = OPS - CLF_OPS - {"checked_sum"}


class FbuError(ValueError):
    """A structured error intended for both agents and humans."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        node_id: int | None = None,
        hint: str | None = None,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.node_id = node_id
        self.hint = hint
        self.details = dict(details) if details is not None else None

    def as_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.node_id is not None:
            result["node_id"] = self.node_id
        if self.hint is not None:
            result["hint"] = self.hint
        if self.details is not None:
            result["details"] = self.details
        return result


def _require_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FbuError("E_TYPE", f"{field} must be an integer")
    return value


def _require_id(value: Any, field: str) -> int:
    result = _require_int(value, field)
    if not 0 < result <= MAX_U32_ID:
        raise FbuError("E_ID_RANGE", f"{field} must be between 1 and {MAX_U32_ID}")
    return result


def _require_short_utf8(value: Any, field: str, code: str) -> str:
    if not isinstance(value, str) or not value:
        raise FbuError(code, f"{field} must be 1 to 255 UTF-8 bytes")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise FbuError(code, f"{field} must be valid UTF-8") from error
    if size > 255:
        raise FbuError(code, f"{field} must be 1 to 255 UTF-8 bytes")
    return value


@dataclass(frozen=True)
class ScalarInput:
    id: int
    name: str
    minimum: int
    maximum: int

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ScalarInput":
        if raw.get("kind") != "scalar" or raw.get("type") != "u64":
            raise FbuError("E_INPUT_TYPE", "v0 accepts one scalar u64 input")
        input_id = _require_id(raw.get("id"), "input.id")
        name = _require_short_utf8(raw.get("name"), "input.name", "E_INPUT_NAME")
        minimum = _require_int(raw.get("min"), "input.min")
        maximum = _require_int(raw.get("max"), "input.max")
        if minimum != 0 or maximum < 0 or maximum > MAX_RANGE_END:
            raise FbuError(
                "E_INPUT_BOUND",
                f"v0 requires min=0 and 0 <= max <= {MAX_RANGE_END}",
            )
        return cls(input_id, name, minimum, maximum)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": "scalar",
            "type": "u64",
            "min": self.minimum,
            "max": self.maximum,
        }


@dataclass(frozen=True)
class BufferInput:
    id: int
    name: str
    maximum_items: int

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "BufferInput":
        if raw.get("kind") != "buffer" or raw.get("type") != "u64":
            raise FbuError("E_INPUT_TYPE", "v1 and v3 accept one u64 buffer input")
        input_id = _require_id(raw.get("id"), "input.id")
        name = _require_short_utf8(raw.get("name"), "input.name", "E_INPUT_NAME")
        maximum_items = _require_int(raw.get("max_items"), "input.max_items")
        if not 0 <= maximum_items <= MAX_BUFFER_ITEMS:
            raise FbuError(
                "E_INPUT_BOUND",
                f"u64 buffers require 0 <= max_items <= {MAX_BUFFER_ITEMS}",
            )
        return cls(input_id, name, maximum_items)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": "buffer",
            "type": "u64",
            "max_items": self.maximum_items,
        }


@dataclass(frozen=True)
class ByteBufferInput:
    id: int
    name: str
    maximum_bytes: int

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ByteBufferInput":
        if raw.get("kind") != "buffer" or raw.get("type") != "u8":
            raise FbuError("E_INPUT_TYPE", "v2 accepts one u8 buffer input")
        input_id = _require_id(raw.get("id"), "input.id")
        name = _require_short_utf8(raw.get("name"), "input.name", "E_INPUT_NAME")
        maximum_bytes = _require_int(raw.get("max_bytes"), "input.max_bytes")
        if not 0 <= maximum_bytes <= MAX_BYTE_BUFFER_BYTES:
            raise FbuError(
                "E_INPUT_BOUND",
                f"v2 requires 0 <= max_bytes <= {MAX_BYTE_BUFFER_BYTES}",
            )
        return cls(input_id, name, maximum_bytes)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": "buffer",
            "type": "u8",
            "max_bytes": self.maximum_bytes,
        }


ProgramInput = Union[ScalarInput, BufferInput, ByteBufferInput]


@dataclass(frozen=True)
class Node:
    id: int
    op: str
    args: Tuple[int, ...]
    attrs: Mapping[str, Any]

    @classmethod
    def from_dict(
        cls, raw: Mapping[str, Any], *, allowed_ops: set[str] = OPS
    ) -> "Node":
        node_id = _require_id(raw.get("id"), "node.id")
        op = raw.get("op")
        if not isinstance(op, str) or op not in allowed_ops:
            raise FbuError("E_OPCODE", f"unsupported opcode {op!r}", node_id=node_id)
        args_raw = raw.get("args", [])
        if not isinstance(args_raw, list):
            raise FbuError("E_ARGS", "node.args must be a list", node_id=node_id)
        args = tuple(_require_id(arg, "node.args[]") for arg in args_raw)
        attrs_raw = raw.get("attrs", {})
        if not isinstance(attrs_raw, dict):
            raise FbuError("E_ATTRS", "node.attrs must be an object", node_id=node_id)
        attrs = dict(attrs_raw)
        if op == "parity":
            parity_value = attrs.get("value")
            if (
                set(attrs) != {"value"}
                or isinstance(parity_value, bool)
                or not isinstance(parity_value, int)
                or parity_value not in (0, 1)
            ):
                raise FbuError(
                    "E_PARITY",
                    "parity requires attrs.value equal to 0 or 1",
                    node_id=node_id,
                )
        elif attrs:
            raise FbuError("E_ATTRS", f"{op} accepts no attributes", node_id=node_id)
        return cls(node_id, op, args, attrs)

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {"id": self.id, "op": self.op, "args": list(self.args)}
        if self.attrs:
            result["attrs"] = dict(sorted(self.attrs.items()))
        return result


@dataclass(frozen=True)
class Program:
    program_id: str
    input: ProgramInput
    nodes: Tuple[Node, ...]
    output: int
    schema: str = SCHEMA_V0

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Program":
        schema = raw.get("schema")
        if not isinstance(schema, str) or schema not in SCHEMAS:
            raise FbuError("E_SCHEMA", f"schema must be one of {sorted(SCHEMAS)!r}")
        program_id = _require_short_utf8(raw.get("program_id"), "program_id", "E_PROGRAM_ID")

        inputs = raw.get("inputs")
        if not isinstance(inputs, list) or len(inputs) != 1 or not isinstance(inputs[0], dict):
            raise FbuError("E_INPUT_COUNT", "Femtobun requires exactly one input")
        program_input: ProgramInput
        if schema == SCHEMA_V0:
            program_input = ScalarInput.from_dict(inputs[0])
        elif schema in (SCHEMA_V1, SCHEMA_V3):
            program_input = BufferInput.from_dict(inputs[0])
        else:  # SCHEMA_V2
            program_input = ByteBufferInput.from_dict(inputs[0])

        nodes_raw = raw.get("nodes")
        if not isinstance(nodes_raw, list) or not nodes_raw:
            raise FbuError("E_NODE_COUNT", "nodes must be a nonempty list")
        expected_node_count = (
            CLF_NODE_COUNT
            if schema == SCHEMA_V2
            else CHECKED_SUM_NODE_COUNT
            if schema == SCHEMA_V3
            else MAX_NODES
        )
        if len(nodes_raw) != expected_node_count:
            message = (
                f"v2 requires exactly {CLF_NODE_COUNT} nodes"
                if schema == SCHEMA_V2
                else f"v3 requires exactly {CHECKED_SUM_NODE_COUNT} nodes"
                if schema == SCHEMA_V3
                else f"Femtobun requires exactly {MAX_NODES} nodes"
            )
            raise FbuError(
                "E_NODE_COUNT",
                message,
            )
        nodes = tuple(
            sorted(
                (
                    Node.from_dict(
                        item,
                        allowed_ops=(
                            CLF_OPS
                            if schema == SCHEMA_V2
                            else CHECKED_SUM_OPS
                            if schema == SCHEMA_V3
                            else LEGACY_OPS
                        ),
                    )
                    for item in nodes_raw
                    if isinstance(item, dict)
                ),
                key=lambda node: node.id,
            )
        )
        if len(nodes) != len(nodes_raw):
            raise FbuError("E_NODE", "every node must be an object")

        output = _require_id(raw.get("output"), "output")
        contract = raw.get("contract")
        expected_contract = {
            "deterministic": True,
            "effects": [],
            "heap_bytes": 0,
            "overflow": "wrap_u64",
        }
        if (
            not isinstance(contract, dict)
            or set(contract) != set(expected_contract)
            or contract.get("deterministic") is not True
            or not isinstance(contract.get("effects"), list)
            or contract.get("effects") != []
            or isinstance(contract.get("heap_bytes"), bool)
            or not isinstance(contract.get("heap_bytes"), int)
            or contract.get("heap_bytes") != 0
            or not isinstance(contract.get("overflow"), str)
            or contract.get("overflow") != "wrap_u64"
        ):
            raise FbuError("E_CONTRACT", f"contract must equal {expected_contract!r}")

        result = cls(program_id, program_input, nodes, output, schema)
        result.verify()
        return result

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": self.schema,
            "program_id": self.program_id,
            "contract": {
                "deterministic": True,
                "effects": [],
                "heap_bytes": 0,
                "overflow": "wrap_u64",
            },
            "inputs": [self.input.to_dict()],
            "nodes": [node.to_dict() for node in sorted(self.nodes, key=lambda item: item.id)],
            "output": self.output,
        }

    @property
    def node_map(self) -> Dict[int, Node]:
        return {node.id: node for node in self.nodes}

    def verify(self) -> None:
        if not isinstance(self.schema, str) or self.schema not in SCHEMAS:
            raise FbuError("E_SCHEMA", f"schema must be one of {sorted(SCHEMAS)!r}")
        _require_short_utf8(self.program_id, "program_id", "E_PROGRAM_ID")
        _require_id(self.input.id, "input.id")
        _require_short_utf8(self.input.name, "input.name", "E_INPUT_NAME")
        if self.schema == SCHEMA_V0:
            if not isinstance(self.input, ScalarInput):
                raise FbuError("E_INPUT_TYPE", "v0 accepts one scalar u64 input")
            if (
                isinstance(self.input.minimum, bool)
                or not isinstance(self.input.minimum, int)
                or isinstance(self.input.maximum, bool)
                or not isinstance(self.input.maximum, int)
                or self.input.minimum != 0
                or not 0 <= self.input.maximum <= MAX_RANGE_END
            ):
                raise FbuError(
                    "E_INPUT_BOUND",
                    f"v0 requires min=0 and 0 <= max <= {MAX_RANGE_END}",
                )
        elif self.schema in (SCHEMA_V1, SCHEMA_V3):
            if not isinstance(self.input, BufferInput):
                version = "v1" if self.schema == SCHEMA_V1 else "v3"
                raise FbuError("E_INPUT_TYPE", f"{version} accepts one u64 buffer input")
            if (
                isinstance(self.input.maximum_items, bool)
                or not isinstance(self.input.maximum_items, int)
                or not 0 <= self.input.maximum_items <= MAX_BUFFER_ITEMS
            ):
                raise FbuError(
                    "E_INPUT_BOUND",
                    f"u64 buffers require 0 <= max_items <= {MAX_BUFFER_ITEMS}",
                )
        else:  # SCHEMA_V2
            if not isinstance(self.input, ByteBufferInput):
                raise FbuError("E_INPUT_TYPE", "v2 accepts one u8 buffer input")
            if (
                isinstance(self.input.maximum_bytes, bool)
                or not isinstance(self.input.maximum_bytes, int)
                or not 0 <= self.input.maximum_bytes <= MAX_BYTE_BUFFER_BYTES
            ):
                raise FbuError(
                    "E_INPUT_BOUND",
                    f"v2 requires 0 <= max_bytes <= {MAX_BYTE_BUFFER_BYTES}",
                )
        expected_node_count = (
            CLF_NODE_COUNT
            if self.schema == SCHEMA_V2
            else CHECKED_SUM_NODE_COUNT
            if self.schema == SCHEMA_V3
            else MAX_NODES
        )
        if len(self.nodes) != expected_node_count:
            message = (
                f"v2 requires exactly {CLF_NODE_COUNT} nodes"
                if self.schema == SCHEMA_V2
                else f"v3 requires exactly {CHECKED_SUM_NODE_COUNT} nodes"
                if self.schema == SCHEMA_V3
                else f"Femtobun requires exactly {MAX_NODES} nodes"
            )
            raise FbuError(
                "E_NODE_COUNT",
                message,
            )
        if [node.id for node in self.nodes] != sorted(node.id for node in self.nodes):
            raise FbuError("E_NODE_ORDER", "program nodes must have increasing IDs")
        _require_id(self.output, "output")
        for node in self.nodes:
            _require_id(node.id, "node.id")
            if not isinstance(node.op, str) or node.op not in OPS:
                raise FbuError("E_OPCODE", f"unsupported opcode {node.op!r}", node_id=node.id)
            allowed_ops = (
                CLF_OPS
                if self.schema == SCHEMA_V2
                else CHECKED_SUM_OPS
                if self.schema == SCHEMA_V3
                else LEGACY_OPS
            )
            if node.op not in allowed_ops:
                raise FbuError("E_OPCODE", f"unsupported opcode {node.op!r}", node_id=node.id)
            for arg in node.args:
                _require_id(arg, "node.args[]")
            if node.op == "parity":
                parity_value = node.attrs.get("value")
                if (
                    set(node.attrs) != {"value"}
                    or isinstance(parity_value, bool)
                    or not isinstance(parity_value, int)
                    or parity_value not in (0, 1)
                ):
                    raise FbuError(
                        "E_PARITY",
                        "parity requires attrs.value equal to 0 or 1",
                        node_id=node.id,
                    )
            elif node.attrs:
                raise FbuError("E_ATTRS", f"{node.op} accepts no attributes", node_id=node.id)

        all_ids = [self.input.id] + [node.id for node in self.nodes]
        if len(all_ids) != len(set(all_ids)):
            raise FbuError("E_DUPLICATE_ID", "input and node IDs must be unique")

        nodes = self.node_map
        if self.output not in nodes:
            raise FbuError("E_OUTPUT", "output must refer to a node")

        state: Dict[int, int] = {}
        if isinstance(self.input, ScalarInput):
            input_kind = "scalar_u64"
        elif isinstance(self.input, BufferInput):
            input_kind = "buffer_u64"
        else:
            input_kind = "buffer_u8"
        derived: Dict[int, Tuple[str, int | None]] = {self.input.id: (input_kind, None)}

        def infer(node_id: int) -> Tuple[str, int | None]:
            if node_id in derived:
                return derived[node_id]
            node = nodes.get(node_id)
            if node is None:
                raise FbuError("E_REFERENCE", f"unknown value ID {node_id}")
            if state.get(node_id) == 1:
                raise FbuError("E_CYCLE", "graph contains a cycle", node_id=node_id)
            state[node_id] = 1
            arg_types = [infer(arg) for arg in node.args]

            if node.op == "range":
                self._signature(node, arg_types, [("scalar_u64", None)])
                if node.args[0] != self.input.id:
                    raise FbuError("E_RANGE_INPUT", "range must consume the program input", node_id=node.id)
                result = ("stream_u64", node.id)
            elif node.op == "elements":
                self._signature(node, arg_types, [("buffer_u64", None)])
                if node.args[0] != self.input.id:
                    raise FbuError(
                        "E_BUFFER_INPUT",
                        "elements must consume the program input",
                        node_id=node.id,
                    )
                result = ("stream_u64", node.id)
            elif node.op == "parity":
                self._stream_signature(node, arg_types, ["stream_u64"])
                result = ("stream_bool", arg_types[0][1])
            elif node.op == "square":
                self._stream_signature(node, arg_types, ["stream_u64"])
                result = ("stream_u64", arg_types[0][1])
            elif node.op == "filter":
                self._stream_signature(node, arg_types, ["stream_u64", "stream_bool"])
                if arg_types[0][1] != arg_types[1][1]:
                    raise FbuError(
                        "E_STREAM_LINEAGE",
                        "filter values and mask must come from the same source",
                        node_id=node.id,
                    )
                result = ("stream_u64", arg_types[0][1])
            elif node.op == "sum":
                self._stream_signature(node, arg_types, ["stream_u64"])
                result = ("scalar_u64", None)
            elif node.op == "checked_sum":
                self._stream_signature(node, arg_types, ["stream_u64"])
                result = ("checked_sum_v0", None)
            elif node.op == "clf_parse":
                self._signature(node, arg_types, [("buffer_u8", None)])
                if node.args[0] != self.input.id:
                    raise FbuError(
                        "E_BUFFER_INPUT",
                        "clf_parse must consume the program input",
                        node_id=node.id,
                    )
                result = ("stream_clf_event", node.id)
            elif node.op == "clf_reduce":
                self._stream_signature(node, arg_types, ["stream_clf_event"])
                result = ("clf_summary_v0", None)
            else:  # pragma: no cover, guarded by construction
                raise FbuError("E_OPCODE", f"unsupported opcode {node.op!r}", node_id=node.id)

            state[node_id] = 2
            derived[node_id] = result
            return result

        output_type = infer(self.output)
        expected_output_type = {
            SCHEMA_V0: ("scalar_u64", None),
            SCHEMA_V1: ("scalar_u64", None),
            SCHEMA_V2: ("clf_summary_v0", None),
            SCHEMA_V3: ("checked_sum_v0", None),
        }[self.schema]
        if output_type != expected_output_type:
            expected_name = {
                SCHEMA_V0: "scalar u64",
                SCHEMA_V1: "scalar u64",
                SCHEMA_V2: "clf_summary_v0",
                SCHEMA_V3: "checked_sum_v0",
            }[self.schema]
            raise FbuError("E_OUTPUT_TYPE", f"output must be {expected_name}")

        reachable: set[int] = set()

        def visit(node_id: int) -> None:
            if node_id == self.input.id or node_id in reachable:
                return
            node = nodes[node_id]
            reachable.add(node_id)
            for arg in node.args:
                visit(arg)

        visit(self.output)
        dead = sorted(set(nodes) - reachable)
        if dead:
            raise FbuError("E_DEAD_NODE", f"unreachable nodes are forbidden: {dead}")
        if self.schema == SCHEMA_V0:
            self._verify_shape(nodes, "range", "v0")
        elif self.schema == SCHEMA_V1:
            self._verify_shape(nodes, "elements", "v1")
        elif self.schema == SCHEMA_V2:
            self._verify_clf_shape(nodes)
        else:
            self._verify_checked_sum_shape(nodes)

    def _verify_shape(self, nodes: Mapping[int, Node], source_op: str, version: str) -> None:
        error_code = "E_V0_SHAPE" if version == "v0" else "E_V1_SHAPE"
        total = nodes.get(self.output)
        if total is None or total.op != "sum" or len(total.args) != 1:
            raise FbuError(
                error_code,
                f"{version} output must be sum(filter(square({source_op}), parity({source_op})))",
            )
        filtered = nodes.get(total.args[0])
        if filtered is None or filtered.op != "filter" or len(filtered.args) != 2:
            raise FbuError(error_code, f"{version} sum must consume one filter node")
        squared = nodes.get(filtered.args[0])
        parity = nodes.get(filtered.args[1])
        if squared is None or squared.op != "square" or len(squared.args) != 1:
            raise FbuError(error_code, f"{version} filter value must be one square node")
        if parity is None or parity.op != "parity" or len(parity.args) != 1:
            raise FbuError(error_code, f"{version} filter mask must be one parity node")
        source = nodes.get(squared.args[0])
        if (
            source is None
            or source.op != source_op
            or source.args != (self.input.id,)
            or parity.args != (source.id,)
        ):
            raise FbuError(
                error_code,
                f"{version} square and parity must consume the same input {source_op}",
            )

    def _verify_clf_shape(self, nodes: Mapping[int, Node]) -> None:
        reduced = nodes.get(self.output)
        if reduced is None or reduced.op != "clf_reduce" or len(reduced.args) != 1:
            raise FbuError("E_V2_SHAPE", "v2 output must be clf_reduce(clf_parse(input))")
        parsed = nodes.get(reduced.args[0])
        if (
            parsed is None
            or parsed.op != "clf_parse"
            or parsed.args != (self.input.id,)
        ):
            raise FbuError("E_V2_SHAPE", "v2 clf_reduce must consume clf_parse(input)")

    def _verify_checked_sum_shape(self, nodes: Mapping[int, Node]) -> None:
        reduced = nodes.get(self.output)
        if reduced is None or reduced.op != "checked_sum" or len(reduced.args) != 1:
            raise FbuError("E_V3_SHAPE", "v3 output must be checked_sum(elements(input))")
        elements = nodes.get(reduced.args[0])
        if (
            elements is None
            or elements.op != "elements"
            or elements.args != (self.input.id,)
        ):
            raise FbuError("E_V3_SHAPE", "v3 checked_sum must consume elements(input)")

    @staticmethod
    def _signature(
        node: Node,
        actual: Sequence[Tuple[str, int | None]],
        expected: Sequence[Tuple[str, int | None]],
    ) -> None:
        if list(actual) != list(expected):
            raise FbuError(
                "E_SIGNATURE",
                f"{node.op} expected {list(expected)!r}, got {list(actual)!r}",
                node_id=node.id,
            )

    @staticmethod
    def _stream_signature(
        node: Node,
        actual: Sequence[Tuple[str, int | None]],
        expected_kinds: Sequence[str],
    ) -> None:
        actual_kinds = [item[0] for item in actual]
        if actual_kinds != list(expected_kinds):
            raise FbuError(
                "E_SIGNATURE",
                f"{node.op} expected {list(expected_kinds)!r}, got {actual_kinds!r}",
                node_id=node.id,
            )


def program_from_dict(raw: Mapping[str, Any]) -> Program:
    """Parse and fully verify a program."""

    if not isinstance(raw, dict):
        raise FbuError("E_DOCUMENT", "program must be a JSON object")
    return Program.from_dict(raw)
