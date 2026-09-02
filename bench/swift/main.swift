import Foundation

@inline(never)
func benchKernel(_ n: UInt64) -> UInt64 {
    var acc: UInt64 = 0
    for value in UInt64(0)..<n {
        if value & 1 == 0 {
            acc = acc &+ (value &* value)
        }
    }
    return acc
}

func rotateLeft17(_ value: UInt64) -> UInt64 {
    return (value << 17) | (value >> 47)
}

let args = CommandLine.arguments
guard args.count == 3,
      let n = UInt64(args[1]),
      let reps = UInt64(args[2]),
      reps > 0,
      n <= 4_294_967_280 else {
    FileHandle.standardError.write(Data("usage: benchmark N REPS\n".utf8))
    exit(2)
}

let kernelResult = benchKernel(n)
let warmup = benchKernel(n &+ 1)
var checksum: UInt64 = 0x6a09e667f3bcc909 ^ warmup
let start = DispatchTime.now().uptimeNanoseconds
for rep in UInt64(0)..<reps {
    let value = benchKernel(n &+ (rep & 15))
    checksum = rotateLeft17(checksum ^ value) &+ 0x9e3779b97f4a7c15
}
let elapsedNs = DispatchTime.now().uptimeNanoseconds - start
print("{\"n\":\(n),\"reps\":\(reps),\"kernel_result\":\(kernelResult),\"checksum\":\(checksum),\"elapsed_ns\":\(elapsedNs)}")
