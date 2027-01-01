import AppIntents
import Core
import Foundation
import Standards

/// What a control, a widget, an activity or a shortcut asks for. What opens a page is the app's; a merge and a pause go
/// straight to the dashboard, with the phone unlocked, and never past the app's own lock.
@MainActor enum Ways {
  static var opens: (@MainActor (String) -> Void)?
  nonisolated static func url(_ path: String) -> URL? { URL(string: "standards://open" + path) }

  /// Kept beside the account, so that what is not the app knows of the lock: nothing is done from outside while there is
  /// one. It is opened first.
  nonisolated static var isLocked: Bool { Standards.shared.data(for: "lock") != nil }
}

nonisolated struct WontDo: Error, CustomLocalizedStringResourceConvertible {
  let words: String
  var localizedStringResource: LocalizedStringResource { "\(words)" }
}

/// Opens the app at a page.
struct OpenPage: AppIntent {
  static let title: LocalizedStringResource = "Open standards"
  static let openAppWhenRun = true
  @Parameter(title: "Page", default: "/") var path: String
  init() {}
  init(_ path: String) { self.path = path }
  @MainActor func perform() async throws -> some IntentResult {
    Ways.opens?(path)
    return .result()
  }
}

/// *Merge*, on a widget: that commit, and no newer one.
struct MergeIt: AppIntent {
  static let title: LocalizedStringResource = "Merge"
  static let isDiscoverable = false
  static let authenticationPolicy = IntentAuthenticationPolicy.requiresAuthentication
  @Parameter(title: "Repository") var repo: String
  @Parameter(title: "Number") var number: Int
  @Parameter(title: "Commit") var commit: String
  init() { (repo, number, commit) = ("", 0, "") }
  init(_ repo: String, _ number: Int, _ commit: String) {
    (self.repo, self.number, self.commit) = (repo, number, commit)
  }
  func perform() async throws -> some IntentResult {
    guard !Ways.isLocked else { throw WontDo(words: "standards is locked. Open it to merge.") }
    if let why = await Glance.merge(
      repo: repo, number: number, commit: commit, in: Standards.shared)
    {
      throw WontDo(words: why)
    }
    return .result()
  }
}
