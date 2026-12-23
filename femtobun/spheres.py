"""Studio-lit orthographic material preview shared by the C and Metal emitters."""

from __future__ import annotations


def sphere_shader(metal: bool) -> str:
    # The same lighting model runs on both targets. No implicit texture or
    # scene reads: each material cell owns an independent square of pixels.
    body = r"""
static inline float fbu_saturate(float a) {
    return fminf(1.0f, fmaxf(0.0f, a));
}

static inline FbuCell fbu_sphere(FbuCell m, uint px, uint py) {
    float x = ((float)px + 0.5f - 0.5f*FBU_RES) / (0.408f*FBU_RES);
    float y = (0.475f*FBU_RES - (float)py - 0.5f) / (0.408f*FBU_RES);
    float r2 = x*x + y*y;
    float shadow = expf(-2.9f*(x-0.09f)*(x-0.09f) - 32.0f*(y+0.96f)*(y+0.96f));
    float bg = 0.024f - 0.021f*shadow;
    if (r2 >= 1.0f) return (FbuCell){bg*0.81f, bg, bg*1.25f, 1.0f};

    // First ray hit on the unit sphere. With an orthographic camera its
    // position is also the unit normal. Reflect the view ray into the studio.
    float z = sqrtf(1.0f-r2);
    float rx = 2.0f*x*z, ry = 2.0f*y*z, rz = 2.0f*z*z-1.0f;
    float rough = fbu_saturate(m.w);
    float gloss = 1.0f-rough;
    float rim = 1.0f-z;
    float fresnel = 0.045f + 0.955f*rim*rim*rim*rim*rim;
    float key = fmaxf(0.0f, -0.52f*x + 0.78f*y + 0.348f*z);
    float diffuse = 0.085f + 0.74f*key + 0.14f*y*y + 0.1f*y;
    float width = 0.014f + 0.29f*rough*rough;
    float a = rx*0.894f + ry*0.447f + 0.08f;
    float b = ry*0.894f - rx*0.447f - 0.76f;
    float keybox = expf(-(a*a*0.085f+b*b)/width) * fbu_saturate(0.8f+rz*3.0f);
    float strip = expf(-((rx-0.84f)*(rx-0.84f) + 0.05f*ry*ry)/width)
                  * fbu_saturate(0.4f-2.5f*rz);
    float sky = fbu_saturate(ry*3.0f+0.2f);
    float light = (0.12f + gloss*gloss) * (keybox*2.7f + sky*0.09f);
    float cool = (0.18f + 1.6f*gloss)*strip + fresnel*(0.24f + 0.52f*sky);
    float red = fbu_saturate(m.x)*diffuse + light + cool*0.42f;
    float green = fbu_saturate(m.y)*diffuse + light*0.92f + cool*0.71f;
    float blue = fbu_saturate(m.z)*diffuse + light*0.82f + cool;
    return (FbuCell){red, green, blue, 1.0f};
}
"""
    if metal:
        for name in ("fmax", "fmin", "exp", "sqrt"):
            body = body.replace(name + "f(", name + "(")
        body = body.replace("(FbuCell){", "float4(").replace("};", ");")
    return body


C_DRAW = """            FbuCell material = fbu_eval(src, x, z, tick);
            for (uint j = 0; j < FBU_RES; ++j) {
                uint offset = (z * FBU_RES + j) * FBU_TW * FBU_RES + x * FBU_RES;
                for (uint i = 0; i < FBU_RES; ++i)
                    dst[offset + i] = fbu_sphere(material, i, j);
            }"""

METAL_DRAW = """    FbuCell material = fbu_eval(src, x / FBU_RES, z / FBU_RES, tick);
    dst[z * FBU_TW * FBU_RES + x] = fbu_sphere(material, x % FBU_RES, z % FBU_RES);"""
