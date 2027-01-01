import Foundation
import Testing

@testable import Wire

@Suite struct EventTests {
  static let text =
    "\u{FEFF}: here\r\n\r\nevent: ready\r\nid: 4\r\ndata: {\"n\":1}\r\n\r\n: beat\n\nevent:change\ndata: ä\ndata:  b\n\nevent: nothing\n\ndata: x\r\r"
  static let events = [
    ServerEvent(name: "ready", data: Data(#"{"n":1}"#.utf8), id: "4"),
    ServerEvent(name: "change", data: Data("ä\n b".utf8), id: "4"),
    ServerEvent(name: "message", data: Data("x".utf8), id: "4"),
  ]

  @Test func whereverItIsCutItIsTheSame() throws {
    let all = Data(Self.text.utf8)
    for size in 1...all.count {
      var parser = EventParser()
      var out: [ServerEvent] = []
      for at in stride(from: 0, to: all.count, by: size) {
        out += try parser.take(all[at..<min(at + size, all.count)])
      }
      #expect(out == Self.events, "in pieces of \(size)")
    }
  }

  @Test func whatIsNotEndedIsNoEvent() throws {
    var parser = EventParser()
    #expect(try parser.take(Data("event: change\ndata: {}\n".utf8)).isEmpty)
  }
}

@Suite struct LiveTests {
  static let ready = "event: ready\ndata: {}\n\n"

  static func rules(_ change: (inout Live.Rules) -> Void = { _ in }) -> Live.Rules {
    var rules = Live.Rules(lookWithout: .seconds(600))
    rules.lookAnyway = .seconds(600)
    rules.first = .milliseconds(20)
    rules.longest = .milliseconds(80)
    change(&rules)
    return rules
  }

  /// The first words of a stream.
  static func first(_ count: Int, of words: AsyncStream<Live.Word>) async -> [Live.Word] {
    var out: [Live.Word] = []
    for await word in words {
      out.append(word)
      if out.count == count { break }
    }
    return out
  }

  @Test func thePauseDoublesUpToThirtySeconds() {
    let rules = Live.Rules(lookWithout: .seconds(2))
    #expect((1...7).map(rules.pause) == [1, 2, 4, 8, 16, 30, 30].map { .seconds($0) })
    #expect(rules.pause(after: 5000) == .seconds(30))
  }

  @Test(.timeLimit(.minutes(1))) func itSaysWhatItHearsAndConnectsAgain() async throws {
    let server = FakeServer { _, time in
      .pours([Self.ready, "event: change\ndata: {\"seq\":7}\n\n"], stays: time > 1)
    }
    let live = Live(try connection(server), rules: Self.rules())
    let words = await Self.first(6, of: live.words())
    #expect(
      words == [
        .connecting, .ready(Data("{}".utf8)), .change(Data(#"{"seq":7}"#.utf8)),
        .lost(.notAnswering, again: .milliseconds(20)), .connecting, .ready(Data("{}".utf8)),
      ])
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func aServerThatHangsUpAtOnceIsAskedLessAndLess() async throws {
    let server = FakeServer { _, _ in .pours([Self.ready], stays: false) }
    let live = Live(try connection(server), rules: Self.rules())
    let pauses = await Self.first(12, of: live.words()).compactMap { word -> Duration? in
      if case .lost(_, let again) = word { again } else { nil }
    }
    #expect(pauses == [20, 40, 80, 80].map { .milliseconds($0) })
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func aLineThatIsSilentIsDeadAndABeatKeepsIt() async throws {
    let server = FakeServer { _, _ in .pours([Self.ready], stays: true) }
    let live = Live(try connection(server), rules: Self.rules { $0.silence = .milliseconds(600) })
    let words = await live.words()
    let began = ContinuousClock.now
    let beats = Task {
      for _ in 0..<6 {
        try? await Task.sleep(for: .milliseconds(200))
        server.pour(more: ": beat\n\n")
      }
    }
    let heard = await Self.first(3, of: words)
    #expect(heard.last == .lost(.notAnswering, again: .milliseconds(20)))
    #expect(ContinuousClock.now - began >= .milliseconds(1700))
    await beats.value
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func aTokenThatWasStoppedIsNotTriedAgain() async throws {
    let no = #"{"error":{"code":"signed_out","message":"Sign in first."}}"#
    let server = FakeServer { _, _ in .says(reply(401, no)) }
    let live = Live(try connection(server), rules: Self.rules())
    #expect(await Self.first(2, of: live.words()) == [.connecting, .signedOut])
    await live.sight(true)
    await live.now()
    try await Task.sleep(for: .milliseconds(200))
    #expect(server.asked.count == 1)
  }

  @Test(.timeLimit(.minutes(1))) func itWaitsAsLongAsTheServerSaysAndNobodyHurriesIt() async throws
  {
    let server = FakeServer { _, time in
      time == 1 ? .says(reply(429, "", ["Retry-After": "1"])) : .pours([Self.ready], stays: true)
    }
    let live = Live(
      try connection(server), rules: Self.rules { $0.lookWithout = .milliseconds(50) })
    var words = await live.words().makeAsyncIterator()
    #expect(await words.next() == .connecting)
    let began = ContinuousClock.now
    var word = await words.next()
    while word == .look { word = await words.next() }  // (on a busy machine, before the answer)
    guard case .lost(.wait(1, _), again: let left) = word, left > .milliseconds(900) else {
      Issue.record("it did not take the server's word")
      return
    }
    await live.now()
    await live.sight(true)
    // Also not by an end and a new beginning.
    await live.stop()
    words = await live.words().makeAsyncIterator()
    guard case .lost(.wait(1, _), again: _) = await words.next() else {
      Issue.record("it forgot what the server said")
      return
    }
    // And the app is not told to look meanwhile: that would ask the same server.
    #expect(await words.next() == .connecting)
    #expect(ContinuousClock.now - began >= .milliseconds(900))
    word = await words.next()
    while word == .look { word = await words.next() }
    #expect(word == .ready(Data("{}".utf8)))
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func anyOtherPauseEndsWhenItIsToBeNow() async throws {
    let server = FakeServer { _, time in
      time == 1 ? .fails(.cannotConnectToHost) : .pours([Self.ready], stays: true)
    }
    let live = Live(
      try connection(server),
      rules: Self.rules {
        $0.first = .seconds(600)
        $0.longest = .seconds(600)
      })
    var words = await live.words().makeAsyncIterator()
    #expect(await words.next() == .connecting)
    #expect(await words.next() == .lost(.notAnswering, again: .seconds(600)))
    await live.now()
    #expect(await words.next() == .connecting)
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func whoeverListensMayJustGoAway() async throws {
    let server = FakeServer { _, _ in .pours([Self.ready], stays: false) }
    weak var gone: Live?
    do {
      let live = Live(try connection(server), rules: Self.rules())
      gone = live
      let reads = Task { for await _ in await live.words() {} }
      #expect(await eventually { server.asked.count > 2 })
      reads.cancel()
    }
    #expect(await eventually { gone == nil })
    let asked = server.asked.count
    try await Task.sleep(for: .milliseconds(300))
    #expect(server.asked.count == asked)
  }

  @Test(.timeLimit(.minutes(1))) func outOfSightItIsLetGoAndBackItBeginsAnew() async throws {
    let server = FakeServer { _, _ in .pours([Self.ready], stays: true) }
    let live = Live(
      try connection(server), rules: Self.rules { $0.outOfSight = .milliseconds(300) })
    var words = await live.words().makeAsyncIterator()
    #expect(await words.next() == .connecting)
    #expect(await words.next() == .ready(Data("{}".utf8)))
    // A look at another app and back changes nothing.
    await live.sight(false)
    await live.sight(true)
    try await Task.sleep(for: .milliseconds(600))
    #expect(server.asked.count == 1)
    await live.sight(false)
    #expect(await words.next() == .resting)
    await live.sight(true)
    #expect(await words.next() == .connecting)
    #expect(await words.next() == .ready(Data("{}".utf8)))
    #expect(server.asked.count == 2)
    await live.stop()
  }

  @Test(.timeLimit(.minutes(1))) func itGoesOnWhereItWasAndLooksByItselfMeanwhile() async throws {
    let server = FakeServer { _, time in
      time == 1 ? .pours(["id: 9\n" + Self.ready], stays: false) : .fails(.cannotConnectToHost)
    }
    let live = Live(
      try connection(server), rules: Self.rules { $0.lookWithout = .milliseconds(50) }
    ) { last in last.map { ["after": $0] } ?? [:] }
    for await word in await live.words() where word == .look && server.asked.count > 1 { break }
    #expect(server.asked[0].url?.query == nil)
    #expect(server.asked[1].url?.query == "after=9")
    await live.stop()
  }
}

@Suite struct ReachTests {
  let now = Date(timeIntervalSince1970: 0)
  let lost = Live.Word.lost(.notAnswering, again: .seconds(1))
  let ready = Live.Word.ready(Data())

  @Test func oneFailureIsNotTold() {
    var reach = Reach()
    #expect(reach.heard(ready, now: now) == nil)
    #expect(reach.heard(lost, now: now) == nil)
    #expect(reach.heard(ready, now: now) == nil)
    #expect(reach.heard(lost, now: now) == nil)
    #expect(reach.heard(lost, now: now) == .notAnswering)
    #expect(reach.heard(lost, now: now) == nil)
    #expect(reach.since == now)
    #expect(reach.heard(ready, now: now) == .back)
    #expect(reach.since == nil)
  }

  @Test func noSignalIsToldAtOnceAndOnceUntilItIsBack() {
    var reach = Reach()
    #expect(reach.signal(false, now: now) == .noSignal)
    #expect(reach.signal(false, now: now) == nil)
    #expect(reach.heard(lost, now: now) == nil)
    #expect(reach.heard(lost, now: now) == nil)
    #expect(reach.signal(true, now: now) == nil)
    #expect(reach.heard(ready, now: now) == .back)
  }
}
