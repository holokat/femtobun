import AppKit
import Combine
import Foundation

@MainActor
public final class ScanModel: ObservableObject {
    public enum State: Equatable {
        case idle
        case scanning(String)
        case finished(FolderScanResult)
        case failed(String)
    }

    @Published public private(set) var state: State = .idle
    public let engineName: String

    private let engines: [any SizeSummingEngine]
    private var scanTask: Task<Void, Never>?

    public init(engine: any SizeSummingEngine) {
        engines = [engine]
        engineName = engine.name
    }

    public init(engines: [any SizeSummingEngine]) {
        self.engines = engines
        engineName = engines.count == 1 ? (engines.first?.name ?? "No engine") : "Matched comparison"
    }

    deinit {
        scanTask?.cancel()
    }

    public func chooseFolder() {
        let panel = NSOpenPanel()
        panel.title = "Choose a folder to scan"
        panel.prompt = "Scan"
        panel.message = "Boulderbun reads file names and sizes. It does not change files."
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.canCreateDirectories = false

        guard panel.runModal() == .OK, let folder = panel.url else { return }
        scanTask?.cancel()
        state = .scanning(folder.lastPathComponent)
        let selectedEngines = engines
        scanTask = Task {
            do {
                let result = try await Task.detached(priority: .userInitiated) {
                    try FolderScanner.scan(folder: folder, engines: selectedEngines)
                }.value
                guard !Task.isCancelled else { return }
                state = .finished(result)
            } catch is CancellationError {
                return
            } catch {
                guard !Task.isCancelled else { return }
                state = .failed(error.localizedDescription)
            }
        }
    }
}
