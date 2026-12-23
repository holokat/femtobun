// The generated Femtobun field supplies signed displacement and derivatives.
// This host shader maps the field around a closed parametric trefoil.
struct VertexOut {
    float4 clip [[position]];
    float3 world;
    float3 normal;
    float relief;
};

constant uint around = 128u;
constant uint along = 512u;

vertex VertexOut knot(uint id [[vertex_id]], device const float4 *cells [[buffer(0)]],
                      constant uint &tick [[buffer(1)]]) {
    constexpr uint offsets[] = {0, 1, 2, 2, 1, 3};
    uint pair = offsets[id % 6u], quad = id / 6u;
    uint i = (quad / around + (pair & 1u)) % along;
    uint j = (quad % around + (pair >> 1u)) % around;
    float u = float(i) * (2.0f*M_PI_F/along), v = float(j) * (2.0f*M_PI_F/around);
    float3 path = float3(sin(u)+2*sin(2*u), cos(u)-2*cos(2*u), -sin(3*u));
    float3 dir = float3(cos(u)+4*cos(2*u), -sin(u)+4*sin(2*u), -3*cos(3*u));
    float3 t = normalize(dir);
    float3 a = normalize(cross(t, float3(0,0,1)));
    float3 b = cross(t,a);
    float3 radial = a*cos(v)+b*sin(v);
    float3 side = b*cos(v)-a*sin(v);
    float4 sample = fbu_sample(cells, i, j);
    float r = 0.545f + 0.014f*sample.x;
    float3 p = path + r*radial;
    float3 n = normalize(sample.z*radial + 0.014f*(sample.y*along/length(dir)*t +
                         sample.w*around/r*side)/(2.0f*M_PI_F));
    float spin = -0.12f + 0.23f*sin(2.0f*M_PI_F*float(tick)/64.0f);
    float c = cos(spin), s = sin(spin);
    float3x3 rot = float3x3(float3(c,s,0),float3(-s,c,0),float3(0,0,1));
    p = rot*p;
    float depth = 13.0f-p.z;
    float4 pos = float4(p.x*3.10f,(p.y+0.34f)*3.10f,depth-1.0f,depth);
    return VertexOut{pos, p, rot*n, sample.x};
}

fragment float4 alloy(VertexOut in [[stage_in]]) {
    float3 n = normalize(in.normal);
    float3 eye = normalize(float3(0,-0.34f,13.0f)-in.world);
    float3 r = reflect(-eye,n);
    float fresnel = pow(1.0f-saturate(dot(n,eye)),4.0f);
    float key = saturate(dot(n,normalize(float3(-0.48f,0.8f,0.62f))));
    float warm = smoothstep(1.5f,1.85f,in.relief+in.world.y*0.38f);
    float3 surface = mix(float3(0.015f,0.20f,0.24f),float3(1.0f,0.37f,0.085f),warm);
    float sky = smoothstep(-0.22f,0.46f,r.y);
    float softbox = exp(-56.0f*powr(abs(r.y-0.64f+0.14f*r.x),2.0f)) * saturate(1.0f-r.x);
    float strip = exp(-92.0f*(r.x-0.78f)*(r.x-0.78f))*saturate(0.6f-r.z);
    float3 rgb = surface*(0.09f+0.56f*key+0.32f*sky);
    rgb += mix(surface,float3(1.0f),0.36f) * (softbox*1.65f + strip*1.8f);
    rgb += float3(0.21f,0.51f,0.65f)*fresnel*(0.42f+sky);
    rgb *= 0.32f + 0.68f*smoothstep(-1.0f,0.75f,in.world.z);
    return float4(rgb/(0.87f+rgb),1.0f);
}
