// swift-tools-version: 6.2
import PackageDescription

// For the tests of `Wire` alone (the suite `wire` in tests/ci.toml). An app's package is made by
// ci/standards_ci/iphone.py.
let package = Package(
  name: "Wire", platforms: [.iOS("27.0"), .macOS("26.0")],
  products: [.library(name: "Wire", targets: ["Wire"])],
  targets: [
    .target(name: "Wire", path: "Wire", swiftSettings: [.treatAllWarnings(as: .error)]),
    .testTarget(
      name: "WireTests", dependencies: ["Wire"], path: "Tests/Wire",
      swiftSettings: [.treatAllWarnings(as: .error)]),
  ], swiftLanguageModes: [.v6])
