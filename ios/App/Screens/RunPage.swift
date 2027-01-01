import Core
import SwiftUI

/// A run: its suites as lines with their trains, what it found, and what can be done.
struct RunPage: View {
  let repo: String
  let id: Int
  @Environment(Desk.self) private var desk

  var body: some View {
    let page = desk.dash.page(.run(repo, id))
    if page.isGone {
      Gone("This run is gone", "GitHub keeps a run for some months, and the dashboard as long as GitHub.")
    } else {
      let run = page.value
      let jobs = run.map(RunJob.all) ?? []
      let lines = Array(jobs.filter { !$0.isNever && !$0.isBefore }.prefix(6))
      Page(
        run?.title ?? "Run", sub: run.map(sub),
        high: run == nil || lines.isEmpty ? (run == nil ? 290 : 0) : run?.isGoing == true ? 290 : 250,
        reads: run == nil && page.wrong == nil, more: run.map(more) ?? [],
        again: { await page.read() }
      ) {
        RailwayPicture(.lines(lines.map(\.line)), height: run?.isGoing == false ? 250 : 290) { i in
          Button { desk.go(.suite(repo, id, lines[i].name)) } label: {
            HStack(spacing: 6) {
              LampDot(lamp: lines[i].lamp, size: 8)
              Text(lines[i].name).type(12.5, 650).lineLimit(1)
            }
            .foregroundStyle(Paint.ink).padding(.horizontal, 9).frame(height: 25)
            .contentShape(.rect.inset(by: -9))
          }
          .buttonStyle(Pops(most: 1.05))
          .glassEffect(.regular.tint(Glass.round), in: .capsule)
          .dynamicTypeSize(...DynamicTypeSize.xLarge)
          .accessibilityLabel("\(lines[i].name), \(lines[i].lamp.word)")
        }
      } content: {
        if let run {
          deck(run)
          if let after = run.after { Night(repo: repo, night: id, after: after) }
          RunBody(run: run).padding(.top, 18)
        } else {
          NotRead(page: page)
        }
      }
      .holds(page)
    }
  }

  private func sub(_ run: Detail) -> Text {
    var what = Words.what(
      mode: run.mode, pull: run.pull, checks: run.checks, became: run.pullIs, goes: run.isGoing
    ).lowercased()
    if let pull = run.pull { what = "[\(what)](/pulls/\(repo)/\(pull))" }
    if let night = run.checks { what = "the check of [the nightly that failed](/runs/\(repo)/\(night))" }
    return Text(
      Linked.made(
        "[\(short(repo))](/repos/\(repo)), \(what) at `\(run.commit.prefix(7))`, \(Say.ago(run.created))"
          + (run.attempt > 1 ? ", attempt \(run.attempt)" : "")))
  }

  private func more(_ run: Detail) -> [PageChoice] {
    var all: [PageChoice] = []
    if run.isGoing {
      let follows = desk.outside?.isFollowed(run.repo, run.id) ?? false
      all.append(
        PageChoice(
          follows ? "Do not follow it" : "Follow it in the island",
          follows ? "eye.slash" : "eye"
        ) { desk.outside?.follow(run, !follows) })
    }
    all += [
      PageChoice("Open it on GitHub", "safari") { desk.safari(run.url) },
      PageChoice("Copy the link", "link") { desk.copy(run.url) },
    ]
    if let pull = run.pull {
      all.append(
        PageChoice("Its pull request", "arrow.triangle.pull") { desk.go(.pull(repo, pull)) })
    }
    return all
  }

  private func deck(_ run: Detail) -> some View {
    Deck {
      TimelineView(.periodic(from: .now, by: run.isGoing ? 1 : 3600)) { now in
        Stand(Words.lamp(run), Words.failed(run.failed, run.ours), line(run, now.date))
      }
      if run.adding == true, run.isGoing {
        EmptyView()
      } else if run.isGoing {
        Do(
          "Cancel run", .danger, .cancel(repo, id),
          sure: Sure(
            "Cancel run?", "Its jobs stop where they are. It can be run again.", "Cancel run"),
          off: run.stopping == true ? "It is being cancelled" : nil)
      } else {
        VStack(spacing: 10) {
          if run.state != "passed", !run.jobs.isEmpty {
            Do("Run failed jobs again", run.after == nil ? .main : .plain, .rerunFailed(repo, id))
          }
          Do("Run everything again", .rerun(repo, id))
        }
      }
    }
  }
  private func line(_ run: Detail, _ now: Date) -> String {
    if run.adding == true, run.isGoing { return "Every suite passed. Only its report is to come." }
    if run.again == true { return "What is missing is started again by itself." }
    let long = (run.ended ?? now).timeIntervalSince(run.attempt > 1 ? run.started : run.created)
    if run.state == "queued" { return "Asked for \(Say.ago(run.created)), not started yet" }
    if run.isGoing { return "Started \(Say.ago(run.created)), running for \(Say.lasted(long))" }
    return run.jobs.isEmpty
      ? ""
      : "\(Say.lasted(long)), \(Words.count(Int((run.minutes ?? 0).rounded()), "runner minute"))"
        + (run.attempt > 1 ? " with the attempts before" : "")
  }
}

/// A job as the app shows it.
struct RunJob: Identifiable {
  let job: Job
  let lamp: Lamp
  let isGoing: Bool
  /// How long all of it is thought to take, for the train.
  let whole: Double?
  var id: Int { job.id }
  var name: String { Self.name(job.name) }
  /// It ended without a machine.
  var isNever: Bool { job.started == nil && job.ended != nil }
  /// Of an earlier attempt, and not run again.
  var isBefore: Bool { job.ended.map { $0 < job.queued } ?? false }

  static func name(_ name: String) -> String {
    (name.components(separatedBy: " / ").last ?? name).trimmingCharacters(in: .whitespaces)
  }
  static func all(_ run: Detail) -> [RunJob] {
    run.jobs.map { job in
      let suites = job.suites ?? []
      let lamp: Lamp =
        if suites.contains(where: { $0.tests.contains { ["failed", "timed-out"].contains($0.verdict) } }) {
          .failed
        } else if suites.contains(where: { $0.steps.contains { !$0.ok } }) {
          .standards
        } else if run.state == "standards", ["failed", "cancelled"].contains(job.state) {
          .standards
        } else {
          Lamp(job.state)
        }
      let usual = run.sums?.suites?[name(job.name)]
      return RunJob(
        job: job, lamp: lamp, isGoing: job.started != nil && job.ended == nil, whole: usual)
    }
  }
  var line: Railway.Line {
    guard isGoing, let began = job.started else { return Railway.Line(Railway.State(lamp)) }
    return Railway.Line(Railway.State(lamp), began: began, whole: max(whole ?? 360, 60))
  }
}

/// What became of a night that failed: its suites have to pass on newer code.
private struct Night: View {
  let repo: String
  let night: Int
  let after: After
  var body: some View {
    Deck {
      VStack(alignment: .leading, spacing: 6) {
        switch after.state {
        case "fixed": Status(.passed, "Nightly fixed")
        case "checking": Status(.running, "Checking the fix")
        case "standards": Status(.standards, "standards has to mend it")
        default:
          Status(
            after.held == true ? .standards : .failed,
            "Still to pass: "
              + after.left.filter { !(after.ours ?? []).contains($0) }.joined(separator: ", "))
        }
        Linked(words).type(14.5, 400).foregroundStyle(Paint.soft).lineSpacing(3)
      }
      if after.state == "failed" { Do("Check the fix", .main, .checkFix(repo), off: after.off) }
    }
    .padding(.top, 12)
  }
  private var words: String {
    var all: [String] = []
    switch after.state {
    case "fixed": all.append("Everything that failed has passed on newer code.")
    case "checking":
      all.append("What is left of it runs again on main: \(after.left.joined(separator: ", ")).")
    case "failed":
      all.append(
        after.held == true
          ? "Nothing new failed, but standards could not finish the check."
          : after.off ?? "A merge that can matter to it has it checked by itself.")
    default: break
    }
    if after.state != "fixed", let run = after.run, run != night {
      all.append(
        "[\(after.state == "checking" ? "Watch the check" : "See the last check")](/runs/\(repo)/\(run))."
      )
    }
    if let ours = after.ours, !ours.isEmpty {
      all.append(
        "\(ours.joined(separator: ", ")) \(ours.count > 1 ? "pass" : "passes") with the version of standards from the last green night, on the same commit. So it is not this repository’s failure, and it is checked again by itself once standards has mended it."
      )
    }
    all += after.fixed.map {
      "\($0.suite) has passed since: [the run that proved it](/runs/\(repo)/\($0.run))."
    }
    all += after.gone.map {
      "\($0) is no longer a suite of this repository, so there is nothing left to prove for it."
    }
    return all.joined(separator: " ")
  }
}

/// What a run did, for its own page and for a pull request's.
struct RunBody: View {
  let run: Detail
  @Environment(Desk.self) private var desk
  @State private var showsAll = false

  var body: some View {
    if run.jobs.isEmpty {
      empty
    } else {
      let page = desk.dash.page(.live(run.repo, run.id))
      let now = run.isGoing ? page.value ?? [] : []
      let jobs = RunJob.all(run)
      let before = jobs.count(where: \.isBefore)
      Group {
        Box { RunLine(run: run, jobs: jobs.filter { !$0.isBefore }) }
        if before > 0 {
          Foot(
            "\(Words.count(before, "job")) passed in an earlier attempt and \(before == 1 ? "was" : "were") not run again."
          )
          .padding(.top, 9)
        }
        why
        early(now)
        failures
        broken
        if !run.flakes.isEmpty {
          Part("Failed once, then passed by itself") {
            Box {
              ForEach(Array(run.flakes.enumerated()), id: \.offset) {
                FailureView(it: $0.element, repo: run.repo, flaky: true)
              }
            }
          }
        }
        Part("Suites") { Box { ForEach(jobs) { suite($0, now) } } }
      }
      .onAppear { if run.isGoing { page.hold() } }
      .onDisappear { if page.isHeld { page.letGo() } }
    }
  }

  @ViewBuilder private var why: some View {
    if let lines = run.unplanned, !lines.isEmpty {
      Part("Why nothing was tested") {
        Box {
          Inset {
            Text("What has to run could not be worked out").type(16, 640)
            Output(lines.joined(separator: "\n"))
          }
        }
      }
    } else if run.state == "failed", run.failures.isEmpty, run.broken.isEmpty {
      Nothing(
        "It failed, and no test is named for it",
        run.recorded
          ? "Something around the tests failed. Open the suite below that is marked Failed: the end of its log says what."
          : "What its suites found has not been read yet, or they never got to write it down. Open the suite below that is marked Failed: the end of its log says what happened."
      )
      .padding(.top, 22)
    }
  }

  @ViewBuilder private func early(_ now: [Tests]) -> some View {
    let known = Set(run.failures.map(\.name))
    let all = now.flatMap { one in one.broken.filter { !known.contains($0.name) }.map { (one.suite, $0) } }
    if !all.isEmpty {
      Part(
        all.count == 1 ? "One test has failed so far" : "\(all.count) tests have failed so far",
        "Each runs once more by itself before it counts. What it said is here when its suite ends."
      ) {
        Box {
          ForEach(Array(all.enumerated()), id: \.offset) { _, one in
            Row(one.1.name, ["\(one.0) · \(Say.lasted(one.1.seconds))"]) {
            } end: {
              Status(.failed)
            }
          }
        }
      }
    }
  }

  @ViewBuilder private var failures: some View {
    let all = run.failures
    if !all.isEmpty {
      Part(all.count == 1 ? "One failure" : "\(all.count) failures") {
        Box {
          ForEach(Array((showsAll ? all : Array(all.prefix(5))).enumerated()), id: \.offset) {
            FailureView(it: $0.element, repo: run.repo)
          }
        }
        if all.count > 5, !showsAll {
          Key("Show \(all.count - 5) more") { withAnimation(Move.gap) { showsAll = true } }
            .padding(.horizontal, 14)
        }
      }
    }
  }

  @ViewBuilder private var broken: some View {
    if !run.broken.isEmpty {
      Part("Not this repository’s to fix", (run.incidents ?? []).joined(separator: " ")) {
        Box {
          ForEach(Array(run.broken.enumerated()), id: \.offset) { _, step in
            Inset(spacing: 8) {
              Text(step.name).type(16, 640)
              if let error = step.error { Output(error) }
            }
          }
        }
      }
    }
  }

  private func suite(_ job: RunJob, _ now: [Tests]) -> some View {
    let going = now.first { RunJob.name($0.job) == job.name && !$0.ended }
    let failed = job.job.suites?.flatMap(\.tests).count { ["failed", "timed-out"].contains($0.verdict) }
    return Row(
      job.name, [line(job, going)],
      go: job.isNever ? nil : { desk.go(.suite(run.repo, run.id, job.name)) }
    ) {
    } end: {
      if let going, going.failed > 0 {
        Status(.failed, "\(going.failed) failed")
      } else {
        Status(job.lamp, failed.flatMap { $0 > 0 ? "\($0) failed" : nil })
      }
    }
  }
  private func line(_ job: RunJob, _ now: Tests?) -> String {
    if job.isNever { return "It was cancelled before it started, so there is no log" }
    if let now {
      let ran = now.passed + now.failed
      return ran > 0
        ? "\(Words.count(ran, "test")) so far"
        : now.doing.isEmpty ? "Getting ready" : "Getting ready: \(now.doing)"
    }
    guard let began = job.job.started else { return "Waits for a machine" }
    let long = (job.job.ended ?? .now).timeIntervalSince(began)
    let checks = job.job.suites?.flatMap(\.tests).count ?? 0
    return checks > 0 ? "\(Words.count(checks, "check")) in \(Say.lasted(long))" : Say.lasted(long)
  }

  // MARK: Nothing to show

  @ViewBuilder private var empty: some View {
    switch run.state {
    case "queued" where run.held == true: WaitsForTurn(run: run)
    case "queued":
      Nothing(
        "It has not started yet",
        "It is waiting for GitHub to give it a machine, which usually takes less than a minute. Its suites show here as soon as it has one."
      )
    case "running":
      Nothing(
        "It is being planned",
        "standards looks at what changed and works out which suites have to run. They show here in a moment."
      )
    case "cancelled":
      Nothing(
        "It was stopped before anything ran",
        "So there are no suites and no results, and nothing failed. Somebody cancelled it, or a newer run of the same branch took its place."
      )
    default:
      VStack(spacing: 14) {
        Nothing(
          "It ended without running anything",
          "GitHub did not start a single job of it. That is mostly a mistake in the workflow file, or a limit of the account."
        )
        Key("Open it on GitHub") { desk.safari(run.url) }.padding(.horizontal, 14)
      }
    }
  }
  private struct WaitsForTurn: View {
    let run: Detail
    @Environment(Desk.self) private var desk
    var body: some View {
      let page = desk.dash.page(.runs(repo: run.repo, state: "running", most: 20))
      let first = page.value?.runs.first {
        $0.id < run.id && $0.branch == run.branch && $0.mode != "one"
      }
      Nothing(
        "It waits for the run before it",
        "Runs of the same branch go one after the other, so that each finds things as the one before left them. It starts by itself once "
          + (first.map { "[\($0.title)](/runs/\($0.repo)/\($0.id))" } ?? "that one")
          + " has ended. If a newer one comes meanwhile, that one takes its place."
      )
      .holds(page)
    }
  }
}

/// A test that failed: what it said, and the command that runs it alone.
struct FailureView: View {
  let it: Failure
  let repo: String
  var flaky = false
  @Environment(Desk.self) private var desk
  var body: some View {
    Inset(spacing: 9) {
      Button {
        desk.go(.test(repo, it.test))
      } label: {
        VStack(alignment: .leading, spacing: 3) {
          Text(it.name).type(16, 680).foregroundStyle(Paint.ink)
          (Text(it.suite)
            + Text(it.file.map { ", \($0)" + (it.line.map { ":\($0)" } ?? "") } ?? ""))
            .type(13.5).foregroundStyle(Paint.soft)
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading).contentShape(.rect)
      }
      .buttonStyle(Gives())
      if let message = it.message, !message.isEmpty { Output(message, lines: 14) }
      HStack(spacing: 10) {
        if let output = it.output, !output.isEmpty, output != it.message {
          Key("Output", small: true) {
            desk.asks(
              .sheet(
                .init("Output") {
                  Text(it.name).type(14).foregroundStyle(Paint.soft)
                  ScrollView { Output(output) }.frame(maxHeight: 430)
                  CloseKey()
                }))
          }
        }
        if let command = it.command, !command.isEmpty {
          Key("Copy command", small: true, sign: "doc.on.doc") { desk.copy(command) }
        }
      }
    }
  }
}

/// Each job over the run's time: a thin rail while it waits for a machine, a bar while it runs.
struct RunLine: View {
  let run: Detail
  let jobs: [RunJob]
  @Environment(Desk.self) private var desk
  @Environment(\.seen) private var seen
  @Environment(\.accessibilityReduceMotion) private var calm
  @State private var at: Int?

  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      TimelineView(.animation(minimumInterval: calm ? 1 : 1 / 15, paused: !run.isGoing || !seen)) {
        drawn(run.isGoing ? $0.date : run.ended ?? $0.date)
      }
      if let at, jobs.indices.contains(at) {
        Text(words(jobs[at])).type(13, 600).foregroundStyle(Paint.ink).monospacedDigit()
      }
    }
    .padding(16)
    .accessibilityElement(children: .ignore)
    .accessibilityLabel("\(jobs.count) jobs. " + jobs.map(words).joined(separator: ". "))
  }

  private func drawn(_ now: Date) -> some View {
    let from = jobs.map(\.job.queued).min() ?? run.created
    let to = max(from.addingTimeInterval(60), jobs.map { $0.job.ended ?? now }.max() ?? now)
    let whole = to.timeIntervalSince(from)
    return VStack(alignment: .leading, spacing: 0) {
      ForEach(Array(jobs.enumerated()), id: \.element.id) { i, job in
        HStack(spacing: 8) {
          Text(job.name).type(12.5, 600).foregroundStyle(Paint.ink).lineLimit(1)
            .truncationMode(.middle)
            .frame(width: 86, alignment: .leading)
          GeometryReader { room in
            let wide = room.size.width
            let x: (Date) -> Double = { max(0, $0.timeIntervalSince(from) / whole * wide) }
            let start = job.job.started ?? (job.isNever ? job.job.queued : now)
            let end = job.job.ended ?? now
            let began = x(start)
            let long = max(3, x(end) - began)
            ZStack(alignment: .leading) {
              Rectangle().fill(Paint.rule).frame(width: max(0, began - x(job.job.queued)), height: 2)
                .offset(x: x(job.job.queued))
              if job.job.started != nil || job.isNever {
                RoundedRectangle(cornerRadius: 4)
                  .fill(job.isNever ? .clear : job.lamp.colour)
                  .strokeBorder(job.isNever ? Paint.idle : .clear, lineWidth: 1.5)
                  .frame(width: long, height: 13)
                  .offset(x: began)
              }
            }
            .frame(maxHeight: .infinity)
          }
          Text(job.job.started.map { Say.lasted((job.job.ended ?? now).timeIntervalSince($0)) } ?? "–")
            .type(12).foregroundStyle(Paint.soft).monospacedDigit().lineLimit(1)
            .frame(width: 48, alignment: .trailing)
        }
        .frame(height: 26)
        .opacity(at == nil || at == i ? 1 : 0.5)
        .contentShape(.rect)
        .onTapGesture { if !job.isNever { desk.go(.suite(run.repo, run.id, job.name)) } }
      }
      HStack {
        Text("0")
        Spacer()
        Text(Say.lasted(whole / 2))
        Spacer()
        Text(Say.lasted(whole))
      }
      .type(11.5).foregroundStyle(Paint.soft).monospacedDigit()
      .padding(.leading, 94).padding(.trailing, 56).padding(.top, 4)
    }
    .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    .simultaneousGesture(
      LongPressGesture(minimumDuration: 0.15).sequenced(before: DragGesture(minimumDistance: 0))
        .onChanged {
          guard case .second(true, let drag?) = $0 else { return }
          let new = min(max(Int(drag.location.y / 26), 0), jobs.count - 1)
          if new != at { Feel.play(.tick, .relay) }
          at = new
        }
        .onEnded { _ in at = nil })
  }

  private func words(_ job: RunJob) -> String {
    if job.isNever { return "\(job.name): never got a machine" }
    guard let began = job.job.started else { return "\(job.name): waits for a machine" }
    return
      "\(job.name): \(job.lamp.word), waited \(Say.lasted(began.timeIntervalSince(job.job.queued))), ran \(Say.lasted((job.job.ended ?? .now).timeIntervalSince(began)))"
  }
}

// MARK: One suite

struct SuitePage: View {
  let repo: String
  let id: Int
  /// The name of its job, or the beginning of it.
  let job: String
  @Environment(Desk.self) private var desk

  var body: some View {
    let page = desk.dash.page(.run(repo, id))
    let run = page.value
    let it = run.flatMap { run in
      let all = RunJob.all(run)
      return all.first { $0.name == job } ?? all.first { $0.name.hasPrefix(job) }
    }
    if page.isGone || (run != nil && it == nil) {
      Gone("This suite is not here", "The run has no suite of that name.")
    } else {
      let live = desk.dash.page(.live(repo, id))
      let now = live.value?.first { RunJob.name($0.job) == it?.name && !$0.ended }
      Page(
        it?.name ?? job,
        sub: run.map {
          Text(Linked.made("[\(short(repo))](/repos/\(repo)), [\($0.title)](/runs/\(repo)/\(id))"))
        }, reads: run == nil && page.wrong == nil, again: { await page.read() }
      ) {
        if let run, let it { content(run, it, now) } else { NotRead(page: page, rows: 3) }
      }
      .holds(page)
      .onAppear { live.hold() }
      .onDisappear { live.letGo() }
    }
  }

  @ViewBuilder private func content(_ run: Detail, _ it: RunJob, _ now: Tests?) -> some View {
    let tests = it.job.suites?.flatMap(\.tests) ?? []
    let failed = now?.failed ?? tests.count { ["failed", "timed-out"].contains($0.verdict) }
    Deck {
      Stand(
        now != nil && failed > 0 ? .failed : it.lamp, failed > 0 ? "\(failed) failed" : nil,
        line(it, now, tests.count))
      Key("Show the log", sign: "text.alignleft", off: logOff(it)) {
        desk.go(.log(repo, id, job: it.job.id, name: it.name))
      }
    }
    if let now {
      if now.last.isEmpty {
        if now.steps.isEmpty {
          Nothing(
            "No test of it has ended yet",
            "First its machine is set up: tools, packages, and what the tests need running."
          )
          .padding(.top, 22)
        } else {
          Part(
            "What is ready",
            "No test of it has ended yet. First its machine is set up: tools, packages, and what the tests need running."
          ) { Box { ForEach(Array(now.steps.enumerated()), id: \.offset) { step($0.element) } } }
        }
      } else {
        Part("The newest tests") { Newest(tests: now.last, count: now.passed + now.failed + now.skipped) }
      }
    } else if !it.isGoing {
      if tests.isEmpty {
        Nothing(
          "No checks of it were written down", "The end of its log says what happened."
        )
        .padding(.top, 22)
      } else {
        Part("Checks") {
          LazyVStack(spacing: 0) {
            ForEach(Array(sorted(tests).enumerated()), id: \.offset) { i, test in
              Row(
                test.name, [Say.lasted(test.seconds)],
                go: {
                  desk.go(.test(repo, "\(suite(of: test, it))::\(test.id ?? test.name)"))
                }
              ) {
              } end: {
                Status(Lamp(test.verdict))
              }
              .overlay(alignment: .top) {
                if i > 0 { Paint.rule.frame(height: 1).padding(.leading, 16) }
              }
            }
          }
          .background(Paint.card.opacity(0.88))
          .clipShape(.rect(cornerRadius: 24, style: .continuous))
          .padding(.horizontal, 14)
        }
      }
      let steps = it.job.suites?.flatMap(\.steps).filter { !$0.ok } ?? []
      if !steps.isEmpty {
        Part("Not this repository’s to fix") {
          Box { ForEach(Array(steps.enumerated()), id: \.offset) { step($0.element) } }
        }
      }
    }
  }
  private func suite(of test: OneTest, _ it: RunJob) -> String {
    it.job.suites?.first { $0.tests.contains(test) }?.suite ?? it.name
  }
  private func sorted(_ all: [OneTest]) -> [OneTest] {
    let bad = ["failed", "timed-out", "flaky"]
    return all.filter { bad.contains($0.verdict) } + all.filter { !bad.contains($0.verdict) }
  }
  private func step(_ it: Core.Step) -> some View {
    Row(it.name, [it.error ?? ""]) {
    } end: {
      Text(Say.lasted(it.seconds)).monospacedDigit()
      Status(it.ok ? .passed : .standards, it.ok ? "Ready" : nil)
    }
  }
  private func line(_ it: RunJob, _ now: Tests?, _ checks: Int) -> String {
    if let now {
      let ran = now.passed + now.failed
      return ran > 0
        ? "\(Words.count(ran, "test")) so far"
        : now.doing.isEmpty ? "Getting ready" : "Getting ready: \(now.doing)"
    }
    guard let began = it.job.started else { return it.isNever ? "It never got a machine" : "Waits for a machine" }
    let long = Say.lasted((it.job.ended ?? .now).timeIntervalSince(began))
    return checks > 0 ? "\(Words.count(checks, "check")) in \(long)" : long
  }
  private func logOff(_ it: RunJob) -> String? {
    if it.isNever { return "It was cancelled before it started, so there is no log" }
    return it.job.ended == nil ? "GitHub gives its log out once it has ended" : nil
  }

  /// At most one change each 900 ms goes in, and all rows move by one together.
  private struct Newest: View {
    let tests: [Seen]
    let count: Int
    @State private var shown: [(id: Int, test: Seen)] = []
    var body: some View {
      VStack(spacing: 0) {
        ForEach(shown, id: \.id) { one in
          HStack(spacing: 10) {
            Status(Lamp(one.test.verdict))
            Text(one.test.name).type(14, 450).lineLimit(1).truncationMode(.middle)
              .frame(maxWidth: .infinity, alignment: .leading)
            Text(Say.lasted(one.test.seconds)).type(13).foregroundStyle(Paint.soft).monospacedDigit()
          }
          .foregroundStyle(Paint.ink)
          .padding(.horizontal, 16).frame(minHeight: 34)
          .transition(.asymmetric(insertion: .opacity.combined(with: .offset(y: -34)), removal: .opacity))
        }
      }
      .padding(.vertical, 8)
      .frame(maxWidth: .infinity)
      .background(Paint.card.opacity(0.88))
      .clipShape(.rect(cornerRadius: 24, style: .continuous))
      .padding(.horizontal, 14)
      .task(id: count) {
        if !shown.isEmpty { try? await Task.sleep(for: .milliseconds(900)) }
        guard !Task.isCancelled || shown.isEmpty else { return }
        withAnimation(.timingCurve(0.32, 0.72, 0, 1, duration: 0.42)) {
          shown = tests.enumerated().map { (count - $0.offset, $0.element) }
        }
      }
    }
  }
}
