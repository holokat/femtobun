"""Deterministic compact binary encoding for Femtobun programs."""

from __future__ import annotations

import hashlib
from typing import Tuple

from .model import FbuError, MAX_NODES, Node, Program, ScalarInput


MAGIC = b"FBU\x00"
VERSION = 0
OP_TO_BYTE = {"range": 1, "parity": 2, "square": 3, "filter": 4, "sum": 5}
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
    out.append(VERSION)
    out.extend(_string(program.program_id))
    out.extend(_uleb(program.input.id))
    out.extend(_string(program.input.name))
    out.extend(_uleb(program.input.minimum))
    out.extend(_uleb(program.input.maximum))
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
    if data[4] != VERSION:
        raise FbuError("E_VERSION", f"unsupported Femtobun version {data[4]}")
    offset = 5
    program_id, offset = _read_string(data, offset)
    input_id, offset = _read_uleb(data, offset)
    input_name, offset = _read_string(data, offset)
    minimum, offset = _read_uleb(data, offset)
    maximum, offset = _read_uleb(data, offset)
    node_count, offset = _read_uleb(data, offset)
    if node_count != MAX_NODES:
        raise FbuError("E_NODE_COUNT", f"v0 requires exactly {MAX_NODES} nodes")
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
        if op is None:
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
        ScalarInput(input_id, input_name, minimum, maximum),
        tuple(nodes),
        output,
    )
    program.verify()
    return program


def content_hash(program_or_bytes: Program | bytes) -> str:
    data = encode(program_or_bytes) if isinstance(program_or_bytes, Program) else program_or_bytes
    return hashlib.sha256(data).hexdigest()
