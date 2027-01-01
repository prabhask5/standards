import Core
import Standards
import SwiftUI
import Wire

/// What is this iPhone's first, then what is the dashboard's.
struct SettingsPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let prefs = desk.dash.page(.settings)
    let sources = desk.dash.page(.sources)
    let standard = desk.dash.page(.standard)
    let mac = desk.dash.page(.mac)
    Page("Settings", again: { await prefs.read() }) {
      Box {
        go(.connection, "Connection", "\(desk.dash.address?.name ?? ""), \(live)")
        go(
          .notifications, "Notifications",
          desk.ringer.stand == .on ? "On this iPhone" : "Off on this iPhone")
        Row("Lock", [lock]) {
        } end: {
          Turn("Lock", desk.lock.isOn) { on in desk.choosing = on ? .lock : .lockOff }
        }
        go(.lock, "Passcode and Face ID", "This iPhone’s own")
      }
      Box {
        Row("Sound", ["Short ones, and none with the silent switch"]) {
        } end: {
          Turn("Sound", desk.choices.sound) { desk.choices.sound = $0 }
        }
        Row("Haptics") {
        } end: {
          Turn("Haptics", desk.choices.haptics) { desk.choices.haptics = $0 }
        }
      }
      .padding(.top, 12)
      Part("The dashboard") {
        Box {
          go(.code, "Its passcode", "Change it. It opens the web app on every device")
          go(.passkeys, "Passkeys", "For the web app")
          go(.devices, "Devices", "The browsers that are signed in")
          go(.tokens, "API tokens", "For an app or a script")
          go(.agents, "Connected agents", "Claude, ChatGPT and others")
          go(.github, "GitHub", github(prefs.value))
          go(
            .repositories, "Your repositories",
            standard.value.map {
              "\($0.repos.count(where: \.held)) held to the standard"
            } ?? "What standards does in them")
          go(
            .machines, "Free machines",
            (["GitHub"] + (sources.value ?? []).filter(\.connected).map(\.title)).joined(
              separator: ", "))
          go(
            .mac, "Your Mac",
            mac.value.map { $0.connected ? "\($0.name ?? "A Mac"), connected" : "Not connected" }
              ?? "")
          go(.merging, "Merging by itself", merging(prefs.value))
          go(.log, "What was done here", "Every merge, rerun, release and change of a setting")
          go(.about, "About", "Version \(Standards.version)")
        }
      }
    }
    .holds(prefs).holds(sources).holds(standard).holds(mac)
    .task { await desk.ringer.looks() }
  }

  private func go(_ one: Place.Setting, _ title: String, _ line: String) -> some View {
    Row(title, [line], go: { desk.go(.setting(one)) })
  }
  private var live: String {
    desk.dash.reach == .noSignal
      ? "no signal" : desk.dash.isLive && !desk.dash.isOld ? "live" : "connecting"
  }
  private var lock: String {
    guard desk.lock.isOn else { return "Off" }
    let who = desk.lock.usesFace ? "Face ID, then your passcode" : "your passcode"
    return "Asks for \(who), \(desk.lock.after.sentence)."
  }
  private func github(_ it: Prefs?) -> String {
    guard let it else { return "" }
    return it.app.isEmpty ? "Connected with a token" : "Connected as \(it.app)"
  }
  private func merging(_ it: Prefs?) -> String {
    guard let it else { return "" }
    let kinds = [it.autoPatch ? "patch" : nil, it.autoMinor ? "minor" : nil].compactMap { $0 }
    let first =
      kinds.isEmpty ? "Nothing" : "Dependabot’s \(kinds.joined(separator: " and ")) updates"
    return it.review ? first + "; every change is reviewed" : first
  }
}

extension Lock.After {
  var words: String {
    switch self {
    case .never: "Never"
    case .atOnce: "At once"
    case .minute: "One minute"
    case .fiveMinutes: "Five minutes"
    case .hour: "One hour"
    }
  }
  var sentence: String {
    switch self {
    case .never: "only when the app begins anew"
    case .atOnce: "each time you come back"
    case .minute: "after one minute away"
    case .fiveMinutes: "after five minutes away"
    case .hour: "after one hour away"
    }
  }
}

struct SettingPage: View {
  let one: Place.Setting
  var body: some View {
    switch one {
    case .connection: ConnectionPage()
    case .notifications: NotificationsPage()
    case .lock: LockSettings()
    case .code: CodePage()
    case .passkeys: PasskeysPage()
    case .devices: DevicesPage()
    case .tokens: TokensPage()
    case .agents: AgentsPage()
    case .github: GitHubPage()
    case .repositories: StandardPage()
    case .machines: SourcesPage()
    case .mac: MacSettingsPage()
    case .merging: MergingPage()
    case .log: AuditPage()
    case .about: AboutPage()
    }
  }
}

// MARK: This iPhone's

private struct ConnectionPage: View {
  @Environment(Desk.self) private var desk
  @State private var asks = false
  @State private var answers: String?
  var body: some View {
    Page("Connection") {
      Box {
        Row("Address", [desk.dash.address?.name ?? ""])
        Row("Token", ["In this iPhone’s Keychain, and nowhere else"])
        TimelineView(.periodic(from: .now, by: Standards.still ? 3600 : 1)) { now in
          Row("Live", [word(now.date)]) {
          } end: {
            Status(
              desk.dash.reach == .noSignal
                ? .failed : desk.dash.isLive && !desk.dash.isOld ? .passed : .queued,
              desk.dash.reach == .noSignal
                ? "No signal"
                : desk.dash.isLive && !desk.dash.isOld ? "Live" : "Connecting again")
          }
        }
        Row("Server", [desk.dash.instance?.version ?? ""])
      }
      if let answers { Foot(answers).padding(.top, 10) }
      VStack(spacing: 10) {
        Key("Try it now", doing: "Asking…", works: asks) {
          asks = true
          Task {
            let began = ContinuousClock.now
            let page = desk.dash.page(.instance)
            await page.read()
            let long = Int((ContinuousClock.now - began) / .milliseconds(1))
            answers = page.wrong ?? "It answers in \(long) ms."
            desk.dash.tryNow()
            Feel.play(page.wrong == nil ? .success : .warning, page.wrong == nil ? .bell : .stop)
            asks = false
          }
        }
        Key("Disconnect", .danger) {
          desk.asks(
            "Disconnect this iPhone?",
            "The address and the token are deleted here, and so is everything it kept. The token itself goes on working until it is stopped: *Sign out here*, under Devices, does both.",
            "Disconnect"
          ) { desk.dash.forget() }
        }
      }
      .padding(.horizontal, 14).padding(.top, 14)
    }
  }
  private func word(_ now: Date) -> String {
    guard let last = desk.dash.lastWord else { return "No word has come yet" }
    let s = Int(now.timeIntervalSince(last))
    return s < 60
      ? "The last word came \(s < 2 ? "just now" : "\(s) seconds ago")"
      : "The last word came \(Say.ago(last, now: now))"
  }
}

private struct NotificationsPage: View {
  @Environment(Desk.self) private var desk
  @State private var ringing: Ringing?

  private struct Rule: Identifiable {
    let id: String
    let name: String
    let says: String
    /// What holds where settings from before it say nothing.
    var unsaid = "off"
  }
  private static let rules = [
    Rule(
      id: "iphone", name: "Your iPhone apps",
      says:
        "A new version can be installed, one opens for 30 days or less, an iPhone was added, or Apple wants something",
      unsaid: "instant"),
    Rule(
      id: "needs", name: "Something needs you",
      says:
        "A pull request is ready to merge, main turned red or green again, a release is out or failed, a command you ran has ended, or a new device signed in"
    ),
    Rule(id: "ci", name: "A pull request failed", says: "Agents see this by themselves"),
    Rule(
      id: "merged", name: "An update merged by itself", says: "Dependabot’s, where you let them",
      unsaid: "batched"),
    Rule(
      id: "system", name: "standards or GitHub has a problem",
      says: "Runs are held up, the reconciler failed, or GitHub cannot be read"),
  ]

  var body: some View {
    let prefs = desk.dash.page(.settings)
    Page("Notifications", again: { await prefs.read() }) {
      mine
      Part("Other devices that ring") {
        Box {
          if let ringing {
            if ringing.devices.isEmpty {
              Text("No browser rings.").type(15, 400).foregroundStyle(Paint.soft).padding(16)
            }
            ForEach(ringing.devices) { one in
              Row(one.name) {
              } end: {
                Do(
                  "Turn off", small: true, .quiet(one),
                  sure: Sure(
                    "Turn off \(one.name)?", "Only the device itself can turn them on again.",
                    "Turn off")
                ) { self.ringing = $0 }
              }
            }
          } else {
            Row("The browsers", ["Shown with the dashboard’s passcode"]) {
            } end: {
              Do("Show", small: true, .readRinging, quiet: true) { ringing = $0 }
            }
          }
        }
      }
      if let it = prefs.value?.notify { told(it) } else { NotRead(page: prefs).padding(.top, 22) }
    }
    .holds(prefs)
    .task { await desk.ringer.looks() }
  }

  @ViewBuilder private var mine: some View {
    let ringer = desk.ringer
    if ringer.stand == .denied {
      Box {
        Inset {
          Text("This iPhone was told to say no").type(16, 640)
          Text(
            "Open the iPhone’s Settings, then Notifications, then standards, and allow them there."
          )
          .type(15, 400).foregroundStyle(Paint.soft)
          Key("Open Settings", .main) {
            if let url = URL(string: UIApplication.openNotificationSettingsURLString) {
              UIApplication.shared.open(url)
            }
          }
        }
      }
    } else {
      Box {
        Row("On this iPhone", ["Also while standards is closed"]) {
        } end: {
          Turn(
            "On this iPhone", ringer.stand == .on, works: ringer.isAtWork, off: desk.far
          ) { on in
            Task {
              do throws(Ringer.Silent) {
                if on { try await ringer.turnsOn() } else { try await ringer.off() }
              } catch { desk.refused(error.why) }
            }
          }
        }
        Row("In the Dynamic Island", ["Runs of main, and what you merged"]) {
        } end: {
          Turn("In the Dynamic Island", desk.choices.activities) {
            desk.choices.activities = $0
            ringer.activitiesChanged()
          }
        }
      }
      if ringer.stand == .on {
        Key("Send a test", doing: "Sending…", works: ringer.isTesting, off: desk.far) {
          Task {
            do throws(Ringer.Silent) { try await ringer.test() } catch { desk.refused(error.why) }
          }
        }
        .padding(.horizontal, 14).padding(.top, 12)
      }
    }
  }

  private func told(_ it: Notify) -> some View {
    Part("What is told") {
      Box {
        ForEach(Self.rules) { rule in
          VStack(alignment: .leading, spacing: 10) {
            Text(rule.name).type(16, 640).foregroundStyle(Paint.ink)
            Text(rule.says).type(13.5, 400).foregroundStyle(Paint.soft)
            Pill(
              rule.name,
              [("instant", "At once"), ("batched", "Collected into one"), ("off", "Never")],
              Binding {
                it.rules[rule.id] ?? rule.unsaid
              } set: { new in
                change(it) { $0.rules[rule.id] = new }
              })
          }
          .padding(16)
        }
      }
      Box {
        Row("Minutes a collected one waits for more") {
        } end: {
          LessMore(
            name: "Minutes a collected one waits for more",
            value: Binding {
              it.minutes
            } set: { new in
              change(it) { $0.minutes = new }
            }, by: 5, within: 1...240
          ) { "\($0)" }
        }
        Row("Hold them at night", ["And send them together in the morning"]) {
        } end: {
          Turn(
            "Hold them at night", it.quiet, works: desk.dash.shows(Deed.notify(it).key),
            off: desk.far
          ) { on in change(it) { $0.quiet = on } }
        }
        if it.quiet {
          hour("From", it.from) { new in change(it) { $0.from = new } }
          hour("To", it.to) { new in change(it) { $0.to = new } }
        }
      }
      .padding(.top, 12)
    }
  }
  private func hour(_ name: String, _ value: String, set: @escaping (String) -> Void) -> some View {
    Row(name) {
    } end: {
      DatePicker(
        name,
        selection: Binding {
          let parts = value.split(separator: ":").compactMap { Int($0) }
          return Calendar.current.date(
            bySettingHour: parts.first ?? 22, minute: parts.count > 1 ? parts[1] : 0, second: 0,
            of: .now) ?? .now
        } set: { date in
          let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
          set(String(format: "%02d:%02d", parts.hour ?? 0, parts.minute ?? 0))
        }, displayedComponents: .hourAndMinute
      )
      .labelsHidden()
    }
  }
  private func change(_ it: Notify, _ how: (inout Notify) -> Void) {
    var new = it
    how(&new)
    guard new != it else { return }
    new.zone = TimeZone.current.identifier
    desk.press(.notify(new))
  }
}

private struct LockSettings: View {
  @Environment(Desk.self) private var desk
  @State private var works = false
  var body: some View {
    let lock = desk.lock
    Page(
      "Passcode and Face ID",
      sub: Text("This iPhone’s own. They work with no signal too, and open nothing else.")
    ) {
      Box {
        Row(
          lock.isOn ? "Change the passcode" : "Choose a passcode",
          [
            lock.isOn
              ? "It asks for the one you have first"
              : "Six to twelve digits. Then this iPhone asks for it"
          ], go: { desk.choosing = .lock })
        Row("Ask", ["When you come back after"]) {
        } end: {
          if lock.isOn {
            Pill(
              "Ask", Lock.After.allCases.map { ($0, $0.words) },
              Binding {
                lock.after
              } set: {
                lock.ask($0)
              })
          } else {
            Text("Never")
          }
        }
        Row(
          "Face ID",
          [lock.isOn ? "It is asked first. The passcode always works" : "Comes with a passcode"]
        ) {
        } end: {
          Turn(
            "Face ID", lock.usesFace, works: works,
            off: !lock.isOn
              ? "Choose a passcode first"
              : lock.hasFace || lock.usesFace
                ? nil : "This iPhone has no Face ID, or it is not allowed"
          ) { on in
            works = true
            Task {
              if await lock.useFace(on, why: "It opens standards.") {
                desk.done(on ? "Face ID opens it now." : "Only the passcode opens it now.")
              } else {
                desk.says(why: "Not recognised")
              }
              works = false
            }
          }
        }
      }
      if lock.isOn {
        Key("Turn the lock off", .danger) { desk.choosing = .lockOff }
          .padding(.horizontal, 14).padding(.top, 14)
      }
    }
  }
}

private struct AboutPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let standing = desk.dash.page(.standards)
    Page("About") {
      Box {
        Row("App") {
        } end: {
          Text(Standards.version)
        }
        Row("Server") {
        } end: {
          Text(desk.dash.instance?.version ?? "")
        }
        if let repo = standing.value?.repository {
          Row("The source", [repo], go: { desk.safari("https://github.com/\(repo)") })
        }
        Row("See the opening again", go: { desk.film += 1 })
        Row("Overpass, the typeface", ["SIL Open Font License 1.1"])
      }
    }
    .holds(standing)
  }
}

// MARK: Shown with the passcode

/// What the dashboard shows a token only with its passcode: asked each time, and gone as one leaves the page.
private struct Gate<A: Decodable & Sendable, Content: View>: View {
  let deed: Deed<A>
  @Binding var value: A?
  @ViewBuilder let content: (A) -> Content
  var body: some View {
    if let value {
      content(value)
    } else {
      Nothing(
        "Shown with the dashboard’s passcode",
        "It is asked each time, and nothing of this page is kept on this iPhone.")
      Do("Show", .main, deed, quiet: true) { new in withAnimation(Move.gap) { value = new } }
        .padding(.horizontal, 14).padding(.top, 16)
    }
  }
}

private struct CodePage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    Page(
      "Its passcode",
      sub: Text("It opens the web app on every device, and what this app asks you for each time.")
    ) {
      Box {
        Row(
          "Change it", ["6 to 12 digits. It asks for the one there is first."],
          go: {
            if let far = desk.far { desk.says(why: far) } else { desk.choosing = .dashboard }
          })
      }
      Foot(
        "Forgotten? Start the container once with `RESET_PASSCODE=1`. This iPhone goes on working meanwhile."
      )
      .padding(.top, 12)
    }
    .holds(desk.dash.page(.session))
  }
}

private struct PasskeysPage: View {
  @Environment(Desk.self) private var desk
  @State private var keys: [PasskeyLine]?
  var body: some View {
    Page(
      "Passkeys",
      sub: Text(
        "They open the web app with Face ID or Touch ID. A passkey is optional: the passcode always works too."
      )
    ) {
      Gate(deed: .readPasskeys, value: $keys) { all in
        if all.isEmpty {
          Nothing("There is no passkey")
        } else {
          Box { ForEach(all) { row($0) } }
        }
        Key("Add one in the browser", sign: "safari") { desk.safari("/settings/passkeys") }
          .padding(.horizontal, 14).padding(.top, 14)
        Foot("A passkey belongs to the web address, so only a browser that is there can make one.")
          .padding(.top, 10)
      }
    }
  }
  private func row(_ one: PasskeyLine) -> some View {
    let used = one.seen.map { "used \(Say.ago($0))" } ?? "never used"
    return Row(one.name, ["Added \(Words.date(one.made)), \(used)"]) {
    } end: {
      Do(
        "Remove", .danger, small: true, .remove(one),
        sure: Sure(
          "Remove the passkey?", "It opens standards no more. Your passcode goes on working.",
          "Remove")
      ) { keys = $0 }
    }
  }
}

private struct DevicesPage: View {
  @Environment(Desk.self) private var desk
  @State private var all: [DeviceLine]?
  var body: some View {
    Page("Devices", sub: Text("The browsers that are signed in.")) {
      Gate(deed: .readDevices, value: $all) { list in
        Box {
          ForEach(list) { one in
            Row(one.name, ["Last seen \(Say.ago(one.seen))"]) {
            } end: {
              Do(
                "Sign out", .danger, small: true, .signOut(one),
                sure: Sure("Sign it out?", "It has to sign in again to come back.", "Sign out")
              ) { all = $0 }
            }
          }
          Row("This iPhone", ["With a token of its own"]) {
          } end: {
            Text("This one").type(14, 640).foregroundStyle(Paint.clear)
          }
        }
      }
      VStack(spacing: 10) {
        Do(
          "Sign out here", .signOut,
          sure: Sure(
            "Sign this iPhone out?",
            "Its token is stopped at the dashboard, and everything it kept is deleted here.",
            "Sign out"))
        Do(
          "Sign out everywhere", .danger, .signOutEverywhere,
          sure: Sure(
            "Sign out everywhere?",
            "Every browser has to sign in again. Tokens go on working, this iPhone’s too.",
            "Sign out")
        ) { _ in if all != nil { all = [] } }
      }
      .padding(.horizontal, 14).padding(.top, 14)
      Foot("Tokens go on working, this iPhone’s too. Stop them under API tokens.")
        .padding(.top, 10)
    }
  }
}

private struct TokensPage: View {
  @Environment(Desk.self) private var desk
  @State private var all: [TokenLine]?
  @State private var made: TokenMade?
  @State private var name = ""
  var body: some View {
    Page(
      "API tokens",
      sub: Text("For your iPhone app or a script. Whoever has one can merge and release.")
    ) {
      Gate(deed: .readTokens, value: $all) { content($0) }
    }
    .onChange(of: made == nil) { desk.hidesInSwitcher = made != nil }
    .onDisappear { desk.hidesInSwitcher = false }
  }

  @ViewBuilder private func content(_ list: [TokenLine]) -> some View {
    if let made {
      Box {
        Inset(spacing: 9) {
          Text("For \(made.name)").type(16, 640)
          Text("Type both into it once. The token is shown only now.").type(14.5, 400)
            .foregroundStyle(Paint.soft)
          Copied(made.address, "Copy the address")
          Copied(made.token, "Copy the token", secret: true)
        }
      }
      .padding(.bottom, 12)
    }
    Box {
      if let made, !list.contains(where: { $0.id == made.id }) {
        Row(made.name, ["\(made.begin)…, never used"])
      }
      ForEach(list) { row($0) }
    }
    Entry(name: "What is the new one for?", hint: "Shortcuts", text: $name).padding(.top, 18)
    let typed = name.trimmingCharacters(in: .whitespaces)
    Do(
      "Make a token", .main, .makeToken(typed), off: typed.isEmpty ? "Say what it is for" : nil,
      quiet: true
    ) {
      made = $0
      name = ""
      Feel.play(.success, .bell)
    }
    .padding(.horizontal, 14)
  }

  private func row(_ one: TokenLine) -> some View {
    let used = one.seen.map { "used \(Say.ago($0))" } ?? "never used"
    let mine = one.this == true
    return Row(one.name, ["\(one.begin)…, \(used)\(mine ? ". This iPhone’s" : "")"]) {
    } end: {
      if mine {
        Do(
          "Stop it", .danger, small: true, .stopMine(one),
          sure: Sure(
            "Stop this iPhone’s own?",
            "This iPhone is signed out at once, and nothing of the dashboard stays on it. You can make another token.",
            "Stop it"))
      } else {
        Do(
          "Stop it", .danger, small: true, .stop(one),
          sure: Sure(
            "Stop this token?",
            "Whatever uses it is signed out at once. It cannot be started again; you can make another.",
            "Stop it")
        ) {
          all = $0
          if made?.id == one.id { made = nil }
        }
      }
    }
  }
}

private struct AgentsPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let audit = desk.dash.page(.audit)
    Page("Connected agents") {
      Gate(deed: .readAgents, value: Bindable(desk).agents) { list in
        if list.isEmpty {
          Nothing("No agent is connected")
        } else {
          Box {
            ForEach(list) { one in
              Row(
                one.name, ["Used \(Say.ago(one.seen)). \(Self.may(one))"],
                go: { desk.go(.agent(one.id)) })
            }
          }
        }
      }
      Part(
        "Connect another",
        "Paste it into Claude or ChatGPT as a custom connector. A page in the browser asks you before anything is allowed."
      ) {
        Copied("https://\(desk.dash.address?.name ?? "")/mcp", "Copy the address")
          .padding(.horizontal, 14)
      }
      let did = (audit.value ?? []).filter { $0.by != nil }
      if !did.isEmpty {
        Part("What they did") { Box { ForEach(did.prefix(20)) { AuditRow(it: $0) } } }
      }
    }
    .holds(audit)
    .onDisappear { if case .agent = desk.top.place {} else { desk.agents = nil } }
  }
  static func may(_ it: AgentLine) -> String {
    switch (it.daily, it.lasting) {
    case (true, true): "May do everything"
    case (true, false): "May do everyday things"
    case (false, true): "May do what lasts"
    case (false, false): "May only read"
    }
  }
}

struct AgentPage: View {
  let id: String
  @Environment(Desk.self) private var desk
  var body: some View {
    let audit = desk.dash.page(.audit)
    if let it = desk.agents?.first(where: { $0.id == id }) {
      Page(it.name, sub: Text("\(it.host), connected \(Say.ago(it.made))")) {
        Box {
          Row(
            "Read everything",
            ["Pull requests, runs, logs, tests, metrics, machines, apps, settings"]
          ) {
          } end: {
            Text("Always")
          }
          Row(
            "Everyday actions",
            ["Run again, stop, try an app, start a machine, let a test out of quarantine"]
          ) {
          } end: {
            may("Everyday actions", it.daily, .mayDo(it, daily: !it.daily, lasting: it.lasting))
          }
          Row(
            "Actions that last", ["Merge, release, withdraw, share an app, change a setting"]
          ) {
          } end: {
            may("Actions that last", it.lasting, .mayDo(it, daily: it.daily, lasting: !it.lasting))
          }
        }
        let did = (audit.value ?? []).filter { $0.by == it.name }
        if !did.isEmpty {
          Part("What it did") { Box { ForEach(did.prefix(30)) { AuditRow(it: $0) } } }
        }
        Do(
          "Disconnect", .danger, .disconnect(it),
          sure: Sure(
            "Disconnect \(it.name)?",
            "It reads and does nothing here from then on. It can ask to be connected again.",
            "Disconnect")
        ) {
          desk.agents = $0
          desk.back()
        }
        .padding(.horizontal, 14).padding(.top, 20)
      }
      .holds(audit)
    } else {
      Gone("This agent is not here", "Open it from [Connected agents](/settings/agents).")
    }
  }
  private func may(_ name: String, _ on: Bool, _ deed: Deed<[AgentLine]>) -> some View {
    Turn(name, on, works: desk.dash.shows(deed.key), off: desk.far) { _ in
      desk.press(deed) { desk.agents = $0 }
    }
  }
}

// MARK: What was done

private struct AuditPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.audit)
    Page(
      "What was done here", sub: Text("Every merge, rerun, release and change of a setting."),
      reads: page.value == nil && page.wrong == nil, again: { await page.read() }
    ) {
      if let all = page.value {
        if all.isEmpty {
          Nothing("Nothing yet")
        } else {
          Days(items: all, at: \.at) { AuditRow(it: $0) }
        }
      } else {
        NotRead(page: page)
      }
    }
    .holds(page)
  }
}
private struct AuditRow: View {
  let it: Core.Entry
  var body: some View {
    let line = [it.target, it.by.map { "with \($0)" } ?? "", Say.ago(it.at)]
      .filter { !$0.isEmpty }.joined(separator: " · ")
    Row(Say.sentence(it.action.replacing("-", with: " ")), [line, it.error ?? ""]) {
    } end: {
      Status(it.error == nil ? .passed : .failed, it.error == nil ? "Done" : "Not done")
    }
  }
}
