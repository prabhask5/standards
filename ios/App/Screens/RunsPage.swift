import Core
import SwiftUI

/// Every run, the newest first.
struct RunsPage: View {
  @Environment(Desk.self) private var desk
  @State private var repo = ""
  @State private var state = ""
  @State private var most = 100
  @State private var list: Filtered<Runs>?
  /// What is shown while one reads on: what is new waits above it.
  @State private var held: Runs?
  @State private var isReadingOn = false

  var body: some View {
    let it = held ?? list?.value
    Page(
      "Runs", reads: it == nil && list?.page.wrong == nil, again: { await list?.page.read() }
    ) {
      Pills {
        Pill("Repository", RepoChoices.all(desk), $repo)
        Pill("Result", Self.states, $state)
      }
      if let it {
        if it.runs.isEmpty {
          if repo.isEmpty, state.isEmpty {
            Nothing(
              "No run has been seen yet",
              "Every CI run of your repositories shows here, from the first push or pull request on."
            )
          } else {
            Nothing(
              "No run is like that",
              "None of the last runs\(repo.isEmpty ? "" : " of \(short(repo))")\(state.isEmpty ? "" : " is like that"). Choose another repository or result above."
            )
          }
        } else {
          Days(items: it.runs, at: \.created) { RunRow(run: $0) }
            .asksAgain(list?.isAsking ?? false)
            .animation(Move.gap, value: it)
          More(left: it.total - it.runs.count, reads: list?.page.isReading ?? false) { most += 100 }
        }
      } else if let list {
        NotRead(page: list.page)
      }
    }
    .onScrollGeometryChange(for: Bool.self) {
      $0.contentOffset.y > 260
    } action: { _, far in
      isReadingOn = far
      held = far ? list?.value : nil
      if !far { desk.isle.take(back: "more runs") }
    }
    .onChange(of: list?.value) { _, new in waits(new) }
    .onAppear {
      if list == nil { list = Filtered(desk.dash, ask) }
      list?.hold()
      desk.dash.page(.repos).hold()
    }
    .onDisappear {
      list?.letGo()
      desk.dash.page(.repos).letGo()
      desk.isle.take(back: "more runs")
    }
    .onChange(of: [repo, state]) {
      most = 100
      held = nil
      list?.turn(to: ask)
    }
    .onChange(of: most) {
      held = nil
      list?.turn(to: ask)
    }
  }

  private var ask: Ask<Runs> { .runs(repo: repo, state: state, most: most) }
  private static let states = [
    ("", "Any result"), ("failed", "Failed"), ("standards", "Held up by standards"),
    ("passed", "Passed"), ("running", "Running"), ("cancelled", "Cancelled"),
  ]

  private func waits(_ new: Runs?) {
    guard isReadingOn, let held, let new else { return }
    let old = Set(held.runs.map(\.id))
    let fresh = new.runs.prefix { !old.contains($0.id) }
    // (what is shown already goes on where it stands)
    self.held?.runs = held.runs.map { one in new.runs.first { $0.id == one.id } ?? one }
    guard !fresh.isEmpty else { return }
    let repos = Array(Set(fresh.map { short($0.repo) })).sorted().joined(separator: ", ")
    desk.isle.say(
      Isle.News(
        key: "more runs", lamp: .running, title: Words.count(fresh.count, "new run"), words: repos,
        button: "Show", stays: nil
      ) {
        desk.isle.goes()
        self.held = nil
        isReadingOn = false
        desk.turn(to: .runs)
      })
  }
}

enum RepoChoices {
  @MainActor static func all(_ desk: Desk) -> [(String, String)] {
    let repos =
      desk.dash.page(.repos).value ?? desk.dash.page(.home).value?.repos ?? []
    return [("", "Every repository")] + repos.filter(\.isWatched).map { ($0.name, short($0.name)) }
  }
}

/// A run in a list.
struct RunRow: View {
  let run: Run
  var withRepo = true
  @Environment(Desk.self) private var desk
  var body: some View {
    Row(
      run.title,
      [
        (withRepo ? short(run.repo) + " · " : "")
          + Words.what(
            mode: run.mode, pull: run.pull, checks: run.checks, became: run.pullIs,
            goes: run.isGoing),
        line,
      ], go: { desk.go(.run(run.repo, run.id)) },
      state: {
        Status(Words.lamp(run), Words.failed(run.failed, run.ours))
      })
  }
  private var line: String {
    if run.state == "queued" { return "Asked for \(Say.ago(run.created)), not started yet" }
    if run.adding == true, run.isGoing {
      return "Started \(Say.ago(run.created)), and only its report is to come"
    }
    let long = (run.ended ?? .now).timeIntervalSince(run.started)
    return
      "Started \(Say.ago(run.created)), \(run.isGoing ? "running" : "ran") for \(Say.lasted(long))"
      + (run.recorded ? ", with " + Words.count(run.tests ?? 0, "check") : "")
  }
}
