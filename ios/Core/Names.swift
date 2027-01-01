import Foundation

// What a list needs of its rows, and what several pages ask of one.

extension Pull: Identifiable {
  public var id: String { "\(repo)#\(number)" }
  /// *harbor #41*.
  public var name: String { "\(Say.short(repo)) #\(number)" }
  public var isReady: Bool { merge == "ready" }
  /// It lacks only what the owner can decide, with the passcode.
  public var mayBeMergedUnreviewed: Bool { merge == "review" || merge == "finding" }
}
extension Repo: Identifiable {
  public var id: String { name }
  public var isWatched: Bool { pipeline != "none" }
}
extension Need: Identifiable { public var id: String { "\(kind) \(link) \(title)" } }
extension Issue: Identifiable { public var id: String { url } }
extension File: Identifiable { public var id: String { filename } }
extension Said: Identifiable { public var id: String { "\(url) \(at.timeIntervalSince1970)" } }
extension Machine: Identifiable { public var id: String { "\(repo)/\(run)" } }
extension Command: Identifiable { public var id: Int { number } }
extension MacCommand: Identifiable { public var id: String { "\(repo)/\(session)/\(number)" } }
extension MacPhoneShown: Identifiable {
  public var id: String { "\(repo)/\(run)" }
  /// Asked for every 700 ms while it is seen (`Dashboard.data`).
  public var picture: String { "/api/v1/mac/phones/" + way(repo, "\(run)") + "/picture" }
}
extension MacLogged: Identifiable {
  public var id: String {
    command?.id ?? waits?.id ?? "\(at.timeIntervalSince1970) \(event?.text ?? "")"
  }
}
extension Source: Identifiable { public var id: String { name } }
extension AppPreview: Identifiable { public var id: Int { pull } }
extension AppVersion: Identifiable { public var id: String { version } }
extension Entry: Identifiable {
  public var id: String { "\(at.timeIntervalSince1970) \(action) \(target)" }
}
extension Commit: Identifiable { public var id: String { sha } }
extension HeldTo: Identifiable { public var id: String { name } }
extension Mark: Identifiable { public var id: Int { run } }
extension Tests: Identifiable { public var id: String { "\(job) \(suite)" } }
extension Suite: Identifiable { public var id: String { name } }
extension Asked: Identifiable { public var id: String { name } }

extension Run {
  /// It goes on: its times grow by the iPhone's clock.
  public var isGoing: Bool { state == "running" || state == "queued" }
}
extension Detail {
  public var isGoing: Bool { state == "running" || state == "queued" }
}
extension Failure { public var test: String { "\(suite)::\(id ?? name)" } }
