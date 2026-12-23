#pragma once
#include "mesh.hpp"
#include "trees.hpp"
#include "cabin.hpp"

namespace shore {
struct Random {
    uint32_t state;
    float unit() {
        state = 1664525*state + 1013904223;
        return (state >> 8) * (1.0f/16777216.0f);
    }
    float range(float a,float b){return a+(b-a)*unit();}
};
inline float sq(float x){return x*x;}
inline float clamp01(float x){return std::clamp(x,0.f,1.f);}
inline float blend(float a,float b,float x){
    float f=clamp01((x-a)/(b-a));return f*f*(3-2*f);
}
inline float hash2(int x,int y) {
    uint32_t q=uint32_t(x)*0x9e3779b9u+uint32_t(y)*0x359c449bu;
    q ^= q >> 16; q *= 0x7feb352du; q ^= q >> 15; q *= 0x846ca68bu; q ^= q >> 16;
    return float(q>>8)*(1.f/16777216.f);
}
inline float noise(float x,float y) {
    int i=int(floorf(x)),j=int(floorf(y));
    float s=blend(0,1,x-i),t=blend(0,1,y-j);
    return (hash2(i,j)*(1-s)+hash2(i+1,j)*s)*(1-t)
          +(hash2(i,j+1)*(1-s)+hash2(i+1,j+1)*s)*t;
}
inline float fbm(float x,float z) {
    return noise(x,z)*.54f+noise(2*x,2*z)*.27f+noise(x*4,z*4)*.13f+noise(x*8,z*8)*.06f;
}

// Generated Femtobun relief, sampled in world space.
inline float relief(float x,float z) {
    float a=x*5, b=z*5;
    int i=int(floorf(a)), j=int(floorf(b));
    float s=a-i,t=b-j;
    auto h=[](int p,int q){return lookupRelief((unsigned)p,(unsigned)q);};
    return (h(i,j)*(1-s)+h(i+1,j)*s)*(1-t)+(h(i,j+1)*(1-s)+h(i+1,j+1)*s)*t;
}
inline float farEdge(float x) {
    return 3.65f + .48f*sinf(x*.66f)+.35f*sinf(2.3f*x)+.28f*sinf(.2f*x)
         - 39.f*blend(.5f,-17.f,x) + 4*blend(10,18,x);
}
inline float nearEdge(float x) {
    return 21.5f - 7.4f*blend(-7,-12,x)-6.5f*blend(-3,2,x) + .42f*sinf(2.8f*x);
}
inline float ground(float x,float z) {
    float d=farEdge(x)-z, e=z-nearEdge(x);
    float rough=fbm(x*.31f,z*.31f)-.48f, h=relief(x,z);
    float base = .23f*std::min(d,4.f) + std::max(0.f,d-6)*(.105f+.055f*h)
        + rough*.53f+h*.21f+blend(7,27,d)*fbm(x*.13f,z*.13f)*3;
    float foundation=blend(-.4f,1,x)*blend(11,9,x)*blend(3.8f,2.4f,z)*blend(-8,-5,z);
    base=base*(1-foundation)+(.84f+rough*.12f)*foundation;
    return std::max(base,.36f*e+rough*.55f+.15f*h);
}
inline void stone(Mesh& m,Random& rnd,V c,V size) {
    float phase=rnd.range(0,6.28f);
    V color=rgb(rnd.unit()<.55f?0x858478:0x686e6c)*rnd.range(.63f,1.17f);
    V p[3][7];
    for(int j=0;j<3;j++)for(int i=0;i<7;i++) {
        float a=phase+i*6.283185f/7+.17f*j, r=rnd.range(.76f,1.14f)*(j==2?.56f:1.f);
        p[j][i]=c+size*V{cosf(a)*r+.09f*j,(j-.94f)*.76f+rnd.range(-.15f,.15f),sinf(a)*r};
    }
    for(int i=0;i<7;i++) {
        int k=(i+1)%7;
        for(int j=0;j<2;j++)m.quad(p[j][i],p[j+1][i],p[j+1][k],p[j][k],color*(.55f+.32f*j),7);
        m.tri(p[2][i],p[2][k],c+V{0,size.y*.96f,0},color,7);
    }
}
inline void grass(Mesh& m, Random& rand, V p, float h, bool reeds) {
    float a=rand.range(0,6.28f);
    int n=reeds?9:6;
    V base=rgb(reeds?0xb19c49:(rand.unit()<.54f?0x607c32:0x909439))*rand.range(.5f,1.3f);
    for(int k=0;k<n;k++) {
        a+=2.4f;
        float l=h*rand.range(.53f,1.33f);
        V bend=V{cosf(a),0,sinf(a)}*l*rand.range(.15f,.6f);
        V w=V{sinf(a),0,-cosf(a)}*std::min(.024f,l*.064f);
        V root=p+bend*.18f, mid=root+V{0,l*.6f,0}+bend*.22f;
        V tip=root+V{0,l,0}+bend;
        V col=base*rand.range(.55f,1.3f);
        m.quad(root-w,root+w,mid+w*.7f,mid-w*.7f,col*.6f,8);
        m.tri(mid-w*.7f,mid+w*.7f,tip,col,8);
    }
    if(reeds && rand.unit()<.36f){
        V q=p+V{.08f,h*1.32f,0};
        m.rod(p,q,.008f,4,rgb(0x887735),8);
        m.rod(q,q+V{.014f,.16f,0},.024f,5,rgb(0x773d20),8);
    } else if(!reeds && rand.unit()<.045f && h>.22f) {
        V q=p+V{.04f,h*1.22f,0};
        m.rod(p,q,.006f,3,rgb(0x647228),8);
        m.ellipsoid(q,V{.04f,.034f,.04f},6,rgb(rand.unit()<.6f?0xffce4b:0xfff4dc),6);
    }
}

inline void mountains(Mesh& m) {
    for(int layer=0;layer<3;layer++) {
        int steps=540, rows=74;
        std::vector<V> points((steps+1)*(rows+1));
        auto at=[&](int i,int j)->V& {return points[i*(rows+1)+j];};
        for(int i=0;i<=steps;i++)for(int j=0;j<=rows;j++) {
            float u=i/float(steps),t=j/float(rows);
            float x=(u-.36f)* (layer==0?255.f:layer==1?380.f:520.f);
            float span=layer==0?70.f:layer==1?116.f:187.f;
            float k=x/span;
            float z=-span-(t-.6f)*span*.48f;
            float f=fbm(k*6+7*layer,t*2.4f);
            float crest=fbm(k*15.2f+t*.58f,layer*3.2f+t*.7f);
            float peak = .16f+.075f*sinf(k*6+layer*3)+.07f*sinf(k*3-layer)+.19f*f;
            if(layer==0)peak=.055f+.092f*f+.05f*sinf(9*k+2)+.09f*std::abs(k);
            if(layer==1)peak=.16f+.23f*f+.095f*cosf((k+.02f)*9)+.048f*sinf(k*21);
            float ridge=peak + .092f*(crest-.5f)+.038f*(noise(k*80,t*4)-.5f);
            float y=span*(-.085f+(.085f+ridge)*t)+span*.19f*(f-.5f)*(1.f-t);
            z+=span*(.20f*(f-.5f)+.17f*(crest-.5f));
            at(i,j)=V{x,y,z};
        }
        for(int i=0;i<steps;i++)for(int j=0;j<rows;j++) {
            V col=rgb(layer==0?0x365648:layer==1?0x736f70:0x9d9391);
            m.quad(at(i,j),at(i+1,j),at(i+1,j+1),at(i,j+1),col,10+layer);
        }
    }
}
inline void landscape(Mesh& m) {
    Random rand{8192};
    mountains(m);
    const int nx=290,nz=316;
    std::vector<V> grid((nx+1)*(nz+1));
    auto v=[&](int i,int j)->V& {return grid[i*(nz+1)+j];};
    for(int i=0;i<=nx;i++)for(int j=0;j<=nz;j++){
        float x=(i-122)*.26f,z=(j-218)*.26f;
        v(i,j)=V{x,ground(x,z),z};
    }
    for(int i=0;i<nx;i++)for(int j=0;j<nz;j++){
        V p=v(i,j);
        if(p.y < -1.8f)continue;
        V col=rgb(0x665746);
        float a=blend(.04f,.54f,p.y);
        col=col*(1-a)+rgb(0x657632)*a;
        col*=.68f+.57f*noise(p.x*.5f,p.z*.5f);
        m.quad(v(i,j),v(i+1,j),v(i+1,j+1),v(i,j+1),col,9);
    }
    for(int bank=0;bank<2;bank++) {
        for(int i=0;i<530;i++) {
            float x=rand.range(-17.f,20.f),z=(bank?nearEdge(x):farEdge(x))+rand.range(-1.45f,1.1f);
            if((x>0 && x<4.8f && !bank) || (bank && x>-8 && x<-2)) continue;
            float r=.065f+sq(rand.unit())*.54f;
            stone(m,rand,V{x,ground(x,z)-r*.22f,z},V{r,r*rand.range(.42f,1.f),r*.74f});
        }
    }
    for(int i=0;i<7700;i++){
        bool near=i<3600;
        float x=near?rand.range(-13.f,3.f):rand.range(-8.f,17.f);
        float z=near?nearEdge(x)+rand.range(-.36f,3.1f):farEdge(x)-rand.range(-.24f,8.f);
        if(!near && x>.4f && x<9.6f && z<3.5f)continue;
        float y=ground(x,z);
        if(y<-.14f || y>4.3f)continue;
        bool reed=y<.12f;
        if(reed && (!near || noise(x*1.4f,z*1.4f)<.54f)) continue;
        grass(m,rand,V{x,y-.035f,z},rand.range(.15f,.42f)*(reed?2.f:1.f),reed);
    }
    for(int i=0;i<1650;i++) {
        float x=rand.range(-35,46),z=rand.range(-62,-5.7f);
        if(z>farEdge(x)-2 || (z>-10 && x>-.4f && x<11.5f)) continue;
        float h=rand.range(2.1f,7.6f)*(.54f+.46f*blend(-12,-4,x));
        bool gold=rand.unit()<.052f;
        pine(m,V{x,ground(x,z)-.25f,z},h,rand.state,i<160 && z>-30 ? 1:2,gold);
    }
    for(int i=0;i<70;i++) {
        float x=rand.range(-7.8f,22),z=rand.range(-11,3.6f);
        if(z>farEdge(x)-1.4f || (x>-1.45f && x<10.4f))continue;
        float h=rand.range(4.2f,15.f);
        pine(m,V{x,ground(x,z)-.12f,z},h,rand.state,i<22?0:1,i%15==2);
    }
    auto hero=[&](float x,float z,float h,bool gold=false) {
        pine(m,V{x,ground(x,z)-.1f,z},h,rand.state++,0,gold);
    };
    hero(-2.18f,1.25f,10.75f); hero(-3,-.85f,8.6f,true);hero(11.35f,2.13f,12.1f);
    hero(-16.35f,15.f,10.f);
    hero(6.5f,17.4f,8.2f,true);
    // Woodland undergrowth and small clusters of flowers at the near bank.
    Random flowers{947};
    for(int i=0;i<2600;++i) {
        float x=flowers.range(9.6f,22.f), z=flowers.range(-10.f,5.6f);
        float y=ground(x,z);
        if(y>.1f)grass(m,flowers,V{x,y-.045f,z},flowers.range(.24f,.52f),false);
    }
    for(int i=0;i<210;++i) {
        float x=flowers.range(-12.6f,2.f), z=nearEdge(x)+flowers.range(.15f,1.5f);
        V root={x,ground(x,z)-.05f,z};
        if(root.y<.03f)continue;
        V top=root+V{flowers.range(-.07f,.07f),flowers.range(.33f,.60f),.025f};
        m.rod(root,top,.006f,3,rgb(0x434b19),8);
        V petal=rgb(flowers.unit()<.67f?0xf3f0d4:0xff8326);
        for(int j=0;j<6;++j) {
            float angle=j*1.0472f;
            V offset={cosf(angle)*.039f,.022f,sinf(angle)*.039f};
            V width={offset.z*.56f,0,-offset.x*.56f};
            m.tri(top,top+offset+width,top+offset-width,petal,8);
        }
        m.ellipsoid(top+V{0,.015f,0},V{.018f,.017f,.018f},4,rgb(0xfbb229),8);
    }
    // Continue the shoreline behind the opening view for free flight. Meet the
    // fine grid exactly on its four edges, then coarsen toward the horizon.
    Random rear{41398};
    for(int edge=0;edge<4;++edge) {
        int count=edge<2 ? nx : nz;
        auto extend=[&](int i,int j) {
            V p=edge<2?v(i,edge?nz:0):v(edge==2?0:nx,i);
            if(!j)return p;
            float t=j/20.f;
            p.x*=1+1.15f*t;
            p.z*=1+1.15f*t;
            p.y=ground(p.x,p.z);
            return p;
        };
        for(int i=0;i<count;++i) for(int j=0;j<20;++j) {
            V p=extend(i,j);
            if(p.y < -4.f) continue;
            m.quad(p,extend(i+1,j),extend(i+1,j+1),extend(i,j+1),rgb(0x556732),9);
        }
    }
    for(int i=0;i<560;++i) {
        float x=rear.range(-51,51), z=rear.range(26,49);
        float ht=rear.range(4.5f,13.f);
        pine(m,V{x,ground(x,z)-.52f,z},ht,rear.state,2,i%16==0);
    }
    // A second, continuous ring of peaks closes the opposite horizon.
    auto distant=[](int i,int j) {
        float angle=6.283185307f*i/680, t=j/24.f;
        float x=cosf(angle),z=sinf(angle),r=79.f+62.f*t;
        float height=fbm(x*7+13.f,z*7+11.f);
        float y=-8.f+t*(22.f+46.f*height+9.f*sinf(8*angle));
        y+=7.f*(noise(x*47+t*3,z*47)-.5f);
        if(z<0)y*=1.f-.74f*blend(0,-.6f,z);
        return V{x*r,y,z*r};
    };
    for(int i=0;i<680;i++)for(int j=0;j<24;j++)
        m.quad(distant(i,j),distant(i+1,j),distant(i+1,j+1),distant(i,j+1),rgb(0x536578),11);
    buildCabin(m);
}
}
