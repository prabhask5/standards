import Core
import SwiftUI

extension MacPage {
  var stands: (Lamp, String) {
    if says.checking == true, state != "asleep", state != "off" {
      return (.running, "Being checked")
    }
    switch state {
    case "works": return (.running, "At work")
    case "idle": return (.passed, "Awake, nobody uses it")
    case "paused": return (.queued, "Paused")
    case "asleep": return (.none, "Asleep")
    case "off": return (.none, "Off")
    case "broken": return (.failed, "Stopped")
    default: return (.none, "Not connected")
    }
  }
  var isAway: Bool { state == "asleep" || state == "off" }
}
private func gigabytes(_ n: Double) -> String {
  n < 10 ? "\(((n * 10).rounded() / 10).formatted()) GB" : "\(Int(n.rounded())) GB"
}

/// The owner's own Mac: how it is, what goes on there, and everything that happened in seven days.
struct YourMacPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.mac)
    let it = page.value
    Page(
      "Your Mac", reads: it == nil && page.wrong == nil,
      more: it?.connected == true
        ? [PageChoice("Its settings", "gearshape") { desk.go(.setting(.mac)) }] : [],
      again: { await page.read() }
    ) {
      if let it {
        if it.connected { content(it) } else { NoMac() }
      } else {
        NotRead(page: page)
      }
    }
    .holds(page)
  }

  @ViewBuilder private func content(_ it: MacPage) -> some View {
    Deck {
      Stand(it.stands.0, it.stands.1, line(it))
      if it.says.full == true {
        VStack(alignment: .leading, spacing: 2) {
          Status(.due, it.set.disk.map { "Its \($0) GB are full" } ?? "Its room is full")
          Button("Room on its disk") { desk.go(.setting(.mac)) }
            .type(14.5, 640).foregroundStyle(Paint.link).frame(minHeight: 44)
        }
      }
      if it.state != "broken" {
        VStack(spacing: 10) {
          pause(it)
          if !it.works.isEmpty {
            Do(
              "Stop everything", .danger, .stopAll,
              sure: Sure(
                "Stop everything?",
                "Every command and server on it ends now. Whoever asked for one is told that you stopped it, and may ask again.",
                "Stop everything"))
          }
        }
      }
    }
    if it.state == "broken" {
      Deck {
        Status(.failed, it.says.trouble ?? "It does nothing now")
        if let what = it.says.do { Linked(what).type(15, 400).foregroundStyle(Paint.soft) }
        Do("Check again", .main, .check)
      }
      .padding(.top, 12)
    }
    if let wants = it.says.wants, !wants.isEmpty {
      Deck {
        Status(
          .due,
          "The new version asks for \(Words.count(wants.count, "more command", "more commands"))")
        Linked(
          wants.map { "`\($0)`" }.joined(separator: ", ")
            + ". Until you allow it, only what was allowed before can be done."
        )
        .type(15, 400).foregroundStyle(Paint.soft)
        Do("Allow", .main, .allowMac)
      }
      .padding(.top, 12)
    }
    phones(it)
    MacLogView(mac: it)
    if !it.week.isEmpty {
      Foot(
        "This week: "
          + it.week.map { "\($0.repo) \(Say.lasted($0.seconds))" }.joined(separator: ", ") + "."
      )
      .padding(.top, 9)
    }
  }

  private func line(_ it: MacPage) -> String {
    if it.isAway || it.state == "paused" {
      return (it.when.map { "Since \(Words.clock($0)). " } ?? "") + "What agents ask for waits."
    }
    let says = it.says
    let power = says.battery < 0 || says.plugged ? "Plugged in" : "On battery, \(says.battery)%"
    return
      "\(power). \(gigabytes(says.used).replacing(" GB", with: "")) of \(gigabytes(says.memory)) memory in use, \(gigabytes(says.free)) of disk free."
  }

  @ViewBuilder private func pause(_ it: MacPage) -> some View {
    if it.state == "paused" {
      Do("Go on", .main, .resume)
    } else if it.works.isEmpty {
      Do("Pause", .pause())
    } else {
      let works = desk.dash.shows(Deed.pause().key)
      Key("Pause", doing: "Pausing…", works: works, off: desk.far) {
        desk.asks(
          .sheet(
            .init("Pause your Mac?") {
              Text(
                "\(Words.count(it.works.count, "command runs", "commands run")) on it now. New ones wait until you go on."
              )
              .type(15, 400).foregroundStyle(Paint.soft)
              VStack(spacing: 10) {
                Key("Let it finish", .main) {
                  desk.closes()
                  desk.press(.pause())
                }
                Key("End it now", .danger) {
                  desk.closes()
                  desk.press(.pause(now: true))
                }
                Key("Stay") { desk.closes() }
              }
            }))
      }
    }
  }

  @ViewBuilder private func phones(_ it: MacPage) -> some View {
    if it.phones.isEmpty {
      Nothing("No iPhone is on").padding(.top, 22)
    } else {
      Part("\(it.phones.count) of \(it.set.phones) iPhones on") {
        ScrollView(.horizontal) {
          HStack(alignment: .top, spacing: 14) {
            ForEach(it.phones) { phone in
              Button {
                opens(phone)
              } label: {
                VStack(alignment: .leading, spacing: 5) {
                  LivePhone(phone: phone).frame(width: 150)
                  Text(phone.repo).type(13.5, 640).foregroundStyle(Paint.ink).lineLimit(1)
                  Text(phone.shows).type(12.5).foregroundStyle(Paint.soft).lineLimit(1)
                }
                .frame(width: 150)
              }
              .buttonStyle(Gives())
              .accessibilityLabel("The iPhone of \(phone.repo), large")
            }
          }
          .padding(.horizontal, 20)
        }
        .scrollIndicators(.hidden)
      }
    }
  }
  private func opens(_ phone: MacPhoneShown) {
    desk.asks(
      .sheet(
        .init(phone.repo) {
          Text("\(phone.name), live. You can only look at it.").type(15, 400)
            .foregroundStyle(Paint.soft)
          LivePhone(phone: phone).frame(maxWidth: 246, maxHeight: 520).frame(maxWidth: .infinity)
          VStack(spacing: 10) {
            Do("Turn it off", .danger, .turnOff(phone)) { _ in desk.closes() }
            CloseKey()
          }
        }))
  }
}

private struct LivePhone: View {
  let phone: MacPhoneShown
  var body: some View {
    Seen(phone.picture, says: "\(phone.name), showing \(phone.shows)", every: .milliseconds(700))
      .clipShape(.rect(cornerRadius: 24, style: .continuous))
      .overlay(alignment: .topTrailing) {
        Text("Live").type(11, 750).foregroundStyle(.white)
          .padding(.horizontal, 8).frame(height: 20).background(Paint.sure, in: .capsule)
          .padding(9).accessibilityHidden(true)
      }
  }
}

/// No Mac is there: a line to paste, and what it is for.
private struct NoMac: View {
  @Environment(Desk.self) private var desk
  @State private var line: MacLine?
  var body: some View {
    Box {
      Inset(spacing: 12) {
        if let line {
          Text("Paste this in the Mac’s Terminal").type(16, 640)
          Copied(line.line, "Copy the line")
          TimelineView(.periodic(from: .now, by: 1)) { now in
            let left = line.until.timeIntervalSince(now.date)
            Status(
              left > 0 ? .queued : .failed,
              left > 0 ? "Good once, for \(Say.clock(left))" : "It is too old now")
          }
          ShareLink("Send it to the Mac", item: line.line).type(15, 640)
            .foregroundStyle(Paint.link).frame(minHeight: 44)
          Do("Make a new line", .connectMac, quiet: true) { self.line = $0 }
        } else {
          Text("No Mac is connected").type(16, 640)
          Text(
            "It needs Xcode and about 15 GB. It calls this dashboard, and nothing on it can be reached from outside."
          )
          .type(15, 400).foregroundStyle(Paint.soft)
          Do("Connect a Mac", .main, .connectMac, quiet: true) { self.line = $0 }
        }
      }
    }
    Part("What it is for") {
      Box {
        Row(
          "What agents can do there",
          [
            "Use a simulated iPhone, and build and serve an app with pnpm, npm and node. There is no way to run another command"
          ])
        Row(
          "What an app cannot do there",
          [
            "Read your files or your Keychain, write outside its own folder, start a program of yours, or reach anything but npm"
          ])
        Row(
          "How it goes away again",
          [
            "Disconnect it here, or paste the same line with remove. All of it is in one folder"
          ])
      }
    }
  }
}

/// *What happened*: ten to a page, every page as high as the first.
private struct MacLogView: View {
  let mac: MacPage
  @Environment(Desk.self) private var desk
  @State private var history: MacHistory?
  @State private var repo = ""

  var body: some View {
    let it = history?.page.value
    Part("What happened") {
      Pill(
        "Repository",
        [("", "Every repository")] + (it?.repos ?? mac.repos).map { ($0, $0) }, $repo)
    } content: {
      if let history, history.page.isGone {
        before
      } else if let it {
        if it.entries.isEmpty {
          Nothing("Nothing this week")
        } else {
          VStack(spacing: 0) {
            ForEach(Array(it.entries.enumerated()), id: \.element.id) { i, one in
              LogRow(it: one).overlay(alignment: .top) {
                if i > 0 { Paint.rule.frame(height: 1).padding(.leading, 16) }
              }
            }
          }
          .frame(minHeight: it.pages > 1 ? 720 : nil, alignment: .top)
          .background(Paint.card.opacity(0.88))
          .clipShape(.rect(cornerRadius: 24, style: .continuous))
          .padding(.horizontal, 14)
          .opacity(history?.isTurning == true ? 0.3 : 1)
          .animation(.easeOut(duration: 0.22), value: history?.isTurning)
          if it.pages > 1, let history { turning(it, history) }
        }
      } else if let history {
        NotRead(page: history.page, rows: 6)
      }
    }
    .onAppear {
      if history == nil { history = MacHistory(desk.dash) }
      history?.hold()
    }
    .onDisappear { history?.letGo() }
    .onChange(of: repo) { Task { await history?.only(repo) } }
  }

  private func turning(_ it: MacLog, _ history: MacHistory) -> some View {
    HStack(spacing: 8) {
      key("Newest", history.canGoNewer) { await history.newest() }
      key("Newer", history.canGoNewer) { await history.newer() }
      Text("Page \(it.page) of \(it.pages)").type(14, 650).foregroundStyle(Paint.ink)
        .monospacedDigit().frame(maxWidth: .infinity)
      key("Older", history.canGoOlder) { await history.older() }
    }
    .padding(.horizontal, 14)
  }
  private func key(_ words: String, _ can: Bool, _ act: @escaping () async -> Void) -> some View {
    Button {
      Feel.play(.tick, .relay)
      Task { await act() }
    } label: {
      Text(words).type(14, 640).foregroundStyle(Paint.ink).padding(.horizontal, 13)
        .frame(minHeight: 44)
    }
    .buttonStyle(Pops(most: 1.05))
    .glassEffect(.regular.tint(Glass.round).interactive(), in: .capsule)
    .disabled(!can).opacity(can ? 1 : 0.4)
  }

  /// A dashboard that has no log yet says what runs, what waits and what was.
  @ViewBuilder private var before: some View {
    let all = (mac.works + mac.past).filter { repo.isEmpty || $0.repo == repo }
    if all.isEmpty, mac.line.isEmpty {
      Nothing("None this week")
    } else {
      Box {
        ForEach(mac.works.filter { repo.isEmpty || $0.repo == repo }) { CommandRow(it: $0) }
        ForEach(mac.line.filter { repo.isEmpty || $0.repo == repo }) { PlaceRow(place: $0) }
        ForEach(mac.past.filter { repo.isEmpty || $0.repo == repo }) { CommandRow(it: $0) }
      }
    }
  }
  private struct CommandRow: View {
    let it: MacCommand
    var body: some View { LogRow(it: nil, command: it) }
  }
}

/// A line of it: a command, whoever waits, or what the Mac itself did.
private struct LogRow: View {
  let event: MacEvent?
  let command: MacCommand?
  let waits: Core.Place?
  let at: Date
  @Environment(Desk.self) private var desk

  init(it: MacLogged?, command: MacCommand? = nil) {
    event = it?.event
    waits = it?.waits
    self.command = it?.command ?? command
    at = it?.at ?? command?.began ?? .now
  }

  var body: some View {
    VStack(alignment: .leading, spacing: 4) {
      HStack(alignment: .firstTextBaseline, spacing: 10) {
        Group {
          if let event {
            Text(event.text).type(15, 560)
          } else {
            Text(command?.run ?? waits?.what ?? "").mono(14, 600)
          }
        }
        .foregroundStyle(Paint.ink).lineLimit(1).truncationMode(.tail)
        .frame(maxWidth: .infinity, alignment: .leading)
        end.type(13).foregroundStyle(Paint.soft).lineLimit(1)
      }
      if let says, !says.isEmpty {
        Text(says).type(13).foregroundStyle(Paint.soft).lineLimit(2)
      }
      HStack(alignment: .firstTextBaseline) {
        Text(command?.repo ?? waits?.repo ?? event?.repo ?? "Your Mac").type(13)
          .foregroundStyle(Paint.soft).lineLimit(1)
        Spacer(minLength: 8)
        if let command {
          let went = Self.went(command)
          Status(went.0, went.1)
        } else if let waits {
          Status(
            .queued, waits.number == 1 ? "Waits, and is next" : "Waits, number \(waits.number)")
        }
      }
    }
    .padding(.horizontal, 16).padding(.vertical, 8)
    .frame(maxWidth: .infinity, minHeight: 72, alignment: .leading)
    .contentShape(.rect)
    .onTapGesture {
      if let command {
        desk.go(.machine(command.repo, command.session, command: command.number))
      }
    }
    .accessibilityAddTraits(command == nil ? [] : .isButton)
  }

  private var says: String? { command?.says ?? waits?.for.joined(separator: ", ") }
  private static func went(_ it: MacCommand) -> (Lamp, String) {
    if it.state == "runs", let port = it.port { return (.running, "Running on port \(port)") }
    let went = Command.went(it.state, it.code)
    return it.state == "passed" ? (went.0, "Passed in \(Say.lasted(it.seconds))") : went
  }

  @ViewBuilder private var end: some View {
    if let command, command.state == "runs" {
      Do("Stop", .wordDanger, .stopCommand(command.repo, command.session, command.number))
    } else if let waits {
      HStack(spacing: 14) {
        if waits.number > 1 { Do("To the front", .word, .toTheFront(waits)) }
        Do(
          "Remove", .wordDanger, .takeOut(waits),
          sure: Sure(
            "Remove it from the line?",
            "Whoever waits is told that you took them out, and may ask again.", "Remove"))
      }
    } else {
      Text(Say.ago(at))
    }
  }
}

// MARK: Its settings

struct MacSettingsPage: View {
  @Environment(Desk.self) private var desk
  @State private var phones: Int?
  @State private var disk: Int?

  var body: some View {
    let page = desk.dash.page(.mac)
    let it = page.value
    Page(
      "Your Mac",
      sub: it.flatMap { mac in
        mac.connected
          ? Text("\(mac.name ?? "A Mac")\(mac.since.map { ", connected \(Say.ago($0))" } ?? "")")
          : nil
      }, reads: it == nil && page.wrong == nil, again: { await page.read() }
    ) {
      if let it {
        if it.connected { content(it) } else { NoMac() }
      } else {
        NotRead(page: page)
      }
    }
    .holds(page)
  }

  @ViewBuilder private func content(_ it: MacPage) -> some View {
    let says = it.says
    Box {
      Row("What happens on it", go: { desk.go(.mac) }) { Status(it.stands.0, it.stands.1) }
      Row(
        "Versions",
        [
          "macOS \(says.macos), Xcode \(says.xcode.isEmpty ? "missing" : says.xcode), iOS \(says.ios.isEmpty ? "missing" : says.ios)"
        ])
      VStack(alignment: .leading, spacing: 0) {
        Row(
          "iPhones at once",
          ["Suggested: \(it.suggested), for \(gigabytes(says.memory)) of memory"]
        ) {
        } end: {
          LessMore(
            name: "iPhones at once",
            value: Binding {
              phones ?? it.set.phones
            } set: {
              phones = $0
            }, by: 1, within: 1...12
          ) { "\($0)" }
        }
        if let phones, phones != it.set.phones {
          Do("Keep \(phones)", .main, small: true, keep(it) { $0.phones = phones }) { _ in
            self.phones = nil
          }
          .padding(.horizontal, 16).padding(.bottom, 14)
        }
      }
      if let room = it.set.disk {
        VStack(alignment: .leading, spacing: 0) {
          Row(
            "Room on its disk", ["\(gigabytes(says.ours)) used now. What nobody uses goes first"]
          ) {
          } end: {
            LessMore(
              name: "Room on its disk",
              value: Binding {
                disk ?? room
              } set: {
                disk = $0
              }, by: 5,
              within: 5...1000
            ) { "\($0) GB" }
          }
          if let disk, disk != room {
            Do("Keep \(disk) GB", .main, small: true, keep(it) { $0.disk = disk }) { _ in
              self.disk = nil
            }
            .padding(.horizontal, 16).padding(.bottom, 14)
          }
        }
      }
      if says.battery >= 0 {
        Row("Only when plugged in", ["On battery, what is asked for waits"]) {
        } end: {
          let deed = keep(it) { $0.battery.toggle() }
          Turn(
            "Only when plugged in", !it.set.battery, works: desk.dash.shows(deed.key), off: desk.far
          ) {
            _ in desk.press(deed)
          }
        }
      }
      Row(
        "iPhone apps",
        [
          says.apps
            ? "On. They can only be turned off at the Mac"
            : "Off. They can only be turned on at the Mac"
        ]
      ) {
      } end: {
        Key("How", small: true) {
          desk.asks(
            .sheet(
              .init("iPhone apps") {
                Text(
                  "This, in the Mac’s Terminal, turns them \(says.apps ? "off. Web apps still work" : "on")."
                )
                .type(15, 400).foregroundStyle(Paint.soft)
                Copied(
                  "~/.standards-mac/mac iphone-apps \(says.apps ? "off" : "on")", "Copy the line")
                CloseKey()
              }))
        }
      }
    }
    Part("Repositories", "All of yours may use it. A fork, or somebody else’s, never can.") {
      Box {
        ForEach(it.repos, id: \.self) { repo in
          Row(repo) {
          } end: {
            let on = !it.set.off.contains(repo)
            let deed = keep(it) {
              if on { $0.off.append(repo) } else { $0.off.removeAll { $0 == repo } }
            }
            Turn(repo, on, works: desk.dash.shows(deed.key), off: desk.far) { _ in desk.press(deed)
            }
          }
        }
      }
    }
    Part(
      "What may happen on it",
      "The Mac has this list itself. A longer one comes only with a new version, and waits for your yes."
    ) {
      Box {
        ForEach(Self.may, id: \.self) { words in
          Text(words).type(15, 500).foregroundStyle(Paint.ink).padding(.horizontal, 16)
            .padding(.vertical, 12).frame(maxWidth: .infinity, alignment: .leading)
        }
      }
    }
    Part("What was checked", "Tried \(Say.ago(says.tried.at)).") {
      Box {
        ForEach(Array(says.checks.enumerated()), id: \.offset) { _, check in
          Row(check.name, [check.says ?? ""]) {
          } end: {
            Status(check.ok ? .passed : .failed, check.ok ? "Works" : "Does not work")
          }
        }
      }
    }
    VStack(spacing: 10) {
      Do("Check again", .check, off: says.checking == true ? "It is being checked" : nil)
      Do(
        "Clean up", .clean,
        sure: Sure(
          "Clean up?",
          "Builds, and tools nobody used for a week. \(gigabytes(says.ours)) on it are standards’. The next build takes longer.",
          "Clean up"))
      Do(
        "Disconnect", .danger, .disconnectMac,
        sure: Sure(
          "Disconnect?",
          "Its key is worthless at once, what runs on it ends, and the Mac takes away everything standards put there. To connect it again you paste a new line.",
          "Disconnect"))
    }
    .padding(.horizontal, 14).padding(.top, 16)
  }

  private func keep(_ it: MacPage, _ how: (inout MacSettings) -> Void) -> Deed<MacPage> {
    var new = it.set
    how(&new)
    return .keep(new)
  }

  /// The Mac's own list, in words (`LIST` in mac/bridge.py).
  private static let may = [
    "Run pnpm, npm and node in a copy of the checkout, locked in",
    "Turn on a simulated iPhone of its own",
    "Open an address of localhost or a public one, or a link into its app",
    "Tap, swipe, type, and go to the Home Screen",
    "Change day and night, text size and motion, and take its signal away",
    "Take pictures and recordings of it, and read what is on its screen",
    "Build its iPhone app, open, test and close it, send it a notification, and read its log",
    "Fetch files of its own copy",
    "Open a port of its own computer at the same address there, and the other way round",
  ]
}
