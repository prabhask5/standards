import Charts
import Core
import SwiftUI

/// How long things take, how they end, and what it costs.
struct MetricsPage: View {
  @Environment(Desk.self) private var desk
  @State private var repo = ""
  @State private var days = 30
  @State private var asNumbers = false
  @State private var list: Filtered<Core.Numbers>?

  var body: some View {
    let it = list?.value
    Page(
      "Metrics", sub: Text("Times are the middle one of all runs."),
      reads: it == nil && list?.page.wrong == nil, again: { await list?.page.read() }
    ) {
      Pills {
        Pill("Repository", RepoChoices.all(desk), $repo)
        Pill(
          "How far back", [(7, "Last 7 days"), (30, "Last 30 days"), (84, "Last 12 weeks")], $days)
      }
      Segments([(false, "Charts"), (true, "Numbers")], $asNumbers).padding(.bottom, 16)
      if let it {
        Group {
          if it.runs.isEmpty {
            Nothing(
              "There is nothing to measure here yet",
              "No run\(repo.isEmpty ? " of standards" : " of \(short(repo))") has ended in this time. Choose a longer time or another repository above; the charts draw themselves from the first run on."
            )
          } else if asNumbers {
            NumbersTable(it: it)
          } else {
            charts(it)
          }
        }
        .asksAgain(list?.isAsking ?? false)
      } else if let list {
        NotRead(page: list.page)
      }
    }
    .onAppear {
      if list == nil { list = Filtered(desk.dash, .metrics(repo: repo, days: days)) }
      list?.hold()
      desk.dash.page(.repos).hold()
    }
    .onDisappear {
      list?.letGo()
      desk.dash.page(.repos).letGo()
    }
    .onChange(of: [repo, "\(days)"]) { list?.turn(to: .metrics(repo: repo, days: days)) }
  }

  @ViewBuilder private func charts(_ it: Core.Numbers) -> some View {
    Measures(it: it)
    LazyVStack(spacing: 12) {
      BoardChart(it: it)
      ScatterChart(it: it)
      EndsChart(it: it)
      BandChart(it: it)
      TargetsChart(it: it)
      HoursChart(it: it)
      BarsChart(
        title: "Where the minutes go", says: "Machine time by suite", list: it.suites,
        none: "No suite has been measured in this time.", words: Measure.minutes)
      BarsChart(
        title: "What had to be tried again",
        says: "By what failed: standards’ part, never a repository’s", list: it.again,
        none:
          "Nothing: no download, machine or answer of GitHub had to be asked for twice in this time.",
        words: { Words.count(Int($0), "time") })
      AmountChart(it: it, title: "Machine minutes", says: "Of every run", value: { $0.minutes })
      AmountChart(
        it: it, title: "Checks on main", says: "The most a run had", value: { $0.checks ?? 0 })
    }
    .padding(.top, 12)
  }
}

/// The last seven days in eight numbers.
struct Measure: Identifiable {
  let name: String
  let says: String
  let value: (Week) -> Double?
  let words: (Double) -> String
  /// It is better when it is small.
  var down = true
  var id: String { name }

  nonisolated static func minutes(_ v: Double) -> String {
    v < 10
      ? "\(v.formatted(.number.precision(.fractionLength(1)))) min"
      : "\(Say.count(Int(v.rounded()))) min"
  }
  nonisolated private static func percent(_ v: Double) -> String { "\(Int((v * 100).rounded()))%" }
  nonisolated private static func whole(_ v: Double) -> String { Say.count(Int(v.rounded())) }

  static let all = [
    Measure(
      name: "Main passed", says: "How many of the default branches’ runs passed.",
      value: \.main, words: percent, down: false),
    Measure(
      name: "Until the first failure", says: "From the push to the first test that failed.",
      value: \.answer, words: minutes),
    Measure(
      name: "A pull request’s run", says: "From the push to the verdict.", value: \.whole,
      words: minutes),
    Measure(
      name: "Runs until green", says: "For each pull request.", value: \.rounds,
      words: { $0.formatted(.number.precision(.fractionLength(1))) }),
    Measure(
      name: "Waiting for a machine", says: "A run’s longest wait.", value: \.queue,
      words: { "\(Int($0.rounded())) s" }),
    Measure(
      name: "Packages from the cache", says: "Of all jobs.", value: \.cached, words: percent,
      down: false),
    Measure(
      name: "Flaky tests", says: "They failed once, then passed.", value: { $0.flaky }, words: whole
    ),
    Measure(
      name: "Held up by standards", says: "Runs that no repository could fix.",
      value: { $0.standards }, words: whole),
  ]
}

private struct Measures: View {
  let it: Core.Numbers
  @State private var open: String?
  var body: some View {
    Box {
      HStack {
        Spacer()
        Text("This week").frame(width: 84, alignment: .trailing)
        Text("Before").frame(width: 76, alignment: .trailing)
      }
      .type(13).foregroundStyle(Paint.soft).padding(.horizontal, 16).padding(.vertical, 9)
      ForEach(Measure.all) { one in row(one) }
    }
    // (four columns: larger than this their words would break)
    .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
  }
  private func row(_ one: Measure) -> some View {
    let now = one.value(it.now)
    let before = one.value(it.before)
    let change = if let now, let before, before != 0 { (now - before) / before } else { 0.0 }
    let worse = abs(change) >= 0.1 && (one.down ? change > 0 : change < 0)
    let words = (now: now.map(one.words) ?? "None yet", before: before.map(one.words) ?? "–")
    return Button {
      Feel.play(.tick, .relay)
      withAnimation(Move.gap) { open = open == one.id ? nil : one.id }
    } label: {
      VStack(alignment: .leading, spacing: 4) {
        line(one, words.now, words.before, worse)
        if open == one.id { Text(one.says).type(13.5).foregroundStyle(Paint.soft) }
      }
      .padding(.horizontal, 16).padding(.vertical, 10)
      .frame(minHeight: 46).contentShape(.rect)
    }
    .buttonStyle(Gives())
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(one.name)
    .accessibilityValue("\(words.now)\(worse ? ", worse" : ""), before \(words.before)")
    .accessibilityHint(one.says)
  }
  private func line(_ one: Measure, _ now: String, _ before: String, _ worse: Bool) -> some View {
    HStack(spacing: 8) {
      Text(one.name).type(14.5, 620).foregroundStyle(Paint.ink).multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
      Spark(values: it.weeks.map(one.value)).frame(width: 52, height: 22)
      Text(now).type(14.5, 680).foregroundStyle(worse ? Paint.danger : Paint.ink)
        .frame(width: 76, alignment: .trailing)
      Text(before).type(14).foregroundStyle(Paint.soft).frame(width: 68, alignment: .trailing)
    }
    .monospacedDigit().lineLimit(2).minimumScaleFactor(0.8)
  }
  private struct Spark: View {
    let values: [Double?]
    var body: some View {
      Canvas { context, size in
        let known = values.compactMap { $0 }
        guard let most = known.max(), let least = known.min(), known.count > 1 else { return }
        var path = Path()
        var begun = false
        for (i, value) in values.enumerated() {
          guard let value else { continue }
          let at = CGPoint(
            x: 2 + Double(i) / Double(values.count - 1) * (size.width - 4),
            y: size.height - 3 - (value - least) / max(most - least, 1e-9) * (size.height - 6))
          if begun { path.addLine(to: at) } else { path.move(to: at) }
          begun = true
        }
        context.stroke(
          path, with: .color(Paint.moving),
          style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round))
      }
      .accessibilityHidden(true)
    }
  }
}

// MARK: The charts

/// A chart on its plate. `tip`: what the finger is on. It draws itself from the left, once.
private struct Card<Content: View>: View {
  let title: String
  let says: String
  var tip: String?
  var hasKey = false
  @ViewBuilder let content: Content
  @State private var came = false
  @Environment(\.accessibilityReduceMotion) private var calm
  init(
    _ title: String, _ says: String, tip: String? = nil, hasKey: Bool = false,
    @ViewBuilder content: () -> Content
  ) {
    (self.title, self.says, self.tip, self.hasKey) = (title, says, tip, hasKey)
    self.content = content()
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 6) {
      Text(title).type(16, 680).foregroundStyle(Paint.ink).accessibilityAddTraits(.isHeader)
      Text(tip ?? says).type(13.5, tip == nil ? 400 : 640)
        .foregroundStyle(tip == nil ? Paint.soft : Paint.ink).monospacedDigit()
        .contentTransition(.opacity)
      if hasKey {
        Flow(spacing: 14, lines: 4) {
          Status(.passed)
          Status(.failed)
          Status(.standards)
        }
      }
      content.padding(.top, 6)
        .mask(alignment: .leading) {
          GeometryReader { room in
            Rectangle().frame(width: came || calm ? room.size.width + 20 : 0).padding(
              .vertical, -10
            )
            .offset(x: -10)
          }
        }
    }
    .padding(16)
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(Paint.card.opacity(0.88), in: .rect(cornerRadius: 24, style: .continuous))
    .padding(.horizontal, 14)
    .onScrollVisibilityChange(threshold: 0.2) {
      if $0, !came { withAnimation(.timingCurve(0.32, 0.72, 0, 1, duration: 0.7)) { came = true } }
    }
  }
}

extension View {
  /// The colours and lines every chart has.
  fileprivate func plain() -> some View {
    chartXAxis {
      AxisMarks(values: .automatic(desiredCount: 3)) {
        AxisValueLabel().foregroundStyle(Paint.soft)
      }
    }
    .chartYAxis {
      AxisMarks(position: .leading, values: .automatic(desiredCount: 3)) {
        AxisGridLine().foregroundStyle(Paint.rule)
        AxisValueLabel().foregroundStyle(Paint.soft)
      }
    }
  }
}

private struct BoardChart: View {
  let it: Core.Numbers
  @Environment(Desk.self) private var desk
  @State private var at: (row: Int, day: Int)?

  private struct Cell { var passed = 0, failed = 0, standards = 0 }
  private var days: Int {
    let first = it.runs.map(\.t).min().map { Date(timeIntervalSince1970: Double($0)) } ?? it.until
    let n =
      Calendar.current.dateComponents(
        [.day], from: Calendar.current.startOfDay(for: first),
        to: Calendar.current.startOfDay(for: it.until)
      ).day ?? 0
    return max(7, min(it.days, n + 1))
  }
  private func day(_ i: Int, of all: Int) -> Date {
    Calendar.current.date(
      byAdding: .day, value: i - all + 1, to: Calendar.current.startOfDay(for: it.until))
      ?? it.until
  }

  var body: some View {
    let all = days
    let cells = cells(all)
    Card(
      "The board", "A row for each repository, a lamp for each day",
      tip: at.map { tip($0.row, $0.day, all, cells) }, hasKey: true
    ) {
      HStack(alignment: .top, spacing: 8) {
        VStack(alignment: .leading, spacing: 0) {
          ForEach(it.repos, id: \.self) {
            Text(short($0)).type(12.5, 620).foregroundStyle(Paint.ink).lineLimit(1)
              .frame(height: 28)
          }
        }
        .frame(maxWidth: 92, alignment: .leading).fixedSize(horizontal: true, vertical: false)
        GeometryReader { room in
          Canvas { context, size in
            let step = size.width / Double(all)
            for (r, row) in cells.enumerated() {
              let y = 14 + Double(r) * 28
              context.fill(
                Path(CGRect(x: 0, y: y - 0.5, width: size.width, height: 1)),
                with: .color(Paint.rule))
              for (d, cell) in row.enumerated() {
                let n = cell.passed + cell.failed + cell.standards
                guard n > 0 else { continue }
                let radius = min(step * 0.44, 3.2 + min(Double(n), 8) * 0.35)
                let colour =
                  cell.failed > 0 ? Paint.danger : cell.standards > 0 ? Paint.caution : Paint.clear
                let x = (Double(d) + 0.5) * step
                context.fill(
                  Path(
                    ellipseIn: CGRect(
                      x: x - radius, y: y - radius, width: radius * 2, height: radius * 2)),
                  with: .color(
                    colour.opacity(at == nil || (at?.row == r && at?.day == d) ? 1 : 0.45)))
              }
            }
          }
          .contentShape(.rect)
          .gesture(
            DragGesture(minimumDistance: 0)
              .onChanged {
                let new = (
                  row: min(max(Int($0.location.y / 28), 0), max(it.repos.count - 1, 0)),
                  day: min(max(Int($0.location.x / room.size.width * Double(all)), 0), all - 1)
                )
                if at == nil || at! != new { Feel.play(.tick, .relay) }
                at = new
              }
              .onEnded { _ in lingers { at = nil } })
        }
        .frame(height: Double(it.repos.count) * 28)
      }
      HStack {
        Text(day(0, of: all), format: .dateTime.day().month())
        Spacer()
        Text("Today")
      }
      .type(12).foregroundStyle(Paint.soft)
    }
    .accessibilityElement(children: .ignore)
    .accessibilityLabel(
      "The board. "
        + zip(it.repos, cells).map { repo, row in
          "\(short(repo)): \(row.reduce(0) { $0 + $1.passed }) passed, \(row.reduce(0) { $0 + $1.failed }) failed"
        }.joined(separator: ". "))
  }

  private func cells(_ all: Int) -> [[Cell]] {
    var out = it.repos.map { _ in Array(repeating: Cell(), count: all) }
    let today = Calendar.current.startOfDay(for: it.until)
    for run in it.runs {
      let day = Calendar.current.startOfDay(for: Date(timeIntervalSince1970: Double(run.t)))
      let back = Int((today.timeIntervalSince(day) / 86_400).rounded())
      let d = all - 1 - back
      guard out.indices.contains(run.r), (0..<all).contains(d) else { continue }
      switch run.s {
      case "passed": out[run.r][d].passed += 1
      case "failed": out[run.r][d].failed += 1
      case "standards": out[run.r][d].standards += 1
      default: break
      }
    }
    return out
  }
  private func tip(_ r: Int, _ d: Int, _ all: Int, _ cells: [[Cell]]) -> String {
    guard it.repos.indices.contains(r) else { return "" }
    let cell = cells[r][d]
    let parts = [
      cell.passed > 0 ? "\(cell.passed) passed" : nil,
      cell.failed > 0 ? "\(cell.failed) failed" : nil,
      cell.standards > 0 ? "\(cell.standards) held up" : nil,
    ].compactMap { $0 }
    return "\(short(it.repos[r])), \(day(d, of: all).formatted(.dateTime.day().month())): "
      + (parts.isEmpty ? "no run" : parts.joined(separator: ", "))
  }
}

/// What a finger was on stays for two seconds after it let go.
@MainActor private func lingers(_ ends: @escaping @MainActor () -> Void) {
  Task {
    try? await Task.sleep(for: .seconds(2))
    ends()
  }
}

private struct ScatterChart: View {
  let it: Core.Numbers
  @Environment(Desk.self) private var desk
  @State private var at: RunPoint?
  var body: some View {
    let all = it.runs.filter { $0.m == "pr" }
    let sorted = all.map(\.d).sorted()
    let most = max((sorted.isEmpty ? 1 : sorted[Int(Double(sorted.count - 1) * 0.95)]) * 1.25, 1)
    Card(
      "Every pull request’s run",
      "Minutes each took; tap one to open it. One at the top edge took longer",
      tip: at.map {
        "\(name($0)), \(Date(timeIntervalSince1970: Double($0.t)).formatted(.dateTime.day().month())): \(Measure.minutes($0.d))"
      }, hasKey: true
    ) {
      Chart(all, id: \.i) { run in
        PointMark(
          x: .value("When", Date(timeIntervalSince1970: Double(run.t))),
          y: .value("Minutes", min(run.d, most))
        )
        .foregroundStyle(Lamp(run.s).colour.opacity(at == nil || at == run ? 0.85 : 0.35))
        .symbolSize(at == run ? 110 : 52)
      }
      .chartYScale(domain: 0...most)
      .plain()
      .frame(height: 180)
      .chartOverlay { proxy in
        GeometryReader { room in
          Color.clear.contentShape(.rect)
            .onTapGesture { place in
              if let run = nearest(place, all, most, proxy, room) {
                Feel.play(.tap, .latch)
                if let repo = repo(run) { desk.go(.run(repo, run.i)) }
              }
            }
            .gesture(
              DragGesture(minimumDistance: 12)
                .onChanged {
                  let new = nearest($0.location, all, most, proxy, room)
                  if new != at { Feel.play(.tick, .relay) }
                  at = new
                }
                .onEnded { _ in lingers { at = nil } })
        }
      }
    }
  }
  private func repo(_ run: RunPoint) -> String? {
    it.repos.indices.contains(run.r) ? it.repos[run.r] : nil
  }
  private func name(_ run: RunPoint) -> String { repo(run).map(short) ?? "" }
  private func nearest(
    _ at: CGPoint, _ all: [RunPoint], _ most: Double, _ proxy: ChartProxy, _ room: GeometryProxy
  ) -> RunPoint? {
    guard let frame = proxy.plotFrame else { return nil }
    let origin = room[frame].origin
    func far(_ run: RunPoint) -> Double {
      let x = proxy.position(forX: Date(timeIntervalSince1970: Double(run.t))) ?? 0
      let y = proxy.position(forY: min(run.d, most)) ?? 0
      return hypot(x + origin.x - at.x, y + origin.y - at.y)
    }
    return all.min { far($0) < far($1) }
  }
}

private func weekName(_ date: Date, _ step: Int) -> String {
  let day = date.formatted(.dateTime.day().month())
  return step == 7 ? "Week of \(day)" : day
}

private struct EndsChart: View {
  let it: Core.Numbers
  @State private var at: Date?
  var body: some View {
    let week = at.flatMap { at in it.weeks.last { $0.start <= at } }
    Card(
      "How runs ended",
      "\(Words.count(it.weeks.reduce(0) { $0 + $1.runs }, "run")), by \(it.step == 7 ? "week" : "day")",
      tip: week.map {
        "\(weekName($0.start, it.step)): \($0.passed) passed, \($0.failed) failed, \(Int($0.standards)) held up"
      }, hasKey: true
    ) {
      Chart(it.weeks, id: \.start) { week in
        ForEach(
          [
            ("passed", Double(week.passed)), ("standards", week.standards),
            ("failed", Double(week.failed)),
          ],
          id: \.0
        ) { kind, n in
          BarMark(
            x: .value("Day", week.start, unit: it.step == 7 ? .weekOfYear : .day),
            y: .value("Runs", n)
          )
          .foregroundStyle(Lamp(kind).colour)
          .cornerRadius(2)
        }
      }
      .chartXSelection(value: $at)
      .plain()
      .frame(height: 160)
    }
    .onChange(of: week?.start) { if at != nil { Feel.play(.tick, .relay) } }
  }
}

private struct BandChart: View {
  let it: Core.Numbers
  @State private var at: Date?
  var body: some View {
    let weeks = it.weeks.filter { $0.whole != nil }
    let week = at.flatMap { at in weeks.last { $0.start <= at } }
    Card(
      "How long a run takes", "Minutes: the middle one, and up to where nine of ten stay",
      tip: week.map {
        "\(weekName($0.start, it.step)): \(Measure.minutes($0.whole ?? 0))"
          + ($0.slow.map { ", nine of ten in \(Measure.minutes($0))" } ?? "")
      }
    ) {
      if weeks.isEmpty {
        Text("No pull request’s run has ended in this time.").type(14).foregroundStyle(Paint.soft)
      } else {
        Chart(weeks, id: \.start) { week in
          AreaMark(
            x: .value("Day", week.start), yStart: .value("Middle", week.whole ?? 0),
            yEnd: .value("Nine of ten", week.slow ?? week.whole ?? 0)
          )
          .foregroundStyle(Paint.moving.opacity(0.18))
          LineMark(x: .value("Day", week.start), y: .value("Middle", week.whole ?? 0))
            .foregroundStyle(Paint.moving).lineStyle(StrokeStyle(lineWidth: 2.5, lineJoin: .round))
          if week.start == weeks.last?.start {
            PointMark(x: .value("Day", week.start), y: .value("Middle", week.whole ?? 0))
              .foregroundStyle(Paint.moving)
          }
        }
        .chartXSelection(value: $at)
        .plain()
        .frame(height: 150)
      }
    }
    .onChange(of: week?.start) { if at != nil { Feel.play(.tick, .relay) } }
  }
}

private struct TargetsChart: View {
  let it: Core.Numbers
  private static let names = [
    "At once", "Lint and unit tests", "Services, browsers, images", "Virtual machines",
  ]
  var body: some View {
    Card("Against the targets", "When each group of suites has answered on a pull request") {
      VStack(spacing: 14) {
        if it.tiers.isEmpty {
          Text("No pull request’s run has been measured yet. Its suites are, once one has ended.")
            .type(14).foregroundStyle(Paint.soft)
        }
        ForEach(it.tiers, id: \.tier) { tier in
          VStack(alignment: .leading, spacing: 6) {
            HStack {
              Text(
                Self.names.indices.contains(tier.tier)
                  ? Self.names[tier.tier] : "Group \(tier.tier)"
              )
              .type(14, 620).foregroundStyle(Paint.ink)
              Spacer()
              Text("\(Measure.minutes(tier.middle)), target \(Measure.minutes(tier.target))").type(
                14
              )
              .foregroundStyle(Paint.soft)
            }
            GeometryReader { room in
              let most = max(tier.slow, tier.target) * 1.1
              ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 5).fill(Paint.sunk)
                RoundedRectangle(cornerRadius: 5).fill(Paint.idle.opacity(0.35))
                  .frame(width: room.size.width * tier.slow / most)
                RoundedRectangle(cornerRadius: 5)
                  .fill(tier.middle <= tier.target ? Paint.clear : Paint.danger)
                  .frame(width: room.size.width * tier.middle / most)
                Capsule().fill(Paint.ink).frame(width: 2.5, height: 21)
                  .offset(x: room.size.width * tier.target / most)
              }
            }
            .frame(height: 13)
          }
          .accessibilityElement(children: .combine)
        }
      }
    }
  }
}

private struct HoursChart: View {
  let it: Core.Numbers
  @State private var at: (day: Int, hour: Int)?
  private static let days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
  var body: some View {
    let cells = counts
    let most = max(cells.flatMap(\.self).max() ?? 1, 1)
    Card(
      "When runs start", "In your own time; the stronger the colour, the more",
      tip: at.map {
        "\(Self.days[$0.day]), \($0.hour):00: \(Words.count(cells[$0.day][$0.hour], "run"))"
      }
    ) {
      HStack(spacing: 6) {
        VStack(alignment: .leading, spacing: 0) {
          ForEach(Self.days, id: \.self) {
            Text($0).type(12).foregroundStyle(Paint.soft).frame(height: 17)
          }
        }
        .fixedSize()
        GeometryReader { room in
          Canvas { context, size in
            let step = size.width / 24
            for d in 0..<7 {
              for h in 0..<24 {
                let n = Double(cells[d][h]) / Double(most)
                context.fill(
                  Path(
                    roundedRect: CGRect(
                      x: Double(h) * step, y: Double(d) * 17 + 1, width: step - 1.8, height: 14.5),
                    cornerRadius: 3),
                  with: .color(Paint.moving.opacity(0.07 + 0.9 * n)))
              }
            }
          }
          .contentShape(.rect)
          .gesture(
            DragGesture(minimumDistance: 0)
              .onChanged {
                let new = (
                  day: min(max(Int($0.location.y / 17), 0), 6),
                  hour: min(max(Int($0.location.x / room.size.width * 24), 0), 23)
                )
                if at == nil || at! != new { Feel.play(.tick, .relay) }
                at = new
              }
              .onEnded { _ in lingers { at = nil } })
        }
        .frame(height: 119)
      }
      HStack {
        ForEach([0, 6, 12, 18], id: \.self) {
          Text("\($0):00").frame(maxWidth: .infinity, alignment: .leading)
        }
      }
      .type(12).foregroundStyle(Paint.soft).padding(.leading, 30)
    }
    .accessibilityElement(children: .combine)
  }
  private var counts: [[Int]] {
    var out = Array(repeating: Array(repeating: 0, count: 24), count: 7)
    for run in it.runs {
      let parts = Calendar.current.dateComponents(
        [.weekday, .hour], from: Date(timeIntervalSince1970: Double(run.t)))
      guard let weekday = parts.weekday, let hour = parts.hour else { continue }
      out[(weekday + 5) % 7][hour] += 1
    }
    return out
  }
}

private struct BarsChart: View {
  let title: String
  let says: String
  let list: [Named]
  let none: String
  let words: (Double) -> String
  @Environment(Desk.self) private var desk
  var body: some View {
    let most = max(list.map(\.value).max() ?? 1, 1e-9)
    Card(title, says) {
      if list.isEmpty {
        Text(none).type(14).foregroundStyle(Paint.soft)
      } else {
        VStack(spacing: 11) {
          ForEach(Array(list.enumerated()), id: \.offset) { _, one in
            VStack(alignment: .leading, spacing: 5) {
              HStack {
                Text(one.repo.map { "\(short($0)), \(one.name)" } ?? one.name).foregroundStyle(
                  Paint.ink)
                Spacer()
                Text(words(one.value)).foregroundStyle(Paint.soft).monospacedDigit()
              }
              .type(14)
              GeometryReader { room in
                Capsule().fill(Paint.moving)
                  .frame(width: max(4, room.size.width * one.value / most))
              }
              .frame(height: 8)
            }
            .contentShape(.rect)
            .onTapGesture { if let repo = one.repo { desk.go(.repo(repo)) } }
            .accessibilityElement(children: .combine)
          }
        }
      }
    }
  }
}

private struct AmountChart: View {
  let it: Core.Numbers
  let title: String
  let says: String
  let value: (Week) -> Double
  @State private var at: Date?
  var body: some View {
    let weeks = Array(it.weeks.drop { value($0) == 0 })
    let week = at.flatMap { at in weeks.last { $0.start <= at } }
    Card(
      title, says,
      tip: week.map { "\(weekName($0.start, it.step)): \(Say.count(Int(value($0).rounded())))" }
    ) {
      Chart(weeks, id: \.start) { week in
        BarMark(
          x: .value("Day", week.start, unit: it.step == 7 ? .weekOfYear : .day),
          y: .value("How much", value(week))
        )
        .foregroundStyle(Paint.moving).cornerRadius(4)
      }
      .chartXSelection(value: $at)
      .plain()
      .frame(height: 130)
    }
    .onChange(of: week?.start) { if at != nil { Feel.play(.tick, .relay) } }
  }
}

// MARK: The same in numbers

private struct NumbersTable: View {
  let it: Core.Numbers
  var body: some View {
    Box {
      ScrollView(.horizontal) {
        Grid(alignment: .trailing, horizontalSpacing: 20, verticalSpacing: 0) {
          GridRow {
            Text(it.step == 7 ? "Week of" : "Day").gridColumnAlignment(.leading)
            ForEach(Measure.all) { Text($0.name) }
            Text("Machine minutes")
            Text("Checks on main")
          }
          .type(13, 640).foregroundStyle(Paint.soft).padding(.vertical, 10)
          ForEach(it.weeks.reversed(), id: \.start) { week in
            Divider().overlay(Paint.rule)
            GridRow {
              Text(week.start, format: .dateTime.day().month())
              ForEach(Measure.all) { one in Text(one.value(week).map(one.words) ?? "none") }
              Text(Say.count(Int(week.minutes.rounded())))
              Text(week.checks.map { Say.count(Int($0)) } ?? "none")
            }
            .type(14).foregroundStyle(Paint.ink).padding(.vertical, 9)
          }
        }
        .monospacedDigit()
        .padding(.horizontal, 16)
      }
      .scrollIndicators(.hidden)
    }
  }
}
