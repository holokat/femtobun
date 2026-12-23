#include "lake.hpp"

struct Benchmark : Lake {
    // Verification is separate so CPU readback does not idle the GPU between
    // timed frames. Keep a single reference image while checking the controls.
    void validate(NSString *folder) {
        std::ofstream csv(std::string(folder.fileSystemRepresentation)+"/pixels.csv");
        csv<<"tick,method,different_pixels,max_channel_error\n";
        bool exact=true;
        for(uint tick=0;tick<128;tick++)@autoreleasepool {
            render(tick,FbuTile);
            auto reference=readback();
            if(!tick)save([folder stringByAppendingPathComponent:@"lake.png"],reference,w,h);
            for(uint mode=1;mode<MethodCount;mode++)@autoreleasepool {
                render(tick,mode);
                auto frame=readback();
                uint mismatch=0,maxError=0;
                if(![reference isEqualToData:frame]) {
                    auto ref=(const uint8_t *)reference.bytes,other=(const uint8_t *)frame.bytes;
                    for(uint j=0;j<w*h*4;j+=4) {
                        if(memcmp(ref+j,other+j,4)==0)continue;
                        mismatch++;
                        for(uint c=0;c<4;c++)maxError=std::max(maxError,(uint)abs(ref[j+c]-other[j+c]));
                    }
                    exact=false;
                }
                csv<<tick<<","<<names[mode]<<","<<mismatch<<","<<maxError<<"\n";
            }
        }
        csv.close();
        check(csv.good(),@"cannot write validation results");
        check(exact,@"different output pixels, see pixels.csv");
    }

    void benchmark(NSString *folder,uint loops) {
        const std::string dir=folder.fileSystemRepresentation;
        std::ofstream csv(dir+"/timings.csv");
        csv<<"round,tick,order,method,gpu_ms,wall_ms\n"<<std::fixed<<std::setprecision(6);
        // 128 and 5 are coprime. Over five loops, each method takes each
        // position once at every pose. Reverse the order on alternating poses.
        for(uint i=0;i<loops*128+warmups;i++)@autoreleasepool {
            uint tick=i<warmups?i*24:(i-warmups)%128;
            for(uint k=0;k<MethodCount;k++) {
                uint a=(i+(tick%2 ? MethodCount-k : k))%MethodCount;
                auto time=render(tick,a);
                if(i>=warmups)csv<<i-warmups<<","<<tick<<","<<k<<","<<names[a]<<","
                                <<time.gpu<<","<<time.wall<<"\n";
            }
        }
        csv.close();
        check(csv.good(),@"cannot write benchmark");

        std::ofstream stages(dir+"/bakes.csv");
        stages<<"round,order,method,dispatches,gpu_ms_per_dispatch\n"<<std::fixed<<std::setprecision(6);
        for(uint i=0;i<99;i++)@autoreleasepool {
            for(uint k=0;k<3;k++) {
                uint a=(i+k)%3;
                double elapsed=bakeBatch(i*batchSize,a);
                if(i>=3)stages<<i-3<<","<<k<<","<<names[a]<<","<<batchSize<<","<<elapsed<<"\n";
            }
        }
        stages.close();
        check(stages.good(),@"cannot write bake times");
    }
};
int main(int argc,char **argv) {
    @autoreleasepool {
        check(argc==7,@"shader output-folder width height still|bench tick-or-loops");
        NSString *folder=@(argv[2]);
        std::string job=argv[5];
        check(job=="bench" || job=="still",@"unknown job");
        uint count=atoi(argv[6]), width=atoi(argv[3]), height=atoi(argv[4]);
        check(width>0 && width<=7680 && height>0 && height<=4320 && width*9==height*16,
              @"expected 16:9 frame up to 8K");
        check(count<=65536 && (count>0 || job=="still"),@"invalid tick or count");
        Benchmark lake{};
        lake.setup(@(argv[1]),width,height,job=="bench");
        if(job=="still"){
            lake.render(count,0);
            save([folder stringByAppendingPathComponent:@"lake.png"],lake.readback(),lake.w,lake.h);
        } else {
            lake.validate(folder);
            lake.benchmark(folder,count);
        }
    }
}
