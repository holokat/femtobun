#pragma once
#include "lake.hpp"
#include <array>

// All velocities are in world units per second. The camera is independent of
// the animation clock, so a paused frame can be inspected from any position.
struct Flight {
    V position;
    float yaw, pitch;
    uint vista=0;
    std::array<bool,128> keys{};
    void lookAt(V eye, V target) {
        position=eye;
        V d=simd_normalize(target-eye);
        yaw=atan2f(d.x,-d.z);pitch=asinf(d.y);
    }
    void preset(uint index) {
        vista=index%4;
        switch(vista) {
            case 0: lookAt({-8.8f,3.78f,25.1f},{-.9f,3.83f,0});break;
            case 1: lookAt({-4.65f,2.20f,15.4f},{3.1f,2.58f,4.5f});break;
            case 2: lookAt({12.6f,12.8f,20.6f},{-1.5f,1.1f,2.5f});break;
            case 3: lookAt({2.72f,2.35f,10.2f},{-14.f,1.3f,7.15f});break;
        }
        keys.fill(false);
    }
    V forward() const {
        return V{sinf(yaw)*cosf(pitch),sinf(pitch),-cosf(yaw)*cosf(pitch)};
    }
    void turn(float dx,float dy) {
        yaw+=dx*.004f;
        pitch=std::clamp(pitch-dy*.004f,-1.48f,1.48f);
    }
    void move(V shift) {
        V n=position+shift;
        n.x=std::clamp(n.x,-25.f,21.f);n.z=std::clamp(n.z,-24.f,28.f);
        float floor=std::max(.65f,shore::ground(n.x,n.z)+.58f);
        if(n.x>.68f&&n.x<9.3f&&n.z>2.5f&&n.z<4.95f)floor=std::max(floor,2.05f);
        if(n.x>1.65f&&n.x<3.75f&&n.z>4.4f&&n.z<11.6f)floor=std::max(floor,1.48f);
        if(n.x>.20f&&n.x<9.8f&&n.z>-5.45f&&n.z<3.4f) {
            float roof=std::max(4.3f,8.85f-1.1f*fabsf(n.x-5));
            if(fabsf(n.x-3.12f)<.7f&&fabsf(n.z+2.85f)<.7f)roof=9.35f;
            if(position.y<roof-.30f)return;
            floor=std::max(floor,roof);
        }
        n.y=std::clamp(n.y,floor,24.f);position=n;
    }
    void advance(float dt,bool sprint) {
        V offset=forward()*float(keys['w']-keys['s'])+
                 V{cosf(yaw),0,sinf(yaw)}*float(keys['d']-keys['a'])+
                 V{0,float(keys['e']-keys['q']),0};
        if(simd_length_squared(offset)>.00001f)
            move(simd_normalize(offset)*dt*(sprint?12.f:4.5f));
    }
    Frame frame(const Lake& lake,uint tick,uint mode) const {
        Frame f=lake.camera(tick,mode);
        f.eye.xyz=position;
        f.target.xyz=position+forward();
        return f;
    }
};

static double median(std::vector<double> values) {
    std::sort(values.begin(),values.end());
    size_t n=values.size();
    return n ? (values[n/2]+values[(n-1)/2])*.5 : 0;
}

// Run one offscreen measurement per refresh so cancellation and window events
// keep working. Every mode sees the same camera, time and 1920 x 1080 target.
struct Comparison {
    static constexpr uint rounds=50, bakeRounds=30;
    static constexpr uint frames=(rounds+warmups)*MethodCount;
    static constexpr uint count=frames+(bakeRounds+3)*3;
    Frame pose{};
    uint step=0;
    bool running=false, complete=false, identical=true;
    std::vector<double> gpu[MethodCount],bakes[3];
    NSData *reference=nil;
    void start(Frame f) {
        *this=Comparison{};
        pose=f;running=true;
    }
    void measure(Lake& lake) {
        if(step<frames) {
            uint round=step/MethodCount, k=step%MethodCount;
            uint mode=(round+(round%2 ? MethodCount-k : k))%MethodCount;
            pose.params.y=mode;
            auto time=lake.render(pose);
            if(round==0) {
                if(!mode)reference=lake.readback();
                else if(![reference isEqualToData:lake.readback()])identical=false;
            }
            if(round>=warmups)gpu[mode].push_back(time.gpu);
        }else {
            uint batch=step-frames;
            uint mode=(batch/3+batch%3)%3;
            double time=lake.bakeBatch(pose.params.x+batch/3*batchSize,mode);
            if(batch>=9)bakes[mode].push_back(time);
        }
        if(++step==count) {running=false;complete=true;reference=nil;}
    }
};
