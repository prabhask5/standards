import Core
import SwiftUI

/// What needs its owner, what runs, and how each main stands.
struct HomePage: View {
  @Environment(Desk.self) private var desk
  @Environment(\.hasLanded) private var hasLanded

  var body: some View {
    let page = desk.dash.page(.home)
    let home = page.value
    let watched = home?.repos.filter(\.isWatched) ?? []
    Page(
      title(home, watched), sub: sub(home, watched).map(Text.init),
      high: watched.isEmpty && home != nil ? 250 : 330,
      reads: home == nil && page.wrong == nil, again: { await page.read() }
    ) {
      if home != nil, watched.isEmpty {
        RailwayPicture(.lost, height: 250)
      } else {
        let shown = Array(Self.drawn(home).prefix(6))
        RailwayPicture(.lines(shown.map(Self.line)), height: 330) { i in
          NamePlate(repo: shown[i]) { desk.go(.repo(shown[i].name)) }
        }
      }
    } under: {
      if let home { Now(synced: home.synced).padding(.top, 2) }
    } content: {
      if let home {
        content(home, watched).animation(Move.gap, value: home)
      } else {
        NotRead(page: page)
      }
    }
    .holds(page)
  }

  @ViewBuilder private func content(_ home: Home, _ watched: [Repo]) -> some View {
    if !home.deaf.isEmpty {
      Box {
        Linked(
          home.deaf
            + " Until then GitHub is asked every few seconds instead. [Settings](/settings/github)"
        )
        .type(15).foregroundStyle(Paint.ink).padding(16)
      }
      .padding(.bottom, 12)
    }
    if !home.needs.isEmpty {
      Box { ForEach(home.needs) { NeedRow(need: $0) } }.comesIn(1, hasLanded)
    }
    if watched.isEmpty {
      NoGitHub()
    } else {
      Part("Running now") {
        if home.going.isEmpty, home.signing.isEmpty {
          Nothing("Nothing")
        } else {
          Box {
            ForEach(home.signing, id: \.name) { it in
              Row(
                "Signing \(it.name)",
                [
                  short(it.repo),
                  it.making.map {
                    ($0.state == "waiting" ? "Asked for " : "Began ") + Say.ago($0.at)
                  } ?? "",
                ], go: { desk.go(.repo(it.repo)) }
              ) { Status(.running, Words.step(it.making)) }
            }
            ForEach(home.going) { RunRow(run: $0) }
          }
        }
      }
      .comesIn(2, hasLanded)
      Part("Main, everywhere") {
        Box {
          ForEach(watched) { repo in
            Row(
              short(repo.name),
              [
                [
                  "Pushed " + Say.ago(repo.pushed),
                  repo.openPulls > 0 ? Words.count(repo.openPulls, "pull request") : nil,
                ].compactMap { $0 }.joined(separator: " · ")
              ],
              go: {
                desk.go(repo.mainRun.map { .run(repo.name, $0) } ?? .repo(repo.name))
              }
            ) {
            } end: {
              Status(Lamp(repo.main))
            }
          }
        }
      }
      .comesIn(3, hasLanded)
    }
  }

  private func title(_ home: Home?, _ watched: [Repo]) -> String {
    guard let home else { return "standards" }
    if watched.isEmpty, home.needs.isEmpty { return "Nothing is watched yet" }
    switch home.needs.count {
    case 0: return "The line is clear"
    case 1: return "One thing needs you"
    case let n: return "\(n) things need you"
    }
  }
  private func sub(_ home: Home?, _ watched: [Repo]) -> String? {
    guard let home else { return nil }
    if watched.isEmpty {
      return "The repositories that call standards show here once GitHub has been read."
    }
    let red = watched.count { $0.main == "failed" }
    let main =
      red > 0
      ? "Main is red in \(red) of \(watched.count) repositories."
      : "Main is green in all \(watched.count) repositories."
    return main
      + (home.week.last?.main.map {
        " Since Monday \(Int(($0 * 100).rounded()))% of main’s runs passed."
      } ?? "")
  }

  // MARK: The lines of the picture

  static func drawn(_ home: Home?) -> [Repo] {
    let all = home?.repos ?? []
    return all.filter(\.isWatched) + all.filter { !$0.isWatched && $0.framework == true }
  }
  static func line(_ repo: Repo) -> Railway.Line {
    Railway.Line(Railway.State(Lamp(repo.main)), train: repo.isWatched)
  }
  /// What the opening ends on.
  static func lines(_ home: Home?) -> [Railway.Line] { drawn(home).prefix(6).map(line) }

  /// A repository's name over its signal.
  private struct NamePlate: View {
    let repo: Repo
    let open: () -> Void
    var body: some View {
      Button(action: open) {
        HStack(spacing: 6) {
          LampDot(lamp: Lamp(repo.main), size: 8)
          Text(short(repo.name)).type(12.5, 650).lineLimit(1)
        }
        .foregroundStyle(Paint.ink)
        .padding(.horizontal, 9).frame(height: 25)
        .contentShape(.rect.inset(by: -9))
      }
      .buttonStyle(Pops(most: 1.05))
      .glassEffect(.regular.tint(Glass.round), in: .capsule)
      .dynamicTypeSize(...DynamicTypeSize.xLarge)
      .accessibilityLabel("\(short(repo.name)), \(Lamp(repo.main).word)")
    }
  }

  /// Whether what is on the page is how GitHub has it.
  private struct Now: View {
    let synced: Date
    @Environment(Desk.self) private var desk
    var body: some View {
      TimelineView(.everyMinute) { now in
        if desk.dash.reach == .noSignal {
          Status(.queued, "No signal")
        } else if desk.dash.reach == .notAnswering || !desk.dash.isLive {
          Status(.queued, "Connecting again")
        } else if now.date.timeIntervalSince(synced) < 7 * 60 {
          Status(.passed, "Live")
        } else {
          Text("GitHub was last read \(Say.ago(synced))").type(14).foregroundStyle(Paint.soft)
        }
      }
    }
  }
}

/// Something that needs its owner, and the one press that helps.
struct NeedRow: View {
  let need: Need
  @Environment(Desk.self) private var desk

  var body: some View {
    let place = need.link == "/" ? nil : Place(path: need.link)
    Row(need.title, [line], go: place.map { at in { desk.go(at) } }) {
      Status(lamp, need.text)
    } end: {
      act
    }
  }

  private var line: String {
    let what =
      need.repo.isEmpty
      ? (["person", "app", "renew"].contains(need.kind) ? "iPhone apps" : "For every iPhone app")
      : short(need.repo) + (need.pull.map { " #\($0.number)" } ?? "")
    return what + (need.days == nil ? " · " + Say.ago(need.at) : "")
  }
  private var lamp: Lamp {
    switch need.kind {
    case "merge", "app": .ready
    case "red", "release", "nightly", "apple": .failed
    case "standards": .standards
    case "person", "review": .due
    default: .none
    }
  }

  @ViewBuilder private var act: some View {
    switch need.kind {
    case "merge":
      if let pull = need.pull { MergeKey(pull: pull) }
    case "app", "renew":
      InstallKey(
        need.kind == "app" ? "Install" : "Renew", need.kind == "app" ? .main : .plain,
        app: app, small: true)
    case "review":
      Key("Decide", small: true) { desk.go(Place(path: need.link)) }
    case "apple":
      if let url = need.url { Key("Open Apple", small: true) { desk.safari(url) } }
    default: EmptyView()
    }
  }
  private var app: String {
    desk.dash.page(.phones).value?.apps.first { $0.repo == need.repo }?.id ?? ""
  }
}

/// *Merge*, in a list.
struct MergeKey: View {
  let pull: Pull
  @Environment(Desk.self) private var desk
  var body: some View {
    Do(
      "Merge", pull.isReady ? .main : .plain, small: true, .merge(pull),
      off: pull.isReady ? nil : Say.notYet(pull.merge)
    ) { _ in
      Feel.play(.thud, .lever)
      desk.outside?.merged(pull)
    }
  }
}

/// It puts an app on this iPhone: iOS asks then.
struct InstallKey: View {
  let words: String
  let style: Key.Style
  let app: String
  var pull: Int?
  var small = false
  @Environment(Desk.self) private var desk
  init(
    _ words: String, _ style: Key.Style = .plain, app: String, pull: Int? = nil,
    small: Bool = false
  ) {
    (self.words, self.style, self.app, self.pull, self.small) = (words, style, app, pull, small)
  }
  var body: some View {
    if app.isEmpty {
      Key(words, style, small: small) { desk.turn(to: .apps) }
    } else {
      Do(words, style, small: small, .install(app: app, pull: pull), quiet: true) {
        desk.safari($0.link)
      }
    }
  }
}

private struct NoGitHub: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    Box {
      Inset(spacing: 12) {
        Text("GitHub is not connected yet").type(16, 640)
        Text(
          "The dashboard reads GitHub through an App of your own. It is made once, and takes a minute."
        )
        .type(15, 400).foregroundStyle(Paint.soft)
        Key("Connect GitHub", .main) { desk.go(.setting(.github)) }
      }
    }
  }
}
