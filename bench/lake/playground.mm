#import <MetalKit/MetalKit.h>
#import <QuartzCore/QuartzCore.h>
#include "panel.hpp"

@interface LakeView : MTKView <MTKViewDelegate> {
    Lake renderer;
    Pipeline presentation;
    Flight flight;
    LakePanel *hud;
    KeyGuide *guide;
    std::vector<double> samples;
    double last,animation;
}
- (void)releaseKeys;
@end

@implementation LakeView
- (instancetype)initWithFrame:(NSRect)bounds shader:(NSString *)path {
    if((self=[super initWithFrame:bounds device:MTLCreateSystemDefaultDevice()])) {
        renderer.setup(path,1920,1080,true);
        self.device=renderer.device;
        self.colorPixelFormat=MTLPixelFormatBGRA8Unorm_sRGB;
        self.autoResizeDrawable=NO;
        self.drawableSize=CGSizeMake(renderer.w,renderer.h);
        self.preferredFramesPerSecond=60;
        presentation=renderer.pipeline(@"screen",@"present",self.colorPixelFormat,false);
        flight.preset(0);
        hud=[[LakePanel alloc] initWithFrame:NSMakeRect(18,NSHeight(bounds)-184,284,166)];
        hud.autoresizingMask=NSViewMaxXMargin|NSViewMinYMargin;
        hud->compare.target=self;hud->compare.action=@selector(compare:);
        hud->reset.target=self;hud->reset.action=@selector(reset:);
        hud->selectMethod.target=self;hud->selectMethod.action=@selector(methodMenu:);
        guide=[[KeyGuide alloc] initWithFrame:NSMakeRect((NSWidth(bounds)-626)/2,16,626,42)];
        guide.autoresizingMask=NSViewMinXMargin|NSViewMaxXMargin|NSViewMaxYMargin;
        [self addSubview:hud];[self addSubview:guide];
        self.delegate=self;
    }
    return self;
}
- (BOOL)acceptsFirstResponder {return YES;}
- (void)releaseKeys {flight.keys.fill(false);}
- (void)select:(id)sender {
    if(hud->comparison.running||[sender tag]<0||[sender tag]>=MethodCount)return;
    hud->mode=(uint)[sender tag];samples.clear();hud->gpu=0;[hud refresh];
}
- (void)methodMenu:(id)sender {
    if(hud->comparison.running)return;
    NSMenu *menu=[NSMenu new];
    for(uint i=0;i<MethodCount;i++) {
        NSMenuItem *item=[menu addItemWithTitle:methodTitle(i) action:@selector(select:) keyEquivalent:@""];
        item.target=self;item.tag=i;
        if(i==hud->mode)item.state=NSControlStateValueOn;
    }
    [menu popUpMenuPositioningItem:nil atLocation:NSMakePoint(0,38) inView:sender];
}
- (void)compare:(id)sender {
    [self releaseKeys];
    if(hud->comparison.running)hud->comparison=Comparison{};
    else hud->comparison.start(flight.frame(renderer,(uint)animation%128,hud->mode));
    samples.clear();hud->gpu=0;[hud refresh];
}
- (void)reset:(id)sender {
    flight.preset(0);animation=0;
    hud->comparison=Comparison{};hud->frozen=NO;hud->mode=FbuTile;
    samples.clear();hud->gpu=0;[hud refresh];
}
- (void)keyDown:(NSEvent *)event {
    NSString *text=event.charactersIgnoringModifiers.lowercaseString;
    if(!text.length)return;
    unichar key=[text characterAtIndex:0];
    if(!event.isARepeat)[self handleKey:key];
}
- (void)handleKey:(unichar)key {
    if(key=='h') {hud.hidden=!hud.hidden;guide.hidden=hud.hidden;return;}
    if(key=='r') {[self reset:nil];return;}
    if(key=='b'||(key==27&&hud->comparison.running)) {[self compare:nil];return;}
    if(hud->comparison.running)return;
    if(key==' ')hud->frozen=!hud->frozen;
    if(key=='v'){flight.preset(flight.vista+1);samples.clear();hud->gpu=0;}
    if(key>='1'&&key<='5'){hud->mode=key-'1';samples.clear();hud->gpu=0;}
    if(key<128)flight.keys[key]=true;
    [hud refresh];
}
- (void)keyUp:(NSEvent *)event {
    NSString *text=event.charactersIgnoringModifiers.lowercaseString;
    if(text.length && [text characterAtIndex:0]<128)flight.keys[[text characterAtIndex:0]]=false;
}
- (void)mouseDown:(NSEvent *)event { [self.window makeFirstResponder:self]; }
- (void)mouseDragged:(NSEvent *)event {
    if(!hud->comparison.running)flight.turn(event.deltaX,event.deltaY);
}
- (void)scrollWheel:(NSEvent *)event {
    if(hud->comparison.running)return;
    float delta=event.scrollingDeltaY*(event.hasPreciseScrollingDeltas?.031f:.46f);
    flight.move(flight.forward()*std::clamp(delta,-1.25f,1.25f));
}
- (void)mtkView:(MTKView *)view drawableSizeWillChange:(CGSize)size {}
- (void)advance:(float)dt sprint:(BOOL)sprint {
    if(hud->comparison.running) {
        hud->comparison.measure(renderer);
        if(hud->comparison.complete)hud->gpu=median(hud->comparison.gpu[hud->mode]);
        if(hud->comparison.complete || hud->comparison.step%6==0)[hud refresh];
    } else {
        flight.advance(dt,sprint);
        if(!hud->frozen)animation=fmod(animation+dt*24,128.);
        auto result=renderer.render(flight.frame(renderer,(uint)animation,hud->mode));
        samples.push_back(result.gpu);
        if(samples.size()>=24) {
            hud->gpu=median(samples);
            samples.clear();
            hud.needsDisplay=YES;
        }
    }
}
- (void)drawInMTKView:(MTKView *)view {
    @autoreleasepool {
        double now=CACurrentMediaTime();
        float dt=last?float(std::min(.05,now-last)):0;
        last=now;
        auto drawable=view.currentDrawable;
        if(!drawable)return;
        [self advance:dt sprint:([NSEvent modifierFlags]&NSEventModifierFlagShift)!=0];
        // Keep the same offscreen texture, shaders and GPU timing as the CLI.
        // Display sync, presentation and the AppKit controls are outside it.
        auto cb=[renderer.queue commandBuffer];
        auto pass=[MTLRenderPassDescriptor renderPassDescriptor];
        pass.colorAttachments[0].texture=drawable.texture;
        pass.colorAttachments[0].loadAction=MTLLoadActionDontCare;
        pass.colorAttachments[0].storeAction=MTLStoreActionStore;
        auto enc=[cb renderCommandEncoderWithDescriptor:pass];
        [enc setRenderPipelineState:presentation];
        [enc setFragmentTexture:renderer.output atIndex:0];
        [enc drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
        [enc endEncoding];[cb presentDrawable:drawable];[cb commit];
    }
}
@end

#ifndef LAKE_CHECK
@interface LakeDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate>
@property (strong) NSWindow *window;
@property (strong) LakeView *view;
@end

@implementation LakeDelegate
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSMenu *menu=[NSMenu new];
    NSMenuItem *app=[NSMenuItem new];[menu addItem:app];
    NSMenu *items=[NSMenu new];app.submenu=items;
    [items addItemWithTitle:@"Hide Lakehouse" action:@selector(hide:) keyEquivalent:@"h"];
    [items addItemWithTitle:@"Close window" action:@selector(performClose:) keyEquivalent:@"w"];
    [items addItemWithTitle:@"Quit Lakehouse" action:@selector(terminate:) keyEquivalent:@"q"];
    NSApp.mainMenu=menu;
    NSRect area=NSScreen.mainScreen.visibleFrame;
    CGFloat width=floor(std::min({1280.,area.size.width*.92,(area.size.height-64)*16./9.})/16)*16;
    NSRect bounds=NSMakeRect(0,0,width,width*9./16.);
    self.window=[[NSWindow alloc] initWithContentRect:bounds
        styleMask:NSWindowStyleMaskTitled|NSWindowStyleMaskClosable|NSWindowStyleMaskMiniaturizable|NSWindowStyleMaskResizable
        backing:NSBackingStoreBuffered defer:NO];
    self.window.title=@"Lakehouse  ·  Femtobun";
    self.window.releasedWhenClosed=NO;
    self.window.delegate=self;
    self.window.contentAspectRatio=NSMakeSize(16,9);
    self.window.contentMinSize=NSMakeSize(832,468);
    self.window.collectionBehavior=NSWindowCollectionBehaviorFullScreenAuxiliary;
    self.view=[[LakeView alloc] initWithFrame:bounds shader:[NSBundle.mainBundle pathForResource:@"lake" ofType:@"metal"]];
    self.window.contentView=self.view;
    [self.window center];[self.window makeKeyAndOrderFront:nil];
    [self.window makeFirstResponder:self.view];
    [NSApp activate];
}
- (void)windowDidResignKey:(NSNotification *)note { [self.view releaseKeys]; }
- (void)windowDidChangeOcclusionState:(NSNotification *)note {
    self.view.paused=(self.window.occlusionState&NSWindowOcclusionStateVisible)==0;
}
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {return YES;}
@end

int main() {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        __attribute__((objc_precise_lifetime)) LakeDelegate *delegate=[LakeDelegate new];
        NSApp.delegate=delegate;
        [NSApp run];
    }
    return 0;
}

#else
#include "check.hpp"
#endif
