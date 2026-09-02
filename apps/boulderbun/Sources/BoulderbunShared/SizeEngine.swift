import Foundation

public let checkedSumMaximumItemsPerCall = 4_194_304

public struct CheckedSizeSum: Sendable, Equatable {
    public let wrappingSum: UInt64
    public let overflow: UInt64

    public init(wrappingSum: UInt64, overflow: UInt64) {
        self.wrappingSum = wrappingSum
        self.overflow = overflow
    }
}

public typealias CheckedSumKernel = @convention(c) (
    UnsafePointer<UInt64>?,
    UInt64,
    UnsafeMutablePointer<UInt64>?
) -> Void

public protocol SizeSummingEngine: Sendable {
    var name: String { get }
    func checkedSum(_ values: [UInt64]) throws -> CheckedSizeSum
}

public extension SizeSummingEngine {
    func sum(_ values: [UInt64]) throws -> UInt64 {
        let result = try checkedSum(values)
        if result.overflow != 0 { throw SizeSumError.overflow }
        return result.wrappingSum
    }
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

public func invokeCheckedSumKernel(
    _ values: [UInt64],
    kernel: CheckedSumKernel
) throws -> CheckedSizeSum {
    var total: UInt64 = 0
    var overflow: UInt64 = 0

    values.withUnsafeBufferPointer { buffer in
        var offset = 0
        repeat {
            let count = min(checkedSumMaximumItemsPerCall, buffer.count - offset)
            let chunk = UnsafeBufferPointer(
                start: buffer.baseAddress?.advanced(by: offset),
                count: count
            )
            let partial = withUnsafeTemporaryAllocation(of: UInt64.self, capacity: 2) { output in
                kernel(chunk.baseAddress, UInt64(chunk.count), output.baseAddress)
                return CheckedSizeSum(wrappingSum: output[0], overflow: output[1])
            }
            let merged = total.addingReportingOverflow(partial.wrappingSum)
            total = merged.partialValue
            if partial.overflow != 0 || merged.overflow { overflow = 1 }
            offset += count
        } while offset < buffer.count
    }

    return CheckedSizeSum(wrappingSum: total, overflow: overflow)
}
