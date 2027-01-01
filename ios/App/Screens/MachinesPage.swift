import Core
import SwiftUI

extension Machine {
  var stands: (Lamp, String) {
    Self.stands(state, rests: rests, held: held, number: 1)
  }
  var place: String { Self.what(system, mac, on) }
  static func what(_ system: String, _ mac: Bool?, _ on: String?) -> String {
    let name = system == "macos" ? "Mac" : "Linux"
    if mac == true { return "Your Mac" }
    return on.map { "\(name), \(Self.service($0))" } ?? name
  }
  static func service(_ name: String) -> String {
    ["freestyle": "Freestyle", "instabox": "InstaBox"][name] ?? name.capitalized
  }
  static func stands(_ state: String, rests: Date?, held: Date?, number: Int) -> (Lamp, String) {
    if state == "queued" {
      return (.queued, number == 1 ? "Next in line" : "Number \(number) in line")
    }
    if let rests { return (.queued, "Rests until \(Words.clock(rests))") }
    switch state {
    case "waits": return (.queued, "Waiting for GitHub")
    case "preparing": return (.running, "Getting ready")
    case "works": return (.running, "At work")
    case "idle":
      guard let held else { return (.none, "Idle") }
      let n = max(1, Int((held.timeIntervalSinceNow / 60).rounded()))
      return (.none, n == 1 ? "Held for a minute" : "Held for \(n) minutes")
    case "elsewhere": return (.running, "In use")
    case "asleep": return (.none, "Asleep")
    case "waking": return (.running, "Waking up")
    case "stopping": return (.cancelled, "Ending")
    case "ended": return (.none, "Ended")
    default: return (.none, Say.sentence(state))
    }
  }
}

/// The machines for big jobs: which there are, who waits, and what is free.
struct MachinesPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.machines)
    let mac = desk.dash.page(.mac)
    let room = page.value
    Page(
      "Machines",
      sub: Text(
        "Free machines for big jobs, yours and your agents’. CI’s machines are not shown here."),
      high: 270, reads: room == nil && page.wrong == nil, again: { await page.read() }
    ) {
      RailwayPicture(
        .yard(bays(room), waits: !(room?.line.isEmpty ?? true)), height: 270)
    } content: {
      Key("Run a command", .main, sign: "plus") { desk.go(.newMachine) }
        .padding(.horizontal, 14).padding(.bottom, 14)
      if let room { content(room, mac.value) } else { NotRead(page: page) }
    }
    .holds(page)
    .holds(mac)
  }

  private func all(_ room: Room) -> [Machine] {
    (room.linux.going + room.macos.going + room.sources.flatMap(\.going))
      .sorted { $0.created > $1.created } + room.ended
  }
  private func bays(_ room: Room?) -> [Railway.Bay] {
    guard let room else { return [] }
    return all(room).prefix(5).map {
      switch $0.state {
      case "works", "elsewhere": .works
      case "waits", "preparing", "waking": .comes
      case "asleep": .asleep
      case "ended": .free
      default: .idle
      }
    }
  }

  @ViewBuilder private func content(_ room: Room, _ mac: MacPage?) -> some View {
    let all = all(room)
    if all.isEmpty, room.line.isEmpty {
      Nothing(
        "No machine is in use",
        "Run a command, and one starts for it. An agent gets one with `standards machine run`. It ends by itself when nobody uses it."
      )
    } else if !all.isEmpty {
      Box { ForEach(all) { MachineRow(machine: $0) } }.animation(Move.gap, value: room)
    }
    if !room.line.isEmpty {
      Part("Waiting") {
        Box { ForEach(room.line) { PlaceRow(place: $0) } }.animation(Move.gap, value: room)
      }
    }
    Part("Free time left") {
      Box {
        free("Linux", "4 cores and 16 GB, for up to 5 h 50 min", room.linux)
        free("Mac", "Xcode and a Simulator, for up to 5 h 50 min", room.macos)
        ForEach(room.sources.filter(\.connected)) { source in
          Row(
            source.title,
            [
              "Linux, \(source.size), for days if it has to be",
              "\(source.going.count) of \(source.most) in use",
            ], go: { desk.go(.source(source.name)) }
          ) {
            if let hours = source.hours {
              Status(hours.left < 1 ? .failed : .passed, hours.words)
            } else {
              Status(
                source.room ? .passed : .none,
                source.room ? "Available" : source.why ?? "All in use")
            }
          }
        }
        Row(
          "Private repositories",
          [
            "Free minutes start over on \(Words.date(room.minutes.again)). A Mac uses \(room.minutes.macIs) a minute, and public repositories use none."
          ]
        ) {
          Status(
            room.minutes.left > 0 ? .passed : .failed,
            room.minutes.left > 0
              ? "\(Say.count(room.minutes.left)) of \(Say.count(room.minutes.included)) free minutes left"
              : "No free minutes left")
        }
        Row(
          "Your Mac", [mac.map(Self.says) ?? ""],
          go: { desk.go(.mac) }
        ) {
          if let mac, mac.connected { Status(mac.stands.0, mac.stands.1) }
        }
        if room.sources.count(where: \.connected) < 2 {
          Row(
            "More free machines",
            ["Other services have some too, for jobs that take longer than GitHub allows"],
            go: { desk.go(.setting(.machines)) })
        }
      }
    }
  }
  private static func says(_ mac: MacPage) -> String {
    guard mac.connected else { return "Agents can try things on its iPhones" }
    let on = "\(mac.phones.count) of \(mac.set.phones) iPhones on"
    return mac.line.isEmpty ? on : "\(on), \(mac.line.count) waiting"
  }

  private func free(_ name: String, _ line: String, _ it: Places) -> some View {
    Row(name, [line, "\(it.going.count) of \(it.most) in use"]) {
      if it.room {
        Status(.passed, "Available")
      } else if it.waits > 0 {
        Status(.queued, it.waits == 1 ? "A CI job goes first" : "\(it.waits) CI jobs go first")
      } else {
        Status(.none, it.why ?? "All in use")
      }
    }
  }
}

extension SourceHours {
  var words: String {
    left < 1 ? "No free hours left" : "\(Int(left)) of \(Int(of)) free hours left"
  }
}

struct StopMachine: View {
  let repo: String
  let run: Int
  let state: String
  var words = "Stop"
  var small = true
  var body: some View {
    Do(
      words, .danger, small: small, .stopMachine(repo, run),
      sure: Sure(
        "Stop?",
        "What runs on it ends now, and files that are only there are gone. An agent that uses it is told that you ended it, and may ask for another.",
        "Stop machine"), off: state == "stopping" ? "It is ending already" : nil)
  }
}

private struct MachineRow: View {
  let machine: Machine
  @Environment(Desk.self) private var desk
  var body: some View {
    let it = machine
    Row(
      it.repo, [[it.place, it.branch].compactMap { $0 }.joined(separator: " · "), line],
      go: {
        it.page == false ? desk.safari(it.url) : desk.go(.machine(it.repo, it.run, command: nil))
      },
      state: {
        Status(it.stands.0, it.stands.1)
      },
      end: {
        if it.state != "ended" { StopMachine(repo: it.repo, run: it.run, state: it.state) }
      })
  }
  private var line: String {
    let it = machine
    let since =
      switch it.state {
      case "works": "began"
      case "idle", "asleep": "last used"
      case "ended": "ended"
      default: "requested"
      }
    let ports = it.ports ?? []
    return [
      (it.commands ?? 0) > 1 ? "\(it.commands ?? 0) commands running" : it.what,
      "\(since) \(Say.ago(it.since))",
      ports.isEmpty
        ? nil
        : "port\(ports.count == 1 ? "" : "s") \(ports.map(String.init).joined(separator: ", ")) open",
      it.until.map { "kept until \(Words.date($0))" },
    ].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
  }
}

/// Whoever waits for a machine, and what may be done about it.
struct PlaceRow: View {
  let place: Core.Place
  @Environment(Desk.self) private var desk
  var body: some View {
    let it = place
    VStack(alignment: .leading, spacing: 0) {
      Row(
        it.repo,
        [
          [it.system == "macos" ? "Mac" : "Linux", it.branch, it.what].compactMap { $0 }
            .joined(separator: " · "),
          (it.for + ["requested \(Say.ago(it.since))"]).joined(separator: " · "),
        ], go: it.run.map { run in { desk.go(.machine(it.repo, run, command: nil)) } }
      ) { Status(.queued, it.number == 1 ? "Next" : "Number \(it.number)") }
      HStack(spacing: 10) {
        if it.number > 1 { Do("To the front", small: true, .toTheFront(it)) }
        Do(
          "Take out", .danger, small: true, .takeOut(it),
          sure: Sure(
            "Take out?", "Whoever waits is told that you took them out, and may ask again.",
            "Take out"))
      }
      .padding(.horizontal, 16).padding(.bottom, 14)
    }
  }
}

/// A command for a machine: one that is there, or a new one.
struct NewMachinePage: View {
  @Environment(Desk.self) private var desk
  @State private var errand = Errand()
  @State private var keep = ""
  @State private var machine = ""
  @State private var wrong: String?

  var body: some View {
    let room = desk.dash.page(.machines)
    let repos = (desk.dash.page(.repos).value ?? []).map(\.name)
    Page("Run a command", sub: Text("It goes on when the app is closed.")) {
      VStack(alignment: .leading, spacing: 7) {
        Text("Repository").type(14, 620).foregroundStyle(Paint.soft)
        Pill("Repository", [("", "Choose one")] + repos.map { ($0, $0) }, $errand.repo)
      }
      .padding(.horizontal, 20).padding(.bottom, 16)
      Entry(name: "Branch", hint: "main", text: $errand.branch, mono: true)
      Entry(
        name: "Command", hint: "make fuzz", text: $errand.command, mono: true, lines: 2,
        wrong: wrong)
      Text("System").type(14, 620).foregroundStyle(Paint.soft).padding(.horizontal, 20)
        .padding(.bottom, 7)
      Segments([("linux", "Linux"), ("macos", "Mac")], $errand.system).padding(.bottom, 16)
      if errand.system == "linux" {
        VStack(alignment: .leading, spacing: 7) {
          Text("Machine").type(14, 620).foregroundStyle(Paint.soft)
          Pill("Machine", machines(room.value), $machine)
          Text(says(room.value)).type(13.5).foregroundStyle(Paint.soft)
        }
        .padding(.horizontal, 20).padding(.bottom, 16)
      } else {
        Foot(says(room.value)).padding(.bottom, 16)
      }
      Box {
        Row("It may take longer than 5 hours") {
        } end: {
          Turn("It may take longer than 5 hours", errand.isLong) { errand.isLong = $0 }
        }
        Row("Notify me when it ends") {
        } end: {
          Turn("Notify me when it ends", errand.tells) { errand.tells = $0 }
        }
      }
      .padding(.bottom, 16)
      Entry(
        name: "Files to keep", hint: "target/criterion, traces", text: $keep, mono: true,
        says: "Folders or files to save when it has ended, with a comma between them")
      if let wrong = made.wrong {
        Key("Run", .main) {
          self.wrong = wrong
          Feel.play(.warning, .latch)
        }
        .padding(.horizontal, 14)
      } else {
        Do("Run", .main, .run(made), quiet: true) { it in
          Feel.play(.thud, .lever)
          desk.back()
          desk.go(.machine(it.repo, it.run, command: it.number))
        }
        .padding(.horizontal, 14)
      }
    }
    .holds(room)
    .holds(desk.dash.page(.repos))
    .onChange(of: errand.command) { wrong = nil }
    .onAppear { errand.tells = desk.choices.rings }
    .onChange(of: desk.dash.page(.repos).value, initial: true) {
      if errand.repo.isEmpty {
        errand.repo = desk.dash.page(.repos).value?.max { $0.pushed < $1.pushed }?.name ?? ""
      }
    }
  }

  private var made: Errand {
    var it = errand
    it.branch = it.branch.trimmingCharacters(in: .whitespaces)
    it.keep = keep.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
      .filter { !$0.isEmpty }
    if it.system == "linux" {
      it.isNew = machine == "new" || machine.hasPrefix("new ")
      if machine.hasPrefix("new ") { it.on = String(machine.dropFirst(4)) }
    }
    return it
  }
  private func machines(_ room: Room?) -> [(String, String)] {
    [("", "Choose for me"), ("new", "A new one")]
      + (room?.sources.filter { $0.connected && $0.ready } ?? []).map {
        ("new \($0.name)", "A new one from \($0.title)")
      }
  }
  private func says(_ room: Room?) -> String {
    guard let room else { return "" }
    let places = errand.system == "macos" ? room.macos : room.linux
    let source = room.sources.first { "new \($0.name)" == machine }
    if errand.system == "linux", let source {
      let isPrivate =
        desk.dash.page(.repos).value?.first { $0.name == errand.repo }?.private ?? false
      if isPrivate, !source.private {
        return "Private repositories do not go to \(source.title). You can allow it in Settings."
      }
      return "A new one from \(source.title). It takes a minute or more to come."
    }
    if !places.room { return "None is free now. It waits in line, and starts by itself." }
    if machine.isEmpty,
      let here = places.going.first(where: { $0.repo == errand.repo && $0.state == "idle" })
    {
      return "The one that is there\(here.branch.map { ", at \($0)" } ?? ""). It starts at once."
    }
    return "A new one from GitHub. It takes a minute or more to come."
  }
}

/// One machine: its commands, what one prints, and what it left.
struct MachineView: View {
  let repo: String
  let run: Int
  @State var command: Int?
  @Environment(Desk.self) private var desk

  var body: some View {
    let page = desk.dash.page(.machine(repo, run))
    if page.isGone {
      Gone(
        "This machine is not here any more", "What is no longer kept is only on GitHub.")
    } else {
      let it = page.value
      Page(
        repo,
        sub: it.map {
          Text(
            Linked.made(
              Machine.what($0.system, $0.mac, $0.on) + ($0.branch.map { " · `\($0)`" } ?? "")))
        }, reads: it == nil && page.wrong == nil, again: { await page.read() }
      ) {
        if let it { content(it) } else { NotRead(page: page) }
      }
      .holds(page)
    }
  }

  @ViewBuilder private func content(_ it: MachinePage) -> some View {
    let over = it.state == "ended"
    let shown =
      it.all.first { $0.number == command }
      ?? it.all.first { $0.state == "runs" && $0.port == nil } ?? it.all.first
    Deck {
      TimelineView(.everyMinute) { now in
        let stands = Machine.stands(
          it.state, rests: it.rests, held: it.held, number: it.place?.number ?? 1)
        Stand(stands.0, stands.1, line(it, now.date))
      }
      VStack(spacing: 10) {
        if it.mac != true { Key("Run a command", .main) { desk.go(.newMachine) } }
        if !over {
          StopMachine(
            repo: repo, run: run, state: it.state,
            words: it.state == "queued"
              ? "Stop waiting" : it.mac == true ? "End all of it" : "Stop machine", small: false)
        }
      }
    }
    Part("Commands") {
      if it.all.isEmpty {
        Nothing("No command yet", "Whoever asked for this machine has not used it.")
      } else {
        Box { ForEach(it.all) { row($0, shown, over) } }.animation(Move.gap, value: it)
      }
    }
    if let shown { CommandOutput(repo: repo, run: run, command: shown) }
    if !it.pictures.isEmpty {
      Part("Screenshots") {
        ScrollView(.horizontal) {
          LazyHStack(alignment: .top, spacing: 14) {
            ForEach(it.pictures, id: \.src) { shot in
              Button {
                desk.asks(
                  .sheet(
                    .init("What was seen") {
                      Seen(shot.src, says: shot.path).frame(maxHeight: 560).frame(
                        maxWidth: .infinity)
                      CloseKey()
                    }))
              } label: {
                VStack(alignment: .leading, spacing: 4) {
                  Seen(shot.src, says: shot.path).frame(width: 130).frame(maxHeight: 280)
                    .clipShape(.rect(cornerRadius: 18, style: .continuous))
                  Text(shot.path.split(separator: "/").last.map(String.init) ?? shot.path)
                    .type(13.5, 640).foregroundStyle(Paint.ink).lineLimit(1)
                  Text(Say.ago(shot.at)).type(12.5).foregroundStyle(Paint.soft)
                }
                .frame(width: 130)
              }
              .buttonStyle(Gives())
            }
          }
          .padding(.horizontal, 20)
        }
        .scrollIndicators(.hidden)
      }
    }
    if !it.kept.isEmpty {
      Part("Files to keep") {
        Box {
          ForEach(Array(it.kept.enumerated()), id: \.offset) { _, kept in
            Row(
              kept.paths.joined(separator: ", "),
              [
                kept.says
                  ?? (kept.files == 0
                    ? "Not here: there was no such folder"
                    : "\(Words.count(kept.files, "file")), \(Say.size(kept.size))")
              ]
            ) {
            } end: {
              if kept.size > 0 { SaveFiles(repo: repo, run: run, kept: kept) }
            }
          }
        }
      }
    }
  }

  private func row(_ one: Command, _ shown: Command?, _ over: Bool) -> some View {
    let going = one.state == "runs" || one.state == "waits"
    return Row(
      one.run,
      [
        [
          going
            ? "\(one.state == "runs" ? "Began" : "Requested") \(Say.ago(one.began))"
            : "Took \(Say.lasted(one.seconds))",
          one.port.map { "port \($0)" + (one.state == "runs" ? " open" : "") },
        ].compactMap { $0 }.joined(separator: " · "), one.says ?? "",
      ], mono: true,
      go: {
        Feel.play(.tick, .relay)
        withAnimation(Move.turn) { command = one.number }
      }
    ) {
      Status(one.went.0, one.went.1)
    } end: {
      if !over {
        if going {
          Do("Stop", .danger, small: true, .stopCommand(repo, run, one.number))
        } else if one.again {
          Do("Again", small: true, .again(repo, run, one.number))
        }
      }
    }
    .background(one == shown ? Paint.ink.opacity(0.05) : .clear)
  }

  private func line(_ it: MachinePage, _ now: Date) -> String {
    let over = it.state == "ended"
    let long = Say.lasted(max(1, (over ? it.since : now).timeIntervalSince(it.began)))
    if over {
      return "Ran for \(long)." + (it.until.map { " Kept until \(Words.date($0))." } ?? "")
    }
    if it.state == "queued" {
      return "Waiting for \(long). "
        + (it.place?.for.map { Say.sentence($0) + "." }.joined(separator: " ") ?? "")
    }
    let end =
      it.mac == true
      ? "What it left there goes after a day."
      : it.on != nil
        ? "Without work it sleeps, and ends after three days."
        : "Ends at \(Words.clock(it.ends)) at the latest"
          + (it.holdFor.map { ", and is held for \($0 / 60) min after each command" } ?? "") + "."
    return "Running for \(long). \(end)"
  }
}

extension Command {
  var went: (Lamp, String) { Self.went(state, code) }
  static func went(_ state: String, _ code: Int) -> (Lamp, String) {
    switch state {
    case "waits": (.queued, "Waiting")
    case "runs": (.running, "Running")
    case "passed": (.passed, "Passed")
    case "stopped": (.cancelled, "Stopped")
    default: (.failed, code == 0 ? "Failed" : "Failed, exit code \(code)")
    }
  }
}

/// What a command prints, as it comes. It stays at its end while one is there.
private struct CommandOutput: View {
  let repo: String
  let run: Int
  let command: Command
  @Environment(Desk.self) private var desk
  @Environment(\.seen) private var seen
  var body: some View {
    let page = desk.dash.page(.output(repo, run, command.number))
    let going = command.state == "runs"
    Part(
      "Output of \(command.run)",
      page.value?.lost == true ? "This is its end. What came before is not kept." : nil
    ) {
      if let text = page.value?.text, !text.isEmpty {
        ScrollView {
          Text(text).mono(12.5).foregroundStyle(Paint.ink).lineSpacing(3).textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading).padding(14)
        }
        .defaultScrollAnchor(.bottom)
        .frame(height: 260)
        .background(Paint.sunk, in: .rect(cornerRadius: 22, style: .continuous))
        .padding(.horizontal, 14)
        Key("Copy all of it", sign: "doc.on.doc") { desk.copy(text) }.padding(.horizontal, 14)
      } else if let wrong = page.wrong, page.value == nil {
        Nothing(wrong)
      } else {
        Nothing(
          command.state == "waits"
            ? "It has not begun yet"
            : going ? "Nothing yet" : page.value == nil ? "Reading it" : "It printed nothing")
      }
    }
    .holds(page)
    .task(id: going && seen) {
      while going, seen, !Task.isCancelled {
        try? await Task.sleep(for: .seconds(2))
        if !Task.isCancelled, desk.dash.canAsk { await page.read() }
      }
    }
  }
}

/// What a machine kept, from the dashboard to wherever its owner sends it.
private struct SaveFiles: View {
  let repo: String
  let run: Int
  let kept: Core.Kept
  @Environment(Desk.self) private var desk
  @State private var works = false
  var body: some View {
    Key("Save", small: true, doing: "Reading…", works: works, off: desk.far) {
      works = true
      Task {
        defer { works = false }
        do {
          let data = try await desk.dash.data(
            at: "/api/v1/machines/\(repo)/\(run)/files/\(kept.of)")
          let name = kept.paths.first?.split(separator: "/").last.map(String.init) ?? "files"
          let file = URL.temporaryDirectory.appending(path: "\(short(repo)) \(name).zip")
          try data.write(to: file, options: .completeFileProtection)
          desk.shares(file)
        } catch {
          desk.refused("The files could not be read.")
        }
      }
    }
  }
}
