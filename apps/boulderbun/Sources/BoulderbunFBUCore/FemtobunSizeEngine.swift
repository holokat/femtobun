import BoulderbunShared
import FemtobunKernel

public struct FemtobunSizeEngine: SizeSummingEngine {
    public let name = "Femtobun 0.4 generated C"
    private let maximumItemsPerCall = 4_194_304

    public init() {}

    @inline(never)
    public func sum(_ values: [UInt64]) throws -> UInt64 {
        guard values.count > maximumItemsPerCall else {
            return try values.withUnsafeBufferPointer(runKernel)
        }

        var partials: [UInt64] = []
        partials.reserveCapacity((values.count + maximumItemsPerCall - 1) / maximumItemsPerCall)
        try values.withUnsafeBufferPointer { buffer in
            var offset = 0
            while offset < buffer.count {
                let count = min(maximumItemsPerCall, buffer.count - offset)
                let chunk = UnsafeBufferPointer(
                    start: buffer.baseAddress?.advanced(by: offset),
                    count: count
                )
                partials.append(try runKernel(chunk))
                offset += count
            }
        }
        return try sum(partials)
    }

    @inline(__always)
    private func runKernel(_ values: UnsafeBufferPointer<UInt64>) throws -> UInt64 {
        try withUnsafeTemporaryAllocation(of: UInt64.self, capacity: 2) { output in
            output.initialize(repeating: 0)
            boulderbun_fbu_checked_sum(
                values.baseAddress,
                UInt64(values.count),
                output.baseAddress
            )
            if output[1] != 0 { throw SizeSumError.overflow }
            return output[0]
        }
    }
}
