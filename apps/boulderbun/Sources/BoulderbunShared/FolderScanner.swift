import Foundation

public struct LargeFile: Identifiable, Sendable, Equatable {
    public let path: String
    public let byteCount: UInt64

    public var id: String { path }
    public var name: String { URL(fileURLWithPath: path).lastPathComponent }
}

public struct FolderScanResult: Sendable, Equatable {
    public let folderName: String
    public let folderPath: String
    public let fileCount: Int
    public let totalBytes: UInt64
    public let unreadableCount: Int
    public let largestFiles: [LargeFile]
    public let scanNanoseconds: UInt64
    public let benchmarks: [EngineBenchmark]
}

public enum FolderScanError: Error, LocalizedError {
    case cannotEnumerate
    case cancelled

    public var errorDescription: String? {
        switch self {
        case .cannotEnumerate:
            "Boulderbun could not read that folder."
        case .cancelled:
            "The scan was cancelled."
        }
    }
}

public enum FolderScanner {
    public static func scan(
        folder: URL,
        engine: any SizeSummingEngine,
        largestLimit: Int = 12
    ) throws -> FolderScanResult {
        try scan(folder: folder, engines: [engine], largestLimit: largestLimit)
    }

    public static func scan(
        folder: URL,
        engines: [any SizeSummingEngine],
        largestLimit: Int = 12
    ) throws -> FolderScanResult {
        let started = DispatchTime.now().uptimeNanoseconds
        let accessed = folder.startAccessingSecurityScopedResource()
        defer {
            if accessed { folder.stopAccessingSecurityScopedResource() }
        }

        let keys: [URLResourceKey] = [
            .isRegularFileKey,
            .isSymbolicLinkKey,
            .fileSizeKey,
        ]
        let keySet = Set(keys)
        var unreadableCount = 0
        guard let enumerator = FileManager.default.enumerator(
            at: folder,
            includingPropertiesForKeys: keys,
            options: [],
            errorHandler: { _, _ in
                unreadableCount += 1
                return true
            }
        ) else {
            throw FolderScanError.cannotEnumerate
        }

        var sizes: [UInt64] = []
        sizes.reserveCapacity(16_384)
        var largest: [LargeFile] = []
        largest.reserveCapacity(largestLimit)

        for case let fileURL as URL in enumerator {
            if Task.isCancelled { throw FolderScanError.cancelled }
            do {
                let values = try fileURL.resourceValues(forKeys: keySet)
                guard values.isRegularFile == true, values.isSymbolicLink != true else { continue }
                guard let rawSize = values.fileSize, rawSize >= 0 else {
                    unreadableCount += 1
                    continue
                }
                let size = UInt64(rawSize)
                sizes.append(size)
                insert(
                    LargeFile(path: fileURL.path, byteCount: size),
                    into: &largest,
                    limit: largestLimit
                )
            } catch {
                unreadableCount += 1
            }
        }

        let scanElapsed = DispatchTime.now().uptimeNanoseconds - started
        guard let primaryEngine = engines.first else { throw EngineBenchmarkError.noEngines }
        let total = try primaryEngine.sum(sizes)
        let benchmarks = try EngineBenchmarker.compare(values: sizes, engines: engines)

        return FolderScanResult(
            folderName: folder.lastPathComponent,
            folderPath: folder.path,
            fileCount: sizes.count,
            totalBytes: total,
            unreadableCount: unreadableCount,
            largestFiles: largest,
            scanNanoseconds: scanElapsed,
            benchmarks: benchmarks
        )
    }

    private static func insert(_ file: LargeFile, into files: inout [LargeFile], limit: Int) {
        guard limit > 0 else { return }
        guard files.count < limit || file.byteCount > files[files.count - 1].byteCount else { return }
        let index = files.firstIndex { existing in
            file.byteCount > existing.byteCount
                || (file.byteCount == existing.byteCount && file.path < existing.path)
        } ?? files.endIndex
        files.insert(file, at: index)
        if files.count > limit { files.removeLast() }
    }
}
