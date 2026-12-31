import Foundation
import Testing

@testable import Wire

@Suite struct ShelfTests {
  static func edit(_ id: String, _ row: String, _ fields: Row?) -> Change {
    Change(
      id: id, kind: "thought.edit", body: .object(fields ?? [:]),
      touches: [.init("thoughts", row, fields)], at: Date(timeIntervalSince1970: 0))
  }
  static func page(
    _ rows: [String: Row], asked: Int = 0, anew: Bool = false, first: Bool = true,
    last: Bool = true,
    seq: Int64 = 1
  )
    -> Arrival
  {
    Arrival(
      asked: asked, anew: anew, isFirst: first, isLast: last, rows: ["thoughts": rows],
      marks: ["seq": .int(seq)])
  }

  let file = folder().appendingPathComponent("feed.shelf")

  @Test func whatIsDoneHereLiesOverWhatTheServerSaysFieldByField() async throws {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(
      Self.page(["a": ["body": "one", "pinned": false, "new_field": [1, .double(2.5)]]]))
    try await shelf.did(Self.edit("1", "a", ["body": "two"]))
    // Another device pins it meanwhile: both stay.
    try await shelf.arrived(
      Self.page(["a": ["body": "one", "pinned": true, "new_field": [1, .double(2.5)]]]))
    #expect(
      await shelf.now.rows("thoughts")["a"]
        == (["body": "two", "pinned": true, "new_field": [1, .double(2.5)]] as Row))
  }

  @Test func whatWasTakenIsShownUntilAPullThatBeganAfterHasIt() async throws {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(Self.page(["a": ["body": "one"]]))
    try await shelf.did(Self.edit("1", "a", ["body": "two"]))
    let before = await shelf.asks()
    try await shelf.taken("1")
    // This pull was on its way when the server took it: it still has the old words.
    try await shelf.arrived(Self.page(["a": ["body": "one"]], asked: before))
    #expect(await shelf.now.rows("thoughts")["a"]?["body"] == "two")
    // And this one has what a third device wrote after ours.
    try await shelf.arrived(Self.page(["a": ["body": "three"]], asked: shelf.asks()))
    #expect(await shelf.now.rows("thoughts")["a"]?["body"] == "three")
  }

  @Test func whatIsRefusedGoesBackAndTheWordsAreKept() async throws {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(Self.page(["a": ["body": "one"]]))
    try await shelf.did(Self.edit("1", "a", nil))
    #expect(await shelf.now.rows("thoughts").isEmpty)
    try await shelf.refused("1", .init(status: 404, code: "not_found", message: "Gone."))
    #expect(await shelf.now.rows("thoughts")["a"]?["body"] == "one")
    #expect(await shelf.now.refused.first?.message == "Gone.")
    try await shelf.seen(refused: "1")
    #expect(try await Shelf(at: file).now.refused.isEmpty)
  }

  @Test func whatBeginsAnewShowsTheOldUntilItIsWhole() async throws {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(Self.page(["a": ["body": "one"], "b": ["body": "b"]], seq: 5))
    try await shelf.arrived(Self.page(["a": ["body": "new"]], anew: true, last: false, seq: 8))
    #expect(await shelf.now.rows("thoughts").count == 2)
    #expect(await shelf.now.marks["seq"] == 5)
    try await shelf.arrived(Self.page(["c": ["body": "c"]], anew: true, first: false, seq: 9))
    #expect(await shelf.now.rows("thoughts").mapValues { $0["body"] } == ["a": "new", "c": "c"])
    #expect(await shelf.now.marks["seq"] == 9)
  }

  @Test(arguments: [false, true]) func onePullThatWasCutOffIsForgottenByTheNext(anew: Bool)
    async throws
  {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(Self.page(["a": ["body": "a"], "b": ["body": "b"]], seq: 5))
    try await shelf.arrived(
      Self.page(["a": ["body": "a"], "x": ["body": "x"]], anew: true, last: false, seq: 8))
    // The app was ended in the middle: it asks again from where it really is.
    let again = try Shelf(at: file)
    #expect(await again.now.marks["seq"] == 5)
    try await again.arrived(Self.page(["c": ["body": "c"]], anew: anew, seq: 9))
    #expect(await again.now.rows("thoughts").keys.sorted() == (anew ? ["c"] : ["a", "b", "c"]))
    #expect(await again.now.marks["seq"] == 9)
  }

  @Test func theFirstPullOfAllIsShownAsItComesAndCountsWhenItIsWhole() async throws {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(Self.page(["a": ["body": "a"]], anew: true, last: false, seq: 8))
    #expect(await shelf.now.rows("thoughts").count == 1)
    #expect(try await Shelf(at: file).now.marks.isEmpty, "the rest would never be asked for")
    try await shelf.arrived(
      Arrival(asked: 0, anew: true, isFirst: false, rows: ["thoughts": ["b": [:]]]))
    #expect(try await Shelf(at: file).now.marks["seq"] == 8)
    #expect(await shelf.now.rows("thoughts").count == 2)
  }

  @Test func whatCannotBeReadIsNotTakenForNothing() async throws {
    // It leads to itself, so that nobody can read it, also who may read everything; and it could be written over.
    try FileManager.default.createDirectory(
      at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    try FileManager.default.createSymbolicLink(at: file, withDestinationURL: file)
    #expect(throws: CocoaError.self) { try Shelf(at: file) }
    #expect(try FileManager.default.destinationOfSymbolicLink(atPath: file.path) == file.path)
  }

  @Test func aDamagedRecordTakesNoOtherWithIt() async throws {
    let shelf = try Shelf(at: file)
    try await shelf.arrived(Self.page(["r": ["body": "r"]], seq: 5))
    var ends = [try Data(contentsOf: file).count]
    for n in 1...4 {
      try await shelf.did(Self.edit("\(n)", "a", ["n": .int(Int64(n))]))
      ends.append(try Data(contentsOf: file).count)
    }
    let whole = try Data(contentsOf: file)
    // In its words, in its sum, in its length, and in the last one of all.
    for (spot, left) in [
      (ends[1] + 20, ["1", "3", "4"]), (ends[1] + 5, ["1", "3", "4"]),
      (ends[1] + 1, ["1", "3", "4"]),
      (ends[3] + 20, ["1", "2", "3"]),
    ] {
      var bad = whole
      bad[spot] ^= 1
      try bad.write(to: file)
      let found = try Shelf(at: file)
      #expect(await found.now.waiting.map(\.id) == left, "\(spot)")
      #expect(await found.now.rows("thoughts")["r"] != nil)
      #expect(
        await found.now.marks.isEmpty, "what the server said may be in the lost one: pull anew")
      #expect(try Data(contentsOf: #require(found.damaged)) == bad)
      #expect(try Shelf(at: file).damaged == nil)
      #expect(try await Shelf(at: file).now.waiting.map(\.id) == left)
    }
  }

  @Test func aFileThatCannotBeWrittenAnewGoesOnAsItIs() async throws {
    let shelf = try Shelf(at: file)
    // Nothing can be written beside it: a folder with something in it has the name.
    let beside = file.appendingPathExtension("new")
    try FileManager.default.createDirectory(
      at: beside.appendingPathComponent("x"), withIntermediateDirectories: true)
    let long = JSON.text(String(repeating: "x", count: 400_000))
    for n in 1...5 { try await shelf.did(Self.edit("\(n)", "a", ["t": long])) }
    #expect(try await Shelf(at: file).now.waiting.count == 5)
  }

  @Test func whereverTheFileIsCutAllBeforeIsThere() async throws {
    let shelf = try Shelf(at: file)
    var ends = [try Data(contentsOf: file).count]
    for n in 1...4 {
      try await shelf.did(Self.edit("\(n)", "a", ["body": .int(Int64(n))]))
      ends.append(try Data(contentsOf: file).count)
    }
    let whole = try Data(contentsOf: file)
    for cut in ends[0]...whole.count {
      let to = folder().appendingPathComponent("cut")
      try FileManager.default.createDirectory(
        at: to.deletingLastPathComponent(), withIntermediateDirectories: true)
      try whole.prefix(cut).write(to: to)
      let found = try Shelf(at: to)
      let there = ends.filter { $0 <= cut }.count - 1
      #expect(await found.now.waiting.count == there)
      // And it goes on from there.
      try await found.did(Self.edit("next", "a", ["body": "x"]))
      #expect(try await Shelf(at: to).now.waiting.count == there + 1)
    }
  }

  @Test func whatANewerVersionWroteIsPutAside() async throws {
    _ = try Shelf(at: file)
    var data = try Data(contentsOf: file)
    data += Shelf.framed(Data(#"{"something_new":{}}"#.utf8))
    try data.write(to: file)
    #expect(throws: Shelf.Wrong.newer(putAside: file.appendingPathExtension("newer"))) {
      try Shelf(at: file)
    }
    #expect(try Data(contentsOf: file.appendingPathExtension("newer")) == data)
    #expect(try await Shelf(at: file).now == Holding())
  }

  @Test func theFileStaysSmallAndLosesNothing() async throws {
    let shelf = try Shelf(at: file)
    let long = JSON.text(String(repeating: "x", count: 20_000))
    for n in 1...300 {
      try await shelf.arrived(Self.page(["a": ["n": .int(Int64(n)), "t": long]]))
    }
    #expect(try Data(contentsOf: file).count < 1_100_000)
    #expect(try await Shelf(at: file).now.rows("thoughts")["a"]?["n"] == 300)
  }

  @Test func itSaysWhichTablesLookDifferent() async throws {
    let shelf = try Shelf(at: file)
    var changes = await shelf.changes().makeAsyncIterator()
    try await shelf.did(Self.edit("1", "a", ["body": "two"]))
    #expect(await changes.next() == ["thoughts"])
    try await shelf.taken("1")
    #expect(await changes.next() == [])
  }

  @Test func aLongKeyIsKeptAndNoOtherIsTakenForIt() async throws {
    let at = folder()
    let last = LastState(in: at)
    let long = String(repeating: "pulls/", count: 60)
    await last.keep(Data("1".utf8), for: long + "1")
    await last.keep(Data("2".utf8), for: long + "2")
    await last.write()
    let again = LastState(in: at)
    #expect(await again.last(long + "1")?.body == Data("1".utf8))
    #expect(await again.last(long + "2")?.body == Data("2".utf8))
    #expect(await again.last(long + "3") == nil)
  }

  @Test func theLastStateIsThereNextTimeAndGoesAltogether() async throws {
    let at = folder()
    let last = LastState(in: at)
    await last.keep(
      Data("{}".utf8), etag: "7", for: "pulls/a/b", at: Date(timeIntervalSince1970: 9))
    await last.write()
    let again = LastState(in: at)
    #expect(await again.last("pulls/a/b")?.at == Date(timeIntervalSince1970: 9))
    #expect(await again.last("pulls/a/b")?.etag == "7")
    await again.forgetAll()
    #expect(!FileManager.default.fileExists(atPath: at.path))
  }

  /// No limit of its own: `standards` measures an app. It prints what the machine takes.
  @Test(.enabled(if: ProcessInfo.processInfo.environment["MEASURE"] != nil))
  func howLongItTakes() async throws {
    let shelf = try Shelf(at: file)
    var rows: [String: Row] = [:]
    for n in 0..<10_000 {
      rows["\(n)"] = [
        "id": .text("\(n)"), "body": .text(String(repeating: "word ", count: 40)),
        "written_at": "2026-12-28T17:20:00.000Z", "pinned": false, "revision": 1,
      ]
    }
    try await shelf.arrived(Self.page(rows))
    let clock = ContinuousClock()
    var size = 0
    let open = try clock.measure { _ = try Shelf(at: file) }
    let write = try await clock.measure {
      try await shelf.did(Self.edit("1", "5", ["body": "two"]))
    }
    let read = await clock.measure { size = await shelf.now.rows("thoughts").count }
    print(
      "MEASURED 10,000 rows, \(try Data(contentsOf: file).count / 1000) KB: open \(open), one change \(write), all of a table \(read) (\(size))"
    )
  }
}

@Suite struct OutboxTests {
  static func filled(_ count: Int) async throws -> Shelf {
    let shelf = try Shelf(at: folder().appendingPathComponent("s"))
    for n in 1...count {
      try await shelf.did(ShelfTests.edit("\(n)", "\(n)", ["n": .int(Int64(n))]))
    }
    return shelf
  }
  /// What was sent, for a test to look at.
  actor Sent {
    var all: [[String]] = []
    var drained = 0
    func add(_ some: [Change]) -> Int {
      all.append(some.map(\.id))
      return all.count
    }
    func drains() { drained += 1 }
  }

  @Test(.timeLimit(.minutes(1))) func allGoesInOrderAndThenItIsTimeToPull() async throws {
    let (shelf, sent) = (try await Self.filled(5), Sent())
    let box = Outbox(shelf, most: 2) { some in
      _ = await sent.add(some)
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    } drained: {
      await sent.drains()
    }
    await box.now()
    #expect(await eventually { await sent.drained == 1 })
    #expect(await sent.all == [["1", "2"], ["3", "4"], ["5"]])
    #expect(await shelf.now.waiting.isEmpty)
    #expect(await shelf.now.rows("thoughts").count == 5)
  }

  @Test(.timeLimit(.minutes(1))) func noAnswerSendsTheSameAgainAndNowIsNow() async throws {
    let (shelf, sent) = (try await Self.filled(1), Sent())
    let box = Outbox(shelf, most: 100, first: .seconds(600), longest: .seconds(600)) { some in
      if await sent.add(some) == 1 { throw Trouble.unanswered }
      return [some[0].id: Outbox.Answer.taken]
    }
    await box.now()
    #expect(await eventually { await box.state == .pausing(.unanswered, .seconds(600)) })
    #expect(await shelf.now.waiting.count == 1)
    await box.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all == [["1"], ["1"]])
  }

  @Test(.timeLimit(.minutes(1))) func oneThatIsNotToBeHoldsUpNoOther() async throws {
    let (shelf, sent) = (try await Self.filled(3), Sent())
    let no = Trouble.Refusal(status: 400, code: "bad", message: "No.")
    let box = Outbox(shelf, most: 100) { some in
      _ = await sent.add(some)
      if some.contains(where: { $0.id == "2" }) { throw Trouble.refused(no) }
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await shelf.now.refused.map(\.change.id) == ["2"])
    #expect(await sent.all.last == ["3"])
  }

  @Test(.timeLimit(.minutes(1))) func aStoppedTokenKeepsEverythingForTheNextOne() async throws {
    let (shelf, sent) = (try await Self.filled(2), Sent())
    let box = Outbox(shelf, most: 100) { some in
      if await sent.add(some) == 1 { throw Trouble.signedOut }
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    }
    await box.now()
    #expect(await eventually { await box.state == .signedOut })
    await box.now()
    #expect(await sent.all.count == 1)
    #expect(await shelf.now.waiting.count == 2)
    await box.signedIn()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
  }

  /// A full disk, as far as a program can tell: every write to it fails.
  @Test(.timeLimit(.minutes(1))) func whatCannotBeWrittenDownIsNotSentAgainAndAgain() async throws {
    let (shelf, sent) = (try await Self.filled(2), Sent())
    await shelf.breaks(true)
    let box = Outbox(shelf, most: 100, first: .milliseconds(20), longest: .milliseconds(20)) {
      some in
      _ = await sent.add(some)
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    }
    await box.now()
    #expect(await eventually { await box.state == .pausing(.notKept, .milliseconds(20)) })
    try await Task.sleep(for: .milliseconds(300))
    #expect(await sent.all == [["1", "2"]])
    #expect(await shelf.now.waiting.count == 2)
    await shelf.breaks(false)
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all == [["1", "2"]])
  }

  @Test(.timeLimit(.minutes(1))) func stoppedAndAskedToGoOnItGoesOn() async throws {
    let (shelf, sent) = (try await Self.filled(1), Sent())
    let (gate, open) = AsyncStream<Void>.makeStream()
    let box = Outbox(shelf, most: 100, first: .seconds(600), longest: .seconds(600)) { some in
      if await sent.add(some) == 1 {
        for await _ in gate { break }
        throw Trouble.unanswered
      }
      return [some[0].id: Outbox.Answer.taken]
    }
    await box.now()
    #expect(await eventually { await sent.all.count == 1 })
    await box.stop()
    await box.now()
    open.yield()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all == [["1"], ["1"]])
  }

  @Test(.timeLimit(.minutes(1))) func aServerThatSaidHowLongIsNotHurried() async throws {
    let (shelf, sent) = (try await Self.filled(1), Sent())
    let box = Outbox(shelf, most: 100, first: .milliseconds(1)) { some in
      _ = await sent.add(some)
      throw Trouble.wait(seconds: 600, .init(status: 429, code: "", message: ""))
    }
    await box.now()
    #expect(await eventually { if case .pausing = await box.state { true } else { false } })
    for _ in 0..<5 { await box.now() }
    try await Task.sleep(for: .milliseconds(100))
    #expect(await sent.all.count == 1)
    await box.stop()
  }

  @Test(.timeLimit(.minutes(1))) func aProxysWordLeavesEverythingWaiting() async throws {
    let shelf = try await Self.filled(3)
    let one = try connection(
      FakeServer { _, _ in .says(reply(404, "404 page not found", ["Content-Type": "text/plain"])) }
    )
    let box = Outbox(shelf, most: 100, first: .seconds(600), longest: .seconds(600)) { _ in
      try await one.act("POST", "notes")
      return [:]
    }
    await box.now()
    #expect(await eventually { if case .pausing = await box.state { true } else { false } })
    #expect(await shelf.now.waiting.count == 3)
    #expect(await shelf.now.refused.isEmpty)
    await box.stop()
  }
}
