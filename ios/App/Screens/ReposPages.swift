import Core
import SwiftUI

struct ReposPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.repos)
    Page(
      "Repositories", reads: page.value == nil && page.wrong == nil, again: { await page.read() }
    ) {
      if let all = page.value {
        let watched = all.filter(\.isWatched)
        let rest = all.filter { !$0.isWatched }
        if watched.isEmpty {
          Nothing(
            "No repository uses standards yet",
            "One shows here once its workflow calls standards. If one is missing, the dashboard’s GitHub App may not be allowed to see it: [Settings](/settings/github), Choose repositories."
          )
        } else {
          Box {
            ForEach(watched) { repo in
              Row(
                short(repo.name), [line(repo), "Pushed \(Say.ago(repo.pushed))"],
                go: { desk.go(.repo(repo.name)) }
              ) {
                Flow(spacing: 16, lines: 4) {
                  Status(Lamp(repo.main))
                  if let night = repo.night { Status(night.0, night.1) }
                }
              }
            }
          }
        }
        if !rest.isEmpty {
          Part("Without standards") {
            Box {
              ForEach(rest) { repo in
                Row(
                  short(repo.name), ["Pushed \(Say.ago(repo.pushed))"],
                  go: { desk.safari("https://github.com/\(repo.name)") })
              }
            }
          }
        }
      } else {
        NotRead(page: page)
      }
    }
    .holds(page)
  }
  private func line(_ it: Repo) -> String {
    let release =
      it.release.map {
        $0.tag + (it.since > 0 ? ", \(Words.count(it.since, "commit")) since" : "")
      } ?? (it.releases ? "No release yet" : nil)
    return [release, it.openPulls > 0 ? Words.count(it.openPulls, "pull request") : nil]
      .compactMap { $0 }.joined(separator: " · ")
  }
}

extension Repo {
  /// How its nights stand, and what became of one that failed.
  var night: (Lamp, String)? {
    switch after?.state {
    case "fixed": return (.passed, "Nightly fixed")
    case "checking": return (.running, "Checking the fix")
    case "standards": return (.standards, "standards has to mend its nightly")
    default: break
    }
    switch nightly {
    case "passed": return (.passed, "Nightly passed")
    case "failed": return (.failed, "Nightly failed")
    case "standards": return (.standards, "Nightly held up")
    case "running", "queued": return (.running, "Nightly is running")
    default: return nil
    }
  }
}

/// One repository: its app, its main, its release, its suites, its settings and its last runs.
struct RepoPage: View {
  let name: String
  @Environment(Desk.self) private var desk
  @State private var kind = "minor"
  @State private var suite = ""
  @State private var ref = ""

  var body: some View {
    let page = desk.dash.page(.repos)
    let repo = page.value?.first { $0.name == name }
    if page.value != nil, repo == nil {
      Gone(
        "The dashboard cannot see this repository",
        "It was renamed or deleted, or the dashboard’s GitHub App is not allowed to see it: [Settings](/settings/github), Choose repositories."
      )
    } else {
      Page(
        short(name),
        sub: Text(
          Linked.made(
            "[\(name)](https://github.com/\(name))"
              + (repo.map { ", pushed \(Say.ago($0.pushed))" } ?? ""))),
        reads: repo == nil && page.wrong == nil, more: repo.map(more) ?? [],
        again: { await page.read() }
      ) {
        if let repo { content(repo) } else { NotRead(page: page) }
      }
      .holds(page)
      .holds(desk.dash.page(.phones))
      .holds(desk.dash.page(.pulls))
    }
  }

  private func more(_ it: Repo) -> [PageChoice] {
    [
      PageChoice("Check its settings", "checkmark.seal") { desk.press(.reconcile(name)) },
      PageChoice("Run the nightly now", "moon.stars") { desk.press(.nightly(name)) },
      PageChoice("Open it on GitHub", "safari") { desk.safari("https://github.com/\(name)") },
    ]
  }

  @ViewBuilder private func content(_ it: Repo) -> some View {
    if let all = desk.dash.page(.phones).value, let app = all.apps.first(where: { $0.repo == name })
    {
      AppSections(app: app, all: all, main: it.default).padding(.top, -22)
    }
    Part("The repository") {
      Box {
        Row(it.default, go: it.mainRun.map { run in { desk.go(.run(name, run)) } }) {
        } end: {
          Status(Lamp(it.main))
        }
        if let night = it.night {
          Row("Nightly", go: it.nightRun.map { run in { desk.go(.run(name, run)) } }) {
          } end: {
            Status(night.0, night.1)
          }
        }
        if it.releases { release(it) }
        ForEach(it.issues) { issue in
          Row(issue.title, ["Issue, \(Say.ago(issue.created))"], go: { desk.safari(issue.url) })
        }
      }
    }
    if !it.suites.isEmpty { suites(it) }
    settings(it)
    runs
  }

  // MARK: The release

  private func release(_ it: Repo) -> some View {
    VStack(alignment: .leading, spacing: 12) {
      VStack(alignment: .leading, spacing: 3) {
        Text(it.release?.tag ?? "No release yet").type(16, 640).foregroundStyle(Paint.ink)
        if let release = it.release {
          Linked(
            "Released \(Say.ago(release.published)) · \(Words.count(it.since, "commit")) since · [Its notes](\(release.url))"
          )
          .type(13.5, 400).foregroundStyle(Paint.soft)
        }
      }
      let busy = it.releasing == true
      HStack(spacing: 10) {
        Pill(
          "Which number goes up",
          [("patch", "Patch"), ("minor", "Minor"), ("major", "Major"), ("pre", "Pre-release")],
          $kind)
        Do(
          "Release", busy ? .plain : .main, .release(name, kind: kind),
          sure: Sure(
            "Release?",
            "Everything on \(it.default) is checked, built and published as the next \(["patch": "patch", "minor": "minor", "major": "major"][kind].map { "\($0) version" } ?? "pre-release"). A failed check publishes nothing."
              + notIn(it), "Release"),
          off: busy ? "A release is being made. The next one can start when it has ended." : nil)
      }
      if let tag = it.release?.tag {
        Do(
          "Withdraw", .danger, .withdraw(name, tag: tag),
          sure: Sure(
            "Withdraw?",
            "\(tag) becomes a draft on GitHub: installers and updates see the release before it. Who has it already keeps it, and a published package stays published.",
            "Withdraw"))
      }
      if busy {
        Why(
          "The next one is being made"
            + (it.makingRun.map { ". [Its run](/runs/\(name)/\($0))" } ?? "")
        )
        .padding(.horizontal, -20)
      }
    }
    .padding(16)
  }
  /// What is not merged yet does not come out.
  private func notIn(_ it: Repo) -> String {
    let open = desk.dash.page(.pulls).value?.filter { $0.repo == name && !$0.draft } ?? []
    guard !open.isEmpty else { return "" }
    let names = open.prefix(3).map(\.title).joined(separator: "; ")
    return
      " Not in it, because \(open.count == 1 ? "it is" : "they are") not merged yet: \(names)\(open.count > 3 ? ", and \(open.count - 3) more" : "")."
  }

  // MARK: Its suites

  private static let tiers = [
    "At once", "On every pull request", "On every pull request", "On main and at night", "At night",
  ]

  private func suites(_ it: Repo) -> some View {
    Part("Suites") {
      Box {
        Inset(spacing: 12) {
          Flow(spacing: 10, lines: 10) {
            Pill("Suite", choices(it), $suite)
            Pill("Of", refs(it), $ref)
          }
          let (chosen, system) = part(suite)
          Do(
            "Run it", .main,
            .suite(name, suite: chosen, system: system, ref: ref.isEmpty ? nil : ref))
        }
        ForEach(it.suites) { one in
          Row(
            one.name,
            [Self.tiers[min(max(one.tier, 0), 4)]],
            go: { desk.turn(to: .tests) }
          ) {
          } end: {
            VStack(alignment: .trailing, spacing: 2) {
              Text(Words.count(one.tests, "check"))
              Text(Say.lasted(one.seconds))
            }
          }
        }
      }
      .onAppear { if suite.isEmpty { suite = choices(it).first?.0 ?? "" } }
    }
  }
  private func choices(_ it: Repo) -> [(String, String)] {
    it.suites.flatMap { one -> [(String, String)] in
      let systems = one.systems ?? []
      return systems.count < 2
        ? [(one.name, one.name)] : systems.map { ("\(one.name)\n\($0)", "\(one.name) on \($0)") }
    }
  }
  private func part(_ chosen: String) -> (String, String?) {
    let two = chosen.split(separator: "\n").map(String.init)
    return (two.first ?? "", two.count > 1 ? two[1] : nil)
  }
  private func refs(_ it: Repo) -> [(String, String)] {
    [("", "on \(it.default)")]
      + (desk.dash.page(.pulls).value ?? []).filter { $0.repo == name }.map {
        ($0.branch, "on #\($0.number) \($0.title.prefix(18))")
      }
  }

  // MARK: Its settings and files

  @ViewBuilder private func settings(_ it: Repo) -> some View {
    let wrong = it.standard.filter { !$0.ok }
    let pulls = Array(Set(wrong.flatMap { $0.pulls ?? [] })).sorted()
    Part(
      "Its settings and files",
      it.standard.isEmpty
        ? nil
        : wrong.isEmpty
          ? "All \(it.standard.count) are as they should be."
          : "\(it.standard.count - wrong.count) of \(it.standard.count) are as they should be. standards puts settings right by itself; a file comes with a pull request"
            + (pulls.isEmpty
              ? "."
              : ": " + pulls.map { "[#\($0)](/pulls/\(name)/\($0))" }.joined(separator: ", ") + ".")
    ) {
      if it.standard.isEmpty {
        Nothing(
          "They have not been compared with the standard yet",
          "That happens every night. Check its settings, above, does it now.")
      } else if !wrong.isEmpty {
        Box {
          ForEach(wrong) { one in
            Row(one.name, [one.says ?? ""]) {
            } end: {
              Status(.failed, "Differs")
            }
          }
        }
      }
    }
  }

  private var runs: some View {
    let page = desk.dash.page(.runs(repo: name, most: 15))
    return Part("Its last runs") {
      if let it = page.value {
        if it.runs.isEmpty {
          Nothing(
            "It has not run yet", "Its first push or pull request starts a run, which shows here.")
        } else {
          Box { ForEach(it.runs) { RunRow(run: $0, withRepo: false) } }.animation(
            Move.gap, value: it)
        }
      } else {
        NotRead(page: page, rows: 3)
      }
    }
    .holds(page)
  }
}

/// The part of a repository's page that is about its app.
private struct AppSections: View {
  let app: PhoneApp
  let all: Phones
  let main: String
  @Environment(Desk.self) private var desk
  @State private var kind = "minor"

  var body: some View {
    VStack(alignment: .leading, spacing: 0) { parts }
  }
  @ViewBuilder private var parts: some View {
    Part("On your iPhones") {
      Box {
        VStack(alignment: .leading, spacing: 14) {
          HStack(spacing: 15) {
            AppIcon(app: app, name: app.name, size: 84)
            VStack(alignment: .leading, spacing: 4) {
              Text([app.name, app.newest?.version].compactMap { $0 }.joined(separator: " ")).type(
                19, 740)
              Text(
                app.newest.map { $0.notes?.first ?? "Released \(Words.date($0.released))" }
                  ?? "Its first version comes with the first merge that has an app in it."
              )
              .type(14.5, 400).foregroundStyle(Paint.soft)
              Status(
                app.stands.lamp, all.phones.isEmpty ? "No iPhone is added yet" : app.stands.words)
            }
          }
          if all.phones.isEmpty {
            Key("Add an iPhone", .main) { desk.go(.addPhone) }
          } else {
            NextKey(app: app, small: false)
          }
        }
        .padding(16)
        if let making = app.making {
          Row(
            making.version.flatMap { $0 == app.newest?.version ? nil : "\($0) is being signed" }
              ?? "It is being signed"
          ) {
          } end: {
            Status(.running, Words.step(making))
          }
        }
        if let trouble = app.trouble ?? all.trouble { TroubleView(trouble: trouble).padding(16) }
        ForEach(Array(app.installed.enumerated()), id: \.offset) { _, one in
          Row(
            one.name,
            [
              "\(one.version), since \(Words.date(one.since))"
                + (Words.date(one.ends).map { ". Opens until \($0)" } ?? "")
            ]
          ) {
          } end: {
            Status(one.newer ? .behind : .passed, one.newer ? "Older" : "Newest")
          }
        }
        if let version = app.newest?.version { next(version) }
        Row("Notifications about this app") {
        } end: {
          Flip("Notifications about this app", app.pushes) { .pushes(app.id, $0) }
        }
      }
    }
    if let newest = app.newest { versions(newest) }
    if !app.previews.isEmpty {
      Part("Pull requests to try") {
        Box { ForEach(app.previews) { PreviewRow(app: app, it: $0, withName: false) } }
      }
    }
  }

  private func next(_ version: String) -> some View {
    VStack(alignment: .leading, spacing: 12) {
      Text(
        app.changes > 0
          ? "\(Words.count(app.changes, "change")) since" : "Nothing merged since \(version)"
      )
      .type(16, 640)
      HStack(spacing: 10) {
        Pill("Which number goes up", [("patch", "Patch"), ("minor", "Minor")], $kind)
        Do(
          "Release", .main, .releaseApp(app.id, kind: kind),
          sure: Sure(
            "Release the app?",
            "A merge comes out by itself once \(main) is green. This tests \(main) again, and what is not in \(version) comes out as the next \(kind) version.",
            "Release"), off: app.changes > 0 ? nil : "Everything that was merged is in \(version)")
      }
    }
    .padding(16)
  }

  private func versions(_ newest: AppVersion) -> some View {
    Part("Versions") {
      Box {
        Row(
          newest.version, (newest.notes ?? ["Nothing was said of it"]) + [Say.ago(newest.released)]
        ) {
          Status(.passed, "Newest")
        } end: {
          Do(
            "Withdraw", small: true, .withdrawApp(app.id, version: newest.version),
            sure: Sure(
              "Withdraw \(newest.version)?",
              "\(app.earlier.first?.version ?? "The one before") is offered instead. An iPhone that has \(newest.version) keeps it.",
              "Withdraw"), off: app.earlier.isEmpty ? "There is no version before it" : nil)
        }
        ForEach(app.earlier) { one in
          Row(one.version, [Say.ago(one.released)]) {
          } end: {
            Do(
              "Go back", small: true, .goBack(app.id, to: one.version),
              sure: Sure(
                "Go back to \(one.version)?",
                "It is signed again as \(after(newest.version)), because iOS takes no lower number. What is in the app stays. \(main) stays as it is, too, and its next merge comes out after it.",
                "Go back"), off: app.making != nil ? "It is being signed" : nil)
          }
        }
      }
    }
  }
  private func after(_ version: String) -> String {
    var parts = version.split(separator: ".").map(String.init)
    if let last = parts.last.flatMap({ Int($0) }) { parts[parts.count - 1] = "\(last + 1)" }
    return parts.joined(separator: ".")
  }
}
