#pragma once
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <ImageIO/ImageIO.h>
#import <CoreGraphics/CoreGraphics.h>
#include <string>
#include <fstream>
#include <iomanip>
#include "ridge.h"
#include "mesh.hpp"

static FbuCell terrain[FBU_CELLS];
static float lookupRelief(unsigned x,unsigned z) {return fbu_sample(terrain,x,z).x;}
#include "landscape.hpp"

enum Method : uint { FbuTile, Dense, ManualTile, ManualInline, FbuInline, MethodCount };
static const char* names[]={"femtobun","dense","tile","direct","femtobun_inline"};
static constexpr uint warmups=5;
static constexpr uint batchSize=16;
struct Frame {simd_float4 eye,target,sun;simd_uint4 params;};
using Texture = id<MTLTexture>;
using Pipeline = id<MTLRenderPipelineState>;
using Compute = id<MTLComputePipelineState>;
using Buffer = id<MTLBuffer>;
static void check(bool ok,id reason) {
    if(!ok){NSLog(@"%@",reason);exit(1);}
}
static inline void save(NSString *path,NSData *rgba,int w,int h) {
    CGDataProviderRef src=CGDataProviderCreateWithCFData((__bridge CFDataRef)rgba);
    CGColorSpaceRef space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef image=CGImageCreate(w,h,8,32,w*4,space,(CGBitmapInfo)kCGImageAlphaLast,
                                  src,nullptr,false,kCGRenderingIntentDefault);
    auto dst=CGImageDestinationCreateWithURL((__bridge CFURLRef)[NSURL fileURLWithPath:path],
                                              CFSTR("public.png"),1,nullptr);
    check(dst&&image,@"failed to create PNG");
    CGImageDestinationAddImage(dst,image,nullptr);
    check(CGImageDestinationFinalize(dst),@"failed to save PNG");
    CFRelease(dst);CGImageRelease(image);CGColorSpaceRelease(space);CGDataProviderRelease(src);
}
struct Lake {
    uint w,h;
    id<MTLDevice> device;
    id<MTLCommandQueue> queue;
    id<MTLLibrary> library;
    id<MTLDepthStencilState> depthState;
    Compute fbu, handwritten;
    Pipeline sky, depthOnly[MethodCount], objects[MethodCount], post[MethodCount];
    Texture shadow, scene, reflection, depth, output;
    Buffer mesh, fields[MethodCount];
    uint vertexCount;
    Texture make(uint width,uint height,MTLPixelFormat format,bool shared=false) {
        auto d=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format width:width height:height mipmapped:NO];
        d.usage=MTLTextureUsageShaderRead|MTLTextureUsageRenderTarget;
        d.storageMode=shared?MTLStorageModeShared:MTLStorageModePrivate;
        Texture result=[device newTextureWithDescriptor:d];check(result,@"texture allocation failed");
        return result;
    }
    // Specialize per method. The precomputed versions contain no inline sine
    // branches, and the inline versions have no texture or table reads.
    id<MTLFunction> function(NSString *name,uint mode) {
        if(![name isEqualToString:@"geometry"] && ![name isEqualToString:@"finish"])
            return [library newFunctionWithName:name];
        auto values=[MTLFunctionConstantValues new];
        [values setConstantValue:&mode type:MTLDataTypeUInt atIndex:0];
        NSError *e=nil;
        auto fn=[library newFunctionWithName:name constantValues:values error:&e];
        check(fn,e);
        return fn;
    }
    Pipeline pipeline(NSString *vertex,NSString *fragment,MTLPixelFormat color,bool z,uint mode=0) {
        MTLRenderPipelineDescriptor *p=[MTLRenderPipelineDescriptor new];
        p.vertexFunction=function(vertex,mode);
        if(fragment)p.fragmentFunction=function(fragment,mode);
        p.colorAttachments[0].pixelFormat=color;
        if(z)p.depthAttachmentPixelFormat=MTLPixelFormatDepth32Float;
        NSError *e=nil;
        Pipeline result=[device newRenderPipelineStateWithDescriptor:p error:&e];
        check(result,e);
        return result;
    }
    void setup(NSString *path,uint width,uint height,bool compare) {
        w=width;h=height;
        device=MTLCreateSystemDefaultDevice();check(device,@"Metal unavailable");
        queue=[device newCommandQueue];
        NSError *e=nil;
        NSString *src=[NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:&e];
        check(src,e);
        auto options=[MTLCompileOptions new];
        options.mathMode=MTLMathModeSafe;
        library=[device newLibraryWithSource:src options:options error:&e];check(library,e);
        fbu=[device newComputePipelineStateWithFunction:[library newFunctionWithName:@"fbu_bake"] error:&e];
        check(fbu,e);
        handwritten=[device newComputePipelineStateWithFunction:[library newFunctionWithName:@"manual_bake"] error:&e];
        check(handwritten,e);
        auto ds=[MTLDepthStencilDescriptor new]; ds.depthCompareFunction=MTLCompareFunctionLess;ds.depthWriteEnabled=YES;
        depthState=[device newDepthStencilStateWithDescriptor:ds];
        auto hdr=MTLPixelFormatRGBA16Float;
        sky=pipeline(@"screen",@"sky",hdr,true);
        for(uint mode=0; mode<(compare?MethodCount:1u); ++mode) {
            depthOnly[mode]=pipeline(@"geometry",nil,MTLPixelFormatInvalid,true,mode);
            objects[mode]=pipeline(@"geometry",@"surface",hdr,true,mode);
            post[mode]=pipeline(@"screen",@"finish",MTLPixelFormatRGBA8Unorm_sRGB,false,mode);
            uint side=mode==Dense ? 2048 : mode>=ManualInline ? 1 : 256;
            fields[mode]=[device newBufferWithLength:side*side*16 options:MTLResourceStorageModePrivate];
            check(fields[mode],@"field allocation failed");
        }
        scene=make(w,h,hdr);reflection=make(w,h,hdr);
        depth=make(w,h,MTLPixelFormatDepth32Float);
        shadow=make(3072,3072,MTLPixelFormatDepth32Float);
        output=make(w,h,MTLPixelFormatRGBA8Unorm_sRGB,true);
        Mesh model;
        model.vertices.reserve(3000000);
        check(fbu_bake(nullptr,0,0,terrain,FBU_CELLS),@"terrain bake failed");
        shore::landscape(model);
        vertexCount=(uint)model.vertices.size();
        mesh=[device newBufferWithBytes:model.vertices.data() length:vertexCount*sizeof(LakeVertex)
                                options:MTLResourceStorageModeShared];
        check(mesh,@"geometry allocation failed");
        fprintf(stderr,"%s, %u x %u, %u triangles, %zu mesh bytes\n",
                device.name.UTF8String,w,h,vertexCount/3,vertexCount*sizeof(LakeVertex));
    }
    Frame camera(uint tick,uint mode) const {
        float t=(tick%128)*6.283185307f/128;
        V sun=simd_normalize(V{-.79f,.52f,.34f});
        return {{-8.8f-1.65f*sinf(t),3.5f+.28f*cosf(t),24.f+1.1f*cosf(t),float(w)},
                {-.9f+.40f*sinf(t),3.83f,0,float(h)},
                {sun.x,sun.y,sun.z,0},{tick,mode,0,0}};
    }
    void prepare(id<MTLCommandBuffer> cb,uint tick,uint mode) {
        if(mode>=ManualInline)return;
        auto c=[cb computeCommandEncoder];
        [c setComputePipelineState:mode==FbuTile?fbu:handwritten];
        float dummy=0;
        if(mode==FbuTile)[c setBytes:&dummy length:4 atIndex:0];
        [c setBuffer:fields[mode] offset:0 atIndex:1];[c setBytes:&tick length:4 atIndex:2];
        uint size=mode==Dense?2048:256;
        [c dispatchThreads:MTLSizeMake(size,size,1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
        [c endEncoding];
    }
    void draw(id<MTLCommandBuffer> cb,Frame f) {
        auto pass=[MTLRenderPassDescriptor renderPassDescriptor];
        bool shadows=f.params.w;
        if(!shadows) {
            pass.colorAttachments[0].texture=f.params.z?reflection:scene;
            pass.colorAttachments[0].loadAction=MTLLoadActionDontCare;
            pass.colorAttachments[0].storeAction=MTLStoreActionStore;
        }
        pass.depthAttachment.texture=shadows?shadow:depth;
        pass.depthAttachment.clearDepth=1;
        pass.depthAttachment.loadAction=MTLLoadActionClear;
        pass.depthAttachment.storeAction=shadows?MTLStoreActionStore:MTLStoreActionDontCare;
        auto enc=[cb renderCommandEncoderWithDescriptor:pass];
        if(!shadows) {
            [enc setRenderPipelineState:sky];
            [enc setFragmentBytes:&f length:sizeof(f) atIndex:0];
            [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
            [enc setFragmentTexture:shadow atIndex:0];
        }
        [enc setRenderPipelineState:shadows?depthOnly[f.params.y]:objects[f.params.y]];
        [enc setDepthStencilState:depthState];
        [enc setVertexBuffer:mesh offset:0 atIndex:0];
        [enc setVertexBytes:&f length:sizeof(f) atIndex:1];
        [enc setVertexBuffer:fields[f.params.y] offset:0 atIndex:2];
        [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:vertexCount];
        [enc endEncoding];
    }
    void composite(id<MTLCommandBuffer> cb, Frame f) {
        auto pass=[MTLRenderPassDescriptor renderPassDescriptor];
        pass.colorAttachments[0].texture=output;
        pass.colorAttachments[0].loadAction=MTLLoadActionDontCare;
        pass.colorAttachments[0].storeAction=MTLStoreActionStore;
        auto enc=[cb renderCommandEncoderWithDescriptor:pass];
        [enc setRenderPipelineState:post[f.params.y]];
        [enc setFragmentBytes:&f length:sizeof(f) atIndex:0];
        [enc setFragmentBuffer:fields[f.params.y] offset:0 atIndex:1];
        [enc setFragmentTexture:scene atIndex:0];
        [enc setFragmentTexture:reflection atIndex:1];
        [enc setFragmentTexture:shadow atIndex:2];
        [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
        [enc endEncoding];
    }
    struct Time { double gpu,wall; };
    Time render(uint tick,uint mode) {
        return render(camera(tick,mode));
    }
    Time render(Frame f) {
        uint64_t start=clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
        auto cb=[queue commandBuffer];
        prepare(cb,f.params.x,f.params.y);
        f.params.w=1;draw(cb,f);
        f.params.w=0;f.params.z=1;draw(cb,f);
        f.params.z=0;draw(cb,f);
        composite(cb,f);
        [cb commit];[cb waitUntilCompleted];
        check(cb.status==MTLCommandBufferStatusCompleted,cb.error);
        return {(cb.GPUEndTime-cb.GPUStartTime)*1000,(clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-start)*1e-6};
    }
    double bakeBatch(uint tick,uint mode) {
        auto cb=[queue commandBuffer];
        // Separate compute encoders write the same tracked buffer in order.
        for(uint j=0;j<batchSize;++j)prepare(cb,tick+j,mode);
        [cb commit];[cb waitUntilCompleted];
        check(cb.status==MTLCommandBufferStatusCompleted,cb.error);
        return (cb.GPUEndTime-cb.GPUStartTime)*1000/batchSize;
    }
    NSMutableData *readback() {
        auto data=[NSMutableData dataWithLength:w*h*4];
        [output getBytes:data.mutableBytes bytesPerRow:w*4 fromRegion:MTLRegionMake2D(0,0,w,h) mipmapLevel:0];
        return data;
    }
};
