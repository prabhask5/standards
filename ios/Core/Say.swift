import Foundation

/// Times as the server writes them: RFC 3339, with as many digits after the point as it likes.
public enum Moment {
  public static func read(_ text: String) -> Date? {
    let all = Array(text.utf8)
    guard all.count >= 20 else { return nil }
    func number(_ from: Int, _ count: Int) -> Int? {
      guard from + count <= all.count else { return nil }
      var sum = 0
      for one in all[from..<from + count] {
        guard (48...57).contains(one) else { return nil }
        sum = sum * 10 + Int(one - 48)
      }
      return sum
    }
    guard all[4] == 45, all[7] == 45, all[10] == 84 || all[10] == 116 || all[10] == 32,
      all[13] == 58, all[16] == 58, let year = number(0, 4), let month = number(5, 2),
      let day = number(8, 2), let hour = number(11, 2), let minute = number(14, 2),
      let second = number(17, 2), (1...12).contains(month), (1...31).contains(day), hour < 24,
      minute < 60, second <= 60
    else { return nil }
    // No time at all, as the server's language writes it.
    if year < 2 { return nil }
    var at = 19
    var part = 0.0
    if all[at] == 46 {
      at += 1
      var size = 0.1
      while at < all.count, (48...57).contains(all[at]) {
        part += Double(all[at] - 48) * size
        size /= 10
        at += 1
      }
    }
    guard at < all.count else { return nil }
    var ahead = 0
    switch all[at] {
    case 90, 122: if at + 1 != all.count { return nil }
    case 43, 45:
      guard at + 6 == all.count, all[at + 3] == 58, let hours = number(at + 1, 2),
        let minutes = number(at + 4, 2)
      else { return nil }
      ahead = (hours * 60 + minutes) * (all[at] == 43 ? 60 : -60)
    default: return nil
    }
    // Days since 1970, by the calendar that is counted from March.
    let y = month <= 2 ? year - 1 : year
    let era = y / 400
    let ofEra = y - era * 400
    let ofYear = (153 * (month + (month > 2 ? -3 : 9)) + 2) / 5 + day - 1
    let days = era * 146_097 + ofEra * 365 + ofEra / 4 - ofEra / 100 + ofYear - 719_468
    return Date(
      timeIntervalSince1970: Double(days * 86_400 + hour * 3600 + minute * 60 + second - ahead)
        + part)
  }
  public static func write(_ date: Date) -> String {
    date.formatted(Date.ISO8601FormatStyle(includingFractionalSeconds: true))
  }
}

/// Numbers and times in words, as the web app says them.
public enum Say {
  /// *just now*, *4 minutes ago*, *yesterday*, *in 3 days*. Nothing at all is *never*.
  public static func ago(_ date: Date?, now: Date = Date()) -> String {
    guard let date, date > .distantPast else { return "never" }
    let s = date.timeIntervalSince(now)
    if abs(s) < 60 { return "just now" }
    for (unit, size, most) in [
      ("minute", 60.0, 60), ("hour", 3600, 24), ("day", 86_400, 30), ("month", 86_400 * 30, 12),
    ] {
      let n = Int((s / size).rounded())
      if abs(n) < most { return relative(n, unit) }
    }
    return relative(Int((s / (86_400 * 365)).rounded()), "year")
  }
  private static func relative(_ n: Int, _ unit: String) -> String {
    switch (n, unit) {
    case (0, "day"): return "today"
    case (-1, "day"): return "yesterday"
    case (1, "day"): return "tomorrow"
    case (0, _): return "this \(unit)"
    case (-1, "month"), (-1, "year"): return "last \(unit)"
    case (1, "month"), (1, "year"): return "next \(unit)"
    default: break
    }
    let much = "\(abs(n)) \(unit)\(abs(n) == 1 ? "" : "s")"
    return n < 0 ? much + " ago" : "in " + much
  }
  /// How long something took: *340 ms*, *8.2 s*, *14 min*, *1.6 h*.
  public static func lasted(_ seconds: Double) -> String {
    if seconds < 1 { return "\(Int((max(seconds, 0) * 1000).rounded())) ms" }
    if seconds < 90 {
      return (seconds < 10 ? tenth(seconds) : "\(Int(seconds.rounded()))") + " s"
    }
    let m = (seconds / 60).rounded()
    return m < 90 ? "\(Int(m)) min" : tenth(m / 60) + " h"
  }
  /// What is left of a wait: *0:30*, *1:02:00*.
  public static func clock(_ seconds: Double) -> String {
    let s = max(Int(seconds.rounded(.up)), 0)
    func two(_ n: Int) -> String { n < 10 ? "0\(n)" : "\(n)" }
    return s < 3600
      ? "\(s / 60):\(two(s % 60))" : "\(s / 3600):\(two(s / 60 % 60)):\(two(s % 60))"
  }
  /// *1,204*.
  public static func count(_ n: Int) -> String {
    var digits = Array(String(abs(n)))
    var at = digits.count - 3
    while at > 0 {
      digits.insert(",", at: at)
      at -= 3
    }
    return (n < 0 ? "-" : "") + String(digits)
  }
  /// *640 bytes*, *48 KB*, *9.4 GB*.
  public static func size(_ bytes: Int) -> String {
    var left = Double(max(bytes, 0))
    if left < 1000 { return "\(bytes) bytes" }
    for unit in ["KB", "MB", "GB"] {
      left /= 1000
      if left < 999.5 || unit == "GB" {
        return (left < 10 ? tenth(left) : "\(Int(left.rounded()))") + " " + unit
      }
    }
    return ""
  }
  /// *harbor* of *alex/harbor*.
  public static func short(_ repo: String) -> String {
    repo.split(separator: "/").last.map(String.init) ?? repo
  }
  static func tenth(_ n: Double) -> String {
    let tenths = Int((n * 10).rounded())
    return "\(tenths / 10).\(tenths % 10)"
  }
  /// A sentence of the server's, as one that begins.
  public static func sentence(_ text: String) -> String {
    guard let first = text.first else { return "" }
    return first.uppercased() + text.dropFirst()
  }

  /// A state, a `merge`, a verdict, in words. What it does not know it says as it came.
  public static func state(_ word: String) -> String {
    states[word] ?? sentence(word.replacingOccurrences(of: "-", with: " "))
  }
  private static let states = [
    "queued": "Waiting for a runner", "held": "Waiting for its turn",
    "standards": "Held up by standards", "none": "No CI yet", "ready": "Ready to merge",
    "failing": "CI failed", "behind": "Behind its base", "waiting": "CI is running",
    "checking": "GitHub is checking", "stopping": "Being cancelled",
    "reviewed": "Reviewed by agents", "due": "Waiting for a review",
    "review": "Waiting for a review", "finding": "A finding is open", "left": "Left as is",
    "timed-out": "Ran out of time",
  ]
  /// Why a pull request cannot be merged now, or nil where it can.
  public static func notYet(_ merge: String) -> String? {
    guard merge != "ready" else { return nil }
    return why[merge] ?? "It cannot be merged now"
  }
  private static let why = [
    "conflicts": "It conflicts with its base", "failing": "Its CI failed",
    "behind": "It is behind its base", "waiting": "Its CI is running",
    "checking": "GitHub is working out whether it can",
    "standards": "standards could not finish its CI", "draft": "It is a draft",
    "review": "No fresh agent has reviewed it as it is now",
    "finding": "A finding of its review is open",
  ]
  public static func mode(_ word: String) -> String {
    ["pr": "Pull request", "one": "One suite"][word] ?? sentence(word)
  }
}
