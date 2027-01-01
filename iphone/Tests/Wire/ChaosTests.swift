import Foundation
import Testing

@testable import Wire

/// Numbers that are the same each time (SplitMix64).
struct Dice: RandomNumberGenerator {
  var state: UInt64
  mutating func next() -> UInt64 {
    state &+= 0x9E37_79B9_7F4A_7C15
    var z = state
    z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
    z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
    return z ^ (z >> 31)
  }
  mutating func chance(_ percent: Int) -> Bool { Int.random(in: 0..<100, using: &self) < percent }
}

/// A server that does each id once, and answers as it likes.
actor WildServer {
  enum Mood: CaseIterable { case good, partly, refuses, proxy, lost, away, busy }
  private var dice: Dice
  private(set) var applied: [Change] = []
  /// Everything that ever came here.
  private(set) var seen: [String: Change] = [:]
  /// An id came twice with something else in it.
  private(set) var forged = 0
  private(set) var refused: Set<String> = []
  /// It falls over these, always.
  private(set) var poison: Set<String> = []
  private var isWild = true
  private(set) var rows: [String: Row] = [:]
  private var changed: [String: Int64] = [:]
  private var seq: Int64 = 0

  /// A request came sooner after some that failed than the pause is by then.
  private(set) var hasty = 0
  private var failed = 0
  private var notBefore = ContinuousClock.now
  private var isNudged = false
  private var isExcused = false

  init(_ seed: UInt64) { dice = Dice(state: seed) }

  func tames() { isWild = false }
  func heals() { poison = [] }
  /// Nothing goes through for a while, and then all but this one.
  private var isDown = false
  func goesDown() { isDown = true }
  func isBack(but one: String) { (isDown, poison) = (false, [one]) }
  /// Somebody presses, or it begins anew: what comes meanwhile may come at once.
  func nudges() { isNudged = true }
  func nudged(anew: Bool = false) {
    isNudged = false
    notBefore = .now
    if anew { failed = 0 }
  }
  func excuses() { isExcused = true }

  private func apply(_ change: Change) {
    guard !applied.contains(where: { $0.id == change.id }) else { return }
    applied.append(change)
    seq += 1
    for touch in change.touches {
      rows[touch.row] = touch.fields.map { (rows[touch.row] ?? [:]).merging($0) { $1 } }
      changed[touch.row] = seq
    }
  }
  private func fails(_ why: Trouble) -> Trouble {
    failed += 1
    notBefore = .now + min(ChaosTests.first * (1 << min(failed - 1, 10)), ChaosTests.longest)
    return why
  }

  func take(_ some: [Change]) throws -> [String: Outbox.Answer] {
    if ContinuousClock.now < notBefore, !isNudged, !isExcused { hasty += 1 }
    for change in some {
      if let before = seen[change.id], before != change { forged += 1 }
      seen[change.id] = change
    }
    let known = Set(applied.map(\.id))
    if isWild, dice.chance(4), let one = some.randomElement(using: &dice), !known.contains(one.id),
      !refused.contains(one.id), poison.count < 2
    {
      poison.insert(one.id)
    }
    if isDown { throw fails(.gate) }
    if some.contains(where: { poison.contains($0.id) }) {
      throw fails(
        dice.chance(70) ? .refused(.init(status: 500, code: "internal", message: "")) : .unanswered)
    }
    let no = Outbox.Answer.refused(.init(status: 409, code: "no", message: ""))
    var out: [String: Outbox.Answer] = [:]
    func does(_ count: Int) {
      for change in some.prefix(count) {
        if refused.contains(change.id) {
          out[change.id] = no
        } else {
          apply(change)
          out[change.id] = .taken
        }
      }
    }
    switch isWild ? Mood.allCases.randomElement(using: &dice) ?? .good : .good {
    case .good: does(some.count)
    case .partly: does(Int.random(in: 0...some.count, using: &dice))
    case .refuses:
      if some.count > 1 { throw Trouble.refused(.init(status: 400, code: "bad", message: "")) }
      if !known.contains(some[0].id) { refused.insert(some[0].id) }
      does(1)
    case .proxy: throw fails(dice.chance(50) ? .gate : .notUnderstood)
    case .lost:  // it did some, and nobody heard
      does(Int.random(in: 0...some.count, using: &dice))
      throw fails(.unanswered)
    case .away: throw fails(dice.chance(50) ? .noSignal : .notAnswering)
    case .busy: throw fails(.wait(seconds: 0.001, .init(status: 429, code: "", message: "")))
    }
    if out.isEmpty { _ = fails(.notUnderstood) } else { failed = 0 }
    return out
  }

  /// What is newer than `since`, or everything, in pages.
  func pages(since: Int64?, asked: Arrival.Asked) -> [Arrival] {
    let new = changed.filter { $0.value > since ?? 0 }.keys.sorted()
    let size = Int.random(in: 1...3, using: &dice)
    let parts = stride(from: 0, to: max(new.count, 1), by: size).map {
      Array(new.dropFirst($0).prefix(size))
    }
    return parts.enumerated().map { n, ids in
      let isLast = n == parts.count - 1
      return Arrival(
        asked: asked, anew: since == nil, isFirst: n == 0, isLast: isLast,
        rows: [
          "t": Dictionary(uniqueKeysWithValues: ids.compactMap { id in rows[id].map { (id, $0) } })
        ],
        gone: ["t": ids.filter { rows[$0] == nil }], marks: isLast ? ["seq": .int(seq)] : [:])
    }
  }
}

/// Whatever happens, in whatever order: what was written is done once and as it was written, or named as waiting or
/// refused; what is about one row is done in its order; nobody's change goes to somebody else's server; at the end the
/// iPhone shows what the server has; and the pause between requests that fail grows. `CHAOS=5000` tries that many.
@Suite struct ChaosTests {
  static let count = Int(ProcessInfo.processInfo.environment["CHAOS"] ?? "") ?? 100
  static let first = Duration.milliseconds(2)
  static let longest = Duration.milliseconds(8)

  @Test(.timeLimit(.minutes(20))) func nothingIsLostWhateverHappens() async throws {
    for batch in stride(from: 0, to: Self.count, by: 10) {
      try await withThrowingTaskGroup(of: Void.self) { group in
        for n in batch..<min(batch + 10, Self.count) {
          group.addTask {
            let at = folder()
            defer { try? FileManager.default.removeItem(at: at) }
            var one = try await Scratch.$at.withValue(at) { try await Life(UInt64(n) &* 7919 &+ 1) }
            try await Scratch.$at.withValue(at) { try await one.goes() }
          }
        }
        try await group.waitForAll()
      }
    }
  }
}

/// One iPhone and what happens to it.
private struct Life {
  let seed: UInt64
  var dice: Dice
  let most: Int
  var file: URL
  var server: WildServer
  var shelf: Shelf
  var outbox: Outbox
  /// What the owner was told is kept, in order, by who is signed in now.
  var told: [Change] = []
  /// And with what was put away since.
  var ever: Set<String> = []
  /// Their order against the others is not what it was: they lay aside for a while.
  var lay: Set<String> = []
  /// The servers of those who were signed in before, and what they may have seen.
  var gone: [(server: WildServer, theirs: Set<String>)] = []
  /// Up to here the file is what somebody was told, if it was not written anew since.
  var sure = 0
  var sureAnew = 0
  var pages: [Arrival] = []

  init(_ seed: UInt64) async throws {
    self.seed = seed
    dice = Dice(state: seed)
    most = [1, 3, 100].randomElement(using: &dice) ?? 1
    file = folder().appendingPathComponent("s")
    server = WildServer(seed ^ 0xFFFF)
    shelf = try Shelf.open(at: file, large: 600)
    outbox = await Self.box(shelf, server, most)
    try await isSure()
  }

  static func box(_ shelf: Shelf, _ server: WildServer, _ most: Int) async -> Outbox {
    await shelf.outbox(most: most, first: ChaosTests.first, longest: ChaosTests.longest) {
      try await server.take($0)
    }
  }

  mutating func isSure() async throws {
    repeat {  // (the outbox writes too: the size is to be of the file that is counted)
      sureAnew = await shelf.timesAnew
      sure = try Data(contentsOf: file).count
    } while await shelf.timesAnew != sureAnew
  }
  func presses() async {
    await server.nudges()
    await outbox.now()
    await server.nudged()
  }

  mutating func goes() async throws {
    for step in 0..<Int.random(in: 10...40, using: &dice) {
      switch Int.random(in: 0..<100, using: &dice) {
      case 0..<46: try await writes(step)
      case 46..<53: try await restarts()
      case 53..<56: try await goesBackAVersion()
      case 56..<61:
        await outbox.stop()
        // (one that was called off on its way is no failure, and what is asked for next may come at once)
        if dice.chance(50) {
          await outbox.ended()
          await server.nudged(anew: true)
        } else {
          await server.excuses()
        }
      case 61..<69: await presses()
      case 69..<72: #expect(try Shelf.open(at: file) === shelf)
      case 72..<75: try await signsInAnew()
      case 75..<80: await shelf.breaks(dice.chance(40))
      case 80..<84:
        if let id = await shelf.now.refused.randomElement(using: &dice)?.change.id,
          (try? await shelf.seen(refused: id)) != nil
        {
          told.removeAll { $0.id == id }
        }
      case 84..<89:
        pages = await server.pages(since: shelf.now.marks["seq"]?.int, asked: shelf.asks())
      case 89..<95: await arrive(all: dice.chance(70))
      default: try await Task.sleep(for: .milliseconds(Int.random(in: 0...3, using: &dice)))
      }
    }
    try await ends()
  }

  mutating func writes(_ step: Int) async throws {
    let rows = Set(
      (0...(dice.chance(25) ? 1 : 0)).map { _ in "r\(Int.random(in: 0..<4, using: &dice))" })
    let field = "f\(Int.random(in: 0..<3, using: &dice))"
    let isGone = dice.chance(10)
    let change = Change(
      id: "\(step)", kind: "k", body: .text(String(repeating: "\(step) ", count: step % 7)),
      touches: rows.sorted().map { .init("t", $0, isGone ? nil : [field: .int(Int64(step))]) },
      at: Date(timeIntervalSince1970: 0))
    do {
      try await shelf.did(change)
      told.append(change)
      ever.insert(change.id)
      try await isSure()
    } catch is CocoaError {}  // the disk is full: the owner is told
    await presses()
  }

  /// The app is ended, at any byte of what nobody was told yet.
  mutating func restarts(_ change: (URL) throws -> Void = { _ in }) async throws {
    await outbox.stop()
    await outbox.ended()
    let whole = try Data(contentsOf: file).count
    let from = await shelf.timesAnew == sureAnew ? sure : shelf.sizeAnew
    if dice.chance(50) {
      file = try restarted(file, cut: Int.random(in: min(from, whole)...whole, using: &dice))
    } else {  // in the middle of the next record
      file = try restarted(file)
      let half = Shelf.framed(Data(#"{"taken":"0"}"#.utf8)).prefix(
        Int.random(in: 1..<20, using: &dice))
      try (Data(contentsOf: file) + half).write(to: file)
    }
    try change(file)
    shelf = try Shelf.open(at: file, large: 600)
    outbox = await Self.box(shelf, server, most)
    await server.nudged(anew: true)
    try await isSure()
    await presses()
  }

  /// Another version of the app wrote the file, and this one is put back.
  mutating func goesBackAVersion() async throws {
    var there: [String] = []
    let seed = seed
    try await restarts { file in
      var data = try Data(contentsOf: file)
      data[Shelf.mark.count - 1] = 2
      try data.write(to: file)
      do {
        _ = try Shelf.open(at: file)
        Issue.record("seed \(seed): a newer file was taken for one of this version's")
      } catch Shelf.Wrong.newer(let waiting, let refused) {
        there = waiting.map(\.id) + refused.map(\.change.id)
      }
      try Shelf.putAside(at: file)
    }
    lay.formUnion(there)
  }

  mutating func signsInAnew() async throws {
    await shelf.breaks(false)
    if dice.chance(50) { await outbox.stop() }  // the app may have forgotten to
    try await shelf.clear()
    gone.append((server, ever))
    (told, lay, ever) = ([], [], [])
    server = WildServer(dice.next())
    outbox = await Self.box(shelf, server, most)
    try await isSure()
  }

  /// Some or all of what was asked for a while ago.
  mutating func arrive(all: Bool) async {
    for page in all ? pages : Array(pages.dropLast()) {
      do { try await shelf.arrived(page) } catch { break }  // too late, or the disk is full
    }
    pages = []
  }

  mutating func ends() async throws {
    // Everything can be read again, and all is well but for what the server falls over: that is named, with what waits
    // behind it.
    await shelf.breaks(false)
    await server.tames()
    try await restarts { file in
      let folder = file.deletingLastPathComponent()
      for name in try FileManager.default.contentsOfDirectory(atPath: folder.path)
      where name.contains(".newer") {
        var data = try Data(contentsOf: folder.appendingPathComponent(name))
        data[Shelf.mark.count - 1] = 1
        try data.write(to: folder.appendingPathComponent(name))
      }
    }
    #expect(await shelf.aside.isEmpty, "seed \(seed)")
    let (now, box, there) = (shelf, outbox, server)
    let settled = await eventually {
      let waiting = Set(await now.now.waiting.map(\.id))
      let state = await box.state
      let held = Set(state.held.flatMap { [$0.id] + $0.behind })
      let poison = await there.poison
      return waiting == held && Set(state.held.map(\.id)).isSubset(of: poison)
    }
    let (left, state) = (await shelf.now.waiting.map(\.id), await outbox.state)
    #expect(settled, "seed \(seed): \(left) \(state)")
    try await check()
    await server.heals()
    #expect(
      await eventually { await now.now.waiting.isEmpty }, "seed \(seed): it is tried for ever")
    try await check()

    // Away for a while, and then it falls over the oldest alone: the others have their turn, with no new beginning.
    await server.goesDown()
    for n in 100..<104 {
      let change = Change(
        id: "\(n)", kind: "k", body: .null, touches: [.init("t", "x\(n)", ["n": 1])],
        at: Date(timeIntervalSince1970: 0))
      try await shelf.did(change)
      told.append(change)
      ever.insert(change.id)
    }
    await presses()
    #expect(await eventually { await box.state.held.count == 4 }, "seed \(seed)")
    await server.isBack(but: "100")
    #expect(
      await eventually { await now.now.waiting.map(\.id) == ["100"] },
      "seed \(seed): one that is aside holds up the others")
    await server.heals()
    #expect(await eventually { await now.now.waiting.isEmpty }, "seed \(seed)")
    try await check()

    // And one more pull shows what the server has.
    pages = await server.pages(since: shelf.now.marks["seq"]?.int, asked: shelf.asks())
    await arrive(all: true)
    #expect(await shelf.now.rows("t") == server.rows, "seed \(seed)")
    #expect(await server.hasty == 0, "seed \(seed): asked without its pause")
    #expect(await server.forged == 0, "seed \(seed): one id for two things")
    for (server, theirs) in gone {
      #expect(await Set(server.seen.keys).isSubset(of: theirs), "seed \(seed): somebody else's")
    }
    await outbox.stop()
    await outbox.ended()
  }

  func check() async throws {
    let (waiting, refused) = (await shelf.now.waiting, await shelf.now.refused.map(\.change))
    let applied = await server.applied
    for change in told {
      let places = [applied, waiting, refused].map { $0.contains(change) }
      // (done, with an answer that nobody heard, one may wait behind an older one that lay aside)
      let isUnheard = places == [true, true, false] && !lay.isEmpty
      #expect(
        isUnheard || places.filter { $0 }.count == 1, "seed \(seed): \(change.id) is \(places)")
    }
    for row in Set(told.flatMap { $0.touches.map(\.row) }) {
      let order = applied.filter { it in
        !lay.contains(it.id) && it.touches.contains { $0.row == row }
      }.compactMap { Int($0.id) }
      #expect(order == order.sorted(), "seed \(seed): \(row) was done as \(order)")
    }
  }
}
