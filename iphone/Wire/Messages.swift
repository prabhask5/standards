import Foundation
import Observation

/// One line of messages, one at a time: the next waits. An app has two of them, what one did (above the tab bar) and
/// what arrives (out of the Dynamic Island).
@MainActor @Observable
public final class Messages {
  public struct Button: Sendable {
    public let label: String
    public let run: @MainActor @Sendable () async -> Void

    public init(_ label: String, run: @escaping @MainActor @Sendable () async -> Void) {
      self.label = label
      self.run = run
    }
  }

  public struct Message: Sendable, Identifiable {
    public enum Stay: Equatable, Sendable {
      case seconds(Double)
      /// Until it is done or put away.
      case untilDone
    }
    /// Another one with the same key takes its place, there or in the line: "signal", say.
    public let key: String
    public let text: String
    public let about: String?
    public let button: Button?
    public let stay: Stay
    public var id: String { key }

    /// Something was done.
    public static func done(_ text: String, key: String = UUID().uuidString) -> Message {
      Message(key: key, text: text, about: nil, button: nil, stay: .seconds(4))
    }
    /// Something was done that can be undone.
    public static func undo(
      _ text: String, key: String = UUID().uuidString, label: String = "Undo",
      run: @escaping @MainActor @Sendable () async -> Void
    ) -> Message {
      Message(key: key, text: text, about: nil, button: Button(label, run: run), stay: .seconds(6))
    }
    /// Something is to be done, or goes on.
    public static func stays(
      _ text: String, about: String? = nil, key: String, button: Button? = nil
    )
      -> Message
    { Message(key: key, text: text, about: about, button: button, stay: .untilDone) }
    /// It says something, and goes.
    public static func says(_ text: String, about: String? = nil, key: String) -> Message {
      Message(key: key, text: text, about: about, button: nil, stay: .seconds(4))
    }
  }

  public private(set) var shown: Message?
  /// When it goes, for the thin line: nil while it stays, is held, or its button is at work.
  public private(set) var goesAt: ContinuousClock.Instant?
  /// Its button is at work.
  public private(set) var isWorking = false
  public var waits: Int { line.count }

  private var line: [Message] = []
  private var left: Duration?
  private var holds = 0
  private var timer: Task<Void, Never>?
  /// Seconds are this long: shorter in a test.
  private let second: Duration

  public init(second: Duration = .seconds(1)) { self.second = second }

  public func say(_ message: Message) {
    if shown?.key == message.key, !isWorking {
      show(message)
    } else if let at = line.firstIndex(where: { $0.key == message.key }) {
      line[at] = message
    } else if shown == nil {
      show(message)
    } else {
      line.append(message)
    }
  }

  /// It is over: the signal is back, say.
  public func take(back key: String) {
    line.removeAll { $0.key == key }
    if shown?.key == key, !isWorking { goOn() }
  }

  /// Swiped away, or its time is over.
  public func putAway() { if !isWorking { goOn() } }

  /// A finger is on it, or a menu lies over it: its time stands still. As many `letGo` as `hold`.
  public func hold() {
    holds += 1
    guard holds == 1, let goesAt else { return }
    left = max(goesAt - .now, .zero)
    self.goesAt = nil
    timer?.cancel()
  }
  public func letGo() {
    holds = max(holds - 1, 0)
    if holds == 0, !isWorking { run() }
  }

  /// Its button, once: it stays until that is done.
  public func pressButton() {
    guard let button = shown?.button, !isWorking else { return }
    isWorking = true
    timer?.cancel()
    goesAt = nil
    Task {
      await button.run()
      isWorking = false
      goOn()
    }
  }

  private func show(_ message: Message) {
    shown = message
    if case .seconds(let time) = message.stay { left = second * time } else { left = nil }
    run()
  }

  private func run() {
    timer?.cancel()
    goesAt = nil
    guard let left, holds == 0 else { return }
    let end = ContinuousClock.now + left
    goesAt = end
    timer = Task {
      try? await Task.sleep(until: end, clock: .continuous)
      if !Task.isCancelled { goOn() }
    }
  }

  private func goOn() {
    timer?.cancel()
    goesAt = nil
    left = nil
    shown = nil
    if !line.isEmpty { show(line.removeFirst()) }
  }
}
