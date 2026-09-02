// swift-tools-version: 6.0

import PackageDescription

let package = Package(
    name: "Boulderbun",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "BoulderbunFemtobun", targets: ["BoulderbunFemtobun"]),
        .executable(name: "BoulderbunSwift", targets: ["BoulderbunSwift"]),
        .executable(name: "BoulderbunCompare", targets: ["BoulderbunCompare"]),
        .executable(name: "BoulderbunBenchmark", targets: ["BoulderbunBenchmark"]),
    ],
    targets: [
        .target(name: "BoulderbunShared"),
        .target(
            name: "FemtobunKernel",
            publicHeadersPath: "include"
        ),
        .target(
            name: "BoulderbunFBUCore",
            dependencies: ["BoulderbunShared", "FemtobunKernel"]
        ),
        .executableTarget(
            name: "BoulderbunFemtobun",
            dependencies: ["BoulderbunShared", "BoulderbunFBUCore"]
        ),
        .executableTarget(
            name: "BoulderbunSwift",
            dependencies: ["BoulderbunShared"]
        ),
        .executableTarget(
            name: "BoulderbunCompare",
            dependencies: ["BoulderbunShared", "BoulderbunFBUCore"]
        ),
        .executableTarget(
            name: "BoulderbunBenchmark",
            dependencies: ["BoulderbunShared", "BoulderbunFBUCore"],
            path: "Tools/BoulderbunBenchmark"
        ),
        .testTarget(
            name: "BoulderbunTests",
            dependencies: ["BoulderbunShared", "BoulderbunFBUCore"]
        ),
    ]
)
