import Foundation

public struct EngineBenchmark: Sendable, Equatable {
    public let engineName: String
    public let rounds: Int
    public let iterationsPerRound: Int
    public let medianValuesPerSecond: Double
    public let p05ValuesPerSecond: Double
    public let p95ValuesPerSecond: Double
    public let checksum: UInt64
}

public enum EngineBenchmarkError: Error, LocalizedError, Equatable {
    case noEngines
    case resultMismatch(String)

    public var errorDescription: String? {
        switch self {
        case .noEngines:
            "No summing engines were provided."
        case let .resultMismatch(name):
            "The \(name) engine returned a different checked sum."
        }
    }
}

public enum EngineBenchmarker {
    private struct TimedBatch {
        let elapsedNanoseconds: UInt64
        let checksum: UInt64
        let finalResult: CheckedSizeSum
    }

    public static func compare(
        values: [UInt64],
        engines: [any SizeSummingEngine],
        rounds: Int = 9,
        minimumRoundNanoseconds: UInt64 = 50_000_000,
        maximumIterations: Int = 1_000_000
    ) throws -> [EngineBenchmark] {
        guard !engines.isEmpty else { throw EngineBenchmarkError.noEngines }
        let measuredRounds = max(1, rounds)

        let expected = try engines[0].checkedSum(values)
        for engine in engines.dropFirst() {
            guard try engine.checkedSum(values) == expected else {
                throw EngineBenchmarkError.resultMismatch(engine.name)
            }
        }

        guard !values.isEmpty else {
            return engines.map {
                EngineBenchmark(
                    engineName: $0.name,
                    rounds: measuredRounds,
                    iterationsPerRound: 0,
                    medianValuesPerSecond: 0,
                    p05ValuesPerSecond: 0,
                    p95ValuesPerSecond: 0,
                    checksum: 0
                )
            }
        }

        let iterationsPerRound = try engines.reduce(1) { current, engine in
            max(
                current,
                try calibratedIterations(
                    values: values,
                    engine: engine,
                    expected: expected,
                    minimumNanoseconds: minimumRoundNanoseconds,
                    maximumIterations: maximumIterations
                )
            )
        }

        var rates = Array(repeating: [Double](), count: engines.count)
        var checksums = Array(repeating: UInt64(0), count: engines.count)
        let forwardOrder = Array(engines.indices)
        let reverseOrder = Array(engines.indices.reversed())

        for round in 0..<measuredRounds {
            let order = round.isMultiple(of: 2) ? forwardOrder : reverseOrder
            for index in order {
                let batch = try timedBatch(
                    values: values,
                    engine: engines[index],
                    iterations: iterationsPerRound
                )
                guard batch.finalResult == expected else {
                    throw EngineBenchmarkError.resultMismatch(engines[index].name)
                }
                let processedValues = Double(values.count) * Double(iterationsPerRound)
                rates[index].append(
                    processedValues / (Double(max(1, batch.elapsedNanoseconds)) / 1_000_000_000)
                )
                checksums[index] &+= batch.checksum
            }
        }

        return engines.indices.map { index in
            let sorted = rates[index].sorted()
            return EngineBenchmark(
                engineName: engines[index].name,
                rounds: measuredRounds,
                iterationsPerRound: iterationsPerRound,
                medianValuesPerSecond: percentile(sorted, 0.50),
                p05ValuesPerSecond: percentile(sorted, 0.05),
                p95ValuesPerSecond: percentile(sorted, 0.95),
                checksum: checksums[index]
            )
        }
    }

    private static func calibratedIterations(
        values: [UInt64],
        engine: any SizeSummingEngine,
        expected: CheckedSizeSum,
        minimumNanoseconds: UInt64,
        maximumIterations: Int
    ) throws -> Int {
        var iterations = 1
        while true {
            let batch = try timedBatch(values: values, engine: engine, iterations: iterations)
            guard batch.finalResult == expected else {
                throw EngineBenchmarkError.resultMismatch(engine.name)
            }
            if batch.elapsedNanoseconds >= minimumNanoseconds || iterations >= maximumIterations {
                return iterations
            }
            iterations = min(maximumIterations, iterations * 2)
        }
    }

    @inline(never)
    private static func timedBatch(
        values: [UInt64],
        engine: any SizeSummingEngine,
        iterations: Int
    ) throws -> TimedBatch {
        var checksum: UInt64 = 0
        var finalResult = CheckedSizeSum(wrappingSum: 0, overflow: 0)
        let started = DispatchTime.now().uptimeNanoseconds
        for _ in 0..<iterations {
            finalResult = try engine.checkedSum(values)
            checksum &+= finalResult.wrappingSum
            checksum &+= finalResult.overflow
        }
        let elapsed = DispatchTime.now().uptimeNanoseconds - started
        return TimedBatch(
            elapsedNanoseconds: elapsed,
            checksum: checksum,
            finalResult: finalResult
        )
    }

    private static func percentile(_ sorted: [Double], _ fraction: Double) -> Double {
        guard !sorted.isEmpty else { return 0 }
        let position = (Double(sorted.count - 1) * fraction).rounded()
        return sorted[Int(position)]
    }
}
