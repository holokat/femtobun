#pragma once
#include <simd/simd.h>
#include <cmath>
#include <cstdint>
#include <vector>
#include <algorithm>

using V = simd_float3;

inline float linearChannel(unsigned c) {
    float x = (c & 255)/255.f;
    return x <= 0.04045f ? x/12.92f : std::pow((x + 0.055f)/1.055f, 2.4f);
}
inline V rgb(unsigned c) { return V{linearChannel(c>>16),linearChannel(c>>8),linearChannel(c)}; }

struct LakeVertex {
    float x,y,z;
    uint32_t n, color;
};
static_assert(sizeof(LakeVertex) == 20);
struct Mesh {
    std::vector<LakeVertex> vertices;
    static uint32_t packColor(V c, int mat) {
        auto chan = [](float f){return (uint32_t)(std::sqrt(std::clamp(f,0.f,1.f))*255.f+.5f);};
        return chan(c.x) | chan(c.y)<<8 | chan(c.z)<<16 | uint32_t(mat)<<24;
    }
    static uint32_t packNormal(V n) {
        auto norm = [](float f){return uint32_t(std::clamp(f*.5f+.5f,0.f,1.f)*1023.f+.5f);};
        return norm(n.x) | norm(n.y)<<10 | norm(n.z)<<20;
    }
    void add(V p, uint32_t n, uint32_t color) {
        vertices.push_back({p.x,p.y,p.z,n,color});
    }
    void tri(V a,V b,V c,V color,int mat=0) {
        V n = simd_cross(b-a,c-a);
        if(simd_length_squared(n) < 1e-16f) return;
        uint32_t q = packNormal(simd_normalize(n)), t = packColor(color,mat);
        add(a,q,t);add(b,q,t);add(c,q,t);
    }
    void quad(V a,V b,V c,V d,V color,int mat=0) {
        tri(a,b,c,color,mat);tri(a,c,d,color,mat);
    }
    void block(V o,V x,V y,V z,V color,int mat) {
        quad(o-x-y+z,o+x-y+z,o+x+y+z,o-x+y+z,color,mat);
        quad(o+x-y-z,o-x-y-z,o-x+y-z,o+x+y-z,color,mat);
        quad(o+x-y+z,o+x-y-z,o+x+y-z,o+x+y+z,color,mat);
        quad(o-x-y-z,o-x-y+z,o-x+y+z,o-x+y-z,color,mat);
        quad(o-x+y+z,o+x+y+z,o+x+y-z,o-x+y-z,color,mat);
        quad(o-x-y-z,o+x-y-z,o+x-y+z,o-x-y+z,color,mat);
    }
    void box(V o,V size,V color,int mat=0) {
        block(o,V{size.x*.5f,0,0},V{0,size.y*.5f,0},V{0,0,size.z*.5f},color,mat);
    }
    static V side(V d) {
        return simd_normalize(simd_cross(fabsf(d.y)>.99999f?V{0,0,1}:V{0,1,0},d));
    }
    void beam(V a,V b,float width,float depth,V color,int mat=0) {
        if(simd_length_squared(b-a)<1e-12f)return;
        V d=simd_normalize(b-a),u=side(d);
        block((a+b)*.5f,u*(width*.5f),simd_cross(d,u)*(depth*.5f),(b-a)*.5f,color,mat);
    }
    void rod(V a,V b,float radius,int sides,V color,int mat=0) {
        if(simd_length_squared(b-a)<1e-12f)return;
        V d=simd_normalize(b-a),u=side(d)*radius,v=simd_cross(d,u),last=u;
        for(int i=1;i<=sides;i++) {
            float t=i*6.283185307f/sides;
            V next=u*cosf(t)+v*sinf(t);
            quad(a+last,b+last,b+next,a+next,color,mat);
            tri(a,a+last,a+next,color,mat);tri(b,b+next,b+last,color,mat);last=next;
        }
    }
    void ellipsoid(V center,V radii,int sides,V color,int mat=0) {
        int lat=std::max(sides/2,3);
        auto at=[&](int i,int j) {
            float a=6.283185307f*i/sides,b=3.14159265f*(j/float(lat)-.5f);
            return center+radii*V{cosf(a)*cosf(b),sinf(b),sinf(a)*cosf(b)};
        };
        for(int j=0;j<lat;j++)for(int i=0;i<sides;i++)
            quad(at(i,j),at(i+1,j),at(i+1,j+1),at(i,j+1),color,mat);
    }
};
