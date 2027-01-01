import Core
import SwiftUI

/// What makes trouble, and the slowest. Search finds every test.
struct TestsPage: View {
  @Environment(Desk.self) private var desk
  @State private var find = ""
  @State private var asked = ""
  @State private var repo = ""
  @State private var order = ""
  @State private var most = 100
  @State private var list: Filtered<TestPage>?

  var body: some View {
    let it = list?.value
    Page(
      "Tests", sub: Text("What makes trouble, and the slowest. Search finds every test."),
      reads: it == nil && list?.page.wrong == nil, again: { await list?.page.read() }
    ) {
      HStack(spacing: 8) {
        Image(systemName: "magnifyingglass").foregroundStyle(Paint.soft)
        TextField("", text: $find, prompt: Text("Find a test").foregroundStyle(Paint.soft))
          .type(16, 500).autocorrectionDisabled().textInputAutocapitalization(.never)
          .submitLabel(.search)
          .accessibilityLabel("Find a test")
        if !find.isEmpty {
          Button {
            find = ""
          } label: {
            Image(systemName: "xmark.circle.fill").foregroundStyle(Paint.soft)
              .frame(width: 44, height: 44)
          }
          .accessibilityLabel("Empty it")
        }
      }
      .padding(.leading, 14).padding(.trailing, find.isEmpty ? 14 : 0).frame(minHeight: 44)
      .glassEffect(.regular.tint(Glass.round).interactive(), in: .capsule)
      .padding(.horizontal, 20).padding(.bottom, 6)
      Pills {
        Pill("Repository", RepoChoices.all(desk), $repo)
        Pill("Order", [("", "Most trouble"), ("slow", "Slowest")], $order)
      }
      if let it, let list {
        if it.held > 0, asked.isEmpty { Quarantine(held: it.held, repo: repo) }
        if !asked.isEmpty {
          Foot(Words.count(shown(it).count < it.tests.count ? shown(it).count : it.total, "test"))
            .padding(.bottom, 8)
        }
        if shown(it).isEmpty {
          if asked.isEmpty {
            Nothing(
              "No test has been recorded yet",
              "Tests are known from the runs that recorded them. They show here once a run\(repo.isEmpty ? "" : " of \(short(repo))") has ended."
            )
          } else {
            Nothing(
              "No test has that in its name",
              "Every test that ran lately was searched for “\(asked)”. A part of a word is enough; try fewer."
            )
          }
        } else {
          Box { ForEach(shown(it)) { TestRow(test: $0) } }
            .asksAgain(list.isAsking)
            .animation(Move.gap, value: it)
          More(left: it.total - it.tests.count, reads: list.page.isReading) { most += 100 }
        }
      } else if let list {
        NotRead(page: list.page)
      }
    }
    .onAppear {
      if list == nil { list = Filtered(desk.dash, ask) }
      list?.hold()
      desk.dash.page(.repos).hold()
    }
    .onDisappear {
      list?.letGo()
      desk.dash.page(.repos).letGo()
    }
    .task(id: find) {
      try? await Task.sleep(for: .milliseconds(120))
      if !Task.isCancelled { asked = find.trimmingCharacters(in: .whitespaces) }
    }
    .onChange(of: [asked, repo, order]) {
      most = 100
      list?.turn(to: ask)
    }
    .onChange(of: most) { list?.turn(to: ask) }
  }

  private var ask: Ask<TestPage> { .tests(repo: repo, find: asked, order: order, most: most) }
  /// With no signal what is kept is looked through here.
  private func shown(_ it: TestPage) -> [TestLine] {
    guard !desk.dash.canAsk, !asked.isEmpty else { return it.tests }
    return it.tests.filter { $0.name.localizedCaseInsensitiveContains(asked) }
  }

  private struct Quarantine: View {
    let held: Int
    let repo: String
    var body: some View {
      Box {
        Inset(spacing: 12) {
          Text(
            "\(Words.count(held, "test is", "tests are")) in quarantine: \(held == 1 ? "it runs" : "they run") without deciding, and \(held == 1 ? "comes" : "come") back by \(held == 1 ? "itself" : "themselves") after 20 clean runs of main."
          )
          .type(15, 400).foregroundStyle(Paint.ink).lineSpacing(3)
          Do(
            held == 1 ? "Let it decide again" : "Let all decide again",
            .letAllDecide(repo: repo.isEmpty ? nil : repo),
            sure: Sure(
              held == 1 ? "Let it decide again?" : "Let all decide again?",
              "Right once what made them flaky is fixed. Their old flakes are forgotten; one that flakes twice again is back in quarantine.",
              held == 1 ? "Let it decide" : "Let them decide"))
        }
      }
      .padding(.bottom, 12)
    }
  }
}

private struct TestRow: View {
  let test: TestLine
  @Environment(Desk.self) private var desk
  var body: some View {
    Row(
      test.name,
      [
        "\(short(test.repo)), \(test.suite) · \(Say.lasted(test.seconds)) · last ran \(Say.ago(test.last))"
      ],
      go: { desk.go(.test(test.repo, "\(test.suite)::\(test.id)")) },
      state: { Status(test.lamp, test.words) })
  }
}

extension TestLine {
  var lamp: Lamp {
    if held != nil { return .quarantined }
    if runs == 0 { return .none }
    return flakes > 0 ? .flaky : failures > 0 ? .failed : .passed
  }
  var words: String {
    if held != nil { return "Quarantined" }
    if runs == 0 { return "Not run lately" }
    let since = clean > 0 ? ", not in the last \(clean)" : ""
    if flakes > 0 { return "Flaky in \(flakes) of \(runs)\(since)" }
    if failures > 0 { return "Failed in \(failures) of \(runs)\(since)" }
    return "Passed"
  }
}

/// One test: how it stands, its last runs, and what it said.
struct TestPageView: View {
  let repo: String
  let test: String
  @Environment(Desk.self) private var desk
  @State private var at: Int?

  var body: some View {
    let page = desk.dash.page(.test(repo, test))
    if page.isGone {
      Gone("The test is not here any more", "None of the runs that are kept has it.")
    } else {
      let it = page.value
      Page(
        it?.name ?? test.split(separator: ":").last.map(String.init) ?? test,
        sub: Text(
          it.map {
            "\(short(repo)), \($0.suite)"
              + ($0.runs > 0 ? ", usually \(Say.lasted($0.seconds))" : "")
          } ?? short(repo)),
        reads: it == nil && page.wrong == nil, again: { await page.read() }
      ) {
        if let it { content(it) } else { NotRead(page: page, rows: 3) }
      }
      .holds(page)
    }
  }

  @ViewBuilder private func content(_ it: TestLine) -> some View {
    let id = "\(it.suite)::\(it.id)"
    Deck {
      Stand(
        it.lamp, it.words,
        it.held.map {
          "Since \(Words.date($0.since) ?? $0.since). It runs without deciding, and comes back after \($0.needs) clean runs in a row; it has \($0.clean)."
        } ?? "")
      if it.held != nil {
        Do(
          "Let it decide again", .hold(false, repo, test: id),
          undo: { desk.press(.hold(true, repo, test: id)) })
      } else {
        Do(
          "Quarantine", .hold(true, repo, test: id),
          undo: { desk.press(.hold(false, repo, test: id)) })
      }
    }
    let trail = it.trail ?? []
    if trail.isEmpty {
      Nothing(
        "None of the runs that are kept has it", "It shows its runs again once one has."
      )
      .padding(.top, 22)
    } else {
      Part("Its last \(Words.count(trail.count, "run"))") {
        Box { Trail(marks: trail, at: $at) { desk.go(.run(repo, $0.run)) } }
      }
      let said = trail.reversed().filter { !($0.message ?? "").isEmpty }
      Part("What it said") {
        if said.isEmpty {
          Nothing(
            "It has not failed",
            "In none of these runs. When it does, what it said is kept here.")
        } else {
          Box {
            ForEach(said) { mark in
              Inset(spacing: 8) {
                Button(Say.ago(mark.at)) { desk.go(.run(repo, mark.run)) }
                  .type(14, 620).foregroundStyle(Paint.link).frame(minHeight: 28)
                Output(mark.message ?? "")
              }
            }
          }
        }
      }
    }
  }

  /// A bar for each run. A finger goes along them, a tick each.
  private struct Trail: View {
    let marks: [Mark]
    @Binding var at: Int?
    let open: (Mark) -> Void
    @Environment(\.accessibilityReduceMotion) private var calm
    @State private var came = false
    var body: some View {
      let longest = max(marks.map(\.seconds).max() ?? 1, 0.001)
      VStack(alignment: .leading, spacing: 10) {
        GeometryReader { room in
          HStack(alignment: .bottom, spacing: 2) {
            ForEach(Array(marks.enumerated()), id: \.offset) { i, mark in
              RoundedRectangle(cornerRadius: 2).fill(Lamp(mark.verdict).colour)
                .frame(height: room.size.height * (0.3 + 0.7 * mark.seconds / longest))
                .scaleEffect(y: came || calm ? 1 : 0, anchor: .bottom)
                .opacity(at == nil || at == i ? 1 : 0.4)
                .animation(.easeOut(duration: 0.4).delay(Double(i) * 0.012), value: came)
            }
          }
          .frame(maxHeight: .infinity, alignment: .bottom)
          .contentShape(.rect)
          .gesture(
            DragGesture(minimumDistance: 0)
              .onChanged {
                let new = min(
                  max(Int($0.location.x / room.size.width * Double(marks.count)), 0),
                  marks.count - 1)
                if new != at { Feel.play(.tick, .relay) }
                at = new
              }
              .onEnded {
                let wasTap = abs($0.translation.width) < 6 && abs($0.translation.height) < 6
                if wasTap, let at { open(marks[at]) }
                at = nil
              })
        }
        .frame(height: 64)
        HStack {
          Text(Say.ago(marks.first?.at))
          Spacer()
          if let at {
            let mark = marks[at]
            Text("\(Lamp(mark.verdict).word), \(Say.lasted(mark.seconds)), \(Say.ago(mark.at))")
              .foregroundStyle(Paint.ink)
          } else {
            Text("Now")
          }
        }
        .type(13).foregroundStyle(Paint.soft).monospacedDigit()
      }
      .padding(16)
      .onAppear { came = true }
      .accessibilityElement()
      .accessibilityLabel(
        "\(marks.count) runs, \(marks.count { $0.verdict == "failed" }) failed")
    }
  }
}
