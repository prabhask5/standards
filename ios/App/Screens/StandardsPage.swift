import Core
import SwiftUI

/// What standards itself held up, and which version of it everybody runs.
struct StandardsPage: View {
  @Environment(Desk.self) private var desk
  @State private var showsAll = false
  var body: some View {
    let page = desk.dash.page(.standards)
    let it = page.value
    Page(
      "Standards", sub: it.map { Text(sub($0)) }, reads: it == nil && page.wrong == nil,
      again: { await page.read() }
    ) {
      if let it { content(it) } else { NotRead(page: page) }
    }
    .holds(page)
  }

  private func sub(_ it: Standing) -> String {
    let n = it.repos.values.reduce(0, +)
    guard let channel = it.channel else {
      return "\(Words.count(n, "repository", "repositories")) run it."
    }
    return
      "\(Words.count(n, "repository runs", "repositories run")) the version the tag \(channel.tag) points at. "
      + (channel.behind > 0
        ? "Main is \(Words.count(channel.behind, "commit")) ahead of it." : "It is the newest.")
  }

  @ViewBuilder private func content(_ it: Standing) -> some View {
    let week = it.incidents.count { $0.created.timeIntervalSinceNow > -7 * 86_400 }
    Part(
      "Runs it held up",
      it.incidents.isEmpty
        ? nil
        : "\(Say.count(week)) in the last seven days. A run counts here, and in the metrics, when nothing of its repository failed."
    ) {
      if it.incidents.isEmpty {
        Nothing(
          "None on record",
          "A run counts here when it ended for a reason its repository could not fix: a download, a machine, GitHub itself."
        )
      } else {
        Box {
          ForEach(showsAll ? it.incidents : Array(it.incidents.prefix(8))) { RunRow(run: $0) }
        }
        if it.incidents.count > 8, !showsAll {
          Key("Show \(it.incidents.count - 8) more") {
            withAnimation(Move.gap) { showsAll = true }
          }
          .padding(.horizontal, 14)
        }
      }
    }
    Part(
      "The version of standards in use",
      it.channel == nil
        ? nil
        : "These are commits of the standards repository itself. Every repository’s CI runs the one marked “In use”. A merge into standards moves it forward by itself once it is tested. If a new version breaks CI, go back to an earlier one here."
    ) {
      if let channel = it.channel {
        Box {
          ForEach(channel.past) { one in
            Row(
              one.title, ["\(one.sha.prefix(7)) · merged \(Say.ago(Moment.read(one.at)))"],
              go: one.pull.map { pull in { desk.go(.pull(it.repository, pull)) } }
            ) {
              Status(
                one.current ? .passed : one.newer ? .queued : .none,
                one.current ? "In use" : one.newer ? "Newer, not in use yet" : "Earlier version")
            } end: {
              if !one.current {
                Do(
                  "Use", small: true, .use(one),
                  sure: Sure(
                    "Use this version?",
                    "From its next run on, every repository’s CI runs standards as it was at \(one.sha.prefix(7)), “\(one.title)”. Your repositories’ own code is not touched. The next merge into standards moves forward again, so fix what was wrong there first.",
                    "Use it"))
              }
            }
          }
        }
        .animation(Move.gap, value: channel)
      } else {
        Nothing(
          "The tag every repository follows cannot be read",
          "The dashboard looked for it in \(it.repository). If its GitHub App may not see that repository, allow it under [Settings](/settings/github), Choose repositories."
        )
      }
    }
  }
}
