// swift-tools-version: 6.0
import PackageDescription

// Host-runnable tests for the same models, networking, repositories, and state used by the app.
let package = Package(
    name: "SetSyncCore",
    platforms: [.macOS(.v14), .iOS(.v18)],
    products: [.library(name: "SetSync", targets: ["SetSync"])],
    targets: [
        .target(name: "SetSync", path: "SetSync", exclude: ["SetSyncApp.swift", "ContentView.swift", "Views", "Assets.xcassets", "Info.plist"], sources: ["Models", "Networking", "Repositories", "State"]),
        .testTarget(name: "SetSyncTests", dependencies: ["SetSync"], path: "SetSyncTests")
    ]
)
