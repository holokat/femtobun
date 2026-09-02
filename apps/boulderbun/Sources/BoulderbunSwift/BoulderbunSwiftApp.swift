import BoulderbunShared
import SwiftUI

@main
struct BoulderbunSwiftApp: App {
    var body: some Scene {
        WindowGroup {
            BoulderbunView(engine: SwiftSizeEngine())
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 760, height: 680)
    }
}
