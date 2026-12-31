import Foundation

/// Sends what waits on the shelf, in order, for as long as there is something.
///
/// Without signal or an answer everything waits as it is. Where answers come that take nothing, one change may be what
/// cannot go through: it is found by sending fewer at once, steps aside, and the others go on. It is never dropped:
/// `state` names it, and it is tried again and again.
public actor Outbox {
  public enum Answer: Equatable, Sendable {
    case taken
    case refused(Trouble.Refusal)
  }
  public enum Doing: Equatable, Sendable {
    /// There is nothing to send, or only what is aside.
    case resting
    case sending
    /// It could not be sent, and is tried again after this long.
    case pausing(Trouble, Duration)
    /// The token is no good any more. Everything is kept.
    case signedOut
  }
  /// A change that is kept and not taken yet, though the server is there.
  public struct Held: Equatable, Sendable, Identifiable {
    public let id: String
    /// The first time it did not go through, since the app was started.
    public let since: Date
    public let tries: Int
    public let last: Trouble
    /// Later changes that wait for it, because they are about the same rows.
    public var behind: [String] = []
  }
  public struct State: Equatable, Sendable {
    public var doing = Doing.resting
    public var held: [Held] = []
  }
  /// Sends some, and says of each by its id what became of it. **A server that leaves one out has stopped there**: it is
  /// sent again with all that follow it. What this throws is about all of them: a `Trouble`, as `Connection` has them.
  public typealias Send = @Sendable ([Change]) async throws -> [String: Answer]

  private struct Hard {
    var since = Date()
    var tries = 0
    var last = Trouble.notUnderstood
    var next = ContinuousClock.now
  }

  private let shelf: Shelf
  private let most: Int
  private let first: Duration
  private let longest: Duration
  private let send: Send
  private let drained: @Sendable () async -> Void
  private let clock = ContinuousClock()

  public private(set) var state = State() {
    didSet { if state != oldValue { for tap in listeners.values { tap.yield(state) } } }
  }
  private var listeners: [Int: AsyncStream<State>.Continuation] = [:]
  private var count = 0

  private var running: Task<Void, Never>?
  private var pausing: Task<Void, any Error>?
  private var pulling: Task<Void, Never>?
  private var pullsAgain = false
  /// Something was put on the shelf while the last look at it was already over.
  private var again = false
  private var isStopped = false
  /// The server said how long to wait: nothing shortens that, also not a new beginning.
  private var told: (why: Trouble, until: ContinuousClock.Instant)?
  /// What became of some, that could not be written down yet. They are not sent again for that.
  private var unwritten: [(id: String, answer: Answer)] = []
  /// Something was taken since the last pull.
  private var took = false

  /// How many go at once now: fewer while it is looked for which one cannot.
  private var size: Int
  /// In a row, whatever they were: how long the next pause is.
  private var failures = 0
  /// In a row, of the same changes, with an answer.
  private var answered = 0
  private var aside: [String: Hard] = [:]
  /// The last request was for one that is aside: now it is the turn of the others, or it would hold them up after all.
  private var wasAside = false

  /// `most` go at once: 100 for Feed and Cascade, 1 for a server that takes each by itself. `drained` is called when
  /// something was taken and nothing more can be sent now: it is time to pull. Sending goes on while it runs, and it is
  /// called once more after it where there was more.
  public init(
    _ shelf: Shelf, most: Int, first: Duration = .seconds(1), longest: Duration = .seconds(30),
    send: @escaping Send, drained: @escaping @Sendable () async -> Void = {}
  ) {
    self.shelf = shelf
    self.most = max(most, 1)
    self.size = max(most, 1)
    self.first = first
    self.longest = longest
    self.send = send
    self.drained = drained
  }

  /// The state now, and each time it is another.
  public func states() -> AsyncStream<State> {
    let (stream, tap) = AsyncStream<State>.makeStream(bufferingPolicy: .bufferingNewest(1))
    count += 1
    let mine = count
    listeners[mine] = tap
    tap.yield(state)
    tap.onTermination = { [weak self] _ in Task { await self?.leaves(mine) } }
    return stream
  }
  private func leaves(_ one: Int) { listeners[one] = nil }

  /// Something was done, the signal is back, or the app was opened: send now, without waiting for the pause to end, but
  /// where the server itself said how long. What is aside keeps its own time.
  public func now() {
    guard state.doing != .signedOut else { return }
    isStopped = false
    again = true
    pausing?.cancel()
    if running == nil { running = Task { await self.goOn() } }
  }

  /// There is a new token.
  public func signedIn() {
    if state.doing == .signedOut { state.doing = .resting }
    now()
  }

  public func stop() {
    isStopped = true
    again = false
    running?.cancel()
    pausing?.cancel()
  }

  /// For a test: once nothing of it runs any more.
  func ended() async {
    while let running { await running.value }
  }

  // MARK: How it goes

  private func goOn() async {
    while !Task.isCancelled, await step() {}
    running = nil
    if state.doing != .signedOut { state.doing = .resting }
    // (stopped, and asked to go on before this one had ended)
    if again, !isStopped, state.doing != .signedOut { running = Task { await self.goOn() } }
  }

  /// One request at most, and the pause after it where it failed. False when there is nothing left to do.
  private func step() async -> Bool {
    again = false
    if !unwritten.isEmpty {
      guard await write() else {
        await pause(.notKept)
        return true
      }
      took = true
    }
    let (some, wakes) = await next()
    if some.isEmpty {
      size = most
      if again { return true }
      if took { pull() }
      guard let wakes else { return false }
      state.doing = .resting
      await sleep(until: wakes)
      return true
    }
    if let (why, until) = told {
      if clock.now < until {
        state.doing = .pausing(why, until - clock.now)
        await sleep(until: until)
        return true
      }
      told = nil
    }
    state.doing = .sending
    let why: Trouble
    do {
      let answers = try await send(some)
      // Up to the first it says nothing of: the order of what follows would be lost.
      unwritten = some.prefix { answers[$0.id] != nil }.map { ($0.id, answers[$0.id] ?? .taken) }
      if !unwritten.isEmpty {
        for (id, answer) in unwritten {
          if case .refused = answer { size = most }
          aside[id] = nil
        }
        failures = 0
        if !wasAside { answered = 0 }
        return true
      }
      why = .notUnderstood
    } catch {
      why = error as? Trouble ?? .unanswered
    }
    if Task.isCancelled { return false }
    if why == .signedOut {
      state.doing = .signedOut
      return false
    }
    if case .refused(let no) = why, !why.isPassing {
      if some.count > 1 {
        size = 1  // one of them is not to be, and which one shows when each goes by itself
      } else {
        unwritten = [(some[0].id, .refused(no))]
        aside[some[0].id] = nil
        size = most
      }
      return true
    }
    if why.isAnswered { failed(some, why) } else { answered = 0 }
    // (how often one that is aside did not go through says nothing of how long the others wait)
    if wasAside { failures = 0 }
    await pause(why)
    return true
  }

  /// An answer that takes nothing: the second time in a row half of them go, then one by one; one that goes on like this
  /// alone steps aside.
  private func failed(_ some: [Change], _ why: Trouble) {
    if wasAside {  // and nothing of the others, among whom another one may be looked for
      stepsAside(some[0].id, why, tries: 1)
      return
    }
    answered += 1
    if some.count > 1 {
      if size < most {
        size = 1
        answered = 0
      } else if answered >= 2 {
        size = max(some.count / 2, 1)
        answered = 0
      }
      return
    }
    guard answered >= 2 else { return }
    stepsAside(some[0].id, why, tries: answered)
    answered = 0
    size = most
  }

  private func stepsAside(_ id: String, _ why: Trouble, tries: Int) {
    var hard = aside[id] ?? Hard()
    hard.tries += tries
    hard.last = why
    hard.next = clock.now + pause(after: hard.tries)
    aside[id] = hard
  }

  /// What can go now, in order, and when to look again. A change behind one that is aside waits for it where both are
  /// about the same row.
  private func next() async -> ([Change], ContinuousClock.Instant?) {
    let waiting = await shelf.now.waiting
    aside = aside.filter { id, _ in waiting.contains { $0.id == id } }
    var some: [Change] = []
    var held: [Held] = []
    var blocked: [[String]: Int] = [:]  // a row: which of `held` it waits for
    var due: Change?
    for change in waiting {
      let rows = change.touches.map { [$0.table, $0.row] }
      let before = rows.compactMap { blocked[$0] }.min()
      if let hard = aside[change.id] {
        // (also one that itself waits for another: it is still the one that did not go through)
        held.append(Held(id: change.id, since: hard.since, tries: hard.tries, last: hard.last))
        for row in rows where blocked[row] == nil { blocked[row] = held.count - 1 }
        if before == nil, due == nil, hard.next <= clock.now { due = change }
      } else if let before {
        held[before].behind.append(change.id)
        for row in rows where blocked[row] == nil { blocked[row] = before }
      } else if some.count < size {
        some.append(change)
      }
    }
    state.held = held
    // One that is aside goes alone, and after it others.
    if let due, some.isEmpty || !wasAside {
      wasAside = true
      return ([due], nil)
    }
    wasAside = false
    return (some, some.isEmpty ? aside.values.map(\.next).min() : nil)
  }

  private func pull() {
    took = false
    guard pulling == nil else {
      pullsAgain = true
      return
    }
    pulling = Task { [drained] in
      await drained()
      self.pulled()
    }
  }
  private func pulled() {
    pulling = nil
    if pullsAgain, !isStopped { pull() }
    pullsAgain = false
  }

  /// False where the shelf could not: what is left is tried again.
  private func write() async -> Bool {
    while let (id, answer) = unwritten.first {
      do {
        switch answer {
        case .taken: try await shelf.taken(id)
        case .refused(let no): try await shelf.refused(id, no)
        }
      } catch {
        return false
      }
      unwritten.removeFirst()
    }
    return true
  }

  private func pause(after times: Int) -> Duration {
    min(first * (1 << min(max(times - 1, 0), 16)), longest)
  }

  private func pause(_ why: Trouble) async {
    failures += 1
    let time = pause(after: failures)
    if case .wait(let seconds, _) = why {
      told = (why, clock.now + max(time, .seconds(seconds)))
      return  // (it is slept before the next one is sent)
    }
    state.doing = .pausing(why, time)
    await sleep(until: clock.now + time)
  }

  private func sleep(until: ContinuousClock.Instant) async {
    let nap = Self.nap(until: until)
    pausing = nap
    if Task.isCancelled { nap.cancel() }
    _ = await nap.result
    pausing = nil
  }
  private nonisolated static func nap(until: ContinuousClock.Instant) -> Task<Void, any Error> {
    Task { try await Task.sleep(until: until, clock: .continuous) }
  }
}
