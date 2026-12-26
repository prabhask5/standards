import XCTest

/// Standards' own, the same for every app: a finger scrolls in its demo, and the app itself writes down how late its
/// frames were (iphone/Standards/Measure.swift).
final class Budgets: XCTestCase {
  @MainActor func testScrolls() {
    let app = XCUIApplication()
    let step = ProcessInfo.processInfo.environment["STEP"] ?? ""
    app.launchArguments = ["-demo", step, "-measure"]
    app.launch()
    for _ in 1...3 {
      app.swipeUp(velocity: .fast)
      app.swipeDown(velocity: .fast)
    }
  }
}
