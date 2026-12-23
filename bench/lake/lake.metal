// Appended to the Metal field emitted from examples/fields/lake.fbf.
#if FBU_W != 2048 || FBU_H != 2048 || FBU_PW != 256 || FBU_PH != 256
#error The independent metal control and host require a 2048 grid with a 256 period
#endif
constant uint backend [[function_constant(0)]];
struct Frame {
    float4 eye, target, sun;
    uint4 params; // tick, backend, mirrored camera, shadow-map pass
};
struct Vertex { packed_float3 pos; uint norm; uint color; };
struct Interpolated {
    float4 clip [[position]];
    float3 world;
    float3 normal;
    float3 tint;
    uint material [[flat]];
};
constant float PI=3.14159265359f;
constant float vertical=0.436f;
constant float aspect=16.0f/9.0f;

// Independent hand-written Metal control. Equal integer phases for negative
// coefficients follow from the power-of-two period and unsigned wraparound.
static float wave(uint phase) {
    return sin(float(phase & 255u)*(2.0f*PI/256.f));
}
static float4 manual(uint x,uint z,uint t) {
    float ripples = wave(2*x+7*z+2*t) + 0.48f*wave(11*z+4*t-4*x)
                    + 0.33f*wave(7*x+17*z-4*t) + 0.21f*wave(25*z+6*t-9*x);
    float sway = wave(x+z+2*t);
    float gust = 0.33f*wave(5*x-2*z-2*t)+sway*wave(2*z-3*x+4*t);
    return float4(ripples,gust,wave(3*x+z+2*t),sway);
}
kernel void manual_bake(device float4 *dst [[buffer(1)]],constant uint &tick [[buffer(2)]],
                        uint2 pos [[thread_position_in_grid]],uint2 shape [[threads_per_grid]]) {
    dst[pos.y*shape.x+pos.x]=manual(pos.x,pos.y,tick);
}
static float4 fetch(device const float4* field,uint2 p,constant Frame& f) {
    if(backend==0) return fbu_sample(field,p.x,p.y);
    if(backend==3) return manual(p.x,p.y,f.params.x);
    if(backend==4) return fbu_eval((device const float*)field,p.x,p.y,f.params.x);
    uint w=backend==1 ? 2048u:256u;
    return field[(p.y&(w-1))*w+(p.x&(w-1))];
}
static float hash(float2 p) {
    float3 v=fract(p.xyx*float3(.1031f,.1030f,.0973f));
    v+=dot(v,v.yzx+33.33f);
    return fract((v.x+v.y)*v.z);
}
static float noise2(float2 p) {
    float2 v=floor(p),t=fract(p);
    t=t*t*(3-2*t);
    return mix(mix(hash(v),hash(v+float2(1,0)),t.x),
               mix(hash(v+float2(0,1)),hash(v+1),t.x),t.y);
}
static float fogNoise(float2 p) {
    return .53f*noise2(p)+.27f*noise2(p*2.13f)+.13f*noise2(p*4.17f)+.07f*noise2(p*8.5f);
}
static float3x3 camera(float3 forward) {
    float3 right=normalize(cross(forward,float3(0,1,0)));
    return float3x3(right,cross(right,forward),forward);
}
static float3 ray(float2 uv,constant Frame &f) {
    float2 q=(uv*2.f-1.f)*float2(aspect,-1)*vertical;
    return normalize(camera(normalize(f.target.xyz-f.eye.xyz))*float3(q,1));
}
static float3 shadowPos(float3 p,constant Frame &f) {
    float3 v=transpose(camera(-f.sun.xyz))*(p-float3(1,3,2));
    return float3(v.xy/32.f,0.50f+v.z/120.f);
}
static float shade(float3 p,float3 n,constant Frame &f,depth2d<float> shadow) {
    constexpr sampler cmp(coord::normalized,address::clamp_to_edge,filter::linear,compare_func::less_equal);
    float3 q=shadowPos(p+n*.016f,f);
    float2 uv=q.xy*float2(.5f,-.5f)+.5f;
    float weight=1-smoothstep(.88f,.999f,max(abs(q.x),abs(q.y)));
    if(weight<.001f)return 1;
    float z=q.z-.00028f;
    float a=shadow.sample_compare(cmp,uv,z,int2(-1,0))
           +shadow.sample_compare(cmp,uv,z,int2(1,0))
           +shadow.sample_compare(cmp,uv,z,int2(0,-1))
           +shadow.sample_compare(cmp,uv,z,int2(0,1));
    return mix(1.f,.25f*a,weight);
}
static float3 atmosphere(float3 r) {
    float3 sky=mix(float3(1.38f,1.14f,.81f),float3(.055f,.253f,.55f),
                   smoothstep(-.04f,.327f,r.y));
    float2 c=r.xz/max(r.y+.04f,.055f)*float2(2.35f,2.75f);
    float clouds=fogNoise(c+9.3f)+.095f*(fogNoise(c*6.f)-.5f);
    clouds+=.037f*(noise2(c*34.f)-.5f);
    sky=mix(sky,float3(1.93f,1.73f,1.4f),smoothstep(.49f,.72f,clouds)*.86f);
    return sky+float3(1.32f,.81f,.38f)*powr(saturate(.20f-r.x),3.f);
}

vertex float4 screen(uint id [[vertex_id]]) {
    return float4(float2((id << 1u)&2u,id&2u)*2.f-1.f,0,1);
}
fragment float4 sky(float4 pos [[position]],constant Frame &f [[buffer(0)]]) {
    float3 r=ray(pos.xy/float2(f.eye.w,f.target.w),f);
    if(f.params.z)r.y=-r.y;
    return float4(atmosphere(r),620);
}

vertex Interpolated geometry(uint id [[vertex_id]],device const Vertex *vertices [[buffer(0)]],
                              constant Frame &f [[buffer(1)]],device const float4* field [[buffer(2)]]) {
    Vertex v=vertices[id];
    uint mat=v.color>>24;
    float3 tint=float3(v.color&255,(v.color>>8)&255,(v.color>>16)&255)/255.f;
    float3 n=float3(v.norm&1023,(v.norm>>10)&1023,(v.norm>>20)&1023)/511.5f-1;
    float3 p=v.pos;
    // A single heave and pitch for the whole canoe, sampled at bow and stern.
    if(mat>=16) {
        mat-=16;
        float bow=fetch(field,uint2(5,102),f).x;
        float stern=fetch(field,uint2(5,57),f).x;
        float pitch=.007f*(bow-stern);
        float2 axis=float2(cos(pitch),sin(pitch));
        float2 local=p.zy-float2(8.62f,.25f);
        p.zy=float2(8.62f,.25f+.018f*(bow+stern))+
             float2(dot(local,axis*float2(1,-1)),dot(local,axis.yx));
        n.zy=float2(dot(n.zy,axis*float2(1,-1)),dot(n.zy,axis.yx));
    }
    if(mat==5 || mat==6 || mat==8) {
        float4 w=fetch(field,uint2(p.xz*5.f+1024.f),f);
        float bend=mat==8 ? .035f : .008f*min(max(p.y,0.f),12.f);
        p.xz+=float2(w.y+.53f*w.z,.36f*w.w)*bend;
    }
    float4 clip;
    if(f.params.w) {
        clip=float4(shadowPos(p,f),1);
    } else {
        float3 view=p;
        if(f.params.z)view.y=-view.y;
        float3 q=transpose(camera(normalize(f.target.xyz-f.eye.xyz)))*(view-f.eye.xyz);
        clip=float4(q.x/(aspect*vertical),q.y/vertical,q.z-.08f,q.z);
    }
    return Interpolated{clip,p,n,tint*tint,mat};
}

fragment float4 surface(Interpolated v [[stage_in]],constant Frame &f [[buffer(0)]],
                         depth2d<float> shadow [[texture(0)]]) {
    float3 p=v.world;
    if(f.params.z && p.y<0)discard_fragment();
    float3 eye=f.eye.xyz;
    if(f.params.z)eye.y=-eye.y;
    float dist=length(eye-p);
    float3 V=(eye-p)/dist,L=f.sun.xyz;
    float3 n=normalize(v.normal);
    if(dot(n,V)<0)n=-n;
    uint mat=v.material;
    float3 col=v.tint;
    bool leaf=mat==5 || mat==6 || mat==8;
    if(mat>=10){
        if(n.y<0.f)n=-n;
        float rock=fogNoise(p.xz*float2(.37f,.15f)+p.y*.09f);
        if(mat>=11) {
            float snow=smoothstep(.65f,.74f,n.y*.5f+rock*.45f+p.y*.007f-.14f);
            col=mix(col*(rock*.75f+.62f),float3(.95f,.98f,1.f),snow);
        }else col*=.51f+rock*.93f;
    }
    if(mat==1 || mat==7 || mat==9) {
        float2 seed=mat==1 ? float2((p.x+p.z)*30.f,p.y*4.f) : float2(p.x+p.y,p.z+p.y)*5.f;
        col*=.80f+.36f*noise2(seed)+.09f*noise2(seed*4.f);
        if(mat!=1) col*=mix(.34f,1.f,smoothstep(-.06f,.33f,p.y));
    }
    float sun=shade(p,n,f,shadow);
    float nd=leaf ? .25f+.58f*abs(dot(n,L)) : max(dot(n,L),0.f);
    float3 ambient=mix(float3(.17f,.19f,.23f),float3(.43f,.55f,.75f),saturate(.5f+.5f*n.y));
    float3 light=float3(1.f,.775f,.48f);
    float3 result=col*(ambient+nd*sun*light*2.56f);
    if(leaf)result+=col*float3(.46f,.36f,.22f)*sun;
    if(mat==5 || mat==6) {
        float cluster=fogNoise(float2(p.x+p.z,p.y)*3.3f);
        result*=.69f+.54f*cluster;
    }
    if(mat==2)result+=light*sun*.34f*powr(saturate(dot(reflect(-L,n),V)),34.f);
    if(mat==3) {
        float3 r=reflect(-V,n);
        // A recessed back wall, timber battens and warm pendant lamps behind the glass.
        float2 room=p.xy-1.6f*V.xy/max(.25f,V.z);
        float lightA=length((room-float2(4.5f,2.75f))*float2(1,.84f));
        float lightB=length(room-float2(8.4f,2.72f));
        float intensity=1.f/(1.f+2.9f*min(lightA*lightA, lightB*lightB));
        float battens=smoothstep(.02f,.065f,fract(room.x*4.f));
        float3 wood=col*float3(.83f,.47f,.21f)*(.20f+1.66f*intensity+.30f*(1.f-smoothstep(1.6f,4.f,p.y)));
        wood*=.74f+.26f*battens;
        float curtains=(1.f-smoothstep(2.5f,2.65f,p.x+.17f*V.x))+smoothstep(7.2f,7.34f,p.x);
        if(p.y < 3.5f)wood=mix(wood,float3(.77f,.40f,.15f)*(.75f+.25f*cos(p.x*29)),curtains);
        float trees=noise2(float2(23.f*r.x,.55f))*.19f + .05f*noise2(float2(137.f*r.x,3));
        float3 reflected=mix(float3(.036f,.080f,.085f),atmosphere(r),smoothstep(trees-.03f,trees,r.y));
        result=wood + reflected*(.069f+.32f*smoothstep(3.45f,7.9f,p.y));
        if(min(lightA,lightB)<.10f && p.y<3.46f)result=float3(3,1.86f,.36f);
    }
    if(mat==4)result=col*3.5f;
    float mist=1-exp(-.0044f*max(dist-20.f,0.f));
    float3 fog=mix(float3(.23f,.36f,.56f),float3(.59f,.71f,.78f),exp(-.053f*max(0.f,p.y)));
    if(mat>=10) mist*=.88f;
    result=mix(result,fog,mist);
    return float4(result,dist);
}

static float4 waves(device const float4 *field,float2 q,constant Frame& f) {
    float2 xy=q+2048.f;
    uint2 p=uint2(int2(floor(xy)));float2 a=fract(xy);
    return mix(mix(fetch(field,p,f),fetch(field,p+uint2(1,0),f),a.x),
               mix(fetch(field,p+uint2(0,1),f),fetch(field,p+1u,f),a.x),a.y);
}
fragment float4 finish(float4 pos [[position]],constant Frame& f [[buffer(0)]],
                       device const float4* field [[buffer(1)]],texture2d<float> scene [[texture(0)]],
                       texture2d<float> reflection [[texture(1)]],depth2d<float> shadow [[texture(2)]]) {
    constexpr sampler textureSampler(coord::normalized,address::clamp_to_edge,filter::linear);
    float2 uv=pos.xy/float2(scene.get_width(),scene.get_height());
    float4 fg=scene.read(uint2(pos.xy));
    float3 rgb=fg.rgb;
    float3 r=ray(uv,f);
    float t=-f.eye.y/min(-.00001f,r.y);
    if(r.y<0 && t<fg.a && t<440.f) {
        float3 p=f.eye.xyz+t*r;
        float4 a=waves(field,p.xz*float2(6.1f,9.3f),f);
        float4 b=waves(field,float2(p.x*9.9f-p.z*3.4f,p.z*25.5f+p.x*1.5f),f);
        float ripple=.70f*a.x + .43f*b.x + .13f*a.z;
        float2 bend=float2(.004f*(a.y+b.x*.39f),.014f*ripple)*min(1.f,17.f/t);
        float2 refUV=uv+bend;
        float3 reflected=reflection.sample(textureSampler,refUV).rgb;
        float3 n=normalize(float3(bend.x*4,1,ripple*.055f));
        float fresnel=.07f + .87f*powr(1.f-saturate(dot(n,-r)),4.f);
        float depth=max(.001f,(fg.a-t)*-r.y);
        float sun=shade(p,float3(0,1,0),f,shadow);
        float3 lake=mix(float3(.031f,.243f,.193f),float3(.006f,.09f,.116f),saturate(depth*.76f));
        lake*=.48f+.57f*sun+.045f*b.y;
        float3 bed=mix(fg.rgb*float3(.36f,.75f,.64f),lake,saturate(depth*1.25f));
        rgb=mix(bed,reflected,clamp(.18f+fresnel,.13f,.92f));
        rgb+=float3(.85f,.86f,.73f)*smoothstep(1.25f,1.60f,abs(ripple))*.07f*sun;
        float glint=dot(reflect(r,n),normalize(float3(-.33f,.22f,-1)));
        rgb+=float3(1.29f,1.08f,.67f)*powr(saturate(glint),920.f)*sun;
        rgb=mix(rgb,float3(1.07f,1.06f,1.f),smoothstep(36.f,150.f,t)*.43f);
    }
    float2 screenPt=uv-.5f;
    rgb*=1.04f-.46f*dot(screenPt,screenPt);
    rgb=max(0.f,rgb);
    float3 film=(rgb*(2.51f*rgb+.03f))/(rgb*(2.43f*rgb+.59f)+.14f);
    return float4(saturate(film),1);
}

// Presentation happens after the measured offscreen pass.
fragment float4 present(float4 pos [[position]],texture2d<float> frame [[texture(0)]]) {
    return frame.read(uint2(pos.xy));
}
