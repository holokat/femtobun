import BoulderbunFBUCore
import BoulderbunShared
import SwiftUI

@main
struct BoulderbunCompareApp: App {
    var body: some Scene {
        WindowGroup {
            BoulderbunView(engines: [
                FemtobunSizeEngine(),
                SwiftSizeEngine(),
            ])
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 760, height: 760)
    }
}
