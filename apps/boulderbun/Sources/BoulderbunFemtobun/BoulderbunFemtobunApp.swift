import BoulderbunFBUCore
import BoulderbunShared
import SwiftUI

@main
struct BoulderbunFemtobunApp: App {
    var body: some Scene {
        WindowGroup {
            BoulderbunView(engine: FemtobunSizeEngine())
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 760, height: 680)
    }
}
