import Foundation

/// Whether the server is reached, of what the stream says and whether the iPhone has signal; and what to say of it. One
/// failure alone is not told: a deployment or a change from Wi-Fi to mobile is over in a second.
public struct Reach: Equatable, Sendable {
  public enum State: Equatable, Sendable { case unknown, fine, noSignal, notAnswering, signedOut }
  public enum News: Equatable, Sendable { case noSignal, notAnswering, back, signedOut }

  public private(set) var state = State.unknown
  /// Since when what is shown is old.
  public private(set) var since: Date?
  private var failures = 0

  public init() {}

  public mutating func signal(_ has: Bool, now: Date) -> News? {
    guard state != .signedOut else { return nil }
    if !has { return turn(.noSignal, now) }
    if state == .noSignal { state = .unknown }  // the stream says the rest
    failures = 0
    return nil
  }

  public mutating func heard(_ word: Live.Word, now: Date) -> News? {
    switch word {
    case .ready:
      failures = 0
      let was = since != nil
      state = .fine
      since = nil
      return was ? .back : nil
    case .lost(let why, _):
      guard state != .noSignal else { return nil }
      if why == .noSignal { return turn(.noSignal, now) }
      failures += 1
      return failures >= 2 ? turn(.notAnswering, now) : nil
    case .signedOut:
      state = .signedOut
      return .signedOut
    case .connecting, .change, .other, .look, .resting: return nil
    }
  }

  private mutating func turn(_ to: State, _ now: Date) -> News? {
    guard state != to else { return nil }
    state = to
    since = since ?? now
    return to == .noSignal ? .noSignal : .notAnswering
  }
}
