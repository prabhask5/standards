import XCTest

/// A finger goes through standards on its invented dashboard.
final class FingerTests: XCTestCase {
  override func setUp() { continueAfterFailure = false }

  @MainActor private func opens(_ step: String) -> XCUIApplication {
    let app = XCUIApplication()
    app.launchArguments = ["-demo", step]
    app.launch()
    return app
  }
  @MainActor private func sees(_ app: XCUIApplication, _ words: String, _ seconds: Double = 12) {
    let found = app.descendants(matching: .any).matching(
      NSPredicate(format: "label CONTAINS %@", words)
    ).firstMatch
    if found.waitForExistence(timeout: seconds) { return }
    let there = app.descendants(matching: .any).allElementsBoundByIndex.prefix(80).map(\.label)
    XCTFail("\(words) is not there, but: \(there.filter { !$0.isEmpty }.joined(separator: " | "))")
  }
  @MainActor private func types(_ app: XCUIApplication, _ code: String) {
    for digit in code { app.buttons["key \(digit)"].firstMatch.tap() }
  }

  @MainActor func testThePlacesAndTheWayBack() {
    let app = opens("home")
    sees(app, "need")
    app.buttons["PRs"].tap()
    sees(app, "Retries wait longer each time")
    app.staticTexts["Retries wait longer each time"].firstMatch.tap()
    sees(app, "Description")
    app.buttons["back"].firstMatch.tap()
    sees(app, "Pull requests")
    app.buttons["Runs"].tap()
    sees(app, "Today")
    app.buttons["More"].tap()
    app.buttons["Settings"].tap()
    sees(app, "Connection")
  }

  @MainActor func testTheLeverMerges() {
    let app = opens("pull")
    let lever = app.buttons["Merge"].firstMatch
    XCTAssertTrue(lever.waitForExistence(timeout: 12))
    // (the list under this page has keys of the same name: VoiceOver must not read them)
    XCTAssertEqual(app.buttons.matching(identifier: "Merge").count, 1)
    lever.tap()
    sees(app, "Merged harbor #41.", 20)
  }

  @MainActor func testARunIsCancelledAfterAQuestion() {
    let app = opens("run")
    app.buttons["Cancel run"].firstMatch.tap()
    sees(app, "Cancel run?")
    app.buttons["Stay"].tap()
    XCTAssertTrue(app.staticTexts["Cancel run?"].waitForNonExistence(timeout: 5))
    app.buttons["Cancel run"].firstMatch.tap()
    app.buttons["yes"].tap()
    sees(app, "It is being cancelled.")
  }

  @MainActor func testARunIsFollowedInTheIsland() {
    let app = opens("run")
    let more = app.buttons["More of it"].firstMatch
    XCTAssertTrue(more.waitForExistence(timeout: 12))
    more.tap()
    app.buttons["Follow it in the island"].firstMatch.tap()
    sees(app, "You see it in the Dynamic Island until it ends.")
  }

  @MainActor func testWhatNeedsThePasscodeAsksForIt() {
    let app = opens("settings-devices")
    app.buttons["Show"].tap()
    sees(app, "The dashboard’s passcode")
    types(app, "111111")
    sees(app, "Not that one.")
    types(app, "123456")
    sees(app, "Last seen")
  }

  // In the largest text the last row of keys once lay under the edge of the screen.
  @MainActor func testThePasscodeIsTypedInTheLargestText() {
    let app = XCUIApplication()
    app.launchArguments = [
      "-demo", "passcode-sheet", "-UIPreferredContentSizeCategoryName",
      "UICTContentSizeCategoryAccessibilityXXXL",
    ]
    app.launch()
    let last = app.buttons["key 0"].firstMatch
    XCTAssertTrue(last.waitForExistence(timeout: 12))
    XCTAssertTrue(last.isHittable)
    XCTAssertLessThan(last.frame.maxY, app.frame.maxY - 8)
    types(app, "000000")
    sees(app, "Not that one.")
  }

  @MainActor func testTheLockOpensWithItsPasscode() {
    let app = opens("lock-keys")
    XCTAssertTrue(app.buttons["key 1"].firstMatch.waitForExistence(timeout: 12))
    XCTAssertFalse(app.staticTexts["Main, everywhere"].exists, "the page is read under the lock")
    types(app, "111111")
    sees(app, "Not that one.")
    types(app, "123456")
    sees(app, "Main, everywhere")
  }

  @MainActor func testASheetIsPulledDown() {
    let app = opens("pull-closed-sheet")
    let title = app.staticTexts["Revert?"]
    XCTAssertTrue(title.waitForExistence(timeout: 12))
    title.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).press(
      forDuration: 0.05,
      thenDragTo: title.coordinate(withNormalizedOffset: .zero).withOffset(
        CGVector(dx: 0, dy: 320)), withVelocity: .fast, thenHoldForDuration: 0)
    XCTAssertTrue(title.waitForNonExistence(timeout: 5))
  }
}
