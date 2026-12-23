"""Parser and static safety checks for retained primitive scenes."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .model import FbuError


MAX_TEXT = 128 * 1024
MAX_AXIS = 4096
MAX_OBJECTS = 512
MAX_ID = (1 << 31) - 1
_INTEGER = re.compile(r"[0-9]+")
_FLOAT = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


@dataclass(frozen=True)
class Object:
    id: int
    a: tuple[float, float, float]
    b: tuple[float, float, float]
    radius: float
    color: tuple[float, float, float]
    roughness: float


@dataclass(frozen=True)
class Orbit:
    id: int
    period: int
    phase: int
    u: tuple[float, float, float]
    v: tuple[float, float, float]


@dataclass(frozen=True)
class Scene:
    width: int
    height: int
    tile: int
    objects: tuple[Object, ...]
    orbits: tuple[Orbit, ...]

    def report(self) -> dict:
        tiles_x = (self.width + self.tile - 1) // self.tile
        tiles_y = (self.height + self.tile - 1) // self.tile
        return {
            "schema": "femtobun.scene/0",
            "dimensions": [self.width, self.height],
            "tile": self.tile,
            "tile_grid": [tiles_x, tiles_y],
            "tiles_x": tiles_x,
            "tiles_y": tiles_y,
            "tile_count": tiles_x * tiles_y,
            "object_count": len(self.objects),
            "orbit_count": len(self.orbits),
            "output_bytes": self.width * self.height * 4,
        }


def _fail(message: str) -> None:
    raise FbuError("E_SCENE", message)


def _integer(token: str, low: int, high: int, field: str) -> int:
    if len(token) > 10 or _INTEGER.fullmatch(token) is None:
        _fail(f"{field} must be an integer from {low} to {high}")
    value = int(token)
    if not low <= value <= high:
        _fail(f"{field} must be an integer from {low} to {high}")
    return value


def _float(token: str, low: float, high: float, field: str) -> float:
    if _FLOAT.fullmatch(token) is None:
        _fail(f"{field} must be a finite decimal from {low:g} to {high:g}")
    value = float(token)
    if not math.isfinite(value) or not low <= value <= high:
        _fail(f"{field} must be a finite decimal from {low:g} to {high:g}")
    return value


def _point(tokens: list[str], field: str) -> tuple[float, float, float]:
    return tuple(_float(token, -16384.0, 16384.0, field) for token in tokens)  # type: ignore[return-value]


def _check_orbit_pose(object_: Object, orbit: Orbit) -> None:
    for endpoint in (object_.a, object_.b):
        for coordinate, u, v in zip(endpoint[:2], orbit.u[:2], orbit.v[:2]):
            if abs(coordinate) + math.hypot(u, v) > 32768.0:
                _fail(f"orbit {orbit.id} can move object outside scene coordinates")
        if endpoint[2] - math.hypot(orbit.u[2], orbit.v[2]) < object_.radius:
            _fail(f"orbit {orbit.id} can move object through the floor")


def _ring(row: list[str], first_id: int) -> tuple[Object, ...]:
    """Lower an elliptical rail to capsules in its own 3D basis."""
    if len(row) != 17:
        _fail(f"ring {first_id} needs a segment count, center, two axes and a material")
    count = _integer(row[2], 6, 192, "segments")
    if first_id + count - 1 > MAX_ID:
        _fail("ring object IDs exceed the supported range")
    center = _point(row[3:6], "ring center")
    u = _point(row[6:9], "ring axis")
    v = _point(row[9:12], "ring axis")
    radius = _float(row[12], 0.25, 4096, "radius")
    color = tuple(_float(token, 0, 1, "color") for token in row[13:16])
    roughness = _float(row[16], 0, 1, "roughness")
    for i in range(3):
        extent = math.hypot(u[i], v[i])
        if abs(center[i]) + extent > 16384 or (i == 2 and center[i]-extent < radius):
            _fail("ring leaves the scene coordinate range or intersects the floor")
    points = []
    for k in range(count):
        angle = math.tau*k/count
        points.append(tuple(c + a*math.cos(angle) + b*math.sin(angle)
                            for c, a, b in zip(center, u, v)))
    return tuple(Object(first_id+k, points[k], points[(k+1) % count], radius, color, roughness)
                 for k in range(count))


def _radial(row: list[str], first_id: int, known: dict[int, Object]) -> tuple[Object, ...]:
    """Complete an array around the view axis, counting the original once."""
    if len(row) != 6:
        _fail("radial expects a source ID, total count and center x y")
    base = known.get(_integer(row[2], 1, MAX_ID, "source"))
    count = _integer(row[3], 2, MAX_OBJECTS, "count")
    if base is None or first_id + count - 2 > MAX_ID:
        _fail("invalid radial source or ID range")
    cx, cy = (_float(token, -16384, 16384, "center") for token in row[4:])

    def rotate(point, angle):
        x, y, z = point
        c, s = math.cos(angle), math.sin(angle)
        rx, ry = cx+c*(x-cx)-s*(y-cy), cy+s*(x-cx)+c*(y-cy)
        if abs(rx) > 16384 or abs(ry) > 16384:
            _fail("radial copy outside coordinate range")
        return rx, ry, z

    copies = []
    for k in range(1, count):
        angle = math.tau*k/count
        copies.append(Object(first_id+k-1, rotate(base.a, angle), rotate(base.b, angle),
                             base.radius, base.color, base.roughness))
    return tuple(copies)


def parse_scene(source: str) -> Scene:
    """Parse an ASCII retained scene and prove every animated pose is safe."""

    if not isinstance(source, str) or not source.isascii() or len(source) > MAX_TEXT:
        _fail("expected at most 131072 ASCII characters")
    rows = [line.split("#", 1)[0].split() for line in source.splitlines()]
    rows = [row for row in rows if row]
    if not rows or len(rows[0]) != 4 or rows[0][0] != "scene":
        _fail("expected scene WIDTH HEIGHT TILE")
    width = _integer(rows[0][1], 1, MAX_AXIS, "width")
    height = _integer(rows[0][2], 1, MAX_AXIS, "height")
    tile = _integer(rows[0][3], 8, 32, "tile")
    if tile not in (8, 16, 32):
        _fail("tile must be one of 8, 16, or 32")

    objects: list[Object] = []
    orbits: list[Orbit] = []
    known: dict[int, Object] = {}
    orbit_ids: set[int] = set()
    rings = {}
    for row in rows[1:]:
        if len(row) < 2:
            _fail("expected geometry or a motion track")
        if row[0] == "follow":
            if len(row) != 5:
                _fail("follow expects object, ring, period and phase")
            ring = rings.get(_integer(row[2], 1, MAX_ID, "ring"))
            if ring is None:
                _fail("follow needs a previously defined ring")
            # Reuse the same displacement basis as the rail.
            row = ["orbit", row[1], row[3], row[4], *ring]
        if row[0] == "orbit":
            if len(row) != 10:
                _fail("orbit has the wrong operand count")
            node_id = _integer(row[1], 1, MAX_ID, "orbit id")
            if node_id not in known:
                _fail(f"orbit {node_id} must target an earlier object")
            if node_id in orbit_ids:
                _fail(f"duplicate orbit for object {node_id}")
            period = _integer(row[2], 1, 65535, "orbit period")
            phase = _integer(row[3], 0, period - 1, "orbit phase")
            u = _point(row[4:7], "orbit vector")
            v = _point(row[7:10], "orbit vector")
            orbit = Orbit(node_id, period, phase, u, v)  # type: ignore[arg-type]
            _check_orbit_pose(known[node_id], orbit)
            orbit_ids.add(node_id)
            orbits.append(orbit)
            continue
        node_id = _integer(row[0], 1, MAX_ID, "id")
        operation = row[1]
        if operation in ("ring", "radial"):
            if operation == "ring":
                group = _ring(row, node_id)
                rings[node_id] = row[6:12]
            else:
                group = _radial(row, node_id, known)
            for segment in group:
                if segment.id in known:
                    _fail(f"duplicate object {segment.id}")
                known[segment.id] = segment
                objects.append(segment)
            if len(objects) > MAX_OBJECTS:
                _fail("scene supports at most 512 objects after expansion")
        elif operation in ("sphere", "capsule"):
            if node_id in known:
                _fail(f"duplicate object {node_id}")
            expected = 10 if operation == "sphere" else 13
            if len(row) != expected:
                _fail(f"{operation} {node_id} has the wrong operand count")
            values = row[2:]
            if operation == "sphere":
                a = _point(values[0:3], "sphere coordinate")
                b = a
                rest = values[3:]
            else:
                a = _point(values[0:3], "capsule endpoint")
                b = _point(values[3:6], "capsule endpoint")
                rest = values[6:]
            radius = _float(rest[0], 0.25, 4096.0, "radius")
            color = tuple(_float(value, 0.0, 1.0, "color") for value in rest[1:4])
            roughness = _float(rest[4], 0.0, 1.0, "roughness")
            if a[2] < radius or b[2] < radius:
                _fail(f"object {node_id} intersects the floor")
            object_ = Object(node_id, a, b, radius, color, roughness)  # type: ignore[arg-type]
            known[node_id] = object_
            objects.append(object_)
            if len(objects) > MAX_OBJECTS:
                _fail("scene supports at most 512 objects")
        else:
            _fail(f"unsupported scene operation {operation!r}")
    if not 1 <= len(objects) <= MAX_OBJECTS:
        _fail("scene requires from 1 to 512 objects")
    return Scene(width, height, tile, tuple(objects), tuple(orbits))
