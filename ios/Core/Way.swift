import Foundation
import Wire

/// A place in the app. Its addresses are the web app's, so a link, a notification, a widget and `standards://` all lead
/// by the same words.
public enum Way: Hashable, Sendable {
  case home, pulls, runs, tests, metrics, repos, apps, machines, standards
  case pull(repo: String, number: Int)
  case run(repo: String, id: Int)
  case test(repo: String, test: String)
  case repo(String)
  case person(String)
  case machine(repo: String, run: Int, command: Int?)
  /// `devices`, `notifications`, … or none for the list.
  case settings(String?)

  /// `/pulls/alex/harbor/41`, `https://ci.example.com/pulls/alex/harbor/41` (whose it is, is not looked at),
  /// `standards://pulls/alex/harbor/41`. Nil for what the app does not know.
  public init?(_ address: String) {
    guard let parts = URLComponents(string: address) else { return nil }
    var path = parts.path.split(separator: "/").map(String.init)
    if let scheme = parts.scheme?.lowercased() {
      if scheme == "standards" {
        if let first = parts.host, !first.isEmpty { path.insert(first, at: 0) }
      } else if scheme != "https" {
        return nil
      }
    }
    let query = Dictionary(
      (parts.queryItems ?? []).map { ($0.name, $0.value ?? "") }, uniquingKeysWith: { $1 })
    let repo = path.count > 2 ? "\(path[1])/\(path[2])" : ""
    switch (path.first, path.count) {
    case (nil, _): self = .home
    case ("pulls", 1), ("pulls", 2): self = .pulls
    case ("runs", 1): self = .runs
    case ("tests", 1): self = .tests
    case ("metrics", 1): self = .metrics
    case ("repos", 1): self = .repos
    case ("apps", 1), ("iphone", 1): self = .apps
    case ("machines", 1), ("machines", 2), ("mac", _): self = .machines
    case ("standards", _): self = .standards
    case ("settings", _): self = .settings(path.count > 1 ? path[1] : nil)
    case ("apps", 3) where path[1] == "people": self = .person(path[2])
    case ("repos", 3): self = .repo(repo)
    case ("tests", 3):
      guard let test = query["test"], !test.isEmpty else { return nil }
      self = .test(repo: repo, test: test)
    case ("pulls", 4...):
      guard let number = Int(path[3]) else { return nil }
      self = .pull(repo: repo, number: number)
    case ("runs", 4...):
      guard let id = Int(path[3]) else { return nil }
      self = .run(repo: repo, id: id)
    case ("machines", 4...):
      guard let run = Int(path[3]) else { return nil }
      self = .machine(repo: repo, run: run, command: query["command"].flatMap { Int($0) })
    default: return nil
    }
  }

  /// A page of GitHub's that the app has too, of a repository that is watched: a pull request, a run.
  public init?(github url: URL, of repos: Set<String>) {
    guard url.scheme?.lowercased() == "https", url.host()?.lowercased() == "github.com" else {
      return nil
    }
    let path = url.path().split(separator: "/").map(String.init)
    guard path.count >= 4, repos.contains("\(path[0])/\(path[1])") else { return nil }
    let repo = "\(path[0])/\(path[1])"
    if path[2] == "pull", path.count == 4, let number = Int(path[3]) {
      self = .pull(repo: repo, number: number)
    } else if path[2] == "actions", path.count >= 5, path[3] == "runs", let id = Int(path[4]) {
      self = .run(repo: repo, id: id)
    } else {
      return nil
    }
  }

  /// As it is written: for a widget's link, and for a page that is found again at the next start.
  public var path: String {
    switch self {
    case .home: "/"
    case .pulls: "/pulls"
    case .runs: "/runs"
    case .tests: "/tests"
    case .metrics: "/metrics"
    case .repos: "/repos"
    case .apps: "/apps"
    case .machines: "/machines"
    case .standards: "/standards"
    case .pull(let repo, let number): "/" + way("pulls", repo, "\(number)")
    case .run(let repo, let id): "/" + way("runs", repo, "\(id)")
    case .test(let repo, let test): "/" + way("tests", repo) + "?test=" + Address.part(test)
    case .repo(let repo): "/" + way("repos", repo)
    case .person(let id): "/" + way("apps/people", id)
    case .machine(let repo, let run, let command):
      "/" + way("machines", repo, "\(run)") + (command.map { "?command=\($0)" } ?? "")
    case .settings(let page): "/settings" + (page.map { "/" + Address.part($0) } ?? "")
    }
  }

  /// A piece of a title or a text: words, or `#41` and `alex/harbor#41` with where it leads.
  public struct Piece: Hashable, Sendable {
    public let text: String
    public let way: Way?
  }
  /// `known`: the numbers of `repo` that are pull requests here (`PullPage.pulls`, `Detail.pulls`), or nil where
  /// nobody said. Another repository's has to be one of `repos`.
  public static func pieces(
    of text: String, in repo: String, known: [Int]? = nil, repos: Set<String> = []
  ) -> [Piece] {
    var out: [Piece] = []
    var from = text.startIndex
    for match in text.matches(of: #/(?<repo>[\w.\-]+/[\w.\-]+)?#(?<number>[0-9]{1,9})(?![\w\-])/#) {
      guard let number = Int(match.number), number > 0 else { continue }
      if match.range.lowerBound > text.startIndex {
        // (`&#41;`, `v1.2#3` and the end of an address are none)
        let before = text[text.index(before: match.range.lowerBound)]
        if before.isLetter || before.isNumber || "/&#._-".contains(before) { continue }
      }
      let its = match.output.repo.map(String.init)
      if let its, its != repo, !repos.contains(its) { continue }
      if its == nil || its == repo, let known, !known.contains(number) { continue }
      if from < match.range.lowerBound {
        out.append(Piece(text: String(text[from..<match.range.lowerBound]), way: nil))
      }
      out.append(
        Piece(text: String(text[match.range]), way: .pull(repo: its ?? repo, number: number)))
      from = match.range.upperBound
    }
    if from < text.endIndex { out.append(Piece(text: String(text[from...]), way: nil)) }
    return out
  }
}
