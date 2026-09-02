import BoulderbunFBUCore
import BoulderbunShared
import Foundation

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write(Data("Usage: BoulderbunBenchmark <folder>\n".utf8))
    exit(64)
}

let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)

do {
    let result = try FolderScanner.scan(
        folder: folder,
        engines: [FemtobunSizeEngine(), SwiftSizeEngine()]
    )
    print("Folder: \(result.folderPath)")
    print("Files: \(result.fileCount)")
    print("Bytes: \(result.totalBytes)")
    for benchmark in result.benchmarks {
        print(
            "\(benchmark.engineName)\tmedian \(benchmark.medianValuesPerSecond)\t"
                + "p05 \(benchmark.p05ValuesPerSecond)\tp95 \(benchmark.p95ValuesPerSecond)\t"
                + "rounds \(benchmark.rounds)\tpasses \(benchmark.iterationsPerRound)"
        )
    }
} catch {
    FileHandle.standardError.write(Data("Benchmark failed: \(error.localizedDescription)\n".utf8))
    exit(1)
}
