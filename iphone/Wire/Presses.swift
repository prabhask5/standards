import Foundation
import Observation

/// Whatever is pressed is done once, and says that it is at work where it was pressed.
///
///     Button("Restart") { presses.press("restart:photos") { await … } }
///     …showing presses.shows("restart:photos")
@MainActor @Observable
public final class Presses {
  /// Under this nobody sees a wait, and a sign of it would only flicker.
  private let before: Duration
  /// A sign that came stays at least this long, for the same reason.
  private let least: Duration

  private var working: Set<String> = []
  private var shown: Set<String> = []

  public init(showsAfter: Duration = .milliseconds(120), atLeast: Duration = .milliseconds(400)) {
    before = showsAfter
    least = atLeast
  }

  /// It is at work: a second press does nothing.
  public func isBusy(_ key: String) -> Bool { working.contains(key) }
  /// The app's motif moves in it.
  public func shows(_ key: String) -> Bool { shown.contains(key) }

  /// False when the same is at work already, and nothing was begun.
  @discardableResult
  public func press(_ key: String, _ work: @escaping @MainActor () async -> Void) -> Bool {
    guard working.insert(key).inserted else { return false }
    Task {
      var since: ContinuousClock.Instant?
      let sign = Task {
        try? await Task.sleep(for: before)
        guard !Task.isCancelled else { return }
        since = .now
        shown.insert(key)
      }
      await work()
      sign.cancel()
      if let since { try? await Task.sleep(until: since + least, clock: .continuous) }
      shown.remove(key)
      working.remove(key)
    }
    return true
  }
}

/// For what has just come under the finger: for 350 ms the second press of a thumb that pressed twice does nothing.
public struct JustCame: Sendable {
  private let at: ContinuousClock.Instant

  public init(at: ContinuousClock.Instant = .now) { self.at = at }

  public func takes(_ now: ContinuousClock.Instant = .now) -> Bool {
    now - at >= .milliseconds(350)
  }
}
