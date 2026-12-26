import XCTest

/// Standards' own, the same for every app: its demo is opened five times, and a finger scrolls. The app itself writes
/// down how long that took (iphone/Standards/Measure.swift).
final class Budgets: XCTestCase {
  @MainActor func testOpensAndScrolls() {
    let app = XCUIApplication()
    let step = ProcessInfo.processInfo.environment["STEP"] ?? ""
    app.launchArguments = ["-demo", step, "-measure"]
    for _ in 1...5 { app.launch() }
    for _ in 1...3 {
      app.swipeUp(velocity: .fast)
      app.swipeDown(velocity: .fast)
    }
  }
}
