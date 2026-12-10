// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "TosAICloud",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "TosAICloud"),
        .testTarget(name: "TosAICloudTests", dependencies: ["TosAICloud"])
    ]
)
