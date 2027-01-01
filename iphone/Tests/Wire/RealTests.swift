import Foundation
import Testing

@testable import Wire

/// Against a program that listens: `SERVER=http://localhost:PORT TOKEN=… NAME=…`. URLSession itself is what is tried here.
@Suite(.enabled(if: ProcessInfo.processInfo.environment["SERVER"] != nil), .serialized)
struct RealTests {
  static let environment = ProcessInfo.processInfo.environment
  let one: Connection
  init() throws {
    one = Connection(
      address: try Address(typed: Self.environment["SERVER"] ?? ""),
      token: Self.environment["TOKEN"] ?? "", transport: Network())
  }

  @Test(.timeLimit(.minutes(1))) func itIsFoundAndSaysReady() async throws {
    let name = Self.environment["NAME"] ?? ""
    #expect(try await one.instance(of: name).name == name)
    let live = Live(one, rules: Live.Rules(lookWithout: .seconds(30)))
    let words = await LiveTests.first(2, of: live.words())
    #expect(words.first == .connecting)
    guard case .ready = words.last else {
      Issue.record("\(words)")
      return
    }
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func aWrongTokenIsSignedOut() async throws {
    let bad = Connection(address: one.address, token: "xx_1", transport: one.transport)
    let live = Live(bad, rules: Live.Rules(lookWithout: .seconds(30)))
    #expect(await LiveTests.first(2, of: live.words()).last == .signedOut)
  }

  @Test(.timeLimit(.minutes(1))) func nobodyThereIsNotAnswering() async throws {
    let none = Connection(
      address: try Address(typed: "http://localhost:1"), token: nil, transport: one.transport)
    await #expect(throws: Trouble.notAnswering) { try await none.act("POST", "x") }
  }

  /// A server says ": beat" every 20 seconds, and 45 without a word are the end: it is open after 70.
  @Test(.enabled(if: environment["LONG"] != nil), .timeLimit(.minutes(2)))
  func itsBeatsKeepItOpen() async throws {
    let live = Live(one, rules: Live.Rules(lookWithout: .seconds(600)))
    let words = await live.words()
    let ends = Task {
      try await Task.sleep(for: .seconds(70))
      await live.stop()
    }
    for await word in words {
      if case .lost(let why, _) = word { Issue.record("it was lost: \(why)") }
    }
    try await ends.value
  }
}
