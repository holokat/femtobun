#pragma once
#import <AppKit/AppKit.h>
#include "flight.hpp"

static NSString *methodTitle(uint m) {
    return @[@"Femtobun tile",@"Metal full grid",@"Metal tile",@"Metal inline",@"Femtobun inline"][m];
}
static NSColor *mint() { return [NSColor colorWithSRGBRed:.62 green:.96 blue:.76 alpha:1]; }
static NSColor *soft() { return [NSColor colorWithWhite:1 alpha:.77]; }
static void rounded(NSRect rect,CGFloat radius,NSColor *color) {
    [color setFill];
    [[NSBezierPath bezierPathWithRoundedRect:rect xRadius:radius yRadius:radius] fill];
}
static void label(NSString *text,NSRect bounds,CGFloat size,NSFontWeight weight,NSColor *color,
                  NSTextAlignment align=NSTextAlignmentLeft,bool numbers=false) {
    NSFont *font=numbers ? [NSFont monospacedDigitSystemFontOfSize:size weight:weight] :
                           [NSFont systemFontOfSize:size weight:weight];
    NSMutableParagraphStyle *style=[NSMutableParagraphStyle new];
    style.alignment=align;
    style.lineBreakMode=NSLineBreakByTruncatingTail;
    auto attrs=@{NSFontAttributeName:font,NSForegroundColorAttributeName:color,NSParagraphStyleAttributeName:style};
    bounds.origin.y+=floor((bounds.size.height-[text sizeWithAttributes:attrs].height)*.5);
    [text drawInRect:bounds withAttributes:attrs];
}

@interface LakeButton : NSButton
@property BOOL primary;
@property BOOL selectorRow;
@property uint method;
@end
@implementation LakeButton
- (BOOL)isFlipped {return YES;}
- (BOOL)acceptsFirstResponder {return NO;}
- (void)drawRect:(NSRect)rect {
    NSRect r=self.bounds;
    if(self.highlighted)r=NSInsetRect(r,r.size.width*.02,r.size.height*.02);
    if(self.selectorRow) {
        if(self.highlighted)rounded(r,8,[NSColor colorWithWhite:1 alpha:.09]);
        label(self.title,r,14,NSFontWeightMedium,NSColor.whiteColor);
        NSRect tag=NSMakeRect(NSMaxX(r)-27,NSMidY(r)-12,27,24);
        rounded(tag,7,[NSColor colorWithWhite:1 alpha:.14]);
        label([NSString stringWithFormat:@"%u",self.method+1],tag,13,NSFontWeightSemibold,
              NSColor.whiteColor,NSTextAlignmentCenter);
    }else{
        rounded(r,20,self.primary?mint():[NSColor colorWithWhite:1 alpha:.12]);
        label(self.title,r,13,NSFontWeightSemibold,self.primary?[NSColor colorWithWhite:.09 alpha:1]:
              NSColor.whiteColor,NSTextAlignmentCenter);
    }
}
@end

@interface LakePanel : NSView {
@public
    Comparison comparison;
    uint mode;
    BOOL frozen;
    double gpu;
    LakeButton *selectMethod,*compare,*reset;
}
- (void)refresh;
@end
@implementation LakePanel
- (BOOL)isFlipped {return YES;}
- (instancetype)initWithFrame:(NSRect)rect {
    if((self=[super initWithFrame:rect])) {
        selectMethod=[LakeButton new];compare=[LakeButton new];reset=[LakeButton new];
        for(LakeButton *b in @[selectMethod,compare,reset]){
            b.bordered=NO;
            [b setButtonType:NSButtonTypeMomentaryChange];
            [self addSubview:b];
        }
        selectMethod.selectorRow=YES;
        selectMethod.toolTip=@"Choose a method with keys 1 through 5";
        selectMethod.frame=NSMakeRect(16,38,252,40);
        compare.primary=YES;
        reset.title=@"Reset";
        reset.toolTip=@"Return to the opening view (R)";
        [self refresh];
    }
    return self;
}
- (void)refresh {
    BOOL results=comparison.complete;
    CGFloat height=results?389:166;
    NSRect rect=self.frame;
    rect.origin.y=NSMaxY(rect)-height;
    rect.size.height=height;
    self.frame=rect;
    selectMethod.method=mode;
    selectMethod.title=methodTitle(mode);
    compare.title=comparison.running?@"Cancel":@"Compare this view";
    compare.frame=NSMakeRect(16,height-56,163,40);
    reset.frame=NSMakeRect(187,height-56,81,40);
    self.needsDisplay=YES;
    selectMethod.needsDisplay=YES;
}
- (void)drawRect:(NSRect)rect {
    NSColor *white=NSColor.whiteColor;
    rounded(self.bounds,21,[NSColor colorWithSRGBRed:.042 green:.085 blue:.125 alpha:.88]);
    label(@"Lakehouse",NSMakeRect(16,11,133,26),18,NSFontWeightBold,white);
    NSString *state=comparison.running?@"Comparing":frozen?@"Paused":@"Live";
    label(state,NSMakeRect(138,11,130,26),13,NSFontWeightSemibold,mint(),NSTextAlignmentRight);
    NSString *timing=gpu>0?[NSString stringWithFormat:@"GPU   %.2f ms",gpu]:@"Measuring GPU";
    if(comparison.running)timing=[NSString stringWithFormat:@"Comparing   %u%%",100*comparison.step/Comparison::count];
    label(timing,NSMakeRect(16,76,155,20),13,NSFontWeightMedium,soft(),NSTextAlignmentLeft,true);
    label(@"1080p",NSMakeRect(171,76,97,20),13,NSFontWeightMedium,soft(),NSTextAlignmentRight);
    if(!comparison.complete)return;
    rounded(NSMakeRect(16,109,252,1),.5,[NSColor colorWithWhite:1 alpha:.16]);
    label(@"Last view",NSMakeRect(16,119,150,20),13,NSFontWeightSemibold,white);
    label(@"Median GPU",NSMakeRect(160,119,108,20),12,NSFontWeightMedium,soft(),NSTextAlignmentRight);
    for(uint m=0;m<MethodCount;m++) {
        NSColor *tone=m==FbuTile?mint():white;
        CGFloat y=146+m*23;
        label(methodTitle(m),NSMakeRect(16,y,155,20),13,NSFontWeightMedium,tone);
        NSString *time=[NSString stringWithFormat:@"%.3f ms",median(comparison.gpu[m])];
        label(time,NSMakeRect(160,y,108,20),13,NSFontWeightMedium,tone,NSTextAlignmentRight,true);
    }
    // Recompute the difference for the selected control without rerunning
    // the experiment. The generated tile is always the reference.
    uint control=mode==FbuTile ? Dense : mode;
    double base=median(comparison.gpu[control]),optimized=median(comparison.gpu[FbuTile]);
    double gain=100*(1-optimized/base);
    NSString *frames=[NSString stringWithFormat:@"Femtobun tile took %.1f%% %@ time",fabs(gain),gain>=0?@"less":@"more"];
    double ratio=median(comparison.bakes[Dense])/median(comparison.bakes[FbuTile]);
    NSString *field=[NSString stringWithFormat:@"vs full grid   ·   Field %.1f×   ·   64 to 1 MiB",ratio];
    if(control==ManualTile)field=@"vs Metal tile    ·    Both use 1 MiB";
    if(control>=ManualInline)field=[NSString stringWithFormat:@"vs %@    ·    No inline grid",methodTitle(control)];
    label(comparison.identical?frames:@"Pixels differ at this view",NSMakeRect(16,266,252,22),13,
          NSFontWeightSemibold,white,NSTextAlignmentLeft,true);
    label(comparison.identical?field:@"Check the shader output",NSMakeRect(16,293,252,22),12,NSFontWeightMedium,soft(),NSTextAlignmentLeft,true);
}
@end

@interface KeyGuide : NSView
@end
@implementation KeyGuide
- (BOOL)isFlipped { return YES; }
- (NSView *)hitTest:(NSPoint)point { return nil; }
- (void)drawRect:(NSRect)rect {
    rounded(self.bounds,19,[NSColor colorWithSRGBRed:.035 green:.08 blue:.116 alpha:.86]);
    NSArray *keys=@[@"WASD",@"Drag",@"Q E",@"V",@"1–5",@"Space",@"H"];
    NSArray *actions=@[@"Move",@"Look",@"Height",@"View",@"Method",@"Pause",@"Hide"];
    CGFloat x=18;
    for(uint i=0;i<keys.count;i++) {
        CGFloat length=ceil([keys[i] sizeWithAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:13 weight:NSFontWeightBold]}].width);
        label(keys[i],NSMakeRect(x,0,length+1,42),13,NSFontWeightBold,NSColor.whiteColor);
        x+=length+6;
        CGFloat width=ceil([actions[i] sizeWithAttributes:@{NSFontAttributeName:[NSFont systemFontOfSize:13]}].width);
        label(actions[i],NSMakeRect(x,0,width+1,42),13,NSFontWeightRegular,soft());
        x+=width+21;
    }
}
@end
