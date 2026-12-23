// Offscreen regression harness for the same AppKit controls and Metal renderer.
// No window, screen capture or input injection is needed.
@implementation LakeView (Checks)
- (void)snapshot:(NSString *)file {
    NSRect bounds=self.bounds;
    auto rep=[[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nullptr
        pixelsWide:bounds.size.width pixelsHigh:bounds.size.height bitsPerSample:8
        samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace
        bytesPerRow:0 bitsPerPixel:0];
    auto context=[NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
    NSData *bytes=renderer.readback();
    CGDataProviderRef source=CGDataProviderCreateWithCFData((__bridge CFDataRef)bytes);
    auto space=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    auto image=CGImageCreate(renderer.w,renderer.h,8,32,renderer.w*4,space,
        (CGBitmapInfo)kCGImageAlphaLast,source,nullptr,true,kCGRenderingIntentDefault);
    CGContextDrawImage(context.CGContext,bounds,image);
    CGImageRelease(image);CGColorSpaceRelease(space);CGDataProviderRelease(source);
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext=context;
    for(NSView *item in @[hud,guide]) {
        [NSGraphicsContext saveGraphicsState];
        CGContextTranslateCTM(context.CGContext,NSMinX(item.frame),NSMinY(item.frame));
        [item displayRectIgnoringOpacity:item.bounds inContext:context];
        [NSGraphicsContext restoreGraphicsState];
    }
    [NSGraphicsContext restoreGraphicsState];
    check([[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
            writeToFile:file atomically:YES],@"snapshot failed");
}
- (void)runChecks:(NSString *)folder {
    check(!self.isFlipped,@"unexpected Metal view orientation");
    check(hud->compare.target==self && hud->compare.action==@selector(compare:),@"compare disconnected");
    check(hud->reset.target==self && hud->reset.action==@selector(reset:),@"reset disconnected");
    check(hud->selectMethod.target==self && hud->selectMethod.action==@selector(methodMenu:),@"picker disconnected");
    for(int i=0;i<24;i++)@autoreleasepool {[self advance:1.f/60 sprint:NO];}
    [self snapshot:[folder stringByAppendingPathComponent:@"overview.png"]];
    auto start=flight.position;
    [self handleKey:'w'];
    [self advance:.05f sprint:YES];
    [self releaseKeys];
    check(simd_distance(start,flight.position)>.5f,@"move failed");
    flight.turn(140,18);
    check(fabsf(flight.yaw-.86f)<.02f,@"look failed");
    [self handleKey:' '];
    double frozen=animation;
    for(int key='1';key<='5';key++) {
        [self handleKey:key];
        [self advance:.05f sprint:NO];
        check(hud->mode==uint(key-'1')&&animation==frozen,@"switch or pause failed");
    }
    [self handleKey:'h'];check(hud.hidden&&guide.hidden,@"hide failed");[self handleKey:'h'];
    [self reset:nil];
    check(simd_distance(start,flight.position)<.001f,@"reset failed");
    for(int i=1;i<4;++i) {
        [self handleKey:'v'];
        for(int j=0;j<24;j++)@autoreleasepool {[self advance:1.f/60 sprint:NO];}
        [self snapshot:[folder stringByAppendingPathComponent:[NSString stringWithFormat:@"view%d.png",i]]];
    }
    [self handleKey:'b'];[self handleKey:27];
    check(!hud->comparison.running,@"cancel failed");
    [self handleKey:'1'];[self reset:nil];[self compare:nil];
    for(uint i=0;i<Comparison::count;i++)@autoreleasepool {[self advance:.016f sprint:NO];}
    check(hud->comparison.complete && hud->comparison.identical,@"benchmark failed");
    for(auto &v:hud->comparison.gpu)check(v.size()==Comparison::rounds&&median(v)>0,@"missing GPU samples");
    for(auto &v:hud->comparison.bakes)check(v.size()==Comparison::bakeRounds&&median(v)>0,@"missing bakes");
    [self snapshot:[folder stringByAppendingPathComponent:@"results.png"]];
    [self handleKey:'3'];
    [self snapshot:[folder stringByAppendingPathComponent:@"tiled.png"]];
    [self handleKey:'4'];
    [self snapshot:[folder stringByAppendingPathComponent:@"inline.png"]];
    [self reset:nil];
    check(!hud->comparison.complete,@"reset retained results");
    NSLog(@"Passed camera, pause, five modes, HUD, reset, presets, cancellation and benchmark checks.");
}
@end
int main(int argc,char **argv) {
    @autoreleasepool {
        check(argc==3,@"expected shader and output directory");
        [NSApplication sharedApplication];
        auto view=[[LakeView alloc] initWithFrame:NSMakeRect(0,0,1280,720) shader:@(argv[1])];
        view.paused=YES;
        [view runChecks:@(argv[2])];
    }
}
