// swift-tools-version: 6.0

import PackageDescription

let package = Package(
    name: "Boulderbun",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "BoulderbunFemtobun", targets: ["BoulderbunFemtobun"]),
        .executable(name: "BoulderbunSwift", targets: ["BoulderbunSwift"]),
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
        .testTarget(
            name: "BoulderbunTests",
            dependencies: ["BoulderbunShared", "BoulderbunFBUCore"]
        ),
    ]
)
