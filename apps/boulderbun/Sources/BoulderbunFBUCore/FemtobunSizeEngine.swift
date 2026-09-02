import BoulderbunShared
import FemtobunKernel

public struct FemtobunSizeEngine: SizeSummingEngine {
    public let name = "Femtobun 0.4 generated C"

    public init() {}

    @inline(never)
    public func checkedSum(_ values: [UInt64]) throws -> CheckedSizeSum {
        try invokeCheckedSumKernel(values, kernel: boulderbun_fbu_checked_sum)
    }
}
