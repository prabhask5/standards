import XCTest

/// A finger walks through the demo.
final class ScreensTests: XCTestCase {
  override func setUp() { continueAfterFailure = false }

  @MainActor func testSomethingWrittenIsInTheList() {
    let app = XCUIApplication()
    app.launchArguments = ["-demo", "empty"]
    app.launch()
    let draft = app.textFields["draft"]
    XCTAssertTrue(draft.waitForExistence(timeout: 10))
    XCTAssertFalse(app.buttons["Add"].isEnabled)
    draft.tap()
    draft.typeText("Water the fern\n")
    XCTAssertTrue(
      app.staticTexts.matching(NSPredicate(format: "label BEGINSWITH 'Water the fern'")).firstMatch
        .waitForExistence(timeout: 5))
  }

  @MainActor func testEveryStepCanBeShownFromTheMenu() {
    let app = XCUIApplication()
    app.launchArguments = ["-demo", "notes"]
    app.launch()
    app.buttons["Show…"].tap()
    app.buttons["A newer version"].tap()
    XCTAssertTrue(app.staticTexts["Version 1.1.0 is ready"].waitForExistence(timeout: 5))
    app.buttons["Later"].tap()
    XCTAssertTrue(app.staticTexts["Version 1.1.0 is ready"].waitForNonExistence(timeout: 5))
  }
}
