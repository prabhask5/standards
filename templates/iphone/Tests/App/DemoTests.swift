import Core
import Foundation
import Standards
import Testing

@testable import App

@MainActor @Suite struct DemoTests {
  @Test func theDemoBeginsWithSomethingToSee() {
    #expect(Standards.steps.first?.id == "notes")
    #expect(Invented.notes.all.count == 3)
  }

  @Test func anAppThatIsNotSharedAnyMoreSaysSoUntilItIs() {
    Updates.shared.pretend(closed: "Alex")
    #expect(Updates.shared.closed == "Alex")
    Updates.shared.pretend()
    #expect(Updates.shared.closed == nil)
  }

  @Test func whatThePartsShareIsKeptAndForgotten() {
    #expect(Standards.shared.set(["a": 1], for: "test"))
    #expect(Standards.shared.value([String: Int].self, for: "test") == ["a": 1])
    #expect(Standards.shared.set(Data("as it is".utf8), for: "test"))
    #expect(Standards.shared.data(for: "test") == Data("as it is".utf8))
    #expect(Standards.shared.set(nil, for: "test"))
    #expect(Standards.shared.data(for: "test") == nil)
  }
}
