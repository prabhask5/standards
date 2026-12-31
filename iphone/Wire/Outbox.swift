import Foundation

/// Sends what waits on the shelf, in order, for as long as there is something.
public actor Outbox {
  public enum Answer: Equatable, Sendable {
    case taken
    case refused(Trouble.Refusal)
  }
  public enum State: Equatable, Sendable {
    case resting
    case sending
    /// It could not be sent, and is tried again after this long.
    case pausing(Trouble, Duration)
    /// The token is no good any more. Everything is kept.
    case signedOut
  }
  /// Sends some, and says of each by its id what became of it. One it says nothing of is sent again. What it throws is
  /// about all of them: a `Trouble`, as `Connection` has them.
  public typealias Send = @Sendable ([Change]) async throws -> [String: Answer]

  private let shelf: Shelf
  private let most: Int
  private let first: Duration
  private let longest: Duration
  private let send: Send
  private let drained: @Sendable () async -> Void

  public private(set) var state = State.resting
  private var running: Task<Void, Never>?
  private var pausing: Task<Void, any Error>?
  /// Something was put on the shelf while the last look at it was already over.
  private var again = false
  private var isStopped = false
  /// The server said how long to wait: nothing shortens that.
  private var isTold = false
  /// What became of some, that could not be written down yet. They are not sent again for that.
  private var unwritten: [(id: String, answer: Answer)] = []

  /// `most` go at once: 100 for Feed and Cascade, 1 for a server that takes each by itself. `drained` is called when
  /// something was taken and nothing waits: it is time to pull.
  public init(
    _ shelf: Shelf, most: Int, first: Duration = .seconds(1), longest: Duration = .seconds(30),
    send: @escaping Send, drained: @escaping @Sendable () async -> Void = {}
  ) {
    self.shelf = shelf
    self.most = most
    self.first = first
    self.longest = longest
    self.send = send
    self.drained = drained
  }

  /// Something was done, the signal is back, or the app was opened: send now, without waiting for the pause to end, but
  /// where the server itself said how long.
  public func now() {
    guard state != .signedOut else { return }
    isStopped = false
    again = true
    if !isTold { pausing?.cancel() }
    if running == nil { running = Task { await self.goOn() } }
  }

  /// There is a new token.
  public func signedIn() {
    if state == .signedOut { state = .resting }
    now()
  }

  public func stop() {
    isStopped = true
    again = false
    running?.cancel()
    pausing?.cancel()
  }

  private func goOn() async {
    defer {
      running = nil
      isTold = false
      if state != .signedOut {
        state = .resting
        // (stopped, and asked to go on before this one had ended)
        if again, !isStopped { running = Task { await self.goOn() } }
      }
    }
    var failures = 0
    var alone = false  // one of them is not to be, and which one shows when each goes by itself
    var took = false
    while !Task.isCancelled {
      again = false
      if !unwritten.isEmpty {
        guard await write() else {
          failures += 1
          await pause(.notKept, after: failures)
          continue
        }
        took = true
      }
      let some = Array(await shelf.now.waiting.prefix(alone ? 1 : most))
      if some.isEmpty {
        if again { continue }
        if took {
          took = false
          await drained()
          if again { continue }
        }
        return
      }
      state = .sending
      var why: Trouble?
      do {
        let answers = try await send(some)
        unwritten = some.compactMap { change in answers[change.id].map { (change.id, $0) } }
        alone = false
        if unwritten.isEmpty { why = .notUnderstood }
      } catch {
        why = error as? Trouble ?? .unanswered
      }
      if Task.isCancelled { return }
      guard let why else {
        failures = 0
        continue
      }
      if why == .signedOut {
        state = .signedOut
        return
      }
      if case .refused(let no) = why, !why.isPassing {
        if some.count > 1 {
          alone = true
        } else {
          unwritten = [(some[0].id, .refused(no))]
          alone = false
        }
        continue
      }
      failures += 1
      await pause(why, after: failures)
    }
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

  private func pause(_ why: Trouble, after failures: Int) async {
    var pause = min(first * (1 << min(failures - 1, 16)), longest)
    if case .wait(let seconds, _) = why {
      pause = max(pause, .seconds(seconds))
      isTold = true
    }
    let nap = Self.nap(pause)
    pausing = nap
    state = .pausing(why, pause)
    _ = await nap.result
    pausing = nil
    isTold = false
  }

  private nonisolated static func nap(_ time: Duration) -> Task<Void, any Error> {
    Task { try await Task.sleep(for: time) }
  }
}
