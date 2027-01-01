import Foundation
import Wire

/// Something the dashboard is asked for: where it is, and which names of the live line stand for it.
public struct Ask<Answer: Decodable & Sendable>: Hashable, Sendable {
  public let path: String
  public let query: [String: String]
  /// A name that ends in `:` stands for all that begin so.
  let names: [String]
  var limit: Duration?
  /// What is long is not written down.
  var isKept = true

  init(_ path: String, _ query: [String: String] = [:], _ names: String...) {
    self.path = path
    self.query = query.filter { !$0.value.isEmpty }
    self.names = names
  }
  /// What it is kept by.
  public var key: String {
    query.isEmpty
      ? path
      : path + "?"
        + query.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: "&")
  }
  func concerns(_ told: [String]) -> Bool {
    told.contains { one in
      one == "all" || names.contains { $0.hasSuffix(":") ? one.hasPrefix($0) : one == $0 }
    }
  }
}

func way(_ parts: String...) -> String {
  parts.flatMap { $0.split(separator: "/") }.map { Address.part(String($0)) }.joined(
    separator: "/")
}

extension Ask where Answer == Home {
  public static var home: Self {
    .init("home", [:], "pull:", "run:", "repo:", "github", "first", "iphone", "machines")
  }
}
extension Ask where Answer == [Pull] {
  public static var pulls: Self { .init("pulls", [:], "pull:") }
}
extension Ask where Answer == PastPulls {
  public static func past(repo: String = "", most: Int = 100) -> Self {
    .init("pulls/past", ["repo": repo, "most": "\(most)"], "pull:")
  }
}
extension Ask where Answer == PullPage {
  public static func pull(_ repo: String, _ number: Int) -> Self {
    .init(way("pulls", repo, "\(number)"), [:], "pull:\(repo)#\(number)")
  }
}
extension Ask where Answer == [File] {
  public static func files(_ repo: String, _ number: Int) -> Self {
    .init(way("pulls", repo, "\(number)", "files"), [:], "pull:\(repo)#\(number)")
  }
}
extension Ask where Answer == PullPhone {
  public static func pullPhone(_ repo: String, _ number: Int) -> Self {
    .init(way("pulls", repo, "\(number)", "iphone"), [:], "iphone", "pull:\(repo)#\(number)")
  }
}
extension Ask where Answer == Runs {
  /// `state`: passed, failed, running, standards, cancelled, or none of them.
  public static func runs(repo: String = "", state: String = "", most: Int = 100) -> Self {
    .init(
      "runs", ["repo": repo, "state": state, "most": "\(most)"],
      repo.isEmpty ? "run:" : "run:\(repo)/")
  }
}
extension Ask where Answer == Detail {
  public static func run(_ repo: String, _ id: Int) -> Self {
    .init(way("runs", repo, "\(id)"), [:], "run:\(repo)/\(id)")
  }
}
extension Ask where Answer == [Tests] {
  public static func live(_ repo: String, _ id: Int) -> Self {
    .init(way("runs", repo, "\(id)", "live"), [:], "live:\(repo)/\(id)", "run:\(repo)/\(id)")
  }
}
extension Ask where Answer == Log {
  public static func log(_ repo: String, _ id: Int, job: Int) -> Self {
    var it = Self(way("runs", repo, "\(id)", "jobs", "\(job)", "log"), [:], "run:\(repo)/\(id)")
    it.limit = .seconds(90)
    it.isKept = false
    return it
  }
}
extension Ask where Answer == TestPage {
  /// `order`: `slow`, or none.
  public static func tests(
    repo: String = "", find: String = "", order: String = "", most: Int = 100
  ) -> Self {
    .init(
      "tests", ["repo": repo, "find": find, "order": order, "most": "\(most)"], "run:", "repo:")
  }
}
extension Ask where Answer == TestLine {
  /// `test`: `suite::id`.
  public static func test(_ repo: String, _ test: String) -> Self {
    .init(way("tests", repo), ["test": test], "run:\(repo)/", "repo:\(repo)")
  }
}
extension Ask where Answer == Numbers {
  /// `days`: 7, 30 or 84. A day begins at this iPhone's midnight.
  public static func metrics(repo: String = "", days: Int = 30, zone: TimeZone = .current) -> Self {
    .init(
      "metrics", ["repo": repo, "days": "\(days)", "zone": "\(zone.secondsFromGMT() / 60)"],
      repo.isEmpty ? "run:" : "run:\(repo)/")
  }
}
extension Ask where Answer == [Repo] {
  public static var repos: Self { .init("repos", [:], "repo:") }
}
extension Ask where Answer == Phones {
  public static var phones: Self { .init("iphone", [:], "iphone") }
}
extension Ask where Answer == Room {
  public static var machines: Self { .init("machines", [:], "machines", "mac") }
}
extension Ask where Answer == MachinePage {
  public static func machine(_ repo: String, _ run: Int) -> Self {
    .init(way("machines", repo, "\(run)"), [:], "machines", "mac")
  }
}
extension Ask where Answer == Printed {
  public static func output(_ repo: String, _ run: Int, _ number: Int) -> Self {
    var it = Self(way("machines", repo, "\(run)", "commands", "\(number)"), [:], "machines", "mac")
    it.isKept = false
    return it
  }
}
extension Ask where Answer == MacPage {
  public static var mac: Self { .init("mac", [:], "mac") }
}
extension Ask where Answer == MacLog {
  /// The first page where both are left out, and it alone is live. `MacHistory` goes from page to page.
  public static func macLog(repo: String = "", from: Int? = nil, until: String? = nil) -> Self {
    let query = [
      "repo": repo, "most": "10", "from": from.map { "\($0)" } ?? "",
      "until": until ?? "",
    ]
    return from == nil ? .init("mac/log", query, "mac") : .init("mac/log", query)
  }
}
extension Ask where Answer == Standing {
  public static var standards: Self { .init("standards", [:], "standards", "repo:", "run:") }
}
extension Ask where Answer == Prefs {
  public static var settings: Self { .init("settings", [:], "settings") }
}
extension Ask where Answer == Hooks {
  public static var hooks: Self { .init("settings/hooks", [:], "github") }
}
extension Ask where Answer == [Source] {
  public static var sources: Self { .init("sources", [:], "machines") }
}
extension Ask where Answer == Standard {
  public static var standard: Self { .init("standard", [:], "standard", "repo:") }
}
extension Ask where Answer == [Entry] {
  public static var audit: Self { .init("audit", [:], "log") }
}
extension Ask where Answer == Session {
  /// How many digits the dashboard's passcode has.
  public static var session: Self { .init("session", [:], "settings") }
}
extension Ask where Answer == ServerInstance {
  public static var instance: Self { .init("instance") }
}
extension Ask where Answer == Notices {
  public static func notices(after: Int = 0) -> Self {
    .init("notices", after > 0 ? ["after": "\(after)"] : [:], "notice")
  }
}
