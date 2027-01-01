import Core
import Foundation
import Wire

#if canImport(FoundationNetworking)
  import FoundationNetworking
#endif

/// An invented dashboard that does what is asked of it, in the place of the network. It has the contents of the web
/// demo (`Contents`), so every page and state is here with nothing real behind it. Its passcode is 123456.
///
/// The same file is the server of the tests and, in App/Demo inside `#if STEPS`, that of the steps.
actor World: Transport {
  static let passcode = "123456"
  static let token = "st_FAKEvTn6Yw3bLx9RdE5mHs7J"
  static let address = "ci.example.com"

  enum Scene: String, CaseIterable, Sendable {
    case usual
    /// The lists of pull requests and of runs have one of each kind there is.
    case each
    /// Nothing needs the owner.
    case calm
    /// It was set up a moment ago.
    case empty
    /// The first reading of GitHub goes on.
    case first
    /// No GitHub App yet.
    case noGitHub
  }
  /// How it behaves as a server.
  enum Manner: Equatable, Sendable {
    case well
    case noSignal
    /// Nothing is there.
    case gone
    /// It takes what comes and never answers; what is asked for is done all the same.
    case silent
    case slow(Duration)
    /// Something in front of it asks who it is.
    case gate
    /// GitHub did not answer it.
    case fails
  }

  private var kept: [String: JSON] = [:]
  private var texts: [String: Substring] = [:]
  private let by: TimeInterval
  private(set) var manner = Manner.well
  private(set) var asked: [String] = []
  /// The bodies of what was sent, without a passcode.
  private(set) var sent: [String] = []
  private(set) var wrongs = 0
  private var knows = true
  /// It refuses what is pressed with this.
  private var no: (Int, String, String)?
  private var taps: [Int: AsyncThrowingStream<Data, any Error>.Continuation] = [:]
  private var nextTap = 0
  private var next = 9500
  private let scene: Scene
  private(set) var instance: JSON = [
    "name": "standards", "version": "2026.12.31", "api_version": 1, "configured": true,
    "push_key": "FAKE", "proof": ["passcode"],
  ]

  init(_ scene: Scene = .usual, now: Date = Date()) {
    self.scene = scene
    by = now.timeIntervalSince(Moment.read(Contents.at) ?? now)
    for line in Contents.all.split(separator: "\n") {
      guard let tab = line.firstIndex(of: "\t") else { continue }
      texts[String(line[..<tab])] = line[line.index(after: tab)...]
    }
  }

  // MARK: What a test or a step does to it

  func behave(_ manner: Manner) {
    self.manner = manner
    if manner != .well { cut() }
  }
  func cut() {
    for tap in taps.values { tap.finish(throwing: URLError(.networkConnectionLost)) }
    taps = [:]
  }
  func stopToken() {
    knows = false
    for tap in taps.values { tap.finish() }
    taps = [:]
  }
  func refuse(_ status: Int, _ code: String, _ message: String) { no = (status, code, message) }
  func accept() { no = nil }
  /// Another version of the dashboard.
  func deploy(_ version: String) {
    instance[set: "version"] = .text(version)
    cut()
  }
  func older() { instance[set: "proof"] = [] }
  func tell(_ names: String...) {
    let told = JSON.object(["names": .list(names.map(JSON.text))])
    let data =
      Data("event: change\ndata: ".utf8) + (try! JSONEncoder().encode(told)) + Data("\n\n".utf8)
    for tap in taps.values { tap.yield(data) }
  }
  /// Something changes by itself.
  func change(_ key: String, _ names: String..., how: @Sendable (inout JSON) -> Void) {
    edit(key, how)
    for name in names { tell(name) }
  }
  func has(_ key: String) -> JSON { at(key) ?? .null }

  // MARK: As the network

  nonisolated func answer(_ request: URLRequest) async throws -> Reply { try await reply(request) }
  nonisolated func pour(_ request: URLRequest) async throws -> Pouring {
    guard request.url?.path == "/api/v1/live" else {
      let reply = try await reply(request)
      let (pieces, tap) = AsyncThrowingStream<Data, any Error>.makeStream()
      tap.yield(reply.body)
      tap.finish()
      return Pouring(head: Reply(status: reply.status, headers: reply.headers), pieces: pieces)
    }
    return try await line(request)
  }
  private func line(_ request: URLRequest) async throws -> Pouring {
    let (pieces, tap) = AsyncThrowingStream<Data, any Error>.makeStream()
    asked.append("GET live")
    if let no = try await behaves(request) {
      tap.yield(no.body)
      tap.finish()
      return Pouring(head: Reply(status: no.status, headers: no.headers), pieces: pieces)
    }
    nextTap += 1
    let mine = nextTap
    taps[mine] = tap
    tap.onTermination = { [weak self] _ in Task { await self?.leaves(mine) } }
    let version = instance["version"]?.text ?? ""
    tap.yield(Data("event: ready\ndata: {\"version\":\"\(version)\"}\n\n".utf8))
    return Pouring(
      head: Reply(status: 200, headers: ["Content-Type": "text/event-stream"]), pieces: pieces)
  }
  private func leaves(_ one: Int) { taps[one] = nil }

  private func behaves(_ request: URLRequest) async throws -> Reply? {
    switch manner {
    case .well: break
    case .noSignal: throw URLError(.notConnectedToInternet)
    case .gone: throw URLError(.cannotConnectToHost)
    case .silent:
      if request.httpMethod != "GET" { _ = does(request) }
      try await Task.sleep(for: .seconds(600))
    case .slow(let time): try await Task.sleep(for: time)
    case .gate:
      return Reply(
        status: 302,
        headers: ["Location": "https://login.example.com", "Content-Type": "text/html"])
    case .fails:
      return refusal(
        502, "github_down", "GitHub did not answer in time. It is asked again by itself.")
    }
    guard request.url?.path != "/api/v1/instance" else { return nil }
    let token = request.value(forHTTPHeaderField: "Authorization")
    guard knows, token == "Bearer \(Self.token)" else {
      return refusal(401, "signed_out", "Sign in first.")
    }
    return nil
  }
  private func reply(_ request: URLRequest) async throws -> Reply {
    let url = request.url?.absoluteString ?? ""
    let path = url.range(of: "/api/v1/").map { String(url[$0.upperBound...]) } ?? ""
    asked.append("\(request.httpMethod ?? "GET") \(path)")
    if let no = try await behaves(request) { return no }
    return does(request)
  }
  private func refusal(_ status: Int, _ code: String, _ message: String, wait: Int? = nil) -> Reply
  {
    let body: JSON = ["error": ["code": .text(code), "message": .text(message)]]
    var headers = ["Content-Type": "application/json"]
    if let wait { headers["Retry-After"] = "\(wait)" }
    return Reply(status: status, headers: headers, body: try! JSONEncoder().encode(body))
  }

  private struct No: Error {
    let status: Int
    let code: String
    let message: String
    var wait: Int?
    static let gone = No(
      status: 404, code: "not_there", message: "It is not there, or this dashboard may not see it.")
  }
  private func does(_ request: URLRequest) -> Reply {
    guard let url = request.url, let parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
    else { return refusal(404, "not_there", "there is nothing at this address") }
    let path = parts.path.split(separator: "/").dropFirst(2).map(String.init)
    let query = Dictionary(
      (parts.queryItems ?? []).map { ($0.name, $0.value ?? "") }, uniquingKeysWith: { $1 })
    let method = request.httpMethod ?? "GET"
    var body =
      request.httpBody.flatMap { try? JSONDecoder().decode(JSON.self, from: $0) } ?? .object([:])
    do throws(No) {
      if method == "GET" {
        if let picture = picture(path) {
          return Reply(status: 200, headers: ["Content-Type": "image/png"], body: picture)
        }
        let it = try reads(path, query)
        let data = (try? Self.encoder.encode(it)) ?? Data()
        let etag =
          "W/\"\(String(data.reduce(UInt64(5381)) { ($0 &* 33) ^ UInt64($1) }, radix: 36))\""
        if request.value(forHTTPHeaderField: "If-None-Match") == etag {
          return Reply(status: 304, headers: ["ETag": etag])
        }
        return Reply(
          status: 200, headers: ["Content-Type": "application/json", "ETag": etag], body: data)
      }
      if let (status, code, message) = no { throw No(status: status, code: code, message: message) }
      let proof = body["proof"]?["passcode"]?.text
      body[set: "proof"] = nil
      sent.append(
        "\(method) \(path.joined(separator: "/")) \(String(decoding: (try? Self.encoder.encode(body)) ?? Data(), as: UTF8.self))"
      )
      if asks(method, path, body) { try proves(proof) }
      let it = try acts(method, path, body)
      return Reply(
        status: 200, headers: ["Content-Type": "application/json"],
        body: (try? Self.encoder.encode(it)) ?? Data())
    } catch {
      return refusal(error.status, error.code, error.message, wait: error.wait)
    }
  }
  private static let encoder: JSONEncoder = {
    let it = JSONEncoder()
    it.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
    return it
  }()

  // MARK: What a token may do only with the passcode

  private func asks(_ method: String, _ path: [String], _ body: JSON) -> Bool {
    switch path.first {
    case "tokens", "devices", "passkeys", "agents", "passcode", "iphones", "session": true
    case "push": path.last == "read" || path.dropFirst().first != "app"
    case "mac": ["connect", "settings", "allow"].contains(path.last ?? "")
    case "pulls": path.last == "merge-unreviewed"
    case "settings": path.last == "review" && body["on"]?.bool == false
    default: false
    }
  }
  private func proves(_ passcode: String?) throws(No) {
    guard let passcode else {
      throw No(status: 403, code: "needs_proof", message: "That needs the dashboard's passcode.")
    }
    if wrongs >= 5 {
      throw No(status: 429, code: "wait", message: "Too many wrong tries.", wait: 30)
    }
    guard passcode == Self.passcode else {
      wrongs += 1
      if wrongs >= 5 {
        throw No(status: 429, code: "wait", message: "Too many wrong tries.", wait: 30)
      }
      throw No(status: 403, code: "wrong_passcode", message: "Not that one.")
    }
    wrongs = 0
  }

  // MARK: What it has

  private func at(_ key: String) -> JSON? {
    if let it = kept[key] { return it }
    guard let text = texts[key],
      let it = try? JSONDecoder().decode(JSON.self, from: Data(text.utf8))
    else { return nil }
    let new = moved(it)
    kept[key] = new
    return new
  }
  private func edit(_ key: String, _ how: (inout JSON) -> Void) {
    guard var it = at(key) else { return }
    how(&it)
    kept[key] = it
  }
  private func moved(_ it: JSON) -> JSON {
    switch it {
    case .text(let text):
      guard text.utf8.count >= 20, text.utf8.count <= 30, text.hasPrefix("20"),
        let date = Moment.read(text)
      else { return it }
      return .text(Moment.write(date + by))
    case .list(let all): return .list(all.map(moved))
    case .object(let all):
      var new = all.mapValues(moved)
      // (a run in few letters has its time as a number)
      if all["m"] != nil, let t = all["t"]?.int { new["t"] = .int(t + Int64(by)) }
      return .object(new)
    default: return it
    }
  }
  private func now(_ ago: TimeInterval = 0) -> JSON { .text(Moment.write(Date() - ago)) }

  // MARK: Reading

  private func reads(_ path: [String], _ query: [String: String]) throws(No) -> JSON {
    let whole = path.joined(separator: "/")
    let most = query["most"].flatMap(Int.init) ?? 100
    let repo = query["repo"] ?? ""
    func page(_ key: String, _ rows: String, _ keep: (JSON) -> Bool) -> JSON {
      var it = at(key) ?? .object([:])
      let all = (it[rows]?.list ?? []).filter {
        (repo.isEmpty || $0["repo"]?.text == repo) && keep($0)
      }
      let whole = repo.isEmpty && all.count == it[rows]?.list?.count
      if !whole { it[set: "total"] = .int(Int64(all.count)) }
      it[set: rows] = .list(Array(all.prefix(most)))
      return it
    }
    if scene == .noGitHub, whole != "session", whole != "instance", whole != "settings",
      whole != "github"
    {
      throw No(status: 409, code: "no_github", message: "The dashboard has no GitHub App yet.")
    }
    switch whole {
    case "instance": return instance
    case "home": return home()
    case "pulls":
      if scene == .empty || scene == .calm { return [] }
      return at(scene == .each ? "each/pulls" : "pulls") ?? []
    case "pulls/past":
      if scene == .empty { return ["pulls": [], "repos": [], "total": 0] }
      return page("pulls/past?most=100", "pulls") { _ in true }
    case "runs":
      if scene == .empty { return ["runs": [], "total": 0] }
      let state = query["state"] ?? ""
      return page(scene == .each ? "each/runs" : "runs?most=100", "runs") {
        state.isEmpty || $0["state"]?.text == state
      }
    case "tests":
      if scene == .empty { return ["tests": [], "held": 0, "total": 0] }
      let find = (query["find"] ?? "").lowercased()
      var it = page("tests?most=100", "tests") {
        find.isEmpty || $0["name"]?.text?.lowercased().contains(find) == true
          || $0["suite"]?.text?.lowercased().contains(find) == true
      }
      if query["order"] == "slow" {
        func seconds(_ it: JSON) -> Double {
          if case .double(let n)? = it["seconds"] { n } else { Double(it["seconds"]?.int ?? 0) }
        }
        it[set: "tests"] = .list((it["tests"]?.list ?? []).sorted { seconds($0) > seconds($1) })
      }
      return it
    case "metrics":
      var it = at("metrics?days=\(query["days"] ?? "30")") ?? .null
      if scene == .empty { it[set: "runs"] = [] }
      return it
    case "mac/log":
      guard let from = query["from"], !from.isEmpty else {
        return page("mac/log?most=10", "entries") { _ in true }
      }
      guard let it = at("mac/log?from=\(from)&most=10") else { throw .gone }
      return it
    case "repos": return scene == .empty ? [] : at(whole) ?? []
    case "iphone":
      if scene == .empty {
        return ["page": "", "apps": [], "phones": [], "people": [], "used": 0, "most": 100]
      }
      return at(whole) ?? .null
    case "github": return ["action": "https://github.com/settings/apps/new", "manifest": [:]]
    case "notices": return ["last": 0, "notices": []]
    default: break
    }
    if path.first == "tests", let test = query["test"] {
      guard path.count == 3 else { throw .gone }
      let key = "tests/\(path[1])/\(path[2])?test=\(test)"
      if let it = at(key) { return it }
      let row = at("tests?most=100")?["tests"]?.list?.first {
        "\($0["suite"]?.text ?? "")::\($0["id"]?.text ?? "")" == test
      }
      guard let row else { throw .gone }
      return row
    }
    if ["tokens", "devices", "passkeys", "agents", "push"].contains(whole) {
      throw No(status: 403, code: "needs_proof", message: "That needs the dashboard's passcode.")
    }
    guard let it = at(whole) else {
      if path.last == "live" { return [] }
      throw .gone
    }
    return it
  }
  private func home() -> JSON {
    var it = at("home") ?? .null
    switch scene {
    case .calm:
      it[set: "needs"] = []
      it[set: "repos"] = .list(
        (it["repos"]?.list ?? []).map {
          var repo = $0
          if repo["main"]?.text == "failed" { repo[set: "main"] = "passed" }
          return repo
        })
    case .empty:
      for key in ["needs", "going", "repos", "signing", "week"] { it[set: key] = [] }
    case .first:
      for key in ["needs", "going", "signing", "week"] { it[set: key] = [] }
      let names = (it["repos"]?.list ?? []).compactMap { $0["name"] }
      it[set: "first"] = [
        "repos": .list(names.enumerated().map { ["name": $1, "read": .bool($0 == 0)] })
      ]
    case .each: if let all = at("each/needs") { it[set: "needs"] = all }
    case .usual, .noGitHub: break
    }
    return it
  }

  // MARK: Doing

  private static let fine: JSON = ["ok": true]

  private func acts(_ method: String, _ path: [String], _ body: JSON) throws(No) -> JSON {
    let whole = path.joined(separator: "/")
    let repo = path.count > 2 ? "\(path[1])/\(path[2])" : ""
    switch path.first {
    case "pulls" where path.count == 5: return try pulls(repo, path[3], path[4], body)
    case "runs" where path.count == 5: return try run(repo, path[3], path[4])
    case "tests":
      let test = body["test"]?.text
      let held = body["held"]?.bool == true
      let hold: JSON? =
        held ? ["test": .text(test ?? ""), "since": now(), "clean": 0, "needs": 20] : nil
      edit("tests?most=100") { it in
        it[set: "tests"] = .list(
          (it["tests"]?.list ?? []).map { row in
            guard test == nil || "\(row["suite"]?.text ?? "")::\(row["id"]?.text ?? "")" == test
            else {
              return row
            }
            var row = row
            row[set: "held"] = hold
            return row
          })
        it[set: "held"] = .int(Int64(it["tests"]?.list?.count { $0["held"] != nil } ?? 0))
      }
      if let test { edit("tests/\(repo)?test=\(test)") { $0[set: "held"] = hold } }
      tell("repo:\(repo)")
      return Self.fine
    case "repos" where path.count == 4:
      switch path[3] {
      case "release":
        row("repos", "name", repo) {
          $0[set: "releasing"] = true
          $0[set: "release_asked"] = now()
        }
      case "withdraw": row("repos", "name", repo) { $0[set: "release"] = nil }
      default: break
      }
      tell("repo:\(repo)")
      return Self.fine
    case "iphone" where path.count == 3: return try phone(path[1], path[2], body)
    case "iphones":
      if method == "POST" {
        return ["profile": "https://ci.example.com/get/profile/FAKE", "until": now(-600)]
      }
      let id = path.count > 1 ? path[1] : ""
      if method == "DELETE" {
        take("iphone", "phones", id)
      } else {
        inner("iphone", "phones", id) { if let name = body["name"] { $0[set: "name"] = name } }
        if body["this"]?.bool == true { edit("iphone") { $0[set: "this"] = .text(id) } }
      }
      tell("iphone")
      return at("iphone") ?? .null
    case "people": return try people(method, path, body)
    case "machines": return try machines(path, body)
    case "mac": return try mac(method, path, body)
    case "settings":
      let key = ["review": "review", "merge-anyway": "merge_anyway"][path.count > 1 ? path[1] : ""]
      edit("settings") { it in
        if let key {
          it[set: key] = body["on"] ?? false
        } else {
          for (name, value) in body.object ?? [:] { it[set: name] = value }
        }
      }
      tell("settings", "log")
      return at("settings") ?? .null
    case "standard":
      if path.last == "take" { return Self.fine }
      edit("standard") { it in
        if let name = body["repo"]?.text {
          it[set: "repos"] = .list(
            (it["repos"]?.list ?? []).map { one in
              guard one["name"]?.text == name else { return one }
              var one = one
              for key in ["held", "nightly"] { if let to = body[key] { one[set: key] = to } }
              return one
            })
        }
        for key in ["updates", "may_write"] { if let to = body[key] { it[set: key] = to } }
      }
      tell("standard")
      return at("standard") ?? .null
    case "standards":
      let sha = body["commit"]?.text ?? ""
      edit("standards") { it in
        var channel = it["channel"] ?? .null
        channel[set: "commit"] = .text(sha)
        channel[set: "past"] = .list(
          (channel["past"]?.list ?? []).map {
            var one = $0
            one[set: "current"] = .bool(one["sha"]?.text == sha)
            return one
          })
        it[set: "channel"] = channel
      }
      tell("standards")
      return at("standards")?["channel"] ?? .null
    case "sources" where path.count > 1:
      if let key = body["key"]?.text, key.contains(where: \.isWhitespace) {
        throw No(
          status: 400, code: "bad_request",
          message: "That is no key: it has no spaces, and is one line.")
      }
      edit("sources") { it in
        it = .list(
          (it.list ?? []).map { one in
            guard one["name"]?.text == path[1] else { return one }
            var one = one
            if method == "DELETE" {
              one[set: "connected"] = false
              one[set: "ready"] = false
            } else if let on = body["private"] {
              one[set: "private"] = on
            } else {
              one[set: "connected"] = true
              one[set: "ready"] = true
            }
            return one
          })
      }
      tell("machines")
      return at("sources") ?? []
    case "github": return Self.fine
    case "passcode" where path.last == "check": return Self.fine
    case "passcode": return at("session") ?? .null
    case "tokens", "devices", "passkeys", "agents": return try access(method, path, body)
    case "session":
      stopToken()
      return Self.fine
    case "push":
      if whole == "push/app/test" { return ["sent": 1, "failed": 0, "removed": 0, "error": .null] }
      if path.count > 1, path[1] == "app" { return Self.fine }
      if method == "DELETE" { rings.removeAll { $0["id"]?.text == path.last } }
      return ["key": "FAKE", "on": true, "gone": false, "devices": .list(rings)]
    default: throw .gone
    }
  }
  private var rings: [JSON] = [
    ["id": "ring-1", "name": "Chrome on Mac"], ["id": "ring-2", "name": "Safari on iPad"],
  ]

  private func row(_ key: String, _ by: String, _ id: String, _ how: (inout JSON) -> Void) {
    edit(key) { it in it = .list((it.list ?? []).map { Self.changed($0, by, id, how) }) }
  }
  private func inner(_ key: String, _ list: String, _ id: String, _ how: (inout JSON) -> Void) {
    edit(key) { it in
      it[set: list] = .list((it[list]?.list ?? []).map { Self.changed($0, "id", id, how) })
    }
  }
  private func take(_ key: String, _ list: String, _ id: String) {
    edit(key) { it in
      it[set: list] = .list((it[list]?.list ?? []).filter { $0["id"]?.text != id })
    }
  }
  private static func changed(_ it: JSON, _ by: String, _ id: String, _ how: (inout JSON) -> Void)
    -> JSON
  {
    guard it[by]?.text == id else { return it }
    var it = it
    how(&it)
    return it
  }

  private func pulls(_ repo: String, _ number: String, _ action: String, _ body: JSON) throws(No)
    -> JSON
  {
    let key = "pulls/\(repo)/\(number)"
    guard var pull = at(key)?["pull"] else { throw .gone }
    if let shown = body["commit"]?.text, shown != pull["commit"]?.text {
      throw No(
        status: 409, code: "moved_on",
        message: "It has a newer commit than the one you were shown. Look at it again.")
    }
    switch action {
    case "merge", "merge-anyway", "merge-unreviewed":
      let merge = pull["merge"]?.text ?? ""
      let may = [
        "merge": ["ready"], "merge-anyway": ["standards"],
        "merge-unreviewed": ["review", "finding"],
      ]
      guard may[action]?.contains(merge) == true else {
        throw No(
          status: 409, code: "not_so",
          message: "It cannot be merged now. \(Say.notYet(merge) ?? "It is merged already").")
      }
      pull[set: "state"] = "merged"
      pull[set: "ended"] = now()
    case "close":
      pull[set: "state"] = "closed"
      pull[set: "ended"] = now()
    case "reopen":
      pull[set: "state"] = "open"
      pull[set: "ended"] = nil
    case "update", "rerun":
      pull[set: "merge"] = "waiting"
      pull[set: "ci"] = "running"
    case "revert", "delete-branch": break
    default: throw .gone
    }
    let isOpen = pull["state"]?.text == "open"
    let same: (JSON) -> Bool = {
      $0["repo"]?.text == repo && $0["number"]?.int.map(String.init) == number
    }
    edit(key) { $0[set: "pull"] = pull }
    for list in ["pulls", "each/pulls"] {
      edit(list) { it in
        var all = it.list ?? []
        if let at = all.firstIndex(where: same) {
          if isOpen { all[at] = pull } else { all.remove(at: at) }
        } else if isOpen, list == "pulls" {
          all.insert(pull, at: 0)
        }
        it = .list(all)
      }
    }
    edit("pulls/past?most=100") { it in
      var all = (it["pulls"]?.list ?? []).filter { !same($0) }
      if !isOpen { all.insert(pull, at: 0) }
      it[set: "pulls"] = .list(all)
    }
    edit("home") { it in
      it[set: "needs"] = .list(
        (it["needs"]?.list ?? []).filter {
          !($0["pull"].map(same) ?? false) || isOpen && pull["merge"]?.text == "ready"
        })
    }
    tell("pull:\(repo)#\(number)")
    return pull
  }

  private func run(_ repo: String, _ id: String, _ action: String) throws(No) -> JSON {
    let key = "runs/\(repo)/\(id)"
    guard at(key) != nil else { throw .gone }
    let how: (inout JSON) -> Void = { it in
      if action == "cancel" {
        it[set: "stopping"] = true
      } else {
        it[set: "state"] = "queued"
        it[set: "ended"] = nil
        it[set: "attempt"] = .int((it["attempt"]?.int ?? 1) + 1)
      }
    }
    edit(key, how)
    for list in ["runs?most=100", "each/runs"] {
      edit(list) { it in
        it[set: "runs"] = .list(
          (it["runs"]?.list ?? []).map {
            guard $0["id"]?.int.map(String.init) == id else { return $0 }
            var one = $0
            how(&one)
            return one
          })
      }
    }
    tell("run:\(repo)/\(id)")
    return at(key) ?? .null
  }

  private func phone(_ id: String, _ action: String, _ body: JSON) throws(No) -> JSON {
    guard at("iphone")?["apps"]?.list?.contains(where: { $0["id"]?.text == id }) == true else {
      throw .gone
    }
    if action == "install" {
      return ["link": "itms-services://?action=download-manifest&url=https://ci.example.com/FAKE"]
    }
    let making: JSON = ["state": "signing", "step": 2, "of": 6, "at": now()]
    inner("iphone", "apps", id) { it in
      switch action {
      case "pushes": it[set: "pushes"] = body["on"] ?? false
      case "try":
        it[set: "previews"] = .list(
          (it["previews"]?.list ?? []).map {
            guard $0["pull"] == body["pull"] else { return $0 }
            var one = $0
            one[set: "making"] = making
            return one
          })
      case "withdraw":
        var earlier = it["earlier"]?.list ?? []
        it[set: "newest"] = earlier.isEmpty ? nil : earlier.removeFirst()
        it[set: "earlier"] = .list(earlier)
      default: it[set: "making"] = making
      }
    }
    tell("iphone")
    return at("iphone")?["apps"]?.list?.first { $0["id"]?.text == id } ?? .null
  }

  private func people(_ method: String, _ path: [String], _ body: JSON) throws(No) -> JSON {
    let names = (at("iphone")?["apps"]?.list ?? []).reduce(into: [String: JSON]()) {
      $0[$1["id"]?.text ?? ""] = $1["name"]
    }
    func apps(_ ids: JSON?) -> JSON {
      .list(
        (ids?.list ?? []).map { ["id": $0, "name": names[$0.text ?? ""] ?? $0, "state": "none"] })
    }
    defer { tell("iphone") }
    if path.count == 1 {
      guard body["name"]?.text?.isEmpty == false else {
        throw No(status: 400, code: "bad_request", message: "Say who it is for.")
      }
      guard body["apps"]?.list?.isEmpty == false else {
        throw No(status: 400, code: "bad_request", message: "Choose an app.")
      }
      next += 1
      let new: JSON = [
        "id": .text("person-\(next)"), "name": body["name"] ?? "", "note": body["note"] ?? "",
        "link": "https://ci.example.com/get/FAKE-link", "state": "waiting", "since": now(),
        "until": now(-7 * 86_400), "apps": apps(body["apps"]),
      ]
      edit("iphone") { $0[set: "people"] = .list(($0["people"]?.list ?? []) + [new]) }
      return new
    }
    guard let old = at("iphone")?["people"]?.list?.first(where: { $0["id"]?.text == path[1] })
    else {
      throw .gone
    }
    if method == "DELETE" {
      if ["ended", "left"].contains(old["state"]?.text ?? "") {
        take("iphone", "people", path[1])
      } else {
        inner("iphone", "people", path[1]) { $0[set: "state"] = "left" }
      }
      return at("iphone") ?? .null
    }
    if path.last == "allow", body["phone"] != old["new_id"] {
      throw No(status: 409, code: "not_so", message: "Another iPhone asks by now. Look again.")
    }
    inner("iphone", "people", path[1]) { it in
      if path.last == "allow" {
        if body["yes"]?.bool == true { it[set: "phone"] = it["new"] }
        it[set: "state"] = body["yes"]?.bool == true ? "checking" : "ready"
        it[set: "new"] = nil
        it[set: "new_id"] = nil
        return
      }
      for key in ["name", "note"] { if let to = body[key] { it[set: key] = to } }
      if body["apps"] != nil { it[set: "apps"] = apps(body["apps"]) }
      if body["link"]?.bool == true { it[set: "state"] = "waiting" }
    }
    edit("home") { it in
      it[set: "needs"] = .list(
        (it["needs"]?.list ?? []).filter { $0["link"]?.text != "/apps/people/\(path[1])" })
    }
    return at("iphone")?["people"]?.list?.first { $0["id"]?.text == path[1] } ?? .null
  }

  private func machines(_ path: [String], _ body: JSON) throws(No) -> JSON {
    defer { tell("machines") }
    if path.count == 1 {
      guard body["command"]?.text?.contains(where: { !$0.isWhitespace }) == true else {
        throw No(status: 400, code: "bad_request", message: "Say what to run.")
      }
      next += 1
      let repo = body["repo"]?.text ?? ""
      let command: JSON = [
        "number": 1, "run": body["command"] ?? "", "state": "waits", "code": 0, "seconds": 0,
        "again": true, "began": now(),
      ]
      let page: JSON = [
        "repo": .text(repo), "run": .int(Int64(next)), "branch": body["branch"] ?? "main",
        "system": body["system"] ?? "linux", "state": "waits", "created": now(), "since": now(),
        "began": now(), "ends": now(-350 * 60), "url": "", "page": true, "all": [command],
        "kept": [], "pictures": [], "commands": 1,
      ]
      kept["machines/\(repo)/\(next)"] = page
      kept["machines/\(repo)/\(next)/commands/1"] = ["text": "", "lost": false]
      let system = body["system"]?.text == "macos" ? "macos" : "linux"
      edit("machines") { it in
        var side = it[system] ?? .null
        side[set: "going"] = .list((side["going"]?.list ?? []) + [page])
        it[set: system] = side
      }
      return ["repo": .text(repo), "run": .int(Int64(next)), "number": 1, "new": true]
    }
    if path[1] == "line", path.count == 4 {
      let all = ["machines", "mac"].filter { key in
        at(key)?["line"]?.list?.contains { $0["id"]?.text == path[2] } == true
      }
      guard !all.isEmpty else {
        throw No(status: 409, code: "not_so", message: "It does not wait any more.")
      }
      for key in all {
        edit(key) { it in
          var line = it["line"]?.list ?? []
          guard let at = line.firstIndex(where: { $0["id"]?.text == path[2] }) else { return }
          var one = line.remove(at: at)
          one[set: "moved"] = true
          if path[3] == "front" { line.insert(one, at: 0) }
          it[set: "line"] = .list(
            line.enumerated().map {
              var one = $1
              one[set: "number"] = .int(Int64($0 + 1))
              return one
            })
        }
      }
      tell("mac")
      return at("machines") ?? .null
    }
    guard path.count >= 5 else { throw .gone }
    let key = path[0...3].joined(separator: "/")
    guard at(key) != nil else { throw .gone }
    if path.last == "stop", path.count == 5 {
      for side in ["linux", "macos"] {
        edit("machines") { it in
          var part = it[side] ?? .null
          part[set: "going"] = .list(
            (part["going"]?.list ?? []).map {
              guard $0["run"]?.int.map(String.init) == path[3] else { return $0 }
              var one = $0
              one[set: "stopping"] = true
              one[set: "state"] = "stopping"
              return one
            })
          it[set: side] = part
        }
      }
      edit(key) {
        $0[set: "state"] = "stopping"
        $0[set: "stopping"] = true
      }
      return at("machines") ?? .null
    }
    guard path.count == 7 else { throw .gone }
    edit(key) { it in
      var all = it["all"]?.list ?? []
      guard let at = all.firstIndex(where: { $0["number"]?.int.map(String.init) == path[5] }) else {
        return
      }
      if path[6] == "stop" {
        all[at][set: "state"] = "stopped"
      } else {
        var new = all[at]
        new[set: "number"] = .int(Int64(all.count + 1))
        new[set: "state"] = "runs"
        new[set: "began"] = now()
        all.insert(new, at: 0)
      }
      it[set: "all"] = .list(all)
    }
    return at(key) ?? .null
  }

  private func mac(_ method: String, _ path: [String], _ body: JSON) throws(No) -> JSON {
    defer { tell("mac") }
    switch path.dropFirst().first {
    case "connect":
      return [
        "line": "curl -fsSL https://ci.example.com/hooks/mac/FAKEFAKE | sh", "until": now(-600),
      ]
    case "settings":
      let phones = body["phones"]?.int ?? 0
      guard (1...12).contains(phones) else {
        throw No(status: 400, code: "bad_request", message: "One to 12 iPhones at once.")
      }
      if let disk = body["disk"]?.int, !(5...1000).contains(disk) {
        throw No(status: 400, code: "bad_request", message: "5 to 1000 GB of its disk.")
      }
      edit("mac") { $0[set: "set"] = body }
    case "pause": edit("mac") { $0[set: "state"] = "paused" }
    case "resume": edit("mac") { $0[set: "state"] = "works" }
    case "stop":
      edit("mac") {
        $0[set: "works"] = []
        $0[set: "state"] = "idle"
      }
    case "phones":
      edit("mac") { it in
        it[set: "phones"] = .list(
          (it["phones"]?.list ?? []).filter {
            $0["run"]?.int.map(String.init) != path[path.count - 2]
          })
      }
    case nil where method == "DELETE":
      edit("mac") {
        $0[set: "connected"] = false
        $0[set: "state"] = "none"
      }
    default: break
    }
    return at("mac") ?? .null
  }

  /// Who may come in.
  private lazy var who: [String: [JSON]] = [
    "tokens": [
      [
        "id": "token-1", "name": "iPhone", "begin": "st_FAKEv", "made": now(9 * 86_400),
        "seen": now(), "this": true,
      ],
      [
        "id": "token-2", "name": "Backup script", "begin": "st_FAKEa", "made": now(90 * 86_400),
        "seen": now(3600), "this": false,
      ],
      [
        "id": "token-3", "name": "Shortcuts", "begin": "st_FAKEb", "made": now(200 * 86_400),
        "seen": .null, "this": false,
      ],
    ],
    "devices": [
      ["id": "device-1", "name": "Safari on iPhone", "seen": now(600), "this": false],
      ["id": "device-2", "name": "Chrome on Mac", "seen": now(26 * 3600), "this": false],
      ["id": "device-3", "name": "Safari on iPad", "seen": now(12 * 86_400), "this": false],
    ],
    "passkeys": [
      ["id": "key-1", "name": "iPhone 18 Pro", "made": now(60 * 86_400), "seen": now(7200)],
      ["id": "key-2", "name": "MacBook Pro", "made": now(61 * 86_400), "seen": .null],
    ],
    "agents": [
      [
        "id": "agent-1", "name": "Claude", "host": "claude.ai", "made": now(20 * 86_400),
        "seen": now(240), "daily": true, "lasting": false,
      ]
    ],
  ]
  private func access(_ method: String, _ path: [String], _ body: JSON) throws(No) -> JSON {
    let kind = path[0]
    if path.last == "read" { return .list(who[kind] ?? []) }
    switch method {
    case "POST":
      guard let name = body["name"]?.text, !name.isEmpty else {
        throw No(status: 400, code: "bad_request", message: "Say what it is for.")
      }
      next += 1
      let new: JSON = [
        "id": .text("token-\(next)"), "name": .text(name), "begin": "st_FAKEn", "made": now(),
        "seen": .null, "this": false,
      ]
      who[kind, default: []].append(new)
      var whole = new
      whole[set: "token"] = "st_FAKEnew7Yw3bLx9RdE5mHs7J"
      whole[set: "address"] = "https://ci.example.com"
      return whole
    case "PUT":
      who[kind] = (who[kind] ?? []).map {
        Self.changed($0, "id", path[1]) { it in
          for key in ["daily", "lasting"] { if let to = body[key] { it[set: key] = to } }
        }
      }
    default:
      guard path.count > 1 else {
        who[kind] = []
        return Self.fine
      }
      let isMine = who[kind]?.first { $0["id"]?.text == path[1] }?["this"]?.bool == true
      who[kind]?.removeAll { $0["id"]?.text == path[1] }
      if isMine { stopToken() }
    }
    return .list(who[kind] ?? [])
  }

  // MARK: Pictures

  /// A screen of an invented app, an icon: drawn here, so that none is in the repository.
  private func picture(_ path: [String]) -> Data? {
    let whole = path.joined(separator: "/")
    if path.last == "icon", path.first == "iphone" {
      let isHarbor = path.dropFirst().first == "harbor"
      return Pixels.png(90, 90) { x, y in
        let isIn = (x - 45) * (x - 45) + (y - 45) * (y - 45) < 500
        return isHarbor
          ? (isIn ? (0x9a, 0xd1, 0xd4) : (0x0f, 0x4c, 0x5c))
          : (isIn ? (0xff, 0xf3, 0xd0) : (0xf2, 0xb5, 0x44))
      }
    }
    guard path.first == "pictures" || path.contains("pictures") || path.last == "picture" else {
      return nil
    }
    let isNight = whole.contains("night")
    let rows = 3 + (whole.utf8.reduce(0) { $0 + Int($1) }) % 3
    return Pixels.png(195, 422) { x, y in
      let isRow = (12..<183).contains(x) && y > 104 && (y - 104) % 60 < 52 && (y - 104) / 60 < rows
      let isTitle = (12..<107).contains(x) && (48..<65).contains(y)
      if isTitle { return isNight ? (0xdf, 0xe9, 0xea) : (0x16, 0x29, 0x2c) }
      if isRow { return isNight ? (0x16, 0x24, 0x27) : (0xff, 0xff, 0xff) }
      return isNight ? (0x0b, 0x14, 0x16) : (0xee, 0xf4, 0xf4)
    }
  }
}

/// The smallest PNG there is: nothing in it is packed.
enum Pixels {
  static func png(_ width: Int, _ height: Int, _ colour: (Int, Int) -> (UInt8, UInt8, UInt8))
    -> Data
  {
    var raw: [UInt8] = []
    raw.reserveCapacity((width * 3 + 1) * height)
    for y in 0..<height {
      raw.append(0)
      for x in 0..<width {
        let (r, g, b) = colour(x, y)
        raw += [r, g, b]
      }
    }
    var packed: [UInt8] = [0x78, 1]
    var at = 0
    while at < raw.count {
      let size = min(raw.count - at, 65_535)
      packed += [
        at + size == raw.count ? 1 : 0, UInt8(size & 255), UInt8(size >> 8), UInt8(~size & 255),
        UInt8((~size >> 8) & 255),
      ]
      packed += raw[at..<at + size]
      at += size
    }
    var (a, b) = (UInt32(1), UInt32(0))
    for one in raw {
      a = (a + UInt32(one)) % 65_521
      b = (b + a) % 65_521
    }
    packed += four(b << 16 | a)
    var out = Data([137, 80, 78, 71, 13, 10, 26, 10])
    out.append(chunk("IHDR", four(UInt32(width)) + four(UInt32(height)) + [8, 2, 0, 0, 0]))
    out.append(chunk("IDAT", packed))
    out.append(chunk("IEND", []))
    return out
  }
  private static func four(_ n: UInt32) -> [UInt8] {
    [UInt8(n >> 24), UInt8(n >> 16 & 255), UInt8(n >> 8 & 255), UInt8(n & 255)]
  }
  private static let table: [UInt32] = (0..<256).map { n in
    (0..<8).reduce(UInt32(n)) { c, _ in c & 1 == 1 ? 0xEDB8_8320 ^ (c >> 1) : c >> 1 }
  }
  private static func chunk(_ name: String, _ body: [UInt8]) -> Data {
    let named = Array(name.utf8) + body
    let sum = ~named.reduce(UInt32.max) { table[Int(($0 ^ UInt32($1)) & 255)] ^ ($0 >> 8) }
    return Data(four(UInt32(body.count)) + named + four(sum))
  }
}

extension JSON {
  /// Writes one value of an object, or takes it away.
  fileprivate subscript(set key: String) -> JSON? {
    get { self[key] }
    set {
      var all = object ?? [:]
      all[key] = newValue
      self = .object(all)
    }
  }
}
