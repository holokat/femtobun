import BoulderbunFBUCore
import BoulderbunShared
import Foundation
import XCTest

final class BoulderbunTests: XCTestCase {
    func testEnginesReturnTheSameCheckedSums() throws {
        let cases: [[UInt64]] = [
            [],
            [0],
            [1, 2, 3, 4],
            [1_024, 5_000_000, UInt64(UInt32.max)],
        ]
        let swift = SwiftSizeEngine()
        let femtobun = FemtobunSizeEngine()
        for values in cases {
            XCTAssertEqual(try swift.sum(values), try femtobun.sum(values))
        }
    }

    func testEnginesRejectOverflow() {
        let values = [UInt64.max, 1]
        XCTAssertThrowsError(try SwiftSizeEngine().sum(values))
        XCTAssertThrowsError(try FemtobunSizeEngine().sum(values))
    }

    func testEnginesUseTheSameStickyOverflowSemantics() throws {
        let values = [UInt64.max, 1, UInt64.max, 1]
        let expected = CheckedSizeSum(wrappingSum: 0, overflow: 1)
        XCTAssertEqual(try SwiftSizeEngine().checkedSum(values), expected)
        XCTAssertEqual(try FemtobunSizeEngine().checkedSum(values), expected)
    }

    func testComparisonUsesMatchedRoundsAndReportsAStableRange() throws {
        let values = Array(0..<256).map(UInt64.init)
        let results = try EngineBenchmarker.compare(
            values: values,
            engines: [FemtobunSizeEngine(), SwiftSizeEngine()],
            rounds: 3,
            minimumRoundNanoseconds: 100_000,
            maximumIterations: 1_024
        )

        XCTAssertEqual(results.count, 2)
        XCTAssertEqual(results.map(\.rounds), [3, 3])
        XCTAssertEqual(Set(results.map(\.iterationsPerRound)).count, 1)
        for result in results {
            XCTAssertGreaterThan(result.iterationsPerRound, 0)
            XCTAssertLessThanOrEqual(result.p05ValuesPerSecond, result.medianValuesPerSecond)
            XCTAssertLessThanOrEqual(result.medianValuesPerSecond, result.p95ValuesPerSecond)
        }
    }

    func testFolderScanFindsEveryRegularFileAndRanksLargest() throws {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("boulderbun-tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }

        try Data(repeating: 1, count: 3).write(to: root.appendingPathComponent("small.txt"))
        try Data(repeating: 2, count: 9).write(to: root.appendingPathComponent("large.bin"))
        try FileManager.default.createDirectory(at: root.appendingPathComponent("nested"), withIntermediateDirectories: true)
        try Data(repeating: 3, count: 5).write(to: root.appendingPathComponent("nested/middle.dat"))

        let result = try FolderScanner.scan(
            folder: root,
            engine: FemtobunSizeEngine(),
            largestLimit: 2
        )
        XCTAssertEqual(result.fileCount, 3)
        XCTAssertEqual(result.totalBytes, 17)
        XCTAssertEqual(result.largestFiles.map(\.byteCount), [9, 5])
        XCTAssertEqual(result.largestFiles.first?.name, "large.bin")
    }
}
