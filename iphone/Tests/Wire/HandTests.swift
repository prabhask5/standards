import Foundation
import Testing

@testable import Wire

@MainActor @Suite struct HandTests {
  @Test(.timeLimit(.minutes(1))) func twiceIsOnceAndTheSignComesOnlyWhenItTakesLong() async {
    let presses = Presses(showsAfter: .milliseconds(50), atLeast: .milliseconds(100))
    var done = 0
    let (gate, open) = AsyncStream<Void>.makeStream()
    #expect(
      presses.press("a") {
        for await _ in gate { break }
        done += 1
      })
    #expect(!presses.press("a") { done += 1 })
    #expect(presses.isBusy("a") && !presses.shows("a"))
    #expect(await eventually { presses.shows("a") })
    open.yield()
    #expect(await eventually { !presses.isBusy("a") })
    #expect(done == 1 && !presses.shows("a"))
    #expect(presses.press("a") { done += 1 })
    #expect(await eventually { done == 2 })
  }

  @Test func aThumbThatPressedTwiceHitsNothingNew() {
    let at = ContinuousClock.now
    #expect(!JustCame(at: at).takes(at + .milliseconds(349)))
    #expect(JustCame(at: at).takes(at + .milliseconds(350)))
  }

  @Test(.timeLimit(.minutes(1))) func messagesComeOneAfterTheOther() async {
    let messages = Messages(second: .milliseconds(20))
    messages.say(.done("One", key: "1"))
    messages.say(.done("Two", key: "2"))
    messages.say(.done("Two again", key: "2"))
    #expect(messages.shown?.text == "One" && messages.waits == 1)
    #expect(await eventually { messages.shown?.text == "Two again" })
    #expect(await eventually { messages.shown == nil })
  }

  @Test(.timeLimit(.minutes(1))) func undoIsPressedOnceAndStaysUntilItIsDone() async {
    let messages = Messages(second: .milliseconds(20))
    var undone = 0
    let (gate, open) = AsyncStream<Void>.makeStream()
    messages.say(
      .undo("Deleted", key: "d") {
        for await _ in gate { break }
        undone += 1
      })
    #expect(messages.goesAt != nil)
    messages.pressButton()
    messages.pressButton()
    messages.putAway()
    try? await Task.sleep(for: .milliseconds(250))
    #expect(messages.isWorking && messages.shown?.key == "d")
    open.yield()
    #expect(await eventually { messages.shown == nil })
    #expect(undone == 1)
  }

  @Test(.timeLimit(.minutes(1))) func heldItStandsStillAndWhatStaysGoesWhenItIsOver() async {
    let messages = Messages(second: .milliseconds(20))
    messages.say(.done("One", key: "1"))
    messages.hold()
    try? await Task.sleep(for: .milliseconds(200))
    #expect(messages.shown?.key == "1" && messages.goesAt == nil)
    messages.letGo()
    #expect(await eventually { messages.shown == nil })
    messages.say(.stays("Your server isn’t answering.", key: "signal"))
    try? await Task.sleep(for: .milliseconds(200))
    #expect(messages.shown?.key == "signal")
    messages.take(back: "signal")
    #expect(messages.shown == nil)
  }
}
