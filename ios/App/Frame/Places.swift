import Foundation

/// Where one can be. The addresses are the web app's, in notifications, widgets and links.
enum Place: Hashable {
  case home, pulls, runs, tests
  case metrics, repos, apps, machines, standards, settings
  case pull(String, Int)
  case run(String, Int)
  /// One suite of a run, by the name of its job.
  case suite(String, Int, String)
  case log(String, Int, job: Int, name: String)
  case test(String, String)
  case repo(String)
  case share, addPhone
  case person(String)
  case newMachine, mac
  case machine(String, Int, command: Int?)
  case setting(Setting)
  case agent(String)
  case source(String)
  case missing(String)

  enum Setting: String, CaseIterable {
    case connection, notifications, lock, code, passkeys, devices, tokens, agents, github
    case repositories, machines, mac, merging, log, about
  }

  /// The four places of the bar, and those behind *More*, in their order.
  static let tabs: [Place] = [.home, .pulls, .runs, .tests]
  static let more: [Place] = [.metrics, .repos, .apps, .machines, .standards, .settings]
  static let roots = tabs + more

  init(path: String) {
    let cut = path.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)
    let p = (cut.first ?? "").split(separator: "/").map {
      String($0).removingPercentEncoding ?? String($0)
    }
    let asked = Self.asked(cut.count > 1 ? String(cut[1]) : "")
    let repo = p.count > 2 ? "\(p[1])/\(p[2])" : ""
    switch (p.first, p.count) {
    case (nil, _): self = .home
    case ("pulls", 4): self = Int(p[3]).map { .pull(repo, $0) } ?? .missing(path)
    case ("runs", 4): self = Int(p[3]).map { .run(repo, $0) } ?? .missing(path)
    case ("runs", 5): self = Int(p[3]).map { .suite(repo, $0, p[4]) } ?? .missing(path)
    case ("tests", 3): self = asked["test"].map { .test(repo, $0) } ?? .tests
    case ("repos", 3): self = .repo(repo)
    case ("apps", 2) where p[1] == "share": self = .share
    case ("apps", 2) where p[1] == "add": self = .addPhone
    case ("apps", 2): self = .person(p[1])
    case ("apps", 3) where p[1] == "people": self = .person(p[2])
    case ("machines", 2) where p[1] == "new": self = .newMachine
    case ("machines", 4):
      self =
        Int(p[3]).map { .machine(repo, $0, command: asked["command"].flatMap(Int.init)) }
        ?? .missing(path)
    case ("mac", 1), ("machines", 2): self = .mac
    case ("settings", 3) where p[1] == "agents": self = .agent(p[2])
    case ("settings", 3) where p[1] == "machines": self = .source(p[2])
    case ("settings", 2): self = Setting(rawValue: p[1]).map(Place.setting) ?? .missing(path)
    case (let one?, 1): self = Self.roots.first { $0.path == "/" + one } ?? .missing(path)
    default: self = .missing(path)
    }
  }

  private static func asked(_ query: String) -> [String: String] {
    var all: [String: String] = [:]
    for pair in query.split(separator: "&") {
      let two = pair.split(separator: "=", maxSplits: 1).map(String.init)
      if two.count == 2 { all[two[0]] = two[1].removingPercentEncoding }
    }
    return all
  }

  /// Its address, for a link and for Safari. What only the app has as a page leads to the one around it.
  var path: String {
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
    case .settings: "/settings"
    case .pull(let repo, let n): "/pulls/\(repo)/\(n)"
    case .run(let repo, let n), .log(let repo, let n, _, _): "/runs/\(repo)/\(n)"
    case .suite(let repo, let n, let job): "/runs/\(repo)/\(n)/\(Self.safe(job))"
    case .test(let repo, let id): "/tests/\(repo)?test=\(Self.safe(id))"
    case .repo(let name): "/repos/\(name)"
    case .share: "/apps/share"
    case .addPhone: "/apps/add"
    case .person(let id): "/apps/people/\(Self.safe(id))"
    case .newMachine: "/machines/new"
    case .mac: "/machines/mac"
    case .machine(let repo, let n, let command):
      "/machines/\(repo)/\(n)" + (command.map { "?command=\($0)" } ?? "")
    case .setting(let one): "/settings/\(one.rawValue)"
    case .agent(let id): "/settings/agents/\(Self.safe(id))"
    case .source(let name): "/settings/machines/\(Self.safe(name))"
    case .missing(let path): path
    }
  }
  private static func safe(_ text: String) -> String {
    text.addingPercentEncoding(
      withAllowedCharacters: .alphanumerics.union(.init(charactersIn: "-_.")))
      ?? text
  }

  /// Which of the places it belongs to.
  var root: Place {
    switch self {
    case .pull: .pulls
    case .run, .suite, .log: .runs
    case .test: .tests
    case .repo: .repos
    case .share, .addPhone, .person: .apps
    case .newMachine, .mac, .machine: .machines
    case .setting, .agent, .source: .settings
    case .missing: .home
    default: self
    }
  }

  /// Where *back* leads when it was opened from outside.
  var parent: Place {
    switch self {
    case .suite(let repo, let n, _), .log(let repo, let n, _, _): .run(repo, n)
    case .agent: .setting(.agents)
    case .source: .setting(.machines)
    default: root
    }
  }

  var name: String {
    switch self {
    case .home: "Home"
    case .pulls: "PRs"
    case .runs: "Runs"
    case .tests: "Tests"
    case .metrics: "Metrics"
    case .repos: "Repositories"
    case .apps: "iPhone apps"
    case .machines: "Machines"
    case .standards: "Standards"
    case .settings: "Settings"
    default: "the page before"
    }
  }
}

/// For a test, which sees Core's `Place`, too.
typealias Where = Place

/// `alex/atlas` is `atlas` wherever it is clear whose it is.
func short(_ repo: String) -> String {
  repo.split(separator: "/").last.map(String.init) ?? repo
}
