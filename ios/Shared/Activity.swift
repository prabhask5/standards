import ActivityKit
import Foundation

/// A run that is followed after standards is left: a release, one of main, one that was chosen. The server writes the same
/// words; its name must match to the letter.
nonisolated struct StandardsActivityAttributes: ActivityAttributes, Sendable {
  struct ContentState: Codable, Hashable, Sendable {
    var state: String
    var title: String
    var text: String
    /// 0 to 1, or nil where nobody knows.
    var done: Double?
    /// Seconds since 1970.
    var startedAt: Int?
    var endsAt: Int?
    /// Grows with each that is sent.
    var version: Int?

    enum CodingKeys: String, CodingKey {
      case state, title, text, done, version
      case startedAt = "started_at"
      case endsAt = "ends_at"
    }
    var isOver: Bool { ["passed", "failed", "standards", "cancelled", "ended"].contains(state) }
  }
  /// `run`.
  var what: String
  /// `run:<owner>/<name>/<id>`
  var about: String
  /// The page of it.
  var url: String
}
