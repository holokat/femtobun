@_cdecl("boulderbun_swift_checked_sum")
public func boulderbunSwiftCheckedSum(
    _ data: UnsafePointer<UInt64>?,
    _ len: UInt64,
    _ out: UnsafeMutablePointer<UInt64>?
) {
    precondition(len <= UInt64(checkedSumMaximumItemsPerCall))
    precondition(out != nil)
    precondition(len == 0 || data != nil)

    var total: UInt64 = 0
    var overflow: UInt64 = 0
    if let data {
        for index in 0..<Int(len) {
            let result = total.addingReportingOverflow(data[index])
            if result.overflow { overflow = 1 }
            total = result.partialValue
        }
    }
    out?[0] = total
    out?[1] = overflow
}

public struct SwiftSizeEngine: SizeSummingEngine {
    public let name = "Swift checked loop"

    public init() {}

    @inline(never)
    public func checkedSum(_ values: [UInt64]) throws -> CheckedSizeSum {
        try invokeCheckedSumKernel(values, kernel: boulderbunSwiftCheckedSum)
    }
}
