import Core
import SwiftUI
import UniformTypeIdentifiers

// The dashboard's own settings: GitHub, the repositories, the machines, what merges by itself.

struct GitHubPage: View {
  @Environment(Desk.self) private var desk
  @State private var id = ""
  @State private var secret = ""
  @State private var file = ""
  @State private var picks = false

  var body: some View {
    let prefs = desk.dash.page(.settings)
    let hooks = desk.dash.page(.hooks)
    let isMissing = desk.dash.page(.home).code == "no_github"
    Page(
      isMissing ? "Connect GitHub" : "GitHub",
      reads: prefs.value == nil && prefs.wrong == nil && !isMissing, again: { await prefs.read() }
    ) {
      if isMissing {
        connect
      } else if let it = prefs.value {
        connected(it, hooks.value)
      } else {
        NotRead(page: prefs, rows: 2)
      }
    }
    .holds(prefs).holds(hooks)
    .fileImporter(
      isPresented: $picks, allowedContentTypes: [UTType(filenameExtension: "pem") ?? .data, .data]
    ) { result in
      guard case .success(let url) = result, url.startAccessingSecurityScopedResource() else {
        return
      }
      defer { url.stopAccessingSecurityScopedResource() }
      guard let text = try? String(contentsOf: url, encoding: .utf8), text.contains("PRIVATE KEY")
      else { return desk.refused("That file has no key in it.") }
      (secret, file) = (text, url.lastPathComponent)
    }
  }

  private func connected(_ it: Prefs, _ hooks: Hooks?) -> some View {
    Box {
      Inset {
        Text(
          it.app.isEmpty
            ? "Connected with the token the server was started with" : "Connected as \(it.app)"
        )
        .type(16, 640)
        if !it.app.isEmpty {
          Text("It reads the repositories it is installed on, and does what is pressed here.")
            .type(15, 400).foregroundStyle(Paint.soft)
          Key("Choose repositories") {
            desk.safari("https://github.com/apps/\(it.app)/installations/new")
          }
        }
      }
      if let hooks, hooks.app {
        heard(it, hooks)
        if !hooks.checks { checks(it) }
      }
    }
  }
  private func heard(_ it: Prefs, _ hooks: Hooks) -> some View {
    let trouble = hooks.trouble.map {
      "\($0) Meanwhile GitHub is asked every \(hooks.every) seconds. "
    }
    let last = hooks.heard.map { "The last webhook came \(Say.ago($0))." }
    return Inset(spacing: 8) {
      Status(
        trouble == nil ? .passed : .standards,
        trouble == nil ? "GitHub says what changes as it does" : "GitHub’s webhooks need a look")
      Text((trouble ?? "") + (last ?? "")).type(14.5, 400).foregroundStyle(Paint.soft)
      if trouble != nil {
        Key("What GitHub sent") {
          desk.safari("https://github.com/settings/apps/\(it.app)/advanced")
        }
      }
    }
  }
  private func checks(_ it: Prefs) -> some View {
    Inset(spacing: 8) {
      Status(.queued, "Green pull requests wait for one more machine")
      Text(
        "Allow the App to write checks, and the dashboard says it at once: under Repository permissions, set Checks to Read and write and save. GitHub then asks you to accept it, under Settings, Applications."
      )
      .type(14.5, 400).foregroundStyle(Paint.soft)
      Key("Open the App’s permissions") {
        desk.safari("https://github.com/settings/apps/\(it.app)/permissions")
      }
    }
  }

  @ViewBuilder private var connect: some View {
    Box {
      Inset(spacing: 12) {
        Text(
          "The dashboard reads GitHub through an App of your own. GitHub makes it from a page of the dashboard: give it a name, press Create, then choose the repositories it may see. Its key comes back to your server by itself."
        )
        .type(15.5, 400)
        Key("Connect GitHub", .main) { desk.safari("/settings/github") }
      }
    }
    Part("An App you have already") {
      VStack(alignment: .leading, spacing: 0) {
        Entry(name: "App ID", hint: "1204417", text: $id, mono: true).keyboardType(.numberPad)
        Box {
          Row(
            "The file with its key",
            [
              file.isEmpty
                ? "It ends in .pem. It stays on your server, and you can delete the download afterwards."
                : file
            ], go: { picks = true })
        }
        Do(
          "Connect this App", .connectApp(id: Int(id) ?? 0, secret: secret),
          off: Int(id) == nil || secret.isEmpty ? "Its App ID and its key are needed" : nil
        ) { _ in (secret, file) = ("", "") }
        .padding(.horizontal, 14).padding(.top, 14)
      }
    }
  }
}

struct StandardPage: View {
  @Environment(Desk.self) private var desk
  @State private var names: String?
  var body: some View {
    let page = desk.dash.page(.standard)
    let it = page.value
    Page(
      "Your repositories",
      sub: it.map {
        Text(
          Linked.made(
            "What standards does in them. It is written in \($0.repo), and `standards settings` in a terminal changes the same."
          ))
      }, reads: it == nil && page.wrong == nil, again: { await page.read() }
    ) {
      if let it { content(it) } else { NotRead(page: page) }
    }
    .holds(page)
  }

  @ViewBuilder private func content(_ it: Standard) -> some View {
    let why = it.readOnly.flatMap { $0.isEmpty ? nil : $0 }
    if let why { Box { Text(why).type(15, 400).padding(16) }.padding(.bottom, 12) }
    versions(it, why)
    Part(
      "Which ones",
      "One that is off keeps its code and its tests. The CI, the branch rule and the checklist it had from standards go, and its runs leave these pages."
    ) {
      Box {
        ForEach(it.repos) { repo in
          Row(short(repo.name), [line(repo)]) {
          } end: {
            turn(short(repo.name), repo.held, .heldTo(repo.name, !repo.held), why)
          }
        }
      }
    }
    Part(
      "Every night",
      "All of its tests run, the long ones too, on every system. In a private one that takes some of your free minutes."
    ) {
      Box {
        ForEach(it.repos.filter(\.held)) { repo in
          Row(short(repo.name), [repo.private ? "Private" : ""]) {
          } end: {
            turn(
              "\(short(repo.name)) every night", repo.nightly,
              .nightlyOf(repo.name, !repo.nightly), why)
          }
        }
      }
    }
    writers(it, why)
  }

  private func line(_ repo: HeldTo) -> String {
    [
      repo.private ? "Private" : "",
      repo.skips.isEmpty ? "" : "Without \(repo.skips.joined(separator: ", "))",
    ].filter { !$0.isEmpty }.joined(separator: " · ")
  }

  private func versions(_ it: Standard, _ why: String?) -> some View {
    let byItself = it.updates == "by itself"
    let name = "New versions come by themselves"
    return Box {
      Row(
        name,
        [
          byItself
            ? "Each is tried on all of these first, and only then do they use it."
            : "One that is out waits until you say so. It is then tried on all of these first."
        ]
      ) {
      } end: {
        turn(name, byItself, .updates(byItself ? "when I say so" : "by itself"), why)
      }
      Row(
        "Version",
        ["\(it.version ?? "")\(it.newer.map { ". \($0) is out" } ?? ", the newest")"]
      ) {
      } end: {
        if let newer = it.newer { Do("Take it", small: true, .takeVersion(newer), off: why) }
      }
    }
  }

  private func writers(_ it: Standard, _ why: String?) -> some View {
    let typed = names ?? it.mayWrite.joined(separator: ", ")
    let new = typed.split(whereSeparator: { ", ".contains($0) }).map(String.init)
    return Part(
      "Who else may write",
      "You and your App may open, close and merge pull requests. Anybody else who can is told to you, unless they are named here."
    ) {
      Entry(
        name: "Their names at GitHub", hint: "sam, kim",
        text: Binding {
          typed
        } set: {
          names = $0
        }, mono: true
      )
      .padding(.bottom, -16)
      Do(
        "Keep", .mayWrite(new), off: why ?? (new == it.mayWrite ? "Nothing was changed" : nil)
      ) { _ in names = nil }
      .padding(.horizontal, 14).padding(.top, 10)
    }
  }
  private func turn(_ name: String, _ on: Bool, _ deed: Deed<Standard>, _ why: String?)
    -> some View
  {
    Turn(name, on, works: desk.dash.shows(deed.key), off: why ?? desk.far) { _ in
      desk.press(deed, quiet: true)
    }
  }
}

// MARK: Machines of others

private struct About {
  let short: String
  let gives: [String]
  let costs: String
  let steps: [String]
  static let all = [
    "freestyle": About(
      short: "50 hours a month at full speed. No card",
      gives: [
        "50 hours a month of a Linux machine with 4 cores and 8 GB, at full speed",
        "A job can run for as long as it takes, not only for GitHub’s 6 hours",
        "The machine sleeps between two jobs. That uses no hours, and everything built on it stays",
      ],
      costs:
        "It asks for no card. Leave it like that: without one nothing can be charged, and when the hours are used up it stops.",
      steps: [
        "Open [dash.freestyle.sh](https://dash.freestyle.sh) and sign up. Skip whatever asks for a card.",
        "Make an API key there and call it `standards`.", "Copy the key and paste it here.",
      ]),
    "instabox": About(
      short: "No limit of hours, slower after one. Wants a card",
      gives: [
        "One Linux machine with 4 cores and 8 GB, and no limit of hours",
        "After about an hour at full load it can be slowed down, to one core at the least",
        "After 8 hours of work it has to rest for some minutes. Your job waits, and goes on where it was",
      ],
      costs:
        "It wants a card before the first machine, to know that you are somebody. Before each machine the dashboard asks whether you are still on the free plan, and uses it on no other.",
      steps: [
        "Open [dashboard.instabox.sh](https://dashboard.instabox.sh) and sign up. Stay on the free plan.",
        "Add a card at [dashboard.instabox.sh/card](https://dashboard.instabox.sh/card).",
        "Make a key at [dashboard.instabox.sh/api-keys](https://dashboard.instabox.sh/api-keys), with full access.",
        "Copy the key, which begins with ibk_, and paste it here.",
      ]),
  ]
}
extension Source {
  fileprivate var stands: (Lamp, String) {
    if trying { return (.running, "Being checked") }
    if ready { return (.passed, "Connected") }
    return connected ? (.failed, why ?? "Not in use") : (.none, "Not connected")
  }
}

struct SourcesPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.sources)
    let room = desk.dash.page(.machines)
    Page(
      "Free machines",
      sub: Text(
        "Where machines for big jobs come from. GitHub’s are used first, and none of them costs anything."
      ), reads: page.value == nil && page.wrong == nil, again: { await page.read() }
    ) {
      if let all = page.value {
        Box {
          Row("GitHub", ["Linux and Mac, for up to 5 h 50 min each"]) {
            Status(.passed, "Connected")
          }
          ForEach(all) { one in
            Row(
              one.title, [About.all[one.name]?.short ?? one.size],
              go: { desk.go(.source(one.name)) }
            ) { Status(one.stands.0, one.stands.1) }
          }
        }
      } else {
        NotRead(page: page, rows: 3)
      }
      chats(room.value)
    }
    .holds(page).holds(room).holds(desk.dash.page(.standards))
  }

  private func chats(_ room: Room?) -> some View {
    let owner = desk.dash.page(.standards).value?.repository.split(separator: "/").first ?? ""
    let name = "\(owner)/standards-line"
    return Part(
      "Chats that reach only GitHub",
      "A chat on claude.ai goes only where you let it. Let it come here: under Settings, Capabilities, Allow network egress, add **\(desk.dash.address?.host ?? "")**."
    ) {
      Box {
        Row(
          "Until then, over GitHub",
          ["A private repository of yours carries what is asked for, some seconds slower"]
        ) {
          if room?.post == "private" {
            Status(.passed, "Through \(name)")
          } else if room?.post == "public" {
            Status(.failed, "\(name) is public, so it is not used")
          }
        } end: {
          if room?.post == "public" {
            Key("Its settings", small: true) { desk.safari("https://github.com/\(name)/settings") }
          } else if let room, room.post == nil {
            Key("Make it", small: true) {
              desk.safari("https://github.com/new?name=standards-line&visibility=private")
            }
          }
        }
      }
    }
  }
}

struct SourcePage: View {
  let name: String
  @Environment(Desk.self) private var desk
  @State private var secret = ""
  @State private var anew = false

  var body: some View {
    let page = desk.dash.page(.sources)
    let it = page.value?.first { $0.name == name }
    if page.value != nil, it == nil {
      Gone("There is no such service", "The dashboard knows none of that name.")
    } else {
      Page(
        it?.title ?? name.capitalized, reads: it == nil && page.wrong == nil,
        again: { await page.read() }
      ) {
        if let it { Status(it.stands.0, it.stands.1) }
      } content: {
        if let it {
          if it.connected, !anew { connected(it) } else { connect(it) }
        } else {
          NotRead(page: page)
        }
      }
      .holds(page)
    }
  }

  @ViewBuilder private func connected(_ it: Source) -> some View {
    if let hours = it.hours {
      Part("This month") {
        Box {
          Inset(spacing: 4) {
            Text(hours.words).type(19, 740)
            Text(
              "They start over on \(Words.date(hours.again)). The last ones are kept back, so that no job is cut off."
            )
            .type(14.5, 400).foregroundStyle(Paint.soft)
          }
        }
      }
    }
    Part("What was checked") {
      Box {
        ForEach(Array(it.checks.enumerated()), id: \.offset) { _, check in
          Inset(spacing: 4) {
            Status(lamp(check.state), words(check))
            if let says = check.says, !says.isEmpty {
              Text(says).type(13.5).foregroundStyle(Paint.soft)
            }
          }
        }
      }
    }
    Part("What may go there") {
      Box {
        Row(
          "Private repositories too",
          [
            it.private
              ? "Their code goes to machines of \(it.title) while a job runs, and is deleted with the machine."
              : "Off. Only the code of public repositories goes to \(it.title)."
          ]
        ) {
        } end: {
          Flip("Private repositories too", it.private) { .privateOn(name, $0) }
        }
      }
    }
    VStack(spacing: 10) {
      Do("Check again", .checkSource(name), off: it.trying ? "It is being checked" : nil)
      Key("Use another key") { withAnimation(Move.gap) { anew = true } }
      Do(
        "Disconnect", .danger, .disconnectSource(it),
        sure: Sure(
          "Disconnect?",
          "Its machines end now, with what runs on them, and then the key is forgotten here. Delete it at \(it.title) after that.",
          "Disconnect")
      ) { _ in desk.back() }
    }
    .padding(.horizontal, 14).padding(.top, 16)
  }

  @ViewBuilder private func connect(_ it: Source) -> some View {
    if let about = About.all[name] {
      Part("What you get") {
        VStack(alignment: .leading, spacing: 7) {
          ForEach(about.gives, id: \.self) { words in
            HStack(alignment: .firstTextBaseline, spacing: 9) {
              Text("•").foregroundStyle(Paint.soft)
              Text(words)
            }
            .type(15.5, 400)
          }
        }
        .padding(.horizontal, 20)
        Box { Text(about.costs).type(15, 400).lineSpacing(3).padding(16) }
      }
      Part("What to do") {
        Box {
          ForEach(Array(about.steps.enumerated()), id: \.offset) { i, words in
            Linked("\(i + 1). \(words)").type(15.5, 400).padding(16)
              .frame(maxWidth: .infinity, alignment: .leading)
          }
        }
      }
    }
    Entry(
      name: "The key from \(it.title)", hint: "Paste it", text: $secret, secret: true,
      says: "It stays on your server. No agent, no machine and no page is ever shown it."
    )
    .padding(.top, 16)
    let typed = secret.trimmingCharacters(in: .whitespacesAndNewlines)
    Do(
      "Connect", .main, .connectSource(name, secret: typed),
      off: typed.isEmpty ? "Paste the key" : nil
    ) { _ in
      secret = ""
      anew = false
      Feel.play(.success, .bell)
    }
    .padding(.horizontal, 14)
    Foot(
      "Then everything a job needs is tried there once: a machine starts, sleeps, wakes up and is removed. It takes a minute or two."
    )
    .padding(.top, 10)
  }

  private func lamp(_ state: String) -> Lamp {
    ["waits": .queued, "without": .skipped][state] ?? Lamp(state)
  }
  private func words(_ it: SourceCheck) -> String {
    switch it.name {
    case "key": name == "instabox" ? "The key works, and the plan is free" : "The key works"
    case "start": "A machine starts"
    case "reach": "It reaches this dashboard"
    case "tools": "It has what a build needs"
    case "kvm":
      it.state == "without"
        ? "No Android emulator or virtual machines. Those stay on GitHub"
        : "Android’s emulator and virtual machines run on it"
    case "sleep": "It sleeps, and wakes up where it was"
    case "remove": "It is gone again"
    default: Say.sentence(it.name)
    }
  }
}

// MARK: Merging

struct MergingPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.settings)
    let repos = desk.dash.page(.repos)
    Page(
      "Merging by itself", reads: page.value == nil && page.wrong == nil,
      again: { await page.read() }
    ) {
      if let it = page.value {
        Box {
          Row("Patch updates", ["Dependabot’s, from 1.4.2 to 1.4.3, once everything passed."]) {
          } end: {
            Flip("Patch updates", it.autoPatch) { .autoPatch($0) }
          }
          Row(
            "Minor updates",
            ["From 1.4.2 to 1.5.0. One below 1.0 or a major one always waits for you."]
          ) {
          } end: {
            Flip("Minor updates", it.autoMinor) { .autoMinor($0) }
          }
        }
        if let on = it.review { review(on) }
        anyway(it, repos.value ?? [])
      } else {
        NotRead(page: page, rows: 3)
      }
    }
    .holds(page).holds(repos)
  }

  private func review(_ on: Bool) -> some View {
    Part("Review before merging") {
      Box {
        Inset {
          Status(on ? .passed : .skipped, on ? "On" : "Off")
          Text(
            "\(on ? "No change" : "Turned on, no change") of more than 10 lines of code is merged before fresh agents have looked at it. Dependabot’s need none."
          )
          .type(14.5, 400).foregroundStyle(Paint.soft)
          if on {
            Do(
              "Turn off", .review(false),
              sure: Sure(
                "Turn off the review?",
                "Agents can then merge a change that nobody but they has looked at.", "Turn off"))
          } else {
            Do("Turn on", .main, .review(true))
          }
        }
      }
    }
  }

  private func anyway(_ it: Prefs, _ repos: [Repo]) -> some View {
    let on = it.mergeAnyway
    let rules = repos.flatMap(\.standard).compactMap(\.apps).map { $0.contains(it.appId) }
    let left = rules.count { $0 != on }
    let all = Words.count(rules.count, "repository", "repositories")
    return Part("Merge anyway") {
      Box {
        Inset {
          if left > 0 {
            Status(
              .running, "Being turned \(on ? "on" : "off"): \(rules.count - left) of \(all)")
          } else {
            Status(on ? .passed : .skipped, on ? "On" : "Off")
          }
          Text(
            "For a pull request that standards or GitHub could not finish checking. It never merges a change that failed."
          )
          .type(14.5, 400).foregroundStyle(Paint.soft)
          Do(
            on ? "Turn off" : "Turn on", .anyway(!on),
            sure: on
              ? nil
              : Sure(
                "Turn on Merge anyway?",
                "GitHub then lets the dashboard merge a pull request into main before its checks are green. The dashboard does so only when you press Merge anyway.",
                "Turn on"))
        }
      }
    }
  }
}
