import Core
import SwiftUI

/// A pull request: whether it can be merged and the lever for it, what was said, its CI, what it changes, its app.
struct PullPageView: View {
  let repo: String
  let number: Int
  @Environment(Desk.self) private var desk
  @State private var junction = Junction()
  @State private var tab = Tab.talk
  @State private var shook = 0
  private enum Tab: Hashable { case talk, ci, files, iphone }

  var body: some View {
    let page = desk.dash.page(.pull(repo, number))
    if page.isGone || (page.value != nil && page.value?.pull == nil) {
      Gone(
        "It is not here any more",
        "\(short(repo)) #\(number) is not at GitHub, or the dashboard’s App may not see it.")
    } else {
      let pull =
        page.value?.pull
        ?? desk.dash.page(.pulls).value?.first { $0.repo == repo && $0.number == number }
      Page(
        pull?.title ?? "\(short(repo)) #\(number)", sub: pull.map(sub), high: 292,
        reads: pull == nil && page.wrong == nil, more: pull.map(more) ?? [],
        again: { await page.read() }
      ) {
        RailwayPicture(
          .pull(
            pull.map { Railway.Pull(Lamp($0.state == "open" ? $0.merge : $0.state)) } ?? .waiting),
          height: 292, junction: junction)
      } content: {
        if let pull {
          content(pull, page)
        } else {
          NotRead(page: page)
        }
      }
      .holds(page)
    }
  }

  private func sub(_ it: Pull) -> Text {
    Text(
      Linked.made(
        "[\(short(repo)) #\(number)](/repos/\(repo)) by \(it.author), from `\(it.branch)`, opened \(Say.ago(it.created))"
      ))
  }
  private func more(_ it: Pull) -> [PageChoice] {
    var all = [
      PageChoice("Open it on GitHub", "safari") { desk.safari(it.url) },
      PageChoice("Copy the link", "link") { desk.copy(it.url) },
      PageChoice("Its repository", "shippingbox") { desk.go(.repo(repo)) },
    ]
    if let run = desk.dash.page(.pull(repo, number)).value?.run {
      all.append(PageChoice("Its run", "tram.fill") { desk.go(.run(repo, run.id)) })
    }
    return all
  }

  @ViewBuilder private func content(_ it: Pull, _ page: Core.Page<PullPage>) -> some View {
    let isOpen = it.state == "open"
    VStack(spacing: 12) {
      if isOpen || it.state == "merged" { merge(it) }
      Keys { acts(it) }.padding(.horizontal, 14)
    }
    Group {
      if isOpen { PullStates(pull: it, all: true) } else { Status(Lamp(it.state)) }
    }
    .padding(.horizontal, 20).padding(.top, 16).padding(.bottom, 18)
    Segments(tabs(it), $tab)
    switch tab {
    case .talk:
      if let whole = page.value {
        Talk(pull: it, page: whole)
      } else {
        NotRead(page: page).padding(.top, 22)
      }
    case .ci:
      Group {
        if let run = page.value?.run {
          RunBody(run: run)
        } else if page.value != nil {
          if isOpen {
            Nothing(
              "Its CI has not begun",
              "GitHub starts a run for the last commit within a minute, and it shows here by itself. None comes while the branch conflicts with its base, because there is nothing GitHub could check then."
            )
          } else {
            Nothing(
              "No run is known for its last commit",
              "It was merged or closed before the dashboard was there to see one, or the run is older than what is kept."
            )
          }
        } else {
          NotRead(page: page)
        }
      }
      .padding(.top, 16)
    case .files: FilesView(pull: it).padding(.top, 16)
    case .iphone: PullPhoneView(pull: it).padding(.top, 16)
    }
  }

  private func tabs(_ it: Pull) -> [(Tab, String)] {
    let failed = desk.dash.page(.pull(repo, number)).value?.run?.failed ?? 0
    var all: [(Tab, String)] = [
      (.talk, "Talk"), (.ci, failed > 0 ? "CI, \(failed) failed" : "CI"),
      (.files, Words.count(it.files, "file")),
    ]
    let hasApp = desk.dash.page(.phones).value?.apps.contains { $0.repo == repo } ?? false
    if hasApp { all.append((.iphone, "iPhone")) }
    return all
  }

  @ViewBuilder private func merge(_ it: Pull) -> some View {
    if it.state == "merged" {
      Lever("Merge", .merged, junction: junction) {
      } landed: {
      } refused: { _ in
      } locked: {
      }
      .padding(.horizontal, 14)
    } else if it.mayBeMergedUnreviewed {
      UnreviewedKey(pull: it) { _ in junction.throwIt() }.padding(.horizontal, 14)
      Why(desk.far ?? Say.notYet(it.merge) ?? "")
    } else {
      let why = desk.far ?? Say.notYet(it.merge)
      Lever("Merge", why == nil ? .ready : .locked, junction: junction) {
        let outcome = await desk.dash.press(.merge(it))
        if !outcome.isDone { throw NotMerged(outcome: outcome) }
      } landed: {
        desk.done("Merged \(it.name).")
        desk.outside?.merged(it)
      } refused: { error in
        if let error = error as? NotMerged { desk.fails(error.outcome) }
      } locked: {
        shook += 1
        if let why { AccessibilityNotification.Announcement(why).post() }
      }
      .padding(.horizontal, 14)
      .accessibilityHint(why ?? "")
      if let why { Why(why).shakes(shook) }
    }
  }
  private struct NotMerged: Error { let outcome: Outcome<Pull> }

  @ViewBuilder private func acts(_ it: Pull) -> some View {
    switch it.state {
    case "merged":
      Do(
        "Revert", .revert(it),
        sure: Sure(
          "Revert?",
          "This opens a pull request that undoes the change. Nothing changes until that one is merged.",
          "Revert"))
      dropBranch(it)
    case "closed":
      Do("Reopen", .reopen(it))
      dropBranch(it)
    default:
      Do("Close", .danger, .close(it), undo: { desk.press(.reopen(it)) })
      switch it.merge {
      case "failing": Do("Run failed jobs again", .rerun(it))
      case "behind": Do("Update branch", .update(it))
      case "standards":
        Do("Run failed jobs again", .rerun(it))
        if desk.dash.page(.settings).value?.mergeAnyway == true {
          Do(
            "Merge anyway", .mergeAnyway(it),
            sure: Sure(
              "Merge anyway?",
              "Nothing of this change failed, but not everything was checked, because standards or GitHub could not finish. The merge is written into the log.",
              "Merge anyway"))
        } else {
          Key("Merge anyway is off") { desk.go(.setting(.merging)) }
        }
      default: EmptyView()
      }
    }
  }
  private func dropBranch(_ it: Pull) -> some View {
    Do(
      "Delete branch", .danger, .deleteBranch(it),
      sure: Sure("Delete branch?", "`\(it.branch)` is deleted on GitHub.", "Delete branch"))
  }
}

/// What was written, its review first.
private struct Talk: View {
  let pull: Pull
  let page: PullPage
  var body: some View {
    ReviewPart(pull: pull, review: page.review, passed: page.run?.ended)
    Part("Description") {
      Box {
        if page.body.isEmpty {
          Text("Whoever opened it wrote no description.").type(15, 400).foregroundStyle(Paint.soft)
            .padding(16)
        } else {
          WrittenView(html: page.body).padding(16)
        }
      }
    }
    Part("Comments") {
      if !page.talk.isEmpty { Text("\(page.talk.count)") }
    } content: {
      if page.talk.isEmpty {
        Nothing(
          "Nobody has said anything yet",
          "Comments, reviews and what standards reports about its CI show here.")
      } else {
        Box { ForEach(page.talk) { Comment(said: $0) } }
      }
    }
  }

  private struct Comment: View {
    let said: Said
    var body: some View {
      Inset(spacing: 8) {
        HStack(spacing: 8) {
          if said.kind == "standards" {
            LampDot(lamp: .standards)
          } else {
            Text(said.author.prefix(1)).type(12, 750).foregroundStyle(Paint.pressInk)
              .frame(width: 22, height: 22).background(Paint.press, in: .circle)
              .accessibilityHidden(true)
          }
          Flow(spacing: 8, lines: 2) {
            Text(said.author).type(14.5, 680).foregroundStyle(Paint.ink)
            if let state { Text(state).type(14).foregroundStyle(Paint.soft) }
            if let file = said.file {
              Text(file + (said.line.map { ":\($0)" } ?? "")).mono(12).foregroundStyle(Paint.soft)
            }
            Text(Say.ago(said.at)).type(14).foregroundStyle(Paint.soft)
          }
        }
        if !said.body.isEmpty { WrittenView(html: said.body) }
      }
    }
    private var state: String? {
      switch said.state?.lowercased() {
      case "approved": "approved it"
      case "changes_requested": "asked for changes"
      case "dismissed": "was dismissed"
      default: nil
      }
    }
  }
}

/// What fresh agents found, and what became of it.
private struct ReviewPart: View {
  let pull: Pull
  let review: Review?
  let passed: Date?
  @Environment(Desk.self) private var desk

  var body: some View {
    if let review {
      let all = review.findings.count + (review.more ?? 0)
      Part("Review") {
        Text(all == 0 ? "nothing found" : counts(review, all))
      } content: {
        Box {
          Inset(spacing: 7) {
            Linked(review.summary).type(15.5, 400).foregroundStyle(Paint.ink).lineSpacing(4)
            Text(
              "\(review.agents > 1 ? "\(review.agents) fresh agents" : "A fresh agent"), \(Say.ago(review.at))"
                + (review.did.isEmpty ? "" : ": " + review.did)
            )
            .type(14, 400).foregroundStyle(Paint.soft).lineSpacing(3)
            if pull.state == "open", !review.current {
              Text("It is of an earlier commit. What came since was not reviewed.").type(14.5)
            } else if pull.state == "open", review.is == "due" {
              Text("It is not complete yet.").type(14.5)
            }
          }
          ForEach(Array(sorted(review).enumerated()), id: \.offset) { FindingView(it: $0.element) }
          if let more = review.more, more > 0 {
            Row("\(more) more on GitHub", go: { desk.safari(review.url) })
          }
        }
      }
    } else if pull.state == "open", pull.review == "due" {
      Part("Review") {
        Box {
          Inset(spacing: 5) {
            Text("No fresh agent has read this change yet.").type(15.5, 400)
            Text(
              "Whoever wrote it starts the review, and it shows here by itself."
                + (pull.ci == "passed" ? passed.map { " CI passed \(Say.ago($0))." } ?? "" : "")
            )
            .type(14.5, 400).foregroundStyle(Paint.soft).lineSpacing(3)
          }
        }
      }
    }
  }
  private func sorted(_ it: Review) -> [Finding] {
    it.findings.filter { $0.state == "open" } + it.findings.filter { $0.state != "open" }
  }
  private func counts(_ it: Review, _ all: Int) -> String {
    let parts = [("open", "open"), ("fixed", "fixed"), ("left", "left as is")].compactMap {
      state, word -> String? in
      let n = it.findings.count { $0.state == state }
      return n > 0 ? "\(n) \(word)" : nil
    }
    return (["\(all) found"] + parts).joined(separator: ", ")
  }

  private struct FindingView: View {
    let it: Finding
    @Environment(Desk.self) private var desk
    var body: some View {
      Inset(spacing: 8) {
        HStack {
          Status(
            it.state == "open" ? .failed : it.state == "left" ? .left : .fixed,
            it.state == "open" ? "Open" : nil)
          Spacer()
          Text(kind).type(14).foregroundStyle(Paint.soft)
        }
        HStack(alignment: .top, spacing: 14) {
          VStack(alignment: .leading, spacing: 6) {
            Linked(it.text).type(15.5, 400).foregroundStyle(Paint.ink).lineSpacing(4)
            if let why = it.why, !why.isEmpty {
              Linked("The agent: " + why).type(14.5, 400).foregroundStyle(Paint.ink).lineSpacing(3)
            }
            if let file = it.file {
              Text(file + (it.line.map { ":\($0)" } ?? "")).mono(12.5).foregroundStyle(Paint.soft)
            }
            if let how = it.how, !how.isEmpty {
              Linked(how).type(14, 400).foregroundStyle(Paint.soft).lineSpacing(3)
            }
          }
          .frame(maxWidth: .infinity, alignment: .leading)
          if let picture = it.picture {
            Button {
              desk.asks(
                .sheet(
                  .init("What was seen") {
                    Seen(picture, says: it.text).frame(maxHeight: 560)
                      .frame(maxWidth: .infinity)
                    CloseKey()
                  }))
            } label: {
              Seen(picture, says: it.text).frame(width: 84).frame(maxHeight: 180)
                .clipShape(.rect(cornerRadius: 12, style: .continuous))
            }
            .buttonStyle(Pops(most: 1.04))
            .accessibilityLabel("What was seen, large")
          }
        }
      }
    }
    private var kind: String {
      [
        "bug": "Bug", "test": "Missing test", "security": "Security", "use": "Found by using it",
        "design": "Design", "docs": "Documents",
      ][it.kind ?? ""] ?? ""
    }
  }
}

struct CloseKey: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    Key("Close") {
      Feel.play(.tap, .latch)
      desk.closes()
    }
  }
}

/// What the change makes of an app: to try it here, and what looks different.
private struct PullPhoneView: View {
  let pull: Pull
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.pullPhone(pull.repo, pull.number))
    Group {
      if let it = page.value {
        trying(it)
        if let pictures = it.pictures { looks(pictures) }
        let checks = (pull.checks ?? []).filter { $0.name.contains("iphone") }
        if !checks.isEmpty {
          Part("Checks for the app") {
            Box {
              ForEach(checks) { check in
                Row(check.name, go: check.url.map { url in { desk.safari(url) } }) {
                } end: {
                  Status(Lamp(check.state))
                }
              }
            }
          }
        }
      } else {
        NotRead(page: page, rows: 3)
      }
    }
    .holds(page)
  }

  private func trying(_ it: PullPhone) -> some View {
    Deck {
      HStack(spacing: 14) {
        AppIcon(app: it.app, name: it.app?.name ?? short(pull.repo), pull: true)
        VStack(alignment: .leading, spacing: 3) {
          Text("Try it on your iPhone").type(16, 680).foregroundStyle(Paint.ink)
          Text(line(it)).type(13.5).foregroundStyle(Paint.soft)
        }
      }
      if let trouble = it.trouble { TroubleView(trouble: trouble) }
      switch it.state {
      case "try":
        if let app = it.app { Do("Try it", .main, .tryIt(app: app.id, pull: pull.number)) }
      case "waiting", "signing": Status(.running, Words.step(it.making))
      case "ready", "installed":
        if let app = it.app {
          InstallKey(
            it.state == "ready" ? "Install" : "Install again", .main, app: app.id,
            pull: pull.number)
        }
      default: EmptyView()
      }
    }
  }
  private func line(_ it: PullPhone) -> String {
    if it.state == "none" { return "It can be tried here once its checks have built it." }
    return "Goes next to \(it.app?.name ?? "the app"), with nothing of yours in it"
      + (it.size.map { " · " + Say.size($0) } ?? "")
  }

  private func looks(_ it: Pictures) -> some View {
    Part(
      "What looks different",
      "\(it.changed) of \(Words.count(it.taken, "picture")) changed, by day and by night. They are the steps of the app’s own demo."
        + (it.gone.isEmpty
          ? ""
          : " \(it.gone.count == 1 ? "One step is" : "\(it.gone.count) steps are") not in the demo any more: \(it.gone.joined(separator: ", ")).")
    ) {
      if it.steps.isEmpty {
        Nothing("Nothing looks different")
      } else {
        LazyVStack(spacing: 20) {
          ForEach(it.steps, id: \.name) { step in
            if let day = step.day { Compared(name: step.name, shot: day) }
            if let night = step.night { Compared(name: step.name + " by night", shot: night) }
          }
        }
        .padding(.horizontal, 14)
      }
    }
  }

  /// Before and now in one picture; a finger moves the line between them.
  private struct Compared: View {
    let name: String
    let shot: Shot
    @State private var at = 0.5
    var body: some View {
      VStack(spacing: 8) {
        ZStack {
          if let before = shot.before {
            Seen(before, says: name + ", before")
            Seen(shot.now, says: name + ", now")
              .mask(alignment: .trailing) {
                GeometryReader { room in
                  Rectangle().frame(width: room.size.width * (1 - at))
                    .frame(maxWidth: .infinity, alignment: .trailing)
                }
              }
              .overlay {
                GeometryReader { room in
                  Capsule().fill(.white).frame(width: 3)
                    .overlay {
                      Image(systemName: "arrow.left.and.right").font(
                        .system(size: 13, weight: .bold)
                      )
                      .foregroundStyle(.black).frame(width: 34, height: 34)
                      .background(.white, in: .circle)
                    }
                    .position(x: room.size.width * at, y: room.size.height / 2)
                  Color.clear.contentShape(.rect).gesture(
                    DragGesture(minimumDistance: 8).onChanged {
                      at = min(max($0.location.x / room.size.width, 0), 1)
                    })
                }
              }
          } else {
            Seen(shot.now, says: name)
          }
        }
        .frame(maxWidth: 290)
        .clipShape(.rect(cornerRadius: 26, style: .continuous))
        Text(name + (shot.before == nil ? ", new" : ", before and now")).type(14)
          .foregroundStyle(Paint.soft)
      }
      .frame(maxWidth: .infinity)
      .accessibilityElement(children: .combine)
      .accessibilityValue("\(Int((1 - at) * 100)) percent of it is how it is now")
      .accessibilityAdjustableAction { at = min(max(at + ($0 == .increment ? -0.1 : 0.1), 0), 1) }
    }
  }
}
