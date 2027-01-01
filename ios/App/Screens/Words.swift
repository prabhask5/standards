import Core
import Foundation

/// Sentences that several pages say.
enum Words {
  static func count(_ n: Int, _ one: String, _ many: String? = nil) -> String {
    "\(Say.count(n)) \(n == 1 ? one : many ?? one + "s")"
  }
  static func step(_ it: Making?) -> String {
    guard let it else { return "Being signed" }
    return it.state == "waiting" ? "Waits for its turn" : "Step \(it.step) of \(it.of)"
  }
  /// How a run stands in one word, also where GitHub's own says something else.
  static func lamp(_ run: Run) -> Lamp {
    lamp(run.state, run.stopping, run.adding, run.held, run.ours, run.isGoing)
  }
  static func lamp(_ run: Detail) -> Lamp {
    lamp(run.state, run.stopping, run.adding, run.held, run.ours, run.isGoing)
  }
  private static func lamp(
    _ state: String, _ stopping: Bool?, _ adding: Bool?, _ held: Bool?, _ ours: Bool?,
    _ goes: Bool
  ) -> Lamp {
    if stopping == true { return .stopping }
    if adding == true, goes { return .passed }
    if held == true, state == "queued" { return .held }
    return ours == true ? .standards : Lamp(state)
  }
  static func failed(_ n: Int?, _ ours: Bool?) -> String? {
    guard let n, n > 0, ours != true else { return nil }
    return "\(Say.count(n)) failed"
  }
  static func what(mode: String, pull: Int?, checks: Int?, became: String?, goes: Bool) -> String {
    if mode == "pr", let pull {
      let end = became.flatMap { $0 == "closed" || goes ? ", " + $0 : nil } ?? ""
      return "Pull request #\(pull)\(end)"
    }
    return checks != nil ? "Check of a nightly" : Say.mode(mode)
  }
  static func day(_ date: Date) -> String {
    let all = Calendar.current
    if all.isDateInToday(date) { return "Today" }
    if all.isDateInYesterday(date) { return "Yesterday" }
    return date.formatted(.dateTime.weekday(.wide).day().month(.wide))
  }
  static func date(_ date: Date) -> String { date.formatted(.dateTime.day().month(.wide)) }
  /// A day of the server's, `2027-12-12`.
  static func date(_ text: String?) -> String? {
    guard let text, !text.isEmpty else { return nil }
    let day = Moment.read(text) ?? Moment.read(text + "T12:00:00Z")
    return day.map { $0.formatted(.dateTime.day().month(.wide).year()) } ?? text
  }
  static func days(until text: String?) -> Int? {
    guard let text, let day = Moment.read(text) ?? Moment.read(text + "T12:00:00Z") else {
      return nil
    }
    return Int((day.timeIntervalSinceNow / 86_400).rounded(.up))
  }
  static func clock(_ date: Date) -> String { date.formatted(date: .omitted, time: .shortened) }
}

/// A list by its days, the newest first.
struct Day<Item: Identifiable>: Identifiable {
  let name: String
  let items: [Item]
  var id: String { name }
  static func all(_ items: [Item], _ at: (Item) -> Date) -> [Day] {
    var out: [(String, [Item])] = []
    for item in items {
      let name = Words.day(at(item))
      if out.last?.0 == name {
        out[out.count - 1].1.append(item)
      } else {
        out.append((name, [item]))
      }
    }
    return out.map { Day(name: $0.0, items: $0.1) }
  }
}
