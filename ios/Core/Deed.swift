import Foundation
import Wire

/// What came of a press.
public enum Outcome<Answer: Sendable>: Sendable {
  case done(Answer)
  /// The server's own sentence: *That was not done.*
  case refused(String)
  case needsPasscode
  case wrongPasscode
  /// Too many wrong tries, or too many at once: so many seconds.
  case wait(Int)
  /// It is another than the one that was shown, and nothing was done. The page is read again already.
  case moved(String)
  /// No answer came, and it may be done all the same. The page is read again already: only then is it offered again.
  case late
  case noSignal
  case notAnswering
  /// This dashboard answers that to a browser alone. `Dashboard.address` in Safari does it.
  case older
  /// It is at work already.
  case busy
  /// The token is no good any more, or was given back just now.
  case signedOut

  public var answer: Answer? { if case .done(let it) = self { it } else { nil } }
  public var isDone: Bool { answer != nil }
  /// What to say of it above the bar, or nil where a keypad or nothing at all says it.
  public var words: String? {
    switch self {
    case .refused(let why), .moved(let why): why
    case .late: "No answer yet."
    case .noSignal: "There is no signal."
    case .notAnswering: "Your server isn’t answering."
    case .wait(let seconds): "Too many tries. Again in \(Say.clock(Double(seconds)))."
    case .older: "This dashboard does that in a browser alone. Update it, or open it in Safari."
    case .done, .needsPasscode, .wrongPasscode, .busy, .signedOut: nil
    }
  }
}

/// Something the dashboard is asked to do, once.
public struct Deed<Answer: Decodable & Sendable>: Sendable {
  /// What is at work under this takes no second press.
  public let key: String
  let method: String
  let path: String
  var query: [String: String] = [:]
  let body: [String: JSON]
  /// What the button says while it waits, and what stands above the bar afterwards.
  public let doing: String
  public let done: String?
  /// The dashboard's passcode goes with it, typed for this once.
  public let needsPasscode: Bool
  var passcode: String?
  /// What of the live line it changes: read again before it counts as done.
  let names: [String]
  /// It ends this iPhone's own way in.
  var ends = false
  var puts: (@MainActor @Sendable (Answer, Dashboard) -> Void)?

  init(
    _ method: String, _ path: String, _ body: [String: JSON] = [:], _ doing: String,
    _ done: String? = nil, passcode: Bool = false, key: String? = nil, names: [String] = [],
    puts: (@MainActor @Sendable (Answer, Dashboard) -> Void)? = nil
  ) {
    self.method = method
    self.path = path
    self.body = body
    self.doing = doing
    self.done = done
    self.needsPasscode = passcode
    self.key = key ?? "\(method) \(path)"
    self.names = names
    self.puts = puts
  }

  /// The same with the passcode that was just typed. It is in that one request's body, and nowhere else.
  public func with(passcode: String) -> Self {
    var it = self
    it.passcode = passcode
    return it
  }
  var sent: Data? {
    var all = body
    if needsPasscode, let passcode { all["proof"] = ["passcode": .text(passcode)] }
    return try? JSONEncoder().encode(JSON.object(all))
  }
}
extension Deed: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
  public var description: String { "Deed(\(key))" }
  public var debugDescription: String { description }
  public var customMirror: Mirror { Mirror(self, children: ["key": key]) }
}

/// An answer that says nothing more than that it was done.
public struct Done: Decodable, Sendable {
  public init(from decoder: any Decoder) throws {}
}

// MARK: Pull requests

extension Deed where Answer == Pull {
  private static func pull(
    _ it: Pull, _ action: String, _ doing: String, _ done: String, passcode: Bool = false,
    commit: Bool = false
  ) -> Self {
    Self(
      "POST", way("pulls", it.repo, "\(it.number)", action),
      commit ? ["commit": .text(it.commit)] : [:], doing, done, passcode: passcode,
      names: ["pull:\(it.repo)#\(it.number)"]
    ) { new, board in
      let page = board.page(.pull(new.repo, new.number))
      if var whole = page.value {
        whole.pull = new
        page.put(whole)
      }
      let list = board.page(.pulls)
      if var all = list.value {
        if new.state != "open" {
          all.removeAll { $0.id == new.id }
        } else if let at = all.firstIndex(where: { $0.id == new.id }) {
          all[at] = new
        }
        list.put(all)
      }
    }
  }
  /// The commit that was shown goes with it: another one is not merged.
  public static func merge(_ it: Pull) -> Self {
    pull(it, "merge", "Merging…", "Merged \(it.name).", commit: true)
  }
  /// Where standards or GitHub could not finish, and Settings allows it.
  public static func mergeAnyway(_ it: Pull) -> Self {
    pull(it, "merge-anyway", "Merging…", "Merged \(it.name).", commit: true)
  }
  /// Without a review, or with a finding open.
  public static func mergeUnreviewed(_ it: Pull) -> Self {
    pull(it, "merge-unreviewed", "Merging…", "Merged \(it.name).", passcode: true, commit: true)
  }
  public static func close(_ it: Pull) -> Self {
    pull(it, "close", "Closing…", "\(it.name) closed.")
  }
  public static func reopen(_ it: Pull) -> Self { pull(it, "reopen", "Reopening…", "Reopened.") }
  public static func rerun(_ it: Pull) -> Self {
    pull(it, "rerun", "Asking GitHub…", "The failed jobs run again.")
  }
  public static func update(_ it: Pull) -> Self {
    pull(it, "update", "Updating…", "The branch is being updated.")
  }
  public static func revert(_ it: Pull) -> Self {
    pull(it, "revert", "Reverting…", "A pull request that takes it back is open.")
  }
  public static func deleteBranch(_ it: Pull) -> Self {
    pull(it, "delete-branch", "Deleting…", "The branch is deleted.")
  }
}

// MARK: Runs and tests

extension Deed where Answer == Run {
  private static func run(
    _ repo: String, _ id: Int, _ action: String, _ doing: String, _ done: String
  )
    -> Self
  {
    Self("POST", way("runs", repo, "\(id)", action), [:], doing, done, names: ["run:\(repo)/\(id)"])
  }
  public static func cancel(_ repo: String, _ id: Int) -> Self {
    run(repo, id, "cancel", "Cancelling…", "It is being cancelled.")
  }
  public static func rerun(_ repo: String, _ id: Int) -> Self {
    run(repo, id, "rerun", "Asking GitHub…", "All of it runs again.")
  }
  public static func rerunFailed(_ repo: String, _ id: Int) -> Self {
    run(repo, id, "rerun-failed", "Asking GitHub…", "The failed jobs run again.")
  }
}

extension Deed where Answer == Done {
  /// Out of what decides, or back into it. The other one is its undo.
  public static func hold(_ held: Bool, _ repo: String, test: String) -> Self {
    Self(
      "POST", way("tests", repo), ["test": .text(test), "held": .bool(held)],
      held ? "Quarantining…" : "Letting go…",
      held ? "Quarantined from the next run on." : "It decides again from the next run on.",
      key: "hold \(repo) \(test)", names: ["repo:\(repo)"])
  }
  /// All that are held, of one repository or of every one.
  public static func letAllDecide(repo: String? = nil) -> Self {
    Self(
      "POST", "tests", repo.map { ["repo": .text($0)] } ?? [:], "Letting go…",
      "They decide again from the next run on.", names: ["repo:\(repo ?? "")", "all"])
  }

  // MARK: Repositories

  private static func repo(
    _ name: String, _ action: String, _ body: [String: JSON] = [:], _ doing: String, _ done: String
  ) -> Self {
    Self("POST", way("repos", name, action), body, doing, done, names: ["repo:\(name)"])
  }
  public static func reconcile(_ name: String) -> Self {
    repo(name, "reconcile", "Starting…", "Its settings are looked at now.")
  }
  public static func nightly(_ name: String) -> Self {
    repo(name, "nightly", "Starting…", "The nightly starts. It is among the runs in a moment.")
  }
  public static func checkFix(_ name: String) -> Self {
    repo(name, "fix", "Starting…", "The check starts. It is among the runs in a moment.")
  }
  private static func repo(_ name: String, _ action: String, _ doing: String, _ done: String)
    -> Self
  {
    repo(name, action, [:], doing, done)
  }
  /// `kind`: patch, minor, major, pre.
  public static func release(_ name: String, kind: String) -> Self {
    repo(
      name, "release", ["kind": .text(kind)], "Starting…",
      "The release starts. It is among its last runs in a moment.")
  }
  public static func withdraw(_ name: String, tag: String) -> Self {
    repo(name, "withdraw", ["tag": .text(tag)], "Withdrawing…", "\(tag) is withdrawn.")
  }
  public static func suite(_ name: String, suite: String, system: String? = nil, ref: String? = nil)
    -> Self
  {
    var body: [String: JSON] = ["suite": .text(suite)]
    if let system { body["system"] = .text(system) }
    if let ref { body["ref"] = .text(ref) }
    return repo(
      name, "suite", body, "Starting…",
      "The suite \(suite) starts. It is among the runs in a moment.")
  }
}

// MARK: iPhone apps and people

extension Deed where Answer == AppLink {
  /// Its `link` is opened then, and iOS asks. `pull`: what a pull request makes of it.
  public static func install(app: String, pull: Int? = nil) -> Self {
    Self(
      "POST", way("iphone", app, "install"), pull.map { ["pull": .int(Int64($0))] } ?? [:],
      "Asking…",
      key: "install \(app) \(pull ?? 0)", names: ["iphone"])
  }
}
extension Deed where Answer == PhoneApp {
  private static func app(
    _ id: String, _ action: String, _ body: [String: JSON], _ doing: String, _ done: String,
    key: String? = nil
  ) -> Self {
    Self(
      "POST", way("iphone", id, action), body, doing, done, key: key, names: ["iphone"]
    ) { new, board in
      let page = board.page(.phones)
      if var all = page.value, let at = all.apps.firstIndex(where: { $0.id == new.id }) {
        all.apps[at] = new
        page.put(all)
      }
    }
  }
  public static func tryIt(app: String, pull: Int) -> Self {
    Self.app(
      app, "try", ["pull": .int(Int64(pull))], "Asking…",
      "It is signed for your iPhone. That takes about a minute.", key: "try \(app) \(pull)")
  }
  /// `kind`: minor, patch.
  public static func releaseApp(_ id: String, kind: String) -> Self {
    Self.app(
      id, "release", ["kind": .text(kind)], "Starting…",
      "main is tested. Once that has passed, the version is signed.")
  }
  public static func withdrawApp(_ id: String, version: String) -> Self {
    Self.app(
      id, "withdraw", ["version": .text(version)], "Withdrawing…", "\(version) is withdrawn.",
      key: "withdraw \(id) \(version)")
  }
  public static func goBack(_ id: String, to version: String) -> Self {
    Self.app(
      id, "back", ["version": .text(version)], "Asking…", "\(version) comes out again.",
      key: "back \(id) \(version)")
  }
  public static func pushes(_ id: String, _ on: Bool) -> Self {
    Self.app(
      id, "pushes", ["on": .bool(on)], "Saving…", on ? "It may notify." : "It notifies nobody.")
  }
}
extension Deed where Answer == PhoneInvite {
  /// Its `profile` is opened in Safari.
  public static var addPhone: Self {
    Self("POST", "iphones", [:], "Asking…", passcode: true, names: ["iphone"])
  }
}
extension Deed where Answer == Phones {
  private static func phones(
    _ method: String, _ path: String, _ body: [String: JSON], _ doing: String, _ done: String?,
    passcode: Bool
  ) -> Self {
    Self(method, path, body, doing, done, passcode: passcode) { $1.page(.phones).put($0) }
  }
  public static func thisIsIt(_ phone: String) -> Self {
    phones("PUT", way("iphones", phone), ["this": true], "Saving…", nil, passcode: true)
  }
  public static func name(_ phone: String, _ name: String) -> Self {
    phones("PUT", way("iphones", phone), ["name": .text(name)], "Saving…", "Saved.", passcode: true)
  }
  public static func takeOff(_ phone: String) -> Self {
    phones("DELETE", way("iphones", phone), [:], "Removing…", "It is off the list.", passcode: true)
  }
  /// Nothing is shared with them any more; once it ended, they go from the list.
  public static func stopSharing(_ it: Person) -> Self {
    let isOver = it.state == "ended" || it.state == "left"
    return phones(
      "DELETE", way("people", it.id), [:], isOver ? "Removing…" : "Stopping…",
      isOver ? "\(it.name) is off the list." : "Nothing is shared with \(it.name) any more.",
      passcode: false)
  }
}
extension Deed where Answer == Person {
  private static func person(
    _ method: String, _ path: String, _ body: [String: JSON], _ doing: String, _ done: String?
  ) -> Self {
    Self(method, path, body, doing, done, names: ["iphone"]) { new, board in
      let page = board.page(.phones)
      guard var all = page.value else { return }
      if let at = all.people.firstIndex(where: { $0.id == new.id }) {
        all.people[at] = new
      } else {
        all.people.append(new)
      }
      page.put(all)
    }
  }
  public static func share(name: String, note: String, apps: [String]) -> Self {
    person(
      "POST", "people",
      ["name": .text(name), "note": .text(note), "apps": .list(apps.map(JSON.text))],
      "Making the link…", nil)
  }
  /// What is left out stays as it is.
  public static func person(
    _ id: String, name: String? = nil, note: String? = nil, apps: [String]? = nil
  ) -> Self {
    var body: [String: JSON] = [:]
    if let name { body["name"] = .text(name) }
    if let note { body["note"] = .text(note) }
    if let apps { body["apps"] = .list(apps.map(JSON.text)) }
    return person("PUT", way("people", id), body, "Saving…", "Saved.")
  }
  public static func newLink(_ id: String) -> Self {
    person("PUT", way("people", id), ["link": true], "Making it…", "There is a new link.")
  }
  /// `phone`: the `new_id` that was shown, so that no other one is let in.
  public static func allow(_ id: String, phone: String, _ yes: Bool) -> Self {
    person(
      "POST", way("people", id, "allow"), ["yes": .bool(yes), "phone": .text(phone)],
      yes ? "Allowing…" : "Refusing…",
      yes ? "It is allowed, and Apple is told." : "It stays with the one before.")
  }
}

// MARK: Machines

/// What to run on a machine.
public struct Errand: Hashable, Sendable {
  public var repo: String
  public var command: String
  /// `linux` or `macos`.
  public var system: String
  public var branch = ""
  /// One of `Room.sources`, or none for GitHub's.
  public var on = ""
  public var isLong = false
  public var isNew = false
  public var tells = false
  public var keep: [String] = []

  public init(repo: String = "", command: String = "", system: String = "linux") {
    self.repo = repo
    self.command = command
    self.system = system
  }
  /// What is missing, for under its field; nil where it can be sent.
  public var wrong: String? {
    if command.allSatisfy(\.isWhitespace) { return "Say what to run." }
    return repo.isEmpty ? "Choose a repository." : nil
  }
  var sent: [String: JSON] {
    var it: [String: JSON] = [
      "repo": .text(repo), "command": .text(command), "system": .text(system),
    ]
    if !branch.isEmpty { it["branch"] = .text(branch) }
    if !on.isEmpty { it["on"] = .text(on) }
    if isLong { it["long"] = true }
    if isNew { it["new"] = true }
    if tells { it["tell"] = true }
    if !keep.isEmpty { it["keep"] = .list(keep.map(JSON.text)) }
    return it
  }
}
extension Deed where Answer == CommandAt {
  public static func run(_ it: Errand) -> Self {
    Self("POST", "machines", it.sent, "Starting…", names: ["machines"])
  }
}
extension Deed where Answer == Room {
  private static func room(_ path: String, _ doing: String, _ done: String) -> Self {
    Self("POST", path, [:], doing, done, names: ["mac"]) { $1.page(.machines).put($0) }
  }
  public static func stopMachine(_ repo: String, _ run: Int) -> Self {
    Self(
      "POST", way("machines", repo, "\(run)", "stop"), [:], "Ending…", "It is ending.",
      names: ["machines"]
    ) { $1.page(.machines).put($0) }
  }
  public static func toTheFront(_ it: Place) -> Self {
    room(way("machines/line", it.id, "front"), "Moving…", "\(it.repo) is next.")
  }
  public static func takeOut(_ it: Place) -> Self {
    room(way("machines/line", it.id, "out"), "Taking out…", "It does not wait any more.")
  }
}
extension Deed where Answer == MachinePage {
  private static func command(
    _ repo: String, _ run: Int, _ number: Int, _ action: String, _ doing: String, _ done: String
  ) -> Self {
    Self(
      "POST", way("machines", repo, "\(run)", "commands", "\(number)", action), [:], doing, done,
      names: ["mac"]
    ) { $1.page(.machine(repo, run)).put($0) }
  }
  public static func stopCommand(_ repo: String, _ run: Int, _ number: Int) -> Self {
    command(repo, run, number, "stop", "Stopping…", "It is told to stop.")
  }
  public static func again(_ repo: String, _ run: Int, _ number: Int) -> Self {
    command(repo, run, number, "again", "Starting…", "It runs again.")
  }
}

// MARK: Your Mac

extension Deed where Answer == MacPage {
  private static func mac(
    _ method: String, _ path: String, _ body: [String: JSON] = [:], _ doing: String, _ done: String,
    passcode: Bool = false
  ) -> Self {
    Self(method, path, body, doing, done, passcode: passcode, names: ["machines"]) {
      $1.page(.mac).put($0)
      $1.page(.macLog()).hears(["mac"])
    }
  }
  /// `now`: what runs is stopped first.
  public static func pause(now: Bool = false) -> Self {
    mac(
      "POST", "mac/pause", now ? ["now": true] : [:], "Pausing…",
      "It is paused. What is asked for waits.")
  }
  public static var resume: Self { mac("POST", "mac/resume", [:], "Going on…", "It goes on.") }
  public static var stopAll: Self {
    mac("POST", "mac/stop", [:], "Stopping…", "All of it is told to stop.")
  }
  public static var check: Self {
    mac("POST", "mac/check", [:], "Checking…", "Everything is tried again.")
  }
  public static var clean: Self {
    mac("POST", "mac/clean", [:], "Cleaning up…", "What nobody uses is going.")
  }
  public static var disconnectMac: Self {
    mac("DELETE", "mac", [:], "Disconnecting…", "It is disconnected.")
  }
  public static func turnOff(_ it: MacPhoneShown) -> Self {
    mac(
      "POST", way("mac/phones", it.repo, "\(it.run)", "off"), [:], "Turning it off…", "It is off.")
  }
  /// Its longer list: what `says.wants` names.
  public static var allowMac: Self {
    mac("POST", "mac/allow", [:], "Allowing…", "It may do that now.", passcode: true)
  }
  /// All of them at once. A dashboard that knows no limit of the disk does not hear of it.
  public static func keep(_ it: MacSettings) -> Self {
    var body: [String: JSON] = [
      "phones": .int(Int64(it.phones)), "battery": .bool(it.battery),
      "off": .list(it.off.map(JSON.text)),
    ]
    if let disk = it.disk { body["disk"] = .int(Int64(disk)) }
    return mac("PUT", "mac/settings", body, "Keeping…", "Kept.", passcode: true)
  }
}
extension Deed where Answer == MacLine {
  /// A line to paste on the Mac, good until its `until`.
  public static var connectMac: Self {
    Self("POST", "mac/connect", [:], "Making a line…", passcode: true, names: ["mac"])
  }
}

// MARK: standards itself

extension Deed where Answer == Channel {
  public static func use(_ it: Commit) -> Self {
    Self(
      "POST", "standards/channel", ["commit": .text(it.sha)], "Moving…",
      "Every repository’s CI runs \(it.sha.prefix(7)) from its next run on.", key: "use \(it.sha)",
      names: ["standards"]
    ) { new, board in
      if var all = board.page(.standards).value {
        all.channel = new
        board.page(.standards).put(all)
      }
    }
  }
}
extension Deed where Answer == Standard {
  private static func standard(_ body: [String: JSON], key: String) -> Self {
    Self("PUT", "standard", body, "Saving…", "Saved.", key: "standard \(key)") {
      $1.page(.standard).put($0)
    }
  }
  public static func heldTo(_ repo: String, _ held: Bool) -> Self {
    standard(["repo": .text(repo), "held": .bool(held)], key: repo)
  }
  public static func nightlyOf(_ repo: String, _ on: Bool) -> Self {
    standard(["repo": .text(repo), "nightly": .bool(on)], key: "\(repo) nightly")
  }
  /// `by itself`, or `when I say so`.
  public static func updates(_ how: String) -> Self {
    standard(["updates": .text(how)], key: "updates")
  }
  public static func mayWrite(_ names: [String]) -> Self {
    standard(["may_write": .list(names.map(JSON.text))], key: "may write")
  }
}
extension Deed where Answer == Done {
  public static func takeVersion(_ version: String) -> Self {
    Self(
      "POST", "standard/take", [:], "Asking…",
      "Version \(version) is tried on your repositories now.", names: ["standard"])
  }
  public static func connectApp(id: Int, secret: String) -> Self {
    Self(
      "POST", "github", ["id": .int(Int64(id)), "key": .text(secret)], "Connecting…", "Connected.",
      names: ["all"])
  }
}

// MARK: Settings

extension Deed where Answer == Prefs {
  private static func prefs(
    _ path: String, _ body: [String: JSON], _ done: String? = nil, passcode: Bool = false,
    key: String
  ) -> Self {
    Self("PUT", path, body, "Saving…", done, passcode: passcode, key: "settings \(key)") {
      $1.page(.settings).put($0)
    }
  }
  public static func autoPatch(_ on: Bool) -> Self {
    prefs("settings", ["auto_patch": .bool(on)], key: "patch")
  }
  public static func autoMinor(_ on: Bool) -> Self {
    prefs("settings", ["auto_minor": .bool(on)], key: "minor")
  }
  /// The whole of it, at each change.
  public static func notify(_ it: Notify) -> Self {
    prefs(
      "settings",
      [
        "notify": [
          "from": .text(it.from), "to": .text(it.to), "zone": .text(it.zone),
          "minutes": .int(Int64(it.minutes)), "quiet": .bool(it.quiet),
          "rules": .object(it.rules.mapValues(JSON.text)),
        ]
      ], key: "notify")
  }
  private static func rule(_ on: Bool) -> String {
    "It is \(on ? "on" : "off"). standards changes the rule of every repository now, which takes a minute or two."
  }
  public static func anyway(_ on: Bool) -> Self {
    prefs("settings/merge-anyway", ["on": .bool(on)], rule(on), key: "anyway")
  }
  /// Off asks for the passcode: agents can then merge what nobody but they has looked at.
  public static func review(_ on: Bool) -> Self {
    prefs("settings/review", ["on": .bool(on)], rule(on), passcode: !on, key: "review")
  }
}
extension Deed where Answer == [Source] {
  private static func source(
    _ method: String, _ path: String, _ body: [String: JSON], _ doing: String, _ done: String?
  ) -> Self {
    Self(method, path, body, doing, done, names: ["machines"]) { $1.page(.sources).put($0) }
  }
  public static func connectSource(_ name: String, secret: String) -> Self {
    source("POST", way("sources", name), ["key": .text(secret)], "Connecting…", nil)
  }
  public static func privateOn(_ name: String, _ on: Bool) -> Self {
    source("POST", way("sources", name), ["private": .bool(on)], "Saving…", nil)
  }
  public static func checkSource(_ name: String) -> Self {
    source("POST", way("sources", name, "check"), [:], "Checking…", nil)
  }
  public static func disconnectSource(_ it: Source) -> Self {
    source(
      "DELETE", way("sources", it.name), [:], "Disconnecting…", "\(it.title) is not used any more.")
  }
}

// MARK: Who may come in. Each asks for the dashboard's passcode, for reading too

extension Deed where Answer == [TokenLine] {
  public static var readTokens: Self { Self("POST", "tokens/read", [:], "Asking…", passcode: true) }
  /// The one marked `this` is this iPhone's own: `Deed.stopMine` then.
  public static func stop(_ it: TokenLine) -> Self {
    Self(
      "DELETE", way("tokens", it.id), [:], "Stopping…", "\(it.name) is stopped.", passcode: true)
  }
  /// This iPhone's own. The app is at its first screen then.
  public static func stopMine(_ it: TokenLine) -> Self {
    var deed = stop(it)
    deed.ends = true
    return deed
  }
}
extension Deed where Answer == TokenMade {
  /// Its `token` is shown this once.
  public static func makeToken(_ name: String) -> Self {
    Self("POST", "tokens", ["name": .text(name)], "Making it…", passcode: true)
  }
}
extension Deed where Answer == [DeviceLine] {
  public static var readDevices: Self {
    Self("POST", "devices/read", [:], "Asking…", passcode: true)
  }
  public static func signOut(_ it: DeviceLine) -> Self {
    Self(
      "DELETE", way("devices", it.id), [:], "Signing out…", "\(it.name) is signed out.",
      passcode: true)
  }
}
extension Deed where Answer == [PasskeyLine] {
  public static var readPasskeys: Self {
    Self("POST", "passkeys/read", [:], "Asking…", passcode: true)
  }
  public static func remove(_ it: PasskeyLine) -> Self {
    Self(
      "DELETE", way("passkeys", it.id), [:], "Removing…", "The passkey of \(it.name) is removed.",
      passcode: true)
  }
}
extension Deed where Answer == [AgentLine] {
  public static var readAgents: Self { Self("POST", "agents/read", [:], "Asking…", passcode: true) }
  public static func mayDo(_ it: AgentLine, daily: Bool, lasting: Bool) -> Self {
    Self(
      "PUT", way("agents", it.id), ["daily": .bool(daily), "lasting": .bool(lasting)], "Saving…",
      "Saved.", passcode: true)
  }
  public static func disconnect(_ it: AgentLine) -> Self {
    Self(
      "DELETE", way("agents", it.id), [:], "Disconnecting…", "\(it.name) is disconnected.",
      passcode: true)
  }
}
extension Deed where Answer == Ringing {
  public static var readRinging: Self { Self("POST", "push/read", [:], "Asking…", passcode: true) }
  public static func quiet(_ it: RingDevice) -> Self {
    Self("DELETE", way("push", it.id), [:], "Turning off…", "\(it.name) is quiet.", passcode: true)
  }
}
extension Deed where Answer == Done {
  /// The dashboard's passcode, as the first of the three when it is changed.
  public static var checkPasscode: Self {
    Self("POST", "passcode/check", [:], "Looking…", passcode: true)
  }
  /// Every browser. Tokens go on working, this iPhone's too.
  public static var signOutEverywhere: Self {
    Self("DELETE", "devices", [:], "Signing out…", "Every browser is signed out.", passcode: true)
  }
  /// This iPhone's own token is stopped at the dashboard, and everything that is kept here is forgotten.
  public static var signOut: Self {
    var it = Self("DELETE", "session", [:], "Signing out…", passcode: true)
    it.ends = true
    return it
  }
}
extension Deed where Answer == Session {
  /// The one before goes with it as the proof. It signs nobody out.
  public static func changePasscode(to new: String) -> Self {
    Self(
      "PUT", "passcode", ["passcode": .text(new)], "Saving…", "The passcode is another now.",
      passcode: true, names: ["settings"])
  }
}
extension Deed where Answer == AppTested {
  /// Its `error` is shown as it is.
  public static var testRinging: Self { Self("POST", "push/app/test", [:], "Sending…") }
}
