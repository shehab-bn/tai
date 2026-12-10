// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "TosAI",
    platforms: [.macOS(.v13)],
    products: [.executable(name: "TosAI", targets: ["TosAI"])],
    targets: [.executableTarget(name: "TosAI", path: "Sources/TosAI")]
)
