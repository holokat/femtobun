// macOS, ARC. Offscreen Metal validation with no window or display sync.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <ImageIO/ImageIO.h>
#import <CoreGraphics/CoreGraphics.h>
#include "field.h"

enum { pixels = 1200, triangles = 512 * 128 * 2 };

static void require(BOOL ok, id message) {
    if (!ok) { NSLog(@"%@", message); exit(1); }
}

static NSString *load(NSString *path) {
    NSError *error = nil;
    NSString *s = [NSString stringWithContentsOfFile:path encoding:NSUTF8StringEncoding error:&error];
    require(s != nil, error);
    return s;
}

static void png(NSString *path, NSData *data) {
    CGDataProviderRef src = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef img = CGImageCreate(pixels, pixels, 8, 32, pixels*4, space,
                                   (CGBitmapInfo)kCGImageAlphaLast, src, NULL, false, kCGRenderingIntentDefault);
    CGImageDestinationRef target = CGImageDestinationCreateWithURL(
        (__bridge CFURLRef)[NSURL fileURLWithPath:path], CFSTR("public.png"), 1, NULL);
    require(target && img, @"cannot create PNG");
    CGImageDestinationAddImage(target, img, NULL);
    require(CGImageDestinationFinalize(target), @"cannot write PNG");
    CFRelease(target);
    CGImageRelease(img);
    CGColorSpaceRelease(space);
    CGDataProviderRelease(src);
}

static id<MTLTexture> texture(id<MTLDevice> device, MTLPixelFormat format) {
    MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:format
                                  width:pixels height:pixels mipmapped:NO];
    desc.usage = MTLTextureUsageRenderTarget;
    if (format == MTLPixelFormatDepth32Float) desc.storageMode = MTLStorageModePrivate;
    return [device newTextureWithDescriptor:desc];
}

int main(int argc, char **argv) {
  @autoreleasepool {
    require(argc == 4, @"expected shader directory, mesh shader and output directory");
    NSString *folder = @(argv[1]), *output = @(argv[3]);
    NSString *mesh = load(@(argv[2]));
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    require(device != nil, @"Metal unavailable");
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTLComputePipelineState> bake[3];
    id<MTLRenderPipelineState> draw[3];
    id<MTLBuffer> buffers[3];
    id<MTLTexture> color[3];
    id<MTLTexture> depth = texture(device, MTLPixelFormatDepth32Float);
    MTLDepthStencilDescriptor *depthDesc = [MTLDepthStencilDescriptor new];
    depthDesc.depthCompareFunction = MTLCompareFunctionLess;
    depthDesc.depthWriteEnabled = YES;
    id<MTLDepthStencilState> depthState = [device newDepthStencilStateWithDescriptor:depthDesc];
    const uint width[] = {FBU_W,FBU_TW,512}, height[] = {FBU_H,FBU_TH,128};
    for (int a = 0; a < 3; ++a) {
        NSError *error = nil;
        NSArray *names = @[@"dense.metal", @"field.metal", @"visible.metal"];
        NSString *src = load([folder stringByAppendingPathComponent:names[a]]);
        MTLCompileOptions *options = [MTLCompileOptions new];
        options.mathMode = MTLMathModeSafe;
        id<MTLLibrary> lib = [device newLibraryWithSource:[src stringByAppendingString:mesh]
                                                  options:options error:&error];
        require(lib != nil, error);
        bake[a] = [device newComputePipelineStateWithFunction:[lib newFunctionWithName:@"fbu_bake"] error:&error];
        require(bake[a] != nil, error);
        MTLRenderPipelineDescriptor *desc = [MTLRenderPipelineDescriptor new];
        desc.vertexFunction = [lib newFunctionWithName:@"knot"];
        desc.fragmentFunction = [lib newFunctionWithName:@"alloy"];
        desc.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm_sRGB;
        desc.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
        draw[a] = [device newRenderPipelineStateWithDescriptor:desc error:&error];
        require(draw[a] != nil, error);
        buffers[a] = [device newBufferWithLength:width[a]*height[a]*16 options:MTLResourceStorageModeShared];
        color[a] = texture(device, MTLPixelFormatRGBA8Unorm_sRGB);
        require(buffers[a] && color[a] && depth, @"allocation failed");
    }
    double maxError = 0;
    NSMutableString *csv = [NSMutableString stringWithString:@"tick,dense_gpu_ms,tile_gpu_ms,dense_wall_ms,tile_wall_ms,visible_gpu_ms,visible_wall_ms\n"];
    BOOL movie = getenv("FBU_RENDER_RGBA") != NULL;
    for (uint tick = 0; tick < (movie ? 64 : 23); ++tick) @autoreleasepool {
        double gpu[3], wall[3];
        NSMutableData *images[3];
        for (int k = 0; k < 3; ++k) {
            int a = (k+tick)%3;
            uint64_t begin = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
            id<MTLCommandBuffer> cb = [queue commandBuffer];
            id<MTLComputeCommandEncoder> c = [cb computeCommandEncoder];
            float dummy = 0;
            [c setComputePipelineState:bake[a]];
            [c setBytes:&dummy length:4 atIndex:0];
            [c setBuffer:buffers[a] offset:0 atIndex:1];
            [c setBytes:&tick length:4 atIndex:2];
            [c dispatchThreads:MTLSizeMake(width[a],height[a],1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
            [c endEncoding];
            MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
            pass.colorAttachments[0].texture = color[a];
            pass.colorAttachments[0].loadAction = MTLLoadActionClear;
            pass.colorAttachments[0].storeAction = MTLStoreActionStore;
            pass.colorAttachments[0].clearColor = MTLClearColorMake(0.006,0.011,0.016,1);
            pass.depthAttachment.texture = depth;
            pass.depthAttachment.clearDepth = 1;
            pass.depthAttachment.loadAction = MTLLoadActionClear;
            pass.depthAttachment.storeAction = MTLStoreActionDontCare;
            id<MTLRenderCommandEncoder> enc = [cb renderCommandEncoderWithDescriptor:pass];
            [enc setRenderPipelineState:draw[a]];
            [enc setDepthStencilState:depthState];
            [enc setVertexBuffer:buffers[a] offset:0 atIndex:0];
            [enc setVertexBytes:&tick length:4 atIndex:1];
            [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3*triangles];
            [enc endEncoding];
            [cb commit];
            [cb waitUntilCompleted];
            wall[a] = (clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW)-begin)*1e-6;
            require(cb.status == MTLCommandBufferStatusCompleted, cb.error);
            gpu[a] = (cb.GPUEndTime - cb.GPUStartTime)*1000;
            images[a] = [NSMutableData dataWithLength:pixels*pixels*4];
            [color[a] getBytes:images[a].mutableBytes bytesPerRow:pixels*4
                     fromRegion:MTLRegionMake2D(0,0,pixels,pixels) mipmapLevel:0];
        }
        require([images[0] isEqualToData:images[1]] && [images[2] isEqualToData:images[1]],
                @"rendered pixels differ");
        if (movie) {
            require(fwrite(images[1].bytes, 1, images[1].length, stdout) == images[1].length, @"video pipe");
        }
        FbuCell cpu[FBU_CELLS];
        require(fbu_bake(NULL,0,tick,cpu,FBU_CELLS), @"C bake failed");
        FbuCell *tile = buffers[1].contents;
        for (uint i = 0; i < FBU_CELLS; i++) {
            float actual[4], expected[4];
            memcpy(actual, &tile[i], 16);
            memcpy(expected, &cpu[i], 16);
            for (int j = 0; j < 4; j++) {
                double d = fabs(actual[j]-expected[j]);
                require(d < 0.0001, @"C and Metal fields disagree");
                maxError = fmax(maxError, d);
            }
        }
        if (tick == 3 && !movie) png([output stringByAppendingPathComponent:@"resonance.png"], images[1]);
        if (tick >= 2) [csv appendFormat:@"%u,%.6f,%.6f,%.6f,%.6f,%.6f,%.6f\n",
                        tick, gpu[0], gpu[1], wall[0], wall[1], gpu[2], wall[2]];
    }
    NSError *error = nil;
    if (movie) return 0;
    BOOL ok = [csv writeToFile:[output stringByAppendingPathComponent:@"metal.csv"]
                      atomically:YES encoding:NSUTF8StringEncoding error:&error];
    require(ok, error);
    NSLog(@"%@, 23 matching frames, max C vs Metal field error %.8g", device.name, maxError);
    return 0;
  }
}
