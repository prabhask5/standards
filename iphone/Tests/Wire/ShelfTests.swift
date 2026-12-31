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
    _ rows: [String: Row], asked: Int = 0, anew: Bool = false, last: Bool = true, seq: Int64 = 1
  )
    -> Arrival
  {
    Arrival(
      asked: asked, anew: anew, isLast: last, rows: ["thoughts": rows], marks: ["seq": .int(seq)])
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
    // The app was ended in the middle: it asks again from where it really is.
    let again = try Shelf(at: file)
    #expect(await again.now.marks["seq"] == 5)
    try await again.arrived(Self.page(["c": ["body": "c"]], seq: 9))
    #expect(await again.now.rows("thoughts").keys.sorted() == ["a", "c"])
    #expect(await again.now.marks["seq"] == 9)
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
}
