import Foundation
import Synchronization
import Testing

@testable import Wire

extension Shelf {
  /// A page of a pull that begins now, unless it says of when it is.
  func comes(_ page: Arrival) throws {
    let asked = Arrival.Asked(step: page.asked.step, life: page.asked.life ?? asks().life)
    try arrived(
      Arrival(
        asked: asked, anew: page.anew, isFirst: page.isFirst, isLast: page.isLast, rows: page.rows,
        gone: page.gone, marks: page.marks))
  }
  func taken(_ id: String) throws { try settle(id, .taken, in: #require(asks().life)) }
  func refused(_ id: String, _ no: Trouble.Refusal) throws {
    try settle(id, .refused(no), in: #require(asks().life))
  }
}

/// What the app finds the next time it is started: everything that lies in the folder now, somewhere else.
func restarted(_ file: URL, cut: Int? = nil) throws -> URL {
  let to = folder()
  try FileManager.default.createDirectory(at: to, withIntermediateDirectories: true)
  let from = file.deletingLastPathComponent()
  for name in try FileManager.default.contentsOfDirectory(atPath: from.path)
  where !name.hasSuffix(".lock") {
    try FileManager.default.copyItem(
      at: from.appendingPathComponent(name), to: to.appendingPathComponent(name))
  }
  let new = to.appendingPathComponent(file.lastPathComponent)
  if let cut { try Data(contentsOf: new).prefix(cut).write(to: new) }
  return new
}

@Suite struct ShelfTests {
  static func edit(_ id: String, _ row: String, _ fields: Row?) -> Change {
    Change(
      id: id, kind: "thought.edit", body: .object(fields ?? [:]),
      touches: [.init("thoughts", row, fields)], at: Date(timeIntervalSince1970: 0))
  }
  static func page(
    _ rows: [String: Row], asked: Arrival.Asked? = nil, anew: Bool = false, first: Bool = true,
    last: Bool = true,
    seq: Int64 = 1
  )
    -> Arrival
  {
    Arrival(
      asked: asked ?? .init(step: 0, life: nil), anew: anew, isFirst: first, isLast: last,
      rows: ["thoughts": rows],
      marks: ["seq": .int(seq)])
  }

  let file = folder().appendingPathComponent("notes.shelf")

  @Test func whatIsDoneHereLiesOverWhatTheServerSaysFieldByField() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(
      Self.page(["a": ["body": "one", "pinned": false, "new_field": [1, .double(2.5)]]]))
    try await shelf.did(Self.edit("1", "a", ["body": "two"]))
    // Another device pins it meanwhile: both stay.
    try await shelf.comes(
      Self.page(["a": ["body": "one", "pinned": true, "new_field": [1, .double(2.5)]]]))
    #expect(
      await shelf.now.rows("thoughts")["a"]
        == (["body": "two", "pinned": true, "new_field": [1, .double(2.5)]] as Row))
  }

  @Test func whatWasTakenIsShownUntilAPullThatBeganAfterHasIt() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(Self.page(["a": ["body": "one"]]))
    try await shelf.did(Self.edit("1", "a", ["body": "two"]))
    let before = await shelf.asks()
    try await shelf.taken("1")
    // This pull was on its way when the server took it: it still has the old words.
    try await shelf.comes(Self.page(["a": ["body": "one"]], asked: before))
    #expect(await shelf.now.rows("thoughts")["a"]?["body"] == "two")
    // And this one has what a third device wrote after ours.
    try await shelf.comes(Self.page(["a": ["body": "three"]], asked: shelf.asks()))
    #expect(await shelf.now.rows("thoughts")["a"]?["body"] == "three")
  }

  @Test func whatIsRefusedGoesBackAndTheWordsAreKept() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(Self.page(["a": ["body": "one"]]))
    try await shelf.did(Self.edit("1", "a", nil))
    #expect(await shelf.now.rows("thoughts").isEmpty)
    try await shelf.refused("1", .init(status: 404, code: "not_found", message: "Gone."))
    #expect(await shelf.now.rows("thoughts")["a"]?["body"] == "one")
    #expect(await shelf.now.refused.first?.message == "Gone.")
    try await shelf.seen(refused: "1")
    #expect(try await Shelf.open(at: restarted(file)).now.refused.isEmpty)
  }

  @Test func whatBeginsAnewShowsTheOldUntilItIsWhole() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(Self.page(["a": ["body": "one"], "b": ["body": "b"]], seq: 5))
    try await shelf.comes(Self.page(["a": ["body": "new"]], anew: true, last: false, seq: 8))
    #expect(await shelf.now.rows("thoughts").count == 2)
    #expect(await shelf.now.marks["seq"] == 5)
    try await shelf.comes(Self.page(["c": ["body": "c"]], anew: true, first: false, seq: 9))
    #expect(await shelf.now.rows("thoughts").mapValues { $0["body"] } == ["a": "new", "c": "c"])
    #expect(await shelf.now.marks["seq"] == 9)
  }

  @Test(arguments: [false, true]) func onePullThatWasCutOffIsForgottenByTheNext(anew: Bool)
    async throws
  {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(Self.page(["a": ["body": "a"], "b": ["body": "b"]], seq: 5))
    try await shelf.comes(
      Self.page(["a": ["body": "a"], "x": ["body": "x"]], anew: true, last: false, seq: 8))
    // The app was ended in the middle: it asks again from where it really is.
    let again = try Shelf.open(at: restarted(file))
    #expect(await again.now.marks["seq"] == 5)
    try await again.comes(Self.page(["c": ["body": "c"]], anew: anew, seq: 9))
    #expect(await again.now.rows("thoughts").keys.sorted() == (anew ? ["c"] : ["a", "b", "c"]))
    #expect(await again.now.marks["seq"] == 9)
  }

  @Test func theFirstPullOfAllIsShownAsItComesAndCountsWhenItIsWhole() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(Self.page(["a": ["body": "a"]], anew: true, last: false, seq: 8))
    #expect(await shelf.now.rows("thoughts").count == 1)
    #expect(
      try await Shelf.open(at: restarted(file)).now.marks.isEmpty,
      "the rest would never be asked for")
    try await shelf.comes(
      Arrival(
        asked: shelf.asks(), anew: true, isFirst: false, isLast: true,
        rows: ["thoughts": ["b": [:]]]))
    #expect(try await Shelf.open(at: restarted(file)).now.marks["seq"] == 8)
    #expect(await shelf.now.rows("thoughts").count == 2)
  }

  @Test func whatCannotBeReadIsNotTakenForNothing() async throws {
    // It leads to itself, so that nobody can read it, also who may read everything; and it could be written over.
    try FileManager.default.createDirectory(
      at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    try FileManager.default.createSymbolicLink(at: file, withDestinationURL: file)
    #expect(throws: CocoaError.self) { try Shelf.open(at: file) }
    #expect(try FileManager.default.destinationOfSymbolicLink(atPath: file.path) == file.path)
  }

  @Test func aDamagedRecordTakesNoOtherWithIt() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.comes(Self.page(["r": ["body": "r"]], seq: 5))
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
      let at = try restarted(file)
      try bad.write(to: at)
      let found = try Shelf.open(at: at)
      #expect(await found.now.waiting.map(\.id) == left, "\(spot)")
      #expect(await found.now.rows("thoughts")["r"] != nil)
      #expect(
        await found.now.marks.isEmpty, "what the server said may be in the lost one: pull anew")
      // It is named at every opening, not only at the one that found it.
      for shelf in [found, try Shelf.open(at: restarted(at))] {
        let aside = await shelf.aside
        #expect(aside.map(\.why) == [.damaged])
        #expect(try Data(contentsOf: #require(aside.first).file) == bad)
        #expect(await shelf.now.waiting.map(\.id) == left)
      }
    }
  }

  @Test func aTurnedBitAtTheVeryBeginningIsDamageAndNoNewerVersion() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.did(Self.edit("1", "a", ["n": 1]))
    let at = try restarted(file)
    var bad = try Data(contentsOf: at)
    bad[2] ^= 1
    try bad.write(to: at)
    let found = try Shelf.open(at: at)
    #expect(await found.now.waiting.map(\.id) == ["1"])
    #expect(await found.aside.map(\.why) == [.damaged])
  }

  @Test func aFileHasOneShelf() async throws {
    let shelf = try Shelf.open(at: file)
    // By another way to it, too.
    let link = folder()
    try FileManager.default.createSymbolicLink(
      at: link, withDestinationURL: file.deletingLastPathComponent())
    let other = try Shelf.open(at: link.appendingPathComponent(file.lastPathComponent))
    #expect(shelf === other)
    try await shelf.did(Self.edit("1", "a", ["n": 1]))
    try await other.did(Self.edit("2", "a", ["n": 2]))
    #expect(try await Shelf.open(at: restarted(file)).now.waiting.count == 2)
  }

  @Test func itIsLetGoWithTheLastWhoHasIt() async throws {
    for n in 1...20 {
      let shelf = try Shelf.open(at: file)
      try await shelf.did(Self.edit("\(n)", "a", ["n": 1]))
      #expect(await shelf.now.waiting.count == n)
    }
  }

  @Test func anotherProcessIsRefused() throws {
    try FileManager.default.createDirectory(
      at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    let other = Process()
    other.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    // (it says so once it has the lock, and keeps it until its input ends)
    other.arguments = [
      "python3", "-c",
      "import fcntl,sys; f=open(sys.argv[1],'w'); fcntl.flock(f,2); print('has it',flush=True); sys.stdin.read()",
      file.appendingPathExtension("lock").path,
    ]
    let (said, input) = (Pipe(), Pipe())
    other.standardOutput = said
    other.standardInput = input
    try other.run()
    _ = said.fileHandleForReading.availableData
    #expect(throws: Shelf.Wrong.inUse) { try Shelf.open(at: file) }
    #expect(throws: Shelf.Wrong.inUse) {
      try Data().write(to: file)
      try Shelf.putAside(at: file)
    }
    kill(other.processIdentifier, SIGKILL)  // it crashes, and the lock is free
    other.waitUntilExit()
    #expect(throws: Never.self) { try Shelf.open(at: file) }
  }

  @Test func aSecondChangeUnderAnIdIsNeverSwallowed() async throws {
    let shelf = try Shelf.open(at: file)
    let one = Self.edit("1", "a", ["n": 1])
    try await shelf.did(one)
    try await shelf.did(one)
    #expect(await shelf.now.waiting.count == 1)
    await #expect(throws: Shelf.Wrong.sameID("1")) {
      try await shelf.did(Self.edit("1", "b", ["n": 1]))
    }
    try await shelf.taken("1")
    try await shelf.did(one)
    #expect(await shelf.now.waiting.isEmpty)
    await #expect(throws: Shelf.Wrong.sameID("1")) {
      try await shelf.did(Self.edit("1", "b", ["n": 1]))
    }
  }

  @Test func whatWouldNotBeReadAgainIsNotTaken() async throws {
    let shelf = try Shelf.open(at: file)
    func nested(_ depth: Int) -> JSON { (0..<depth).reduce(1) { it, _ in .list([it]) } }
    await #expect(throws: Shelf.Wrong.tooDeep) {
      try await shelf.did(Self.edit("1", "a", ["n": nested(260)]))
    }
    try await shelf.did(Self.edit("2", "a", ["n": nested(200)]))
    #expect(try await Shelf.open(at: restarted(file)).now.waiting.count == 1)
  }

  @Test func clearedNothingIsLeftAndWhatWasAskedForBeforeComesTooLate() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.did(Self.edit("1", "a", ["n": 1]))
    let at = try restarted(file)
    try Data(contentsOf: at).write(to: at.appendingPathExtension("newer"))
    var bad = try Data(contentsOf: at)
    bad[Shelf.mark.count + 12] ^= 1
    try bad.write(to: at)
    let found = try Shelf.open(at: at)
    let asked = await found.asks()
    try await found.clear()
    let left = try FileManager.default.contentsOfDirectory(
      atPath: at.deletingLastPathComponent().path)
    #expect(left.sorted() == ["notes.shelf", "notes.shelf.lock"])
    #expect(await found.aside.isEmpty)
    let late = Arrival(
      asked: asked, isFirst: false, isLast: true, rows: ["thoughts": ["x": [:]]],
      marks: ["seq": 900])
    await #expect(throws: Shelf.Wrong.tooLate) { try await found.arrived(late) }
    #expect(await found.now == Holding())
  }

  /// The app ends in the middle of it: what lies aside is gone by then, and does not come back to whoever is next.
  @Test func clearingBeginsWithWhatLiesAside() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.did(Self.edit("1", "a", ["n": 1]))
    let at = try restarted(file)
    var data = try Data(contentsOf: at)
    data[Shelf.mark.count - 1] = 2
    try data.write(to: at.appendingPathExtension("newer"))
    let found = try Shelf.open(at: at)
    #expect(await found.aside.count == 1)
    // Nothing can be written beside it: it stops at the file itself.
    try FileManager.default.createDirectory(
      at: at.appendingPathExtension("new").appendingPathComponent("x"),
      withIntermediateDirectories: true)
    await #expect(throws: (any Error).self) { try await found.clear() }
    #expect(!FileManager.default.fileExists(atPath: at.appendingPathExtension("newer").path))
  }

  @Test func whatLayAsideMayBeGoneAlready() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.did(Self.edit("1", "a", ["n": 1]))
    let at = try restarted(file)
    var data = try Data(contentsOf: at)
    data[Shelf.mark.count - 1] = 2
    try data.write(to: at.appendingPathExtension("newer"))
    let found = try Shelf.open(at: at)
    for one in await found.aside { try FileManager.default.removeItem(at: one.file) }
    try await found.clear()
    #expect(await found.now.waiting.isEmpty)
    #expect(await found.aside.isEmpty)
  }

  @Test func aRowThatIsOnlyNeededIsNotMade() async throws {
    let shelf = try Shelf.open(at: file)
    try await shelf.did(Self.edit("1", "a", [:]))
    #expect(await shelf.now.rows("thoughts").isEmpty)
  }

  @Test func aFileThatCannotBeWrittenAnewGoesOnAsItIs() async throws {
    let shelf = try Shelf.open(at: file)
    // Nothing can be written beside it: a folder with something in it has the name.
    let beside = file.appendingPathExtension("new")
    try FileManager.default.createDirectory(
      at: beside.appendingPathComponent("x"), withIntermediateDirectories: true)
    let long = JSON.text(String(repeating: "x", count: 400_000))
    for n in 1...5 { try await shelf.did(Self.edit("\(n)", "a", ["t": long])) }
    #expect(try await Shelf.open(at: restarted(file)).now.waiting.count == 5)
  }

  @Test func whereverTheFileIsCutAllBeforeIsThere() async throws {
    let shelf = try Shelf.open(at: file)
    var ends = [try Data(contentsOf: file).count]
    for n in 1...4 {
      try await shelf.did(Self.edit("\(n)", "a", ["body": .int(Int64(n))]))
      ends.append(try Data(contentsOf: file).count)
    }
    let whole = try Data(contentsOf: file)
    for cut in ends[0]...whole.count {
      let to = try restarted(file, cut: cut)
      let found = try Shelf.open(at: to)
      let there = ends.filter { $0 <= cut }.count - 1
      #expect(await found.now.waiting.count == there)
      // And it goes on from there.
      try await found.did(Self.edit("next", "a", ["body": "x"]))
      #expect(try await Shelf.open(at: restarted(to)).now.waiting.count == there + 1)
    }
  }

  @Test(arguments: [false, true]) func whatANewerVersionWroteIsNeverTakenForNothing(number: Bool)
    async throws
  {
    let shelf = try Shelf.open(at: file)
    try await shelf.did(Self.edit("1", "a", ["n": 1]))
    try await shelf.did(Self.edit("0", "b", ["n": 1]))
    try await shelf.refused("0", .init(status: 409, code: "no", message: "No."))
    let at = try restarted(file)
    let mine = try Data(contentsOf: at)
    var data = mine
    if number {
      data[Shelf.mark.count - 1] = 2
    } else {
      data += Shelf.framed(Data(#"{"new":{}}"#.utf8))
    }
    try data.write(to: at)
    let wrong = Shelf.Wrong.newer(
      waiting: [Self.edit("1", "a", ["n": 1])],
      refused: [.init(change: Self.edit("0", "b", ["n": 1]), code: "no", message: "No.")])
    for _ in 1...2 { #expect(throws: wrong) { try Shelf.open(at: at) } }
    #expect(try Data(contentsOf: at) == data)
    // The owner goes on without it. It is still named, with what waits in it, each time.
    try Shelf.putAside(at: at)
    for at in [at, try restarted(at)] {
      let aside = try await Shelf.open(at: at).aside
      #expect(aside.map(\.why) == [.newer] && aside.first?.waiting.map(\.id) == ["1"])
      #expect(aside.first?.refused.map(\.change.id) == ["0"])
    }
    // It cannot be read for once: it stays, and is named.
    let blocked = try restarted(at)
    let aside = blocked.appendingPathExtension("newer")
    try FileManager.default.removeItem(at: aside)
    try FileManager.default.createSymbolicLink(at: aside, withDestinationURL: aside)
    #expect(try await Shelf.open(at: blocked).aside.map(\.why) == [.newer])
    #expect(try FileManager.default.destinationOfSymbolicLink(atPath: aside.path) == aside.path)
    // Then the app is newer: here, the file is one that it can read.
    let later = try restarted(at)
    try mine.write(to: later.appendingPathExtension("newer"))
    let found = try Shelf.open(at: later)
    #expect(await found.now.waiting.map(\.id) == ["1"])
    #expect(await found.now.refused.map(\.change.id) == ["0"])
    #expect(await found.aside.isEmpty)
    #expect(try await Shelf.open(at: restarted(later)).now.waiting.map(\.id) == ["1"])
  }

  @Test func theFileStaysSmallAndLosesNothing() async throws {
    let shelf = try Shelf.open(at: file)
    let long = JSON.text(String(repeating: "x", count: 20_000))
    for n in 1...300 {
      try await shelf.comes(Self.page(["a": ["n": .int(Int64(n)), "t": long]]))
    }
    #expect(try Data(contentsOf: file).count < 1_100_000)
    #expect(try await Shelf.open(at: restarted(file)).now.rows("thoughts")["a"]?["n"] == 300)
  }

  @Test func itSaysWhichTablesLookDifferent() async throws {
    let shelf = try Shelf.open(at: file)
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
    let shelf = try Shelf.open(at: file)
    var rows: [String: Row] = [:]
    for n in 0..<10_000 {
      rows["\(n)"] = [
        "id": .text("\(n)"), "body": .text(String(repeating: "word ", count: 40)),
        "written_at": "2026-12-28T17:20:00.000Z", "pinned": false, "revision": 1,
      ]
    }
    try await shelf.comes(Self.page(rows))
    let clock = ContinuousClock()
    var size = 0
    let open = try clock.measure { _ = try Shelf.open(at: restarted(file)) }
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
    let shelf = try Shelf.open(at: folder().appendingPathComponent("s"))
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
    let box = await shelf.outbox(most: 2) { some in
      _ = await sent.add(some)
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    } drained: { _ in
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
    let box = await shelf.outbox(most: 100, first: .seconds(600), longest: .seconds(600)) { some in
      if await sent.add(some) == 1 { throw Trouble.unanswered }
      return [some[0].id: Outbox.Answer.taken]
    }
    await box.now()
    #expect(await eventually { await box.state.doing == .pausing(.unanswered, .seconds(600)) })
    #expect(await shelf.now.waiting.count == 1)
    await box.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all == [["1"], ["1"]])
  }

  @Test(.timeLimit(.minutes(1))) func oneThatIsNotToBeHoldsUpNoOther() async throws {
    let (shelf, sent) = (try await Self.filled(3), Sent())
    let no = Trouble.Refusal(status: 400, code: "bad", message: "No.")
    let box = await shelf.outbox(most: 100) { some in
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
    let box = await shelf.outbox(most: 100) { some in
      if await sent.add(some) == 1 { throw Trouble.signedOut }
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    }
    await box.now()
    #expect(await eventually { await box.state.doing == .signedOut })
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
    let box = await shelf.outbox(most: 100, first: .milliseconds(20), longest: .milliseconds(20)) {
      some in
      _ = await sent.add(some)
      return Dictionary(uniqueKeysWithValues: some.map { ($0.id, Outbox.Answer.taken) })
    }
    await box.now()
    #expect(await eventually { await box.state.doing == .pausing(.notKept, .milliseconds(20)) })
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
    let box = await shelf.outbox(most: 100, first: .seconds(600), longest: .seconds(600)) { some in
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
    let box = await shelf.outbox(most: 100, first: .milliseconds(1)) { some in
      _ = await sent.add(some)
      throw Trouble.wait(seconds: 600, .init(status: 429, code: "", message: ""))
    }
    await box.now()
    #expect(await eventually { if case .pausing = await box.state.doing { true } else { false } })
    for _ in 0..<5 { await box.now() }
    // Also not by an end and a new beginning.
    await box.stop()
    await box.now()
    try await Task.sleep(for: .milliseconds(100))
    #expect(await sent.all.count == 1)
    await box.stop()
  }

  @Test(.timeLimit(.minutes(1))) func aProxysWordLeavesEverythingWaiting() async throws {
    let shelf = try await Self.filled(3)
    let one = try connection(
      FakeServer { _, _ in .says(reply(404, "404 page not found", ["Content-Type": "text/plain"])) }
    )
    let box = await shelf.outbox(most: 100, first: .seconds(600), longest: .seconds(600)) { _ in
      try await one.act("POST", "notes")
      return [:]
    }
    await box.now()
    #expect(await eventually { if case .pausing = await box.state.doing { true } else { false } })
    #expect(await shelf.now.waiting.count == 3)
    #expect(await shelf.now.refused.isEmpty)
    await box.stop()
  }

  static let no = Trouble.Refusal(status: 500, code: "internal", message: "")
  static func all(_ some: [Change]) -> [String: Outbox.Answer] {
    Dictionary(uniqueKeysWithValues: some.map { ($0.id, .taken) })
  }

  @Test(.timeLimit(.minutes(1))) func oneThatCannotGoThroughStepsAsideAndIsNamed() async throws {
    let (shelf, sent) = (try Shelf.open(at: folder().appendingPathComponent("s")), Sent())
    // 2 is what the server falls over, and 4 is about the same row.
    for (id, row) in [("1", "a"), ("2", "b"), ("3", "c"), ("4", "b"), ("5", "d")] {
      try await shelf.did(ShelfTests.edit(id, row, ["n": 1]))
    }
    let heals = Mutex(false)
    let box = await shelf.outbox(most: 100, first: .milliseconds(5), longest: .milliseconds(40)) {
      some in
      _ = await sent.add(some)
      if some.contains(where: { $0.id == "2" }), !heals.withLock({ $0 }) {
        throw Trouble.refused(Self.no)
      }
      return Self.all(some)
    }
    let states = await box.states()
    await box.now()
    #expect(await eventually { await shelf.now.waiting.map(\.id) == ["2", "4"] })
    #expect(
      await sent.all.prefix(3) == [
        ["1", "2", "3", "4", "5"], ["1", "2", "3", "4", "5"], ["1", "2"],
      ])
    #expect(await eventually { await box.state.held.first?.tries ?? 0 >= 4 })
    let held = try #require(await box.state.held.first)
    #expect(held.id == "2" && held.behind == ["4"] && held.last == .refused(Self.no))
    #expect(held.since <= Date())
    #expect(await !sent.all.contains(["4"]))
    // and whoever listens hears of it
    for await state in states where !state.held.isEmpty { break }
    // It is tried for ever, and what waited behind it follows.
    heals.withLock { $0 = true }
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all.suffix(2) == [["2"], ["4"]])
    #expect(await eventually { await box.state == .init() })
  }

  @Test(.timeLimit(.minutes(1))) func tooMuchAtOnceGoesInSmallerParts() async throws {
    let (shelf, sent) = (try await Self.filled(4), Sent())
    let box = await shelf.outbox(most: 100, first: .milliseconds(5), longest: .milliseconds(5)) {
      some in
      _ = await sent.add(some)
      if some.count > 1 { throw Trouble.gate }
      return Self.all(some)
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all.map(\.count) == [4, 4, 2, 1, 1, 1, 1])
    #expect(await box.state.held.isEmpty)
  }

  @Test(.timeLimit(.minutes(1))) func oneThatIsAsideHoldsUpNoOther() async throws {
    let (shelf, sent) = (try await Self.filled(4), Sent())
    // Its time has always come again when the pause is over, and among the others there is one more.
    let box = await shelf.outbox(most: 2, first: .milliseconds(5), longest: .milliseconds(5)) {
      some in
      _ = await sent.add(some)
      if some.contains(where: { ["1", "3"].contains($0.id) }) { throw Trouble.gate }
      return Self.all(some)
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.map(\.id) == ["1", "3"] })
    #expect(await eventually { await box.state.held.map(\.id) == ["1", "3"] })
    #expect(await sent.all.prefix(4) == [["1", "2"], ["1", "2"], ["1"], ["1"]])
    await box.stop()
  }

  @Test(.timeLimit(.minutes(1))) func withoutSignalAllOfItWaits() async throws {
    let (shelf, sent) = (try await Self.filled(4), Sent())
    let box = await shelf.outbox(most: 100, first: .milliseconds(2), longest: .milliseconds(2)) {
      some in
      throw await sent.add(some) % 2 == 0 ? Trouble.noSignal : Trouble.notAnswering
    }
    await box.now()
    #expect(await eventually { await sent.all.count > 12 })
    #expect(await sent.all.allSatisfy { $0.count == 4 })
    #expect(await box.state.held.isEmpty)
    await box.stop()
  }

  /// A server that falls over one change says so, or nothing at all, or there is no signal in between.
  @Test(
    .timeLimit(.minutes(1)),
    arguments: [
      [Trouble.refused(no), .noSignal], [.unanswered], [.unanswered, .notAnswering],
      [.wait(seconds: 0, .init(status: 503, code: "", message: ""))],
    ]) func whateverItSaysOfTheOneTheOthersGo(says: [Trouble]) async throws
  {
    let (shelf, sent) = (try await Self.filled(3), Sent())
    let box = await shelf.outbox(most: 100, first: .milliseconds(2), longest: .milliseconds(2)) {
      some in
      let time = await sent.add(some)
      let why = says[time % says.count]
      // (without signal nobody gets through)
      if some.contains(where: { $0.id == "2" }) || why == .noSignal || why == .notAnswering {
        throw why
      }
      return Self.all(some)
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.map(\.id) == ["2"] })
    #expect(await eventually { await box.state.held.map(\.id) == ["2"] })
    await box.stop()
  }

  /// Nothing at all is taken: one request for each pause, which grows, however many are aside.
  @Test(.timeLimit(.minutes(1)), arguments: [Trouble.gate, .noSignal, .unanswered])
  func whileNothingIsTakenThePauseGrows(says: Trouble) async throws {
    let (shelf, sent) = (try await Self.filled(12), Sent())
    let isOneAlone = Mutex(true)
    let box = await shelf.outbox(most: 4, first: .milliseconds(4), longest: .milliseconds(128)) {
      some in
      _ = await sent.add(some)
      if isOneAlone.withLock({ $0 }), !some.contains(where: { $0.id == "1" }) {
        return Self.all(some)
      }
      throw isOneAlone.withLock { $0 } ? Trouble.gate : says
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.map(\.id) == ["1"] })
    isOneAlone.withLock { $0 = false }
    for n in 20..<40 { try await shelf.did(ShelfTests.edit("\(n)", "\(n)", ["n": 1])) }
    let before = await sent.all.count
    await box.now()
    try await Task.sleep(for: .milliseconds(1200))
    // 4, 8, 16, 32, 64, 128, 128 …: 14 in that time.
    let count = await sent.all.count - before
    #expect(count <= 16, "\(count)")
    await box.stop()
  }

  /// The server is back for all but the oldest, whose turn must not come each time.
  @Test(.timeLimit(.minutes(1))) func amongThoseThatAreAsideEachHasItsTurn() async throws {
    let shelf = try await Self.filled(4)
    let isBack = Mutex(false)
    let box = await shelf.outbox(most: 100, first: .milliseconds(3), longest: .milliseconds(3)) {
      some in
      if !isBack.withLock({ $0 }) { throw Trouble.gate }
      if some.contains(where: { $0.id == "1" }) { throw Trouble.refused(Self.no) }
      return Self.all(some)
    }
    await box.now()
    #expect(await eventually { await box.state.held.count == 4 })
    isBack.withLock { $0 = true }
    #expect(await eventually { await shelf.now.waiting.map(\.id) == ["1"] })
    await box.stop()
  }

  /// A pull that an outbox asked for and that goes on after somebody else signed in.
  @Test(.timeLimit(.minutes(1))) func aPullOfBeforeReachesNobodyElse() async throws {
    for _ in 0..<50 {
      let shelf = try await Self.filled(1)
      let box = await shelf.outbox(most: 100) { some in
        Self.all(some)
      } drained: { asked in
        try? await shelf.arrived(
          Arrival(
            asked: asked, anew: true, isFirst: true, isLast: true,
            rows: ["thoughts": ["theirs": [:]]],
            marks: ["seq": 900]))
      }
      await box.now()
      while await !shelf.now.waiting.isEmpty { await Task.yield() }
      try await shelf.clear()
      await box.pulls()
      #expect(await shelf.now == Holding())
    }
  }

  @Test func aLifeHasOneOutbox() async throws {
    let shelf = try await Self.filled(1)
    let one = await shelf.outbox(most: 1) { _ in [:] }
    #expect(await shelf.outbox(most: 1) { _ in [:] } === one)
    try await shelf.clear()
    #expect(await shelf.outbox(most: 1) { _ in [:] } !== one)
  }

  @Test(.timeLimit(.minutes(1))) func onceAllIsWellManyGoAtOnceAgain() async throws {
    let (shelf, sent) = (try await Self.filled(40), Sent())
    let box = await shelf.outbox(most: 100, first: .milliseconds(1), longest: .milliseconds(1)) {
      some in
      if await sent.add(some) <= 3 { throw Trouble.gate }
      return Self.all(some)
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all.map(\.count) == [40, 40, 20, 1, 2, 4, 8, 10, 10, 5])
  }

  @Test(.timeLimit(.minutes(1))) func anOutboxEndsWithWhoWasSignedIn() async throws {
    let (shelf, sent, new) = (try await Self.filled(1), Sent(), Sent())
    let isAway = Mutex(true)
    let old = await shelf.outbox(most: 100, first: .milliseconds(1), longest: .milliseconds(1)) {
      some in
      _ = await sent.add(some)
      if isAway.withLock({ $0 }) { throw Trouble.noSignal }
      return Self.all(some)
    }
    await old.now()
    #expect(await eventually { await !sent.all.isEmpty })
    try await shelf.clear()  // and nobody thought of stopping it
    isAway.withLock { $0 = false }
    try await shelf.did(ShelfTests.edit("2", "a", ["n": 1]))
    await old.now()
    await old.signedIn()
    #expect(await eventually { await old.state.doing == .ended })
    try await Task.sleep(for: .milliseconds(50))
    #expect(await sent.all.allSatisfy { $0 == ["1"] })
    #expect(await shelf.now.waiting.map(\.id) == ["2"])
    await shelf.outbox(most: 100) { some in
      _ = await new.add(some)
      return Self.all(some)
    }.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await new.all == [["2"]])
  }

  /// Its answer comes after somebody else signed in, who wrote a change under the same id.
  @Test(.timeLimit(.minutes(1))) func anAnswerThatComesTooLateIsNobodys() async throws {
    let shelf = try await Self.filled(1)
    let (gate, open) = AsyncStream<Void>.makeStream()
    let began = Mutex(false)
    let old = await shelf.outbox(most: 100) { some in
      began.withLock { $0 = true }
      for await _ in gate { break }
      return Self.all(some)
    }
    await old.now()
    #expect(await eventually { began.withLock { $0 } })
    try await shelf.clear()
    try await shelf.did(ShelfTests.edit("1", "a", ["n": 2]))
    open.yield()
    await old.ended()
    #expect(await shelf.now.waiting.map(\.id) == ["1"])
    try await shelf.settle("1", .taken, in: UUID())  // (the shelf minds it too, whoever asks)
    #expect(await shelf.now.waiting.map(\.id) == ["1"])
  }

  @Test(.timeLimit(.minutes(1))) func whatFollowsOneThatWasLeftOutIsSentAgainAfterIt() async throws
  {
    let (shelf, sent) = (try Shelf.open(at: folder().appendingPathComponent("s")), Sent())
    try await shelf.did(ShelfTests.edit("1", "a", ["n": "first"]))
    try await shelf.did(ShelfTests.edit("2", "a", ["n": "last"]))
    let box = await shelf.outbox(most: 100, first: .milliseconds(2)) { some in
      await sent.add(some) == 1 ? ["2": .taken] : Self.all(some)
    }
    await box.now()
    #expect(await eventually { await shelf.now.waiting.isEmpty })
    #expect(await sent.all == [["1", "2"], ["1", "2"]])
    #expect(await shelf.now.rows("thoughts")["a"]?["n"] == "last")
  }

  @Test(.timeLimit(.minutes(1))) func aLongPullHoldsUpNoWrite() async throws {
    let (shelf, sent) = (try await Self.filled(1), Sent())
    let (gate, open) = AsyncStream<Void>.makeStream()
    let box = await shelf.outbox(most: 100) { some in
      _ = await sent.add(some)
      return Self.all(some)
    } drained: { _ in
      await sent.drains()
      for await _ in gate { break }
    }
    await box.now()
    #expect(await eventually { await sent.drained == 1 })
    try await shelf.did(ShelfTests.edit("9", "a", ["n": 1]))
    await box.now()
    #expect(await eventually { await sent.all == [["1"], ["9"]] })
    #expect(await sent.drained == 1, "one pull at a time")
    open.yield()
    // and once more for what was taken meanwhile
    #expect(await eventually { await sent.drained == 2 })
    open.finish()
  }
}
