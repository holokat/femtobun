// Offscreen Metal. The CPU writes directly into the scene's shared Metal buffers.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <ImageIO/ImageIO.h>
#import <CoreGraphics/CoreGraphics.h>
#include "scene.h"

static void require(BOOL pass, id reason) {
    if (!pass) { NSLog(@"%@",reason); exit(1); }
}

static void save(NSString *path, const void *rgba) {
    NSData *data = [NSData dataWithBytesNoCopy:(void *)rgba length:FBU_PIXELS*4 freeWhenDone:NO];
    CGDataProviderRef src = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef img = CGImageCreate(FBU_WIDTH,FBU_HEIGHT,8,32,FBU_WIDTH*4,space,
        (CGBitmapInfo)kCGImageAlphaLast,src,NULL,false,kCGRenderingIntentDefault);
    CGImageDestinationRef target = CGImageDestinationCreateWithURL(
        (__bridge CFURLRef)[NSURL fileURLWithPath:path],CFSTR("public.png"),1,NULL);
    require(target && img, @"cannot create PNG");
    CGImageDestinationAddImage(target,img,NULL);
    require(CGImageDestinationFinalize(target), @"cannot save PNG");
    CFRelease(target);
    CGImageRelease(img);
    CGColorSpaceRelease(space);
    CGDataProviderRelease(src);
}

int main(int argc, char **argv) {
  @autoreleasepool {
    require(argc == 5, @"expected shader, output directory, frame count, video flag");
    NSString *folder = @(argv[2]);
    int frames = atoi(argv[3]);
    BOOL stream = atoi(argv[4]) == 1;
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    require(device != nil, @"Metal unavailable");
    id<MTLCommandQueue> queue = [device newCommandQueue];
    NSError *error = nil;
    NSString *src = [NSString stringWithContentsOfFile:@(argv[1]) encoding:NSUTF8StringEncoding error:&error];
    require(src != nil, error);
    MTLCompileOptions *options = [MTLCompileOptions new];
    options.mathMode = MTLMathModeSafe;
    options.preprocessorMacros = @{@"FBU_AA4":@1};
    id<MTLLibrary> library = [device newLibraryWithSource:src options:options error:&error];
    require(library != nil, error);
    id<MTLComputePipelineState> pipeline = [device newComputePipelineStateWithFunction:
        [library newFunctionWithName:@"fbu_tiles"] error:&error];
    require(pipeline != nil, error);
    id<MTLBuffer> scene[2], image[2];
    for (int k = 0; k < 2; ++k) {
        scene[k] = [device newBufferWithLength:sizeof(FbuScene) options:MTLResourceStorageModeShared];
        image[k] = [device newBufferWithLength:FBU_PIXELS*4 options:MTLResourceStorageModeShared];
        require(scene[k] && image[k], @"allocation failed");
        fbu_init(scene[k].contents);
    }
    NSMutableString *csv = [NSMutableString stringWithString:
        @"tick,tiles,total_tiles,full_gpu_ms,retained_gpu_ms,full_wall_ms,retained_wall_ms,changed_pixels\n"];
    NSMutableData *previous = [NSMutableData dataWithLength:FBU_PIXELS*4];
    for (int tick = 0; tick < frames; ++tick) @autoreleasepool {
        double wall[2], gpu[2];
        uint work[2];
        for (int pass = 0; pass < 2; ++pass) {
            int k = (tick+pass) % 2;
            uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            FbuScene *s = scene[k].contents;
            fbu_advance(s,tick);
            if (k == 0) fbu_redraw(s);
            work[k] = s->count;
            gpu[k] = 0;
            if (s->count) {
                id<MTLCommandBuffer> cb = [queue commandBuffer];
                id<MTLComputeCommandEncoder> enc = [cb computeCommandEncoder];
                [enc setComputePipelineState:pipeline];
                [enc setBuffer:scene[k] offset:offsetof(FbuScene,bodies) atIndex:0];
                [enc setBuffer:scene[k] offset:offsetof(FbuScene,bins) atIndex:1];
                [enc setBuffer:scene[k] offset:offsetof(FbuScene,tiles) atIndex:2];
                [enc setBuffer:image[k] offset:0 atIndex:3];
                [enc dispatchThreadgroups:MTLSizeMake(s->count,1,1)
                     threadsPerThreadgroup:MTLSizeMake(64,1,1)];
                [enc endEncoding];
                [cb commit];
                [cb waitUntilCompleted];
                require(cb.status == MTLCommandBufferStatusCompleted, cb.error);
                gpu[k] = (cb.GPUEndTime-cb.GPUStartTime)*1000;
                fbu_complete(s);
            }
            wall[k] = (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-start)*1e-6;
        }
        require(!memcmp(image[0].contents,image[1].contents,FBU_PIXELS*4), @"stale GPU pixels");
        uint changed = 0;
        uint *pixels = image[1].contents, *old = previous.mutableBytes;
        for (size_t i = 0; i < FBU_PIXELS; ++i) changed += pixels[i] != old[i];
        memcpy(old,pixels,FBU_PIXELS*4);
        if (tick == 0) save([folder stringByAppendingPathComponent:@"scene.png"],pixels);
        if (stream) require(fwrite(pixels,4,FBU_PIXELS,stdout)==FBU_PIXELS, @"video pipe");
        [csv appendFormat:@"%d,%u,%u,%.6f,%.6f,%.6f,%.6f,%u\n",tick,work[1],work[0],
             gpu[0],gpu[1],wall[0],wall[1],changed];
    }
    BOOL ok = [csv writeToFile:[folder stringByAppendingPathComponent:@"metal.csv"]
                    atomically:YES encoding:NSUTF8StringEncoding error:&error];
    require(ok,error);
    NSLog(@"%@, %d matching frames, %u objects",device.name,frames,FBU_N);
    return 0;
  }
}
