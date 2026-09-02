import Foundation

public protocol SizeSummingEngine: Sendable {
    var name: String { get }
    func sum(_ values: [UInt64]) throws -> UInt64
}

public enum SizeSumError: Error, LocalizedError, Equatable {
    case overflow

    public var errorDescription: String? {
        switch self {
        case .overflow:
            "The selected files exceed the 64-bit size range."
        }
    }
}

public struct SwiftSizeEngine: SizeSummingEngine {
    public let name = "Swift checked loop"

    public init() {}

    @inline(never)
    public func sum(_ values: [UInt64]) throws -> UInt64 {
        var total: UInt64 = 0
        for value in values {
            let result = total.addingReportingOverflow(value)
            if result.overflow {
                throw SizeSumError.overflow
            }
            total = result.partialValue
        }
        return total
    }
}

public struct EngineBenchmark: Sendable, Equatable {
    public let iterations: Int
    public let elapsedNanoseconds: UInt64
    public let valuesPerSecond: Double
    public let checksum: UInt64
}

public enum EngineBenchmarker {
    public static func measure(
        values: [UInt64],
        engine: any SizeSummingEngine,
        minimumNanoseconds: UInt64 = 150_000_000,
        maximumIterations: Int = 1_000_000
    ) throws -> EngineBenchmark {
        guard !values.isEmpty else {
            return EngineBenchmark(
                iterations: 0,
                elapsedNanoseconds: 0,
                valuesPerSecond: 0,
                checksum: 0
            )
        }

        _ = try engine.sum(values)
        let batchSize = max(1, min(4_096, 1_000_000 / values.count))
        var iterations = 0
        var checksum: UInt64 = 0
        let started = DispatchTime.now().uptimeNanoseconds

        repeat {
            let remaining = maximumIterations - iterations
            let batch = min(batchSize, remaining)
            for _ in 0..<batch {
                checksum &+= try engine.sum(values)
            }
            iterations += batch
        } while iterations < maximumIterations
            && DispatchTime.now().uptimeNanoseconds - started < minimumNanoseconds

        let elapsed = max(1, DispatchTime.now().uptimeNanoseconds - started)
        let processed = Double(values.count) * Double(iterations)
        return EngineBenchmark(
            iterations: iterations,
            elapsedNanoseconds: elapsed,
            valuesPerSecond: processed / (Double(elapsed) / 1_000_000_000),
            checksum: checksum
        )
    }
}
