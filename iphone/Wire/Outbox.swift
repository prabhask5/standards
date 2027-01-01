import Foundation

/// Sends what waits on the shelf, in order, for as long as there is something.
///
/// Without signal everything waits as it is. Where the server is there and takes nothing, one change may be what cannot
/// go through: it is found by sending fewer at once, steps aside, and the others go on. It is never dropped: `state`
/// names it, and it is tried again and again. While nothing at all is taken there is one pause for all of them, that
/// grows.
///
/// `Shelf.outbox` makes one, for who is signed in then. `stop()` it before `Shelf.clear()`, which ends it for good.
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
    /// The shelf was cleared: this one sends nothing any more.
    case ended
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

  /// It is time to pull. What it is given is for its `Arrival`s, in place of `Shelf.asks()`: of who was signed in when
  /// the outbox was made, so that a pull of theirs never reaches whoever comes after.
  public typealias Drained = @Sendable (_ asked: Arrival.Asked) async -> Void

  private struct Hard {
    var since = Date()
    var tries = 0
    var last = Trouble.notUnderstood
    var next = ContinuousClock.now
  }

  private let shelf: Shelf
  private let life: UUID
  private let most: Int
  private let first: Duration
  private let longest: Duration
  private let send: Send
  private let drained: Drained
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
  private var isEnded = false
  /// The server said how long to wait: nothing shortens that, also not a new beginning.
  private var told: (why: Trouble, until: ContinuousClock.Instant)?
  /// What became of some, that could not be written down yet. They are not sent again for that.
  private var unwritten: [(id: String, answer: Answer)] = []
  /// Something was taken since the last pull.
  private var took = false

  /// How many go at once now: fewer while it is looked for which one cannot.
  private var size: Int
  /// More than this did not go through, until nothing waits.
  private var fits: Int
  /// In a row, whoever they were for: how long the next pause is.
  private var failures = 0
  /// How much speaks for it that one of these cannot go through: 2 for an answer that takes nothing, 1 for none.
  private var doubt = 0
  private var tries = 0
  private var aside: [String: Hard] = [:]
  /// The last request was for one that is aside: now it is the turn of the others, or it would hold them up after all.
  private var wasAside = false

  init(
    _ shelf: Shelf, _ life: UUID, _ most: Int, _ first: Duration, _ longest: Duration,
    _ send: @escaping Send, _ drained: @escaping Drained
  ) {
    self.shelf = shelf
    self.life = life
    self.most = max(most, 1)
    self.size = max(most, 1)
    self.fits = max(most, 1)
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
    guard !isEnded, state.doing != .signedOut else { return }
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
    if let pulling {
      pulling.cancel()
      took = true  // (it is asked for again)
    }
  }

  /// The shelf was cleared.
  func ends() {
    isEnded = true
    stop()
    state = State(doing: .ended)
    unwritten = []
    aside = [:]
  }

  /// For a test: once nothing of it runs any more.
  func ended() async {
    while let running { await running.value }
  }

  /// For a test: once it pulls no more.
  func pulls() async {
    while let pulling { await pulling.value }
  }

  // MARK: How it goes

  private func goOn() async {
    while !Task.isCancelled, await step() {}
    running = nil
    if isEnded { state = State(doing: .ended) }
    if isEnded || state.doing == .signedOut { return }
    state.doing = .resting
    // (stopped, and asked to go on before this one had ended)
    if again, !isStopped { running = Task { await self.goOn() } }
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
    guard let (some, wakes) = await next() else {
      ends()
      return false
    }
    if some.isEmpty {
      (size, fits, doubt) = (most, most, 0)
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
    wasAside = aside[some[0].id] != nil
    let why: Trouble
    do {
      let answers = try await send(some)
      // Up to the first it says nothing of: the order of what follows would be lost.
      unwritten = some.prefix { answers[$0.id] != nil }.map { ($0.id, answers[$0.id] ?? .taken) }
      if !unwritten.isEmpty {
        if isEnded { return false }
        went(unwritten)
        return true
      }
      why = .notUnderstood
    } catch {
      why = error as? Trouble ?? .unanswered
    }
    if Task.isCancelled || isEnded { return false }
    if why == .signedOut {
      state.doing = .signedOut
      return false
    }
    if case .refused(let no) = why, !why.isPassing {
      if some.count > 1 {
        size = 1  // one of them is not to be, and which one shows when each goes by itself
      } else {
        unwritten = [(some[0].id, .refused(no))]
        went(unwritten)
      }
      return true
    }
    failed(some, why)
    await pause(why)
    return true
  }

  /// Something got its answer: all is well again.
  private func went(_ these: [(id: String, answer: Answer)]) {
    failures = 0
    if !wasAside {
      (doubt, tries) = (0, 0)
      size = min(size * 2, fits)
    }
    for (id, answer) in these {
      // (it was the one: the others can go as before)
      if case .refused = answer { (size, fits) = (most, most) }
      if aside.removeValue(forKey: id) != nil {
        // What it could not take, it takes now: so it may be with the others that are aside.
        for other in aside.keys { aside[other]?.next = clock.now }
      }
    }
  }

  /// Nothing was taken. When enough speaks for it that it is one of these, half of them go, then one by one; one that
  /// goes on like this alone steps aside.
  private func failed(_ some: [Change], _ why: Trouble) {
    let speaks =
      switch why {
      case .noSignal, .notAnswering, .notKept, .signedOut: 0  // it says nothing of any change
      case .wait(_, let no): no.status == 429 ? 0 : 1
      case .unanswered: 1  // it may be what the server falls over, or takes too long for
      case .gate, .notUnderstood, .refused: 2
      }
    guard speaks > 0 else { return }
    if wasAside {  // and nothing of the others, among whom another one may be looked for
      stepsAside(some[0].id, why, tries: 1)
      return
    }
    doubt += speaks
    tries += 1
    if some.count > 1 {
      if size < most, doubt >= 2 {
        (size, fits, doubt, tries) = (1, max(some.count / 2, 1), 0, 0)
      } else if doubt >= 4 {
        (size, doubt, tries) = (max(some.count / 2, 1), 0, 0)
      }
      return
    }
    guard doubt >= 4 else { return }
    stepsAside(some[0].id, why, tries: tries)
    (size, fits, doubt, tries) = (most, most, 0, 0)
  }

  private func stepsAside(_ id: String, _ why: Trouble, tries: Int) {
    var hard = aside[id] ?? Hard()
    hard.tries += tries
    hard.last = why
    hard.next = clock.now + pause(after: hard.tries)
    aside[id] = hard
  }

  /// What can go now, in order, and when to look again. A change behind one that is aside waits for it where both are
  /// about the same row. Nil once the shelf is another's.
  private func next() async -> ([Change], ContinuousClock.Instant?)? {
    guard let waiting = await shelf.waiting(in: life), !isEnded else { return nil }
    aside = aside.filter { id, _ in waiting.contains { $0.id == id } }
    var some: [Change] = []
    var held: [Held] = []
    var blocked: [[String]: Int] = [:]  // a row: which of `held` it waits for
    var due: (change: Change, next: ContinuousClock.Instant)?
    for change in waiting {
      let rows = change.touches.map { [$0.table, $0.row] }
      let before = rows.compactMap { blocked[$0] }.min()
      if let hard = aside[change.id] {
        // (also one that itself waits for another: it is still the one that did not go through)
        held.append(Held(id: change.id, since: hard.since, tries: hard.tries, last: hard.last))
        for row in rows where blocked[row] == nil { blocked[row] = held.count - 1 }
        // The one that waits longest: the pause may be as long as a turn, and the first would be due again each time.
        if before == nil, hard.next <= clock.now, due.map({ hard.next < $0.next }) ?? true {
          due = (change, hard.next)
        }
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
      return ([due.change], nil)
    }
    return (some, some.isEmpty ? aside.values.map(\.next).min() : nil)
  }

  private func pull() {
    took = false
    guard pulling == nil else {
      pullsAgain = true
      return
    }
    pulling = Task { [drained, shelf, life] in
      if let asked = await shelf.asks(in: life), !Task.isCancelled { await drained(asked) }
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
        try await shelf.settle(id, answer, in: life)
      } catch {
        return false
      }
      if !unwritten.isEmpty { unwritten.removeFirst() }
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
