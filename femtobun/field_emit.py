"""Emit one scalar DAG evaluator shared by the C11 and Metal backends."""

from __future__ import annotations

from .field import Field, Value
from .spheres import C_DRAW, METAL_DRAW, sphere_shader

_ARITH = {"mul": "*", "add": "+", "sub": "-"}


def _expression(node: Value, metal: bool) -> str:
    op, args = node.op, node.args
    if op == "input":
        return "src[z * FBU_W + x]"
    if op == "const":
        return f"{args[0]:.9e}f"
    if op == "wave":
        dx, dz, period, speed = args
        # Mod before adding the time term keeps intermediates within uint32.
        phase = f"((x * {dx}u + z * {dz}u) % {period}u + (tick % {period}u) * {speed}u) % {period}u"
        sin = "sin" if metal else "sinf"
        return f"{sin}((float)({phase}) * {6.283185307179586 / period:.9e}f)"
    a = f"v{args[0]}"
    if op == "neg":
        return "-" + a
    if op == "abs":
        return ("abs" if metal else "fabsf") + f"({a})"
    b = f"v{args[1]}"
    if op in _ARITH:
        return f"{a} {_ARITH[op]} {b}"
    name = op if metal else f"f{op}f"
    return f"{name}({a}, {b})"


def _evaluator(field: Field, metal: bool) -> str:
    w, h = field.size
    tw, th = field.tile
    outputs = ", ".join(f"v{i}" for i in field.roots)
    result = "float" if field.halo else "FbuCell"
    prefix = "device " if metal else ""
    if not field.halo:
        outputs = f"float4({outputs})" if metal else f"(FbuCell){{{outputs}}}"
    lines = [
        f"#define FBU_W {w}u", f"#define FBU_H {h}u",
        f"#define FBU_TW {tw}u", f"#define FBU_TH {th}u",
        f"#define FBU_RES {field.resolution}u",
        "#define FBU_PW (FBU_TW * FBU_RES)", "#define FBU_PH (FBU_TH * FBU_RES)",
        "#define FBU_CELLS (FBU_PW * FBU_PH)",
        f"static inline {result} fbu_eval({prefix}const float *src, uint x, uint z, uint tick) {{",
        "    (void)src; (void)x; (void)z; (void)tick;",
    ]
    lines.extend(f"    float v{n.id} = {_expression(n, metal)};" for n in field.nodes)
    lines.extend([f"    return {outputs};", "}", ""])
    if field.output == "spheres":
        lines.append(sphere_shader(metal))
    return "\n".join(lines)


_C_HEADER = """#include <stdint.h>
#include <stddef.h>
#include <math.h>
typedef uint32_t uint;
typedef struct { float x, y, z, w; } FbuCell;
_Static_assert(sizeof(FbuCell) == 16, "expected four packed floats");
"""

_C_NORMALS = """
    nx = nx + 2u < FBU_TW ? nx + 2u : FBU_TW;
    nz = nz + 2u < FBU_TH ? nz + 2u : FBU_TH;
    x0 = nx == FBU_TW ? 0 : (x0 + FBU_TW - 1u) % FBU_TW;
    z0 = nz == FBU_TH ? 0 : (z0 + FBU_TH - 1u) % FBU_TH;
    for (uint j = 0; j < nz; ++j) {
        uint z = (z0 + j) % FBU_TH;
        uint up = ((z + FBU_TH - 1u) % FBU_TH) * FBU_TW;
        uint down = ((z + 1u) % FBU_TH) * FBU_TW;
        for (uint i = 0; i < nx; ++i) {
            uint x = (x0 + i) % FBU_TW;
            FbuCell *row = dst + z * FBU_TW;
            float dx = row[(x + FBU_TW - 1u) % FBU_TW].x - row[(x + 1u) % FBU_TW].x;
            float dz = dst[up + x].x - dst[down + x].x;
            float inv = 1.0f / sqrtf(dx * dx + 4.0f + dz * dz);
            row[x].y = dx * inv;
            row[x].z = 2.0f * inv;
            row[x].w = dz * inv;
        }
    }
"""


def emit_field_c(field: Field) -> str:
    src_check = "if (!src || n < FBU_W * FBU_H) return 0;" if field.external else "(void)src; (void)n;"
    write = ".x" if field.halo else ""
    draw = C_DRAW if field.output == "spheres" else (
        f"            dst[z * FBU_TW + x]{write} = fbu_eval(src, x, z, tick);")
    output = _C_HEADER + _evaluator(field, False) + f"""
static inline FbuCell fbu_sample(const FbuCell *dst, uint x, uint z) {{
    return dst[(z % FBU_PH) * FBU_PW + x % FBU_PW];
}}

static int fbu_region(const float *src, size_t n, uint tick, FbuCell *dst, size_t cap,
                      uint x0, uint z0, uint nx, uint nz) {{
    if (!dst || cap < FBU_CELLS) return 0;
    {src_check}
    if (!nx || !nz || nx > FBU_TW || nz > FBU_TH ||
        x0 > FBU_TW - nx || z0 > FBU_TH - nz) return 0;
    for (uint z = z0; z < z0 + nz; ++z) {{
        for (uint x = x0; x < x0 + nx; ++x) {{
{draw}
        }}
    }}
{_C_NORMALS if field.halo else ""}
    return 1;
}}

int fbu_bake(const float *src, size_t n, uint tick, FbuCell *dst, size_t cap) {{
    return fbu_region(src, n, tick, dst, cap, 0, 0, FBU_TW, FBU_TH);
}}
"""
    if field.external:
        animated = any(node.animated for node in field.nodes)
        guard = ("if (old_tick != tick) return fbu_bake(src, n, tick, dst, cap);"
                 if animated else "(void)old_tick;")
        output += f"""
int fbu_update(const float *src, size_t n, uint old_tick, uint tick, FbuCell *dst,
               size_t cap, uint x, uint z, uint width, uint depth) {{
    if (!width || !depth || width > FBU_W || depth > FBU_H ||
        x > FBU_W - width || z > FBU_H - depth) return 0;
    {guard}
    return fbu_region(src, n, tick, dst, cap, x, z, width, depth);
}}
"""
    return output


def emit_field_metal(field: Field) -> str:
    header = """#include <metal_stdlib>
using namespace metal;
typedef float4 FbuCell;
"""
    body = """    dst[z * FBU_TW + x] = fbu_eval(src, x, z, tick);"""
    if field.output == "spheres":
        body = METAL_DRAW
    elif field.halo:
        body = """    float h = fbu_eval(src, x, z, tick);
    float dx = fbu_eval(src, (x + FBU_TW - 1u) % FBU_TW, z, tick)
             - fbu_eval(src, (x + 1u) % FBU_TW, z, tick);
    float dz = fbu_eval(src, x, (z + FBU_TH - 1u) % FBU_TH, tick)
             - fbu_eval(src, x, (z + 1u) % FBU_TH, tick);
    dst[z * FBU_TW + x] = float4(h, normalize(float3(dx, 2.0f, dz)));"""
    return header + _evaluator(field, True) + """
static inline float4 fbu_sample(device const float4 *dst, uint x, uint z) {
    return dst[(z % FBU_PH) * FBU_PW + x % FBU_PW];
}

kernel void fbu_bake(device const float *src [[buffer(0)]],
                     device float4 *dst [[buffer(1)]],
                     constant uint &tick [[buffer(2)]],
                     uint2 pos [[thread_position_in_grid]]) {
    uint x = pos.x, z = pos.y;
    if (x >= FBU_PW || z >= FBU_PH) return;
""" + body + "\n}\n"
