import XCTest

/// Standards' own, the same for every app: how long the demo takes to open, and whether it keeps up with a finger.
final class Budgets: XCTestCase {
  private func demo() -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-demo", ProcessInfo.processInfo.environment["STEP"] ?? ""]
    return app
  }

  func testOpens() {
    let options = XCTMeasureOptions()
    options.iterationCount = 5
    measure(metrics: [XCTApplicationLaunchMetric()], options: options) { demo().launch() }
  }

  func testScrolls() {
    let app = demo()
    app.launch()
    let options = XCTMeasureOptions()
    options.iterationCount = 3
    options.invocationOptions = [.manuallyStop]
    measure(metrics: [XCTOSSignpostMetric.scrollingAndDecelerationMetric], options: options) {
      app.swipeUp(velocity: .fast)
      stopMeasuring()
      app.swipeDown(velocity: .fast)
    }
  }
}
