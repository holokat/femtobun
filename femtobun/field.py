"""Bounded, composable scalar fields with structural period proofs."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .model import FbuError

BINARY = ("add", "sub", "mul", "min", "max")
UNARY = ("abs", "neg")
MAX_AXIS = 4096
MAX_OPS = 128
MAX_TEXT = 16384
MAX_INPUT = 65536
MAX_BOUND = 1e15


@dataclass(frozen=True)
class Value:
    id: int
    op: str
    args: tuple
    period: tuple[int, int]
    magnitude: float
    animated: bool


@dataclass(frozen=True)
class Field:
    size: tuple[int, int]
    nodes: tuple[Value, ...]
    output: str
    roots: tuple[int, ...]
    tile: tuple[int, int]
    resolution: int = 1

    @property
    def external(self) -> bool:
        return any(node.op == "input" for node in self.nodes)

    @property
    def halo(self) -> int:
        return int(self.output == "surface")

    def report(self) -> dict:
        return {
            "schema": "femtobun.field/0",
            "grid": self.size,
            "stored_grid": self.tile,
            "output": self.output,
            "components": ["height", "nx", "ny", "nz"] if self.halo else list("rgba"),
            "active_ops": len(self.nodes),
            "materialized_intermediate_grids": 0,
            "input_floats": math.prod(self.size) if self.external else 0,
            "stored_pixels": tuple(n * self.resolution for n in self.tile),
            "pixels_per_cell_edge": self.resolution,
            "stored_bytes": math.prod(self.tile) * self.resolution**2 * 16,
            "dense_bytes": math.prod(self.size) * self.resolution**2 * 16,
            "updates_require_halo": self.halo,
            "time_dependent": any(node.animated for node in self.nodes),
            "nodes": [{"id": n.id, "op": n.op, "period": n.period} for n in self.nodes],
        }


def _fail(message: str):
    raise FbuError("E_FIELD", message)


def _number(text: str, low: int, high: int) -> int:
    if not re.fullmatch(r"-?(0|[1-9][0-9]{0,8})", text) or not low <= int(text) <= high:
        _fail(f"expected an integer from {low} to {high}, got {text[:32]!r}")
    return int(text)


def _join(values: list[Value]) -> tuple[int, int]:
    # Each period divides its finite axis. The LCM therefore divides it too.
    return tuple(math.lcm(*(node.period[i] for node in values)) for i in (0, 1))


def parse_field(source: str, *, dense: bool = False) -> Field:
    if not source.isascii() or len(source) > MAX_TEXT:
        _fail("expected at most 16384 ASCII characters")
    rows = [line.split() for line in source.splitlines() if line.strip()]
    if not 3 <= len(rows) <= MAX_OPS + 2 or len(rows[0]) != 3 or rows[0][0] != "grid":
        _fail("expected grid WIDTH DEPTH, 1 to 128 nodes, then a terminal")
    size = tuple(_number(s, 1, MAX_AXIS) for s in rows[0][1:])
    nodes = {}

    def refs(tokens: list[str]) -> list[Value]:
        result = []
        for token in tokens:
            node = nodes.get(_number(token, 1, 999999999))
            if node is None:
                _fail(f"reference {token} must identify an earlier node")
            result.append(node)
        return result

    for row in rows[1:-1]:
        if len(row) < 2:
            _fail("expected ID OP operands")
        key = _number(row[0], 1, 999999999)
        if key in nodes:
            _fail(f"duplicate node {key}")
        op, tokens = row[1], row[2:]
        animated = False
        if op == "input" and not tokens:
            args, period, bound = (), size, MAX_INPUT
        elif op == "const" and len(tokens) == 1:
            if not re.fullmatch(r"-?[0-9]{1,8}(?:\.[0-9]{1,9})?", tokens[0]):
                _fail("expected a finite decimal constant")
            value = float(tokens[0])
            args, period, bound = (value,), (1, 1), abs(value)
        elif op == "wave" and len(tokens) == 4:
            dx, dz, length, speed = (_number(t, -65535, 65535) for t in tokens)
            if length < 1:
                _fail("wave period must be positive")
            # Reduce signed coefficients before conversion to unsigned target code.
            args = (dx % length, dz % length, length, speed % length)
            animated = args[3] != 0
            raw = [length // math.gcd(length, step) for step in (dx, dz)]
            period = tuple(p if n % p == 0 else n for n, p in zip(size, raw))
            bound = 1.0
        elif (op in BINARY and len(tokens) == 2) or (op in UNARY and len(tokens) == 1):
            children = refs(tokens)
            args = tuple(child.id for child in children)
            period = _join(children)
            animated = any(child.animated for child in children)
            bounds = [c.magnitude for c in children]
            if op == "mul":
                bound = math.prod(bounds)
            elif op in ("add", "sub"):
                bound = sum(bounds)
            else:
                bound = max(bounds)
        else:
            _fail(f"invalid operation or operand count at node {key}")
        # Include float32 rounding in the conservative magnitude bound.
        bound *= 1.000001
        if bound > MAX_BOUND:
            _fail(f"possible magnitude above {MAX_BOUND:g} at node {key}")
        nodes[key] = Value(key, op, args, period, bound, animated)

    output, *tokens = rows[-1]
    resolution = 1
    if output == "spheres" and tokens:
        resolution = _number(tokens.pop(0), 1, MAX_AXIS)
        if max(size) * resolution > MAX_AXIS:
            _fail("rendered axis exceeds 4096 pixels")
    if len(tokens) != {"surface": 1, "channels": 4, "spheres": 4}.get(output):
        _fail("expected surface HEIGHT or channels R G B A or spheres RES R G B ROUGHNESS")
    roots = refs(tokens)
    needed = {n.id for n in roots}
    for node in reversed(list(nodes.values())):
        if node.id in needed and node.op in BINARY + UNARY:
            needed.update(node.args)
    active = tuple(n for n in nodes.values() if n.id in needed)
    tile = size if dense else _join(roots)
    return Field(size, active, output, tuple(n.id for n in roots), tile, resolution)
