import Core
import SwiftUI

/// The open ones, and those that were merged or closed.
struct PullsPage: View {
  @Environment(Desk.self) private var desk
  @State private var isPast = false
  @State private var repo = ""
  @State private var most = 100
  @State private var past: Filtered<PastPulls>?

  var body: some View {
    let page = desk.dash.page(.pulls)
    Page(
      "Pull requests", reads: page.value == nil && page.wrong == nil,
      again: { await isPast ? past?.page.read() : page.read() }
    ) {
      Pills {
        if isPast {
          Pill("Repository", repos(past?.value?.repos ?? []), $repo)
        } else {
          Pill("Whose", Self.whose, Bindable(desk.choices).whose)
        }
      }
      Segments([(false, "Open"), (true, "Merged and closed")], $isPast).padding(.bottom, 16)
      if isPast { older } else { open(page) }
    }
    .holds(page)
    .onChange(of: isPast, initial: true) {
      if isPast {
        if past == nil { past = Filtered(desk.dash, .past(repo: repo, most: most)) }
        past?.hold()
      } else {
        past?.letGo()
      }
    }
    .onChange(of: repo) {
      most = 100
      past?.turn(to: .past(repo: repo, most: most))
    }
    .onChange(of: most) { past?.turn(to: .past(repo: repo, most: most)) }
    .onDisappear { past?.letGo() }
  }

  private static let whose = [
    (0, "Everyone’s"), (1, "People’s and agents’"), (2, "Dependency updates"),
  ]
  private func repos(_ all: [String]) -> [(String, String)] {
    [("", "Every repository")] + all.map { ($0, short($0)) }
  }

  @ViewBuilder private func open(_ page: Core.Page<[Pull]>) -> some View {
    if let all = page.value {
      let whose = desk.choices.whose
      let shown = all.filter { whose == 0 || $0.bot == (whose == 2) }
      if !shown.isEmpty {
        Box { ForEach(shown) { PullRow(pull: $0) } }.animation(Move.gap, value: shown)
      } else if all.isEmpty {
        Nothing(
          "No pull request is open",
          "One shows here as soon as it is opened in any of your repositories. Once it is merged or closed, it is in the other tab."
        )
      } else {
        Nothing(
          whose == 2 ? "No dependency update is open" : "Only dependency updates are open",
          "\(Words.count(all.count, "pull request is", "pull requests are")) open, but not of that kind."
        )
      }
    } else {
      NotRead(page: page)
    }
  }

  @ViewBuilder private var older: some View {
    if let past, let it = past.value {
      if it.pulls.isEmpty {
        Nothing(
          "No pull request has been merged or closed yet",
          "One moves here from the open ones the moment it is merged or closed. From its page a merged one can be reverted, and a closed one reopened."
        )
      } else {
        Days(items: it.pulls, at: { $0.ended ?? $0.updated }) { PullRow(pull: $0) }
          .asksAgain(past.isAsking)
        More(left: it.total - it.pulls.count, reads: past.page.isReading) { most += 100 }
      }
    } else if let past {
      NotRead(page: past.page)
    }
  }
}

/// A list under its days.
struct Days<Item: Identifiable & Equatable, One: View>: View {
  let items: [Item]
  let at: (Item) -> Date
  @ViewBuilder let row: (Item) -> One
  var body: some View {
    LazyVStack(alignment: .leading, spacing: 14) {
      ForEach(Day.all(items, at)) { day in
        VStack(alignment: .leading, spacing: 8) {
          Text(day.name).type(14, 680).foregroundStyle(Paint.soft).padding(.horizontal, 20)
            .accessibilityAddTraits(.isHeader)
          Box { ForEach(day.items) { row($0) } }
        }
      }
    }
  }
}
/// *Show more: 112 left*.
struct More: View {
  let left: Int
  let reads: Bool
  let more: () -> Void
  var body: some View {
    if left > 0 {
      Key("Show more: \(Say.count(left)) left", doing: "Reading more…", works: reads, action: more)
        .padding(.horizontal, 14).padding(.top, 14)
        .onScrollVisibilityChange(threshold: 0.01) { if $0, !reads { more() } }
    }
  }
}
extension View {
  /// The list of the filter before, while the next one is asked for.
  func asksAgain(_ asks: Bool) -> some View {
    opacity(asks ? 0.6 : 1).waitsBelow(asks).animation(.easeOut(duration: 0.2), value: asks)
  }
}

/// A pull request in a list.
struct PullRow: View {
  let pull: Pull
  @Environment(Desk.self) private var desk

  var body: some View {
    let over = pull.state != "open"
    VStack(alignment: .leading, spacing: 0) {
      Row(pull.title, [line], go: { desk.go(.pull(pull.repo, pull.number)) }) {
        if over { Status(Lamp(pull.state)) } else { PullStates(pull: pull) }
      } end: {
        if !over, !pull.mayBeMergedUnreviewed { MergeKey(pull: pull) }
      }
      if !over, pull.mayBeMergedUnreviewed {
        HStack(spacing: 10) {
          if pull.merge == "finding" {
            Key(
              (pull.findings ?? 1) > 1 ? "See the findings" : "See the finding", small: true
            ) { desk.go(.pull(pull.repo, pull.number)) }
          } else {
            UnreviewedKey(pull: pull, small: true)
          }
        }
        .padding(.horizontal, 16).padding(.bottom, 14)
      }
    }
    .contextMenu {
      Button("Open it on GitHub", systemImage: "safari") { desk.safari(pull.url) }
      Button("Copy the link", systemImage: "link") { desk.copy(pull.url) }
    }
  }
  private var line: String {
    let at =
      pull.state == "open"
      ? Say.ago(pull.created) : "\(pull.state) \(Say.ago(pull.ended ?? pull.updated))"
    return "\(pull.name) · \(at) by \(pull.author)"
  }
}

/// How a pull request stands: whether it can be merged, and what its review says of that.
struct PullStates: View {
  let pull: Pull
  var all = false
  var body: some View {
    Flow(spacing: 16, lines: 4) {
      if all, pull.state == "open" { Status(.open) }
      if pull.merge == "finding" {
        Status(.finding, Words.count(pull.findings ?? 1, "finding is open", "findings are open"))
      } else {
        Status(Lamp(pull.merge), pull.merge == "none" ? nil : Say.state(pull.merge))
      }
      if pull.review == "due", !pull.mayBeMergedUnreviewed { Status(.due) }
      if all, pull.review == "reviewed" { Status(.reviewed) }
    }
  }
}

/// *Merge without a review*, or with what is open: asked, and with the dashboard's passcode.
struct UnreviewedKey: View {
  let pull: Pull
  var small = false
  var then: (Pull) -> Void = { _ in }
  var body: some View {
    let n = pull.findings ?? 1
    let words =
      pull.merge == "finding"
      ? "Merge with \(Words.count(n, "finding")) open" : "Merge without a review"
    Do(
      words, small: small, .mergeUnreviewed(pull),
      sure: pull.merge == "finding"
        ? Sure(
          words + "?",
          "CI passed, but the \(n == 1 ? "finding is" : "findings are") not mended. The merge is written into the log.",
          words)
        : Sure(
          words + "?",
          "CI passed, but no fresh agent has read this change. The merge is written into the log.",
          words),
      then: then)
  }
}

/// Things beside each other, in as many lines as they need.
struct Flow: Layout {
  var spacing = 8.0
  var lines = 8.0
  func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
    let put = places(proposal.width ?? .infinity, subviews)
    return CGSize(width: put.wide, height: put.high)
  }
  func placeSubviews(
    in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
  ) {
    for (view, at) in zip(subviews, places(bounds.width, subviews).all) {
      view.place(
        at: CGPoint(x: bounds.minX + at.minX, y: bounds.minY + at.minY),
        proposal: ProposedViewSize(at.size))
    }
  }
  private func places(_ width: Double, _ views: Subviews) -> (
    all: [CGRect], wide: Double, high: Double
  ) {
    var all: [CGRect] = []
    var (x, y, high, wide) = (0.0, 0.0, 0.0, 0.0)
    for view in views {
      let size = view.sizeThatFits(ProposedViewSize(width: width, height: nil))
      if x > 0, x + size.width > width { (x, y, high) = (0, y + high + lines, 0) }
      all.append(CGRect(origin: CGPoint(x: x, y: y), size: size))
      x += size.width + spacing
      high = max(high, size.height)
      wide = max(wide, x - spacing)
    }
    return (all, wide, y + high)
  }
}
