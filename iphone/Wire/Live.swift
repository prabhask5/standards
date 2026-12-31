import Foundation

#if canImport(FoundationNetworking)
  import FoundationNetworking
#endif

/// The one stream that keeps the app current (`GET /api/v1/live`), held for as long as the app is looked at.
///
///     for await word in await live.words() { … }
///
/// It connects again by itself: after 1 second, then 2, 4 and so on up to 30, at once when `now()` is called.
public actor Live {
  public struct Rules: Sendable {
    public var silence = Duration.seconds(45)
    public var first = Duration.seconds(1)
    public var longest = Duration.seconds(30)
    /// The app may be out of sight for this long before the stream is let go.
    public var outOfSight = Duration.seconds(30)
    /// A stream that ends sooner than this counts as one that failed, or a server that hangs up at once would be
    /// asked every second for ever.
    public var steady = Duration.seconds(5)
    /// While there is no stream the app is told to look by itself this often: 2 s for an app that keeps things, 30 s
    /// for one that runs things.
    public var lookWithout: Duration
    /// And this often in any case.
    public var lookAnyway = Duration.seconds(30)

    public init(lookWithout: Duration) { self.lookWithout = lookWithout }

    func pause(after failures: Int) -> Duration {
      min(first * (1 << min(max(failures - 1, 0), 16)), longest)
    }
  }

  public enum Word: Equatable, Sendable {
    case connecting
    /// The server listens: read once what is shown, or ask for what is newer.
    case ready(Data)
    case change(Data)
    /// An event of the app's own (moi has none today, and may).
    case other(ServerEvent)
    /// Time to look without being told.
    case look
    /// It broke off, and is tried again after this long.
    case lost(Trouble, again: Duration)
    /// The token is no good any more. Nothing is tried again.
    case signedOut
    /// Let go because nobody looks.
    case resting
  }

  private let connection: Connection
  private let rules: Rules
  /// Adds what the server needs to go on where it was (DevRex: `after`).
  private let goingOn: @Sendable (_ lastID: String?) -> [String: String]
  private let clock = ContinuousClock()

  private var tap: AsyncStream<Word>.Continuation?
  private var running: Task<Void, Never>?
  private var looking: Task<Void, Never>?
  private var leaving: Task<Void, Never>?
  private var pausing: Task<Void, any Error>?
  private var isOpen = false
  private var heard = ContinuousClock.now
  private var lastID: String?
  private var round = 0
  private var listener = 0
  /// The server said to wait, and until when: nobody hurries it, also not by a new beginning, and the app is not told
  /// to look.
  private var told: (why: Trouble, until: ContinuousClock.Instant)?
  private var isOver = false

  public init(
    _ connection: Connection, rules: Rules,
    goingOn: @escaping @Sendable (_ lastID: String?) -> [String: String] = { _ in [:] }
  ) {
    self.connection = connection
    self.rules = rules
    self.goingOn = goingOn
  }

  /// Begins, and says everything until `stop()`. One listener: whoever asks again takes its place.
  public func words() -> AsyncStream<Word> {
    end()
    tap?.finish()
    let (stream, new) = AsyncStream<Word>.makeStream()
    tap = new
    listener += 1
    // (whoever reads may just go away, as a view's task does: then nobody holds the stream)
    new.onTermination = { [weak self, listener] _ in Task { await self?.leaves(listener) } }
    isOver = false
    begin()
    return stream
  }

  /// The signal is back, the app was opened, or somebody pressed *Try now*. It does not hurry one that is connecting,
  /// nor a server that said how long to wait.
  public func now() { pausing?.cancel() }

  /// Whether the app is in front. Out of sight the stream is kept for a moment; back, it goes on or begins anew.
  public func sight(_ inFront: Bool) {
    leaving?.cancel()
    leaving = nil
    if inFront {
      if running == nil { begin() } else { now() }
    } else if running != nil {
      leaving = Task { [rules] in
        try? await Task.sleep(for: rules.outOfSight)
        if !Task.isCancelled { self.rest() }
      }
    }
  }

  public func stop() {
    end()
    leaving?.cancel()
    leaving = nil
    tap?.finish()
    tap = nil
  }

  private func leaves(_ one: Int) { if one == listener { stop() } }

  // MARK: How it goes

  private func say(_ word: Word) { tap?.yield(word) }

  private func begin() {
    guard running == nil, tap != nil, !isOver else { return }
    round += 1
    let mine = round
    running = Task { await self.goOn(mine) }
    looking = Task { await self.lookNowAndThen(mine) }
  }

  private func end() {
    round += 1  // whatever still comes of the old one is nobody's
    running?.cancel()
    looking?.cancel()
    pausing?.cancel()
    running = nil
    looking = nil
    isOpen = false
  }

  private func rest() {
    guard running != nil else { return }
    end()
    say(.resting)
  }

  private func goOn(_ mine: Int) async {
    var failures = 0
    while round == mine {
      if let (why, until) = told {
        let left = until - clock.now
        if left > .zero {
          say(.lost(why, again: left))
          while round == mine, clock.now < until { try? await clock.sleep(until: until) }
          continue
        }
        told = nil
      }
      say(.connecting)
      let began = clock.now
      let why: Trouble
      do {
        why = try await listen(mine)
      } catch {
        why = Connection.trouble(of: error, changes: false)
      }
      guard round == mine else { return }
      let was = isOpen
      isOpen = false
      if why == .signedOut {
        isOver = true
        end()
        return say(.signedOut)
      }
      failures = was && clock.now - began >= rules.steady ? 1 : failures + 1
      let pause = rules.pause(after: failures)
      if case .wait(let seconds, _) = why {
        told = (why, clock.now + max(pause, .seconds(seconds)))
        continue
      }
      let nap = Self.nap(pause)
      pausing = nap
      say(.lost(why, again: pause))
      _ = await nap.result
      if round == mine { pausing = nil }
    }
  }

  private nonisolated static func nap(_ time: Duration) -> Task<Void, any Error> {
    Task { try await Task.sleep(for: time) }
  }

  /// One stream, to its end; what ended it.
  private func listen(_ mine: Int) async throws -> Trouble {
    var asked = connection.request("GET", "live", goingOn(lastID))
    asked.setValue("text/event-stream", forHTTPHeaderField: "Accept")
    let (transport, request) = (connection.transport, asked)
    let pouring = try await within(connection.limits.read) { try await transport.pour(request) }
    let head = pouring.head
    guard head.status == 200 else {
      let body = try await within(connection.limits.read) {
        var body = Data()
        for try await piece in pouring.pieces {
          body.append(piece)
          if body.count > 65_536 { break }
        }
        return body
      }
      return .of(status: head.status, headers: head.headers, body: body, now: Date())
    }
    guard head.headers["content-type"]?.lowercased().hasPrefix("text/event-stream") == true else {
      return .gate
    }
    heard = clock.now
    return try await withThrowingTaskGroup(of: Trouble.self) { group in
      defer { group.cancelAll() }
      group.addTask {
        var parser = EventParser()
        for try await piece in pouring.pieces {
          await self.hear(try parser.take(piece), mine)
        }
        return .notAnswering
      }
      group.addTask { try await self.silent() }
      return try await group.next() ?? .notAnswering
    }
  }

  private func hear(_ events: [ServerEvent], _ mine: Int) {
    guard round == mine else { return }
    heard = clock.now
    for event in events {
      if let id = event.id { lastID = id }
      switch event.name {
      case "ready":
        isOpen = true
        say(.ready(event.data))
      case "change": say(.change(event.data))
      default: say(.other(event))
      }
    }
  }

  /// Comes back once there was no byte for 45 seconds.
  private func silent() async throws -> Trouble {
    while true {
      let until = heard + rules.silence
      if clock.now >= until { return .notAnswering }
      try await clock.sleep(until: until)
    }
  }

  private func lookNowAndThen(_ mine: Int) async {
    var last = clock.now
    while round == mine {
      try? await Task.sleep(for: min(rules.lookWithout, rules.lookAnyway))
      guard !Task.isCancelled, round == mine else { return }
      guard clock.now - last >= (isOpen ? rules.lookAnyway : rules.lookWithout) else { continue }
      last = clock.now
      if told == nil { say(.look) }
    }
  }
}
