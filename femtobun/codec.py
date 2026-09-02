"""Deterministic compact binary encoding for Femtobun programs."""

from __future__ import annotations

import hashlib
from typing import Tuple

from .model import (
    BufferInput,
    ByteBufferInput,
    CHECKED_SUM_NODE_COUNT,
    CHECKED_SUM_OPS,
    CLF_OPS,
    CLF_NODE_COUNT,
    FbuError,
    MAX_NODES,
    Node,
    Program,
    SCHEMA_V0,
    SCHEMA_V1,
    SCHEMA_V2,
    SCHEMA_V3,
    ScalarInput,
)


MAGIC = b"FBU\x00"
VERSION_V0 = 0
VERSION_V1 = 1
VERSION_V2 = 2
VERSION_V3 = 3
BUFFER_U64_INPUT = 1
BUFFER_U8_INPUT = 2
OP_TO_BYTE = {
    "range": 1,
    "parity": 2,
    "square": 3,
    "filter": 4,
    "sum": 5,
    "elements": 6,
    "clf_parse": 7,
    "clf_reduce": 8,
    "checked_sum": 9,
}
BYTE_TO_OP = {value: key for key, value in OP_TO_BYTE.items()}


def _uleb(value: int) -> bytes:
    if value < 0:
        raise FbuError("E_ENCODING", "ULEB128 cannot encode a negative integer")
    result = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            result.append(byte | 0x80)
        else:
            result.append(byte)
            return bytes(result)


def _read_uleb(data: bytes, offset: int) -> Tuple[int, int]:
    value = 0
    shift = 0
    start = offset
    for _ in range(10):
        if offset >= len(data):
            raise FbuError("E_TRUNCATED", "truncated ULEB128 value")
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            if offset - start > 1 and byte == 0:
                raise FbuError("E_NONCANONICAL", "ULEB128 value is not minimally encoded")
            return value, offset
        shift += 7
    raise FbuError("E_ENCODING", "ULEB128 value is too wide")


def _string(value: str) -> bytes:
    encoded = value.encode("utf-8")
    return _uleb(len(encoded)) + encoded


def _read_string(data: bytes, offset: int) -> Tuple[str, int]:
    length, offset = _read_uleb(data, offset)
    end = offset + length
    if end > len(data):
        raise FbuError("E_TRUNCATED", "truncated UTF-8 string")
    try:
        return data[offset:end].decode("utf-8"), end
    except UnicodeDecodeError as error:
        raise FbuError("E_UTF8", "invalid UTF-8 metadata") from error


def encode(program: Program) -> bytes:
    """Encode a verified program in its canonical form."""

    program.verify()
    out = bytearray(MAGIC)
    if program.schema == SCHEMA_V0:
        version = VERSION_V0
    elif program.schema == SCHEMA_V1:
        version = VERSION_V1
    elif program.schema == SCHEMA_V2:
        version = VERSION_V2
    elif program.schema == SCHEMA_V3:
        version = VERSION_V3
    else:  # pragma: no cover, guarded by verification
        raise FbuError("E_VERSION", f"unsupported schema {program.schema!r}")
    out.append(version)
    out.extend(_string(program.program_id))
    if version == VERSION_V0:
        if not isinstance(program.input, ScalarInput):  # pragma: no cover
            raise FbuError("E_INPUT_TYPE", "v0 binary requires a scalar input")
        out.extend(_uleb(program.input.id))
        out.extend(_string(program.input.name))
        out.extend(_uleb(program.input.minimum))
        out.extend(_uleb(program.input.maximum))
    elif version in (VERSION_V1, VERSION_V3):
        if not isinstance(program.input, BufferInput):  # pragma: no cover
            raise FbuError("E_INPUT_TYPE", "u64-buffer binary requires a buffer input")
        out.append(BUFFER_U64_INPUT)
        out.extend(_uleb(program.input.id))
        out.extend(_string(program.input.name))
        out.extend(_uleb(program.input.maximum_items))
    else:  # VERSION_V2
        if not isinstance(program.input, ByteBufferInput):  # pragma: no cover
            raise FbuError("E_INPUT_TYPE", "v2 binary requires a byte buffer input")
        out.append(BUFFER_U8_INPUT)
        out.extend(_uleb(program.input.id))
        out.extend(_string(program.input.name))
        out.extend(_uleb(program.input.maximum_bytes))
    nodes = sorted(program.nodes, key=lambda node: node.id)
    out.extend(_uleb(len(nodes)))
    for node in nodes:
        out.extend(_uleb(node.id))
        out.append(OP_TO_BYTE[node.op])
        out.extend(_uleb(len(node.args)))
        for arg in node.args:
            out.extend(_uleb(arg))
        if node.op == "parity":
            out.append(int(node.attrs["value"]))
    out.extend(_uleb(program.output))
    return bytes(out)


def decode(data: bytes) -> Program:
    """Decode and fully verify a canonical program."""

    if len(data) < 5 or data[:4] != MAGIC:
        raise FbuError("E_MAGIC", "not a Femtobun module")
    version = data[4]
    if version not in (VERSION_V0, VERSION_V1, VERSION_V2, VERSION_V3):
        raise FbuError("E_VERSION", f"unsupported Femtobun version {version}")
    offset = 5
    program_id, offset = _read_string(data, offset)
    if version == VERSION_V0:
        input_id, offset = _read_uleb(data, offset)
        input_name, offset = _read_string(data, offset)
        minimum, offset = _read_uleb(data, offset)
        maximum, offset = _read_uleb(data, offset)
        program_input = ScalarInput(input_id, input_name, minimum, maximum)
        schema = SCHEMA_V0
    elif version in (VERSION_V1, VERSION_V3):
        if offset >= len(data):
            raise FbuError("E_TRUNCATED", "missing input kind")
        input_kind = data[offset]
        offset += 1
        if input_kind != BUFFER_U64_INPUT:
            raise FbuError("E_INPUT_TYPE", f"unknown binary input kind {input_kind}")
        input_id, offset = _read_uleb(data, offset)
        input_name, offset = _read_string(data, offset)
        maximum_items, offset = _read_uleb(data, offset)
        program_input = BufferInput(input_id, input_name, maximum_items)
        schema = SCHEMA_V1 if version == VERSION_V1 else SCHEMA_V3
    else:  # VERSION_V2
        if offset >= len(data):
            raise FbuError("E_TRUNCATED", "missing input kind")
        input_kind = data[offset]
        offset += 1
        if input_kind != BUFFER_U8_INPUT:
            raise FbuError("E_INPUT_TYPE", f"unknown binary input kind {input_kind}")
        input_id, offset = _read_uleb(data, offset)
        input_name, offset = _read_string(data, offset)
        maximum_bytes, offset = _read_uleb(data, offset)
        program_input = ByteBufferInput(input_id, input_name, maximum_bytes)
        schema = SCHEMA_V2
    node_count, offset = _read_uleb(data, offset)
    expected_node_count = (
        CLF_NODE_COUNT
        if version == VERSION_V2
        else CHECKED_SUM_NODE_COUNT
        if version == VERSION_V3
        else MAX_NODES
    )
    if node_count != expected_node_count:
        message = (
            f"v2 requires exactly {CLF_NODE_COUNT} nodes"
            if version == VERSION_V2
            else f"v3 requires exactly {CHECKED_SUM_NODE_COUNT} nodes"
            if version == VERSION_V3
            else f"Femtobun requires exactly {MAX_NODES} nodes"
        )
        raise FbuError("E_NODE_COUNT", message)
    nodes = []
    previous_node_id = 0
    for _ in range(node_count):
        node_id, offset = _read_uleb(data, offset)
        if node_id <= previous_node_id:
            raise FbuError("E_NODE_ORDER", "binary node records must have increasing IDs")
        previous_node_id = node_id
        if offset >= len(data):
            raise FbuError("E_TRUNCATED", "missing opcode")
        opcode = data[offset]
        offset += 1
        op = BYTE_TO_OP.get(opcode)
        allowed_ops = (
            CLF_OPS
            if version == VERSION_V2
            else CHECKED_SUM_OPS
            if version == VERSION_V3
            else set(OP_TO_BYTE) - CLF_OPS - {"checked_sum"}
        )
        if op is None or op not in allowed_ops:
            raise FbuError("E_OPCODE", f"unknown binary opcode {opcode}", node_id=node_id)
        arg_count, offset = _read_uleb(data, offset)
        args = []
        for _ in range(arg_count):
            arg, offset = _read_uleb(data, offset)
            args.append(arg)
        attrs = {}
        if op == "parity":
            if offset >= len(data):
                raise FbuError("E_TRUNCATED", "missing parity attribute", node_id=node_id)
            attrs["value"] = data[offset]
            offset += 1
        nodes.append(Node(node_id, op, tuple(args), attrs))
    output, offset = _read_uleb(data, offset)
    if offset != len(data):
        raise FbuError("E_TRAILING", f"{len(data) - offset} trailing bytes")
    program = Program(
        program_id,
        program_input,
        tuple(nodes),
        output,
        schema,
    )
    program.verify()
    return program


def content_hash(program_or_bytes: Program | bytes) -> str:
    data = encode(program_or_bytes) if isinstance(program_or_bytes, Program) else program_or_bytes
    return hashlib.sha256(data).hexdigest()
