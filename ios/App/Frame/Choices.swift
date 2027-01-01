import Foundation
import Observation

/// What is chosen on this iPhone, and kept on it alone.
@MainActor @Observable
final class Choices {
  @ObservationIgnored private let kept: UserDefaults?

  /// `kept` nil: nothing is written down, for the steps of a test.
  init(in kept: UserDefaults? = .standard) {
    self.kept = kept
    rings = kept?.bool(forKey: "rings") ?? false
    activities = kept?.object(forKey: "activities") as? Bool ?? true
    wasOffered = kept?.bool(forKey: "face.offered") ?? false
    whose = kept?.integer(forKey: "whose") ?? 0
  }

  var rings: Bool { didSet { kept?.set(rings, forKey: "rings") } }
  /// *In the Dynamic Island*.
  var activities: Bool { didSet { kept?.set(activities, forKey: "activities") } }
  /// *Use Face ID?* was asked once.
  var wasOffered: Bool { didSet { kept?.set(wasOffered, forKey: "face.offered") } }
  /// Whose pull requests are shown: all, people's and agents', dependency updates.
  var whose: Int { didSet { kept?.set(whose, forKey: "whose") } }

  var sound = Feel.sound { didSet { Feel.sound = sound } }
  var haptics = Feel.haptics { didSet { Feel.haptics = haptics } }

  func forgets() { rings = false }
}
