import Foundation
import Synchronization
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
  private(set) var ids: Set<String> = []
  private(set) var refused: Set<String> = []
  /// It falls over these, always.
  private(set) var poison: Set<String> = []
  var isWild = true
  /// A request came sooner after one that failed than the pause is.
  private(set) var hasty = 0
  private var notBefore = ContinuousClock.now
  private let pause: Duration

  init(_ seed: UInt64, pause: Duration) {
    dice = Dice(state: seed)
    self.pause = pause
  }

  func tames() { isWild = false }
  func heals() { poison = [] }
  /// Somebody presses, or it begins anew: what comes meanwhile may come at once.
  private var isNudged = false
  func nudges() { isNudged = true }
  private var isExcused = false
  func excuses() { isExcused = true }
  func nudged() {
    isNudged = false
    notBefore = .now
  }

  private func apply(_ change: Change) {
    if ids.insert(change.id).inserted { applied.append(change) }
  }
  private func fails(_ why: Trouble) -> Trouble {
    notBefore = .now + pause
    return why
  }

  func take(_ some: [Change]) throws -> [String: Outbox.Answer] {
    if ContinuousClock.now < notBefore, !isNudged, !isExcused { hasty += 1 }
    if isWild, dice.chance(4), let one = some.randomElement(using: &dice), !ids.contains(one.id),
      !refused.contains(one.id),
      poison.count < 2
    {
      poison.insert(one.id)
    }
    if some.contains(where: { poison.contains($0.id) }) {
      throw fails(.refused(.init(status: 500, code: "internal", message: "")))
    }
    let mood = isWild ? Mood.allCases.randomElement(using: &dice) ?? .good : .good
    var out: [String: Outbox.Answer] = [:]
    switch mood {
    case .good:
      for change in some where !refused.contains(change.id) {
        apply(change)
        out[change.id] = .taken
      }
      for change in some where refused.contains(change.id) {
        out[change.id] = .refused(.init(status: 409, code: "no", message: ""))
      }
    case .partly:  // it stops somewhere
      for change in some.prefix(Int.random(in: 0...some.count, using: &dice)) {
        if refused.contains(change.id) {
          out[change.id] = .refused(.init(status: 409, code: "no", message: ""))
        } else {
          apply(change)
          out[change.id] = .taken
        }
      }
      if out.isEmpty { _ = fails(.notUnderstood) }
    case .refuses:
      if some.count == 1, ids.contains(some[0].id) { return [some[0].id: .taken] }
      guard some.count == 1 else {
        throw Trouble.refused(.init(status: 400, code: "bad", message: ""))
      }
      refused.insert(some[0].id)
      return [some[0].id: .refused(.init(status: 409, code: "no", message: ""))]
    case .proxy: throw fails(dice.chance(50) ? .gate : .notUnderstood)
    case .lost:  // it did some, and nobody heard
      for change in some.prefix(Int.random(in: 0...some.count, using: &dice))
      where !refused.contains(change.id) { apply(change) }
      throw fails(.unanswered)
    case .away: throw fails(.noSignal)
    case .busy: throw fails(.wait(seconds: 0.001, .init(status: 429, code: "", message: "")))
    }
    return out
  }
}

/// Whatever happens, in whatever order: what was written is done once, or named as waiting or refused; what is about one
/// row is done in its order; and nothing is asked in a loop without a pause. `CHAOS=5000` tries that many.
@Suite struct ChaosTests {
  static let count = Int(ProcessInfo.processInfo.environment["CHAOS"] ?? "") ?? 100
  static let pause = Duration.milliseconds(2)

  @Test(.timeLimit(.minutes(20))) func nothingIsLostWhateverHappens() async throws {
    for batch in stride(from: 0, to: Self.count, by: 10) {
      try await withThrowingTaskGroup(of: Void.self) { group in
        for n in batch..<min(batch + 10, Self.count) {
          group.addTask { try await Self.one(UInt64(n) &* 7919 &+ 1) }
        }
        try await group.waitForAll()
      }
    }
  }

  static func box(_ shelf: Shelf, _ server: WildServer, _ most: Int) -> Outbox {
    Outbox(shelf, most: most, first: pause, longest: .milliseconds(6)) { try await server.take($0) }
  }

  static func one(_ seed: UInt64) async throws {
    var dice = Dice(state: seed)
    let server = WildServer(seed ^ 0xFFFF, pause: pause)
    let most = [1, 3, 100].randomElement(using: &dice) ?? 1
    var file = folder().appendingPathComponent("s")
    var shelf = try Shelf.open(at: file)
    var outbox = box(shelf, server, most)
    /// What the owner was told is kept, in order, since the last `clear`.
    var told: [Change] = []
    var before: Set<String> = []
    /// Up to here the file is what somebody was told.
    var sure = try Data(contentsOf: file).count

    for step in 0..<Int.random(in: 10...40, using: &dice) {
      switch Int.random(in: 0..<100, using: &dice) {
      case 0..<50:
        let rows = (0...(dice.chance(25) ? 1 : 0)).map { _ in
          "r\(Int.random(in: 0..<4, using: &dice))"
        }
        let change = Change(
          id: "\(step)", kind: "k", body: .int(Int64(step)),
          touches: Set(rows).sorted().map { .init("t", $0, ["n": .int(Int64(step))]) },
          at: Date(timeIntervalSince1970: 0))
        do {
          try await shelf.did(change)
          told.append(change)
          sure = try Data(contentsOf: file).count
        } catch is CocoaError {}  // the disk is full: the owner is told
        await server.nudges()
        await outbox.now()
        await server.nudged()
      case 50..<58:  // the app is ended, at any byte of what was not sure yet
        await outbox.stop()
        await outbox.ended()
        await server.nudged()
        let whole = try Data(contentsOf: file).count
        file = try restarted(file, cut: Int.random(in: min(sure, whole)...whole, using: &dice))
        if dice.chance(50) {  // in the middle of a record
          let half = Shelf.framed(Data(#"{"taken":"0"}"#.utf8)).prefix(
            Int.random(in: 1..<20, using: &dice))
          try (Data(contentsOf: file) + half).write(to: file)
        }
        shelf = try Shelf.open(at: file)
        outbox = box(shelf, server, most)
        sure = try Data(contentsOf: file).count
        await server.nudges()
        await outbox.now()
        await server.nudged()
      case 58..<64:
        await outbox.stop()
        // (one that was called off on its way is no failure, and what is asked for next may come at once)
        if dice.chance(50) { await outbox.ended() } else { await server.excuses() }
      case 64..<74:
        await server.nudges()
        await outbox.now()
        await server.nudged()
      case 74..<78:
        let other = try Shelf.open(at: file)
        #expect(other === shelf)
      case 78..<80:
        await outbox.stop()
        await outbox.ended()
        try await shelf.clear()
        before.formUnion(told.map(\.id))
        told = []
        sure = try Data(contentsOf: file).count
        outbox = box(shelf, server, most)
      case 80..<86: await shelf.breaks(dice.chance(40))
      case 86..<90:
        if let id = await shelf.now.refused.randomElement(using: &dice)?.change.id,
          (try? await shelf.seen(refused: id)) != nil
        {
          told.removeAll { $0.id == id }
          before.insert(id)
        }
      default: try await Task.sleep(for: .milliseconds(Int.random(in: 0...3, using: &dice)))
      }
    }

    // At the end all is well but for those the server falls over: they, and what waits behind them, are named.
    await shelf.breaks(false)
    await server.tames()
    await server.nudges()
    await outbox.now()
    await server.nudged()
    let (now, box) = (shelf, outbox)
    let settled = await eventually {
      let waiting = Set(await now.now.waiting.map(\.id))
      let state = await box.state
      let poison = await server.poison
      let held = Set(state.held.flatMap { [$0.id] + $0.behind })
      return waiting == held && Set(state.held.map(\.id)).isSubset(of: poison)
    }
    let (left, state) = (await now.now.waiting.map(\.id), await box.state)
    #expect(settled, "seed \(seed): \(left) \(state)")
    try await check(told, before, shelf, server, seed)
    await server.heals()
    #expect(
      await eventually { await now.now.waiting.isEmpty }, "seed \(seed): it is tried for ever")
    try await check(told, before, shelf, server, seed)
    #expect(await server.hasty == 0, "seed \(seed): asked without a pause")
    await outbox.stop()
  }

  static func check(
    _ told: [Change], _ before: Set<String>, _ shelf: Shelf, _ server: WildServer, _ seed: UInt64
  ) async throws {
    let (waiting, refused) = (await shelf.now.waiting, await shelf.now.refused.map(\.change.id))
    let applied = await server.applied
    for change in told {
      let places = [
        applied.contains { $0.id == change.id }, waiting.contains { $0.id == change.id },
        refused.contains(change.id),
      ]
      #expect(places.filter { $0 }.count == 1, "seed \(seed): \(change.id) is \(places)")
    }
    for row in Set(told.flatMap { $0.touches.map(\.row) }) {
      let about = applied.filter { it in
        !before.contains(it.id) && it.touches.contains { $0.row == row }
      }
      let order = about.compactMap { Int($0.id) }
      #expect(order == order.sorted(), "seed \(seed): \(row) was done as \(order)")
    }
  }
}
