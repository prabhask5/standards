import Foundation

/// A log, as it is drawn: each line with its colours, and where the error is. Made away from the main thread, once.
public struct LogText: Hashable, Sendable {
  public enum Colour: Hashable, Sendable {
    /// The eight of a terminal; `bright` is their lighter half.
    case black, red, green, yellow, blue, magenta, cyan, white
  }
  public struct Piece: Hashable, Sendable {
    public var text: String
    public var colour: Colour?
    public var isBright = false
    public var isBold = false
    public var isFaint = false
  }
  public struct Line: Hashable, Identifiable, Sendable {
    public enum Kind: Hashable, Sendable { case plain, heading, command, error, warning }
    public let id: Int
    public let kind: Kind
    public let pieces: [Piece]
    /// When it was printed, where the log says so.
    public let at: Date?
    public var text: String { pieces.map(\.text).joined() }
  }
  public let lines: [Line]
  /// Only its end is here.
  public let isCut: Bool
  /// The line to go to: the first that GitHub calls an error, else the first that is red or says that it failed.
  public let error: Int?

  @concurrent public static func read(_ log: Log) async -> LogText {
    LogText(log.text, isCut: log.cut)
  }
  /// What a command on a machine printed.
  @concurrent public static func read(_ it: Printed) async -> LogText {
    LogText(it.text, isCut: it.lost)
  }

  public init(_ text: String, isCut: Bool = false) {
    self.isCut = isCut
    var lines: [Line] = []
    var style = Piece(text: "")
    var (said, guessed): (Int?, Int?) = (nil, nil)
    var all = text.split(omittingEmptySubsequences: false) { $0 == "\n" || $0 == "\r\n" }
    if all.last?.isEmpty == true { all.removeLast() }
    for raw in all {
      var rest = raw
      var at: Date?
      // (GitHub begins each with its moment)
      if rest.utf8.count > 20, let space = rest.firstIndex(of: " "),
        (20...36).contains(rest.utf8.distance(from: rest.startIndex, to: space)),
        rest.first?.isNumber == true, let date = Moment.read(String(rest[..<space]))
      {
        at = date
        rest = rest[rest.index(after: space)...]
      } else if rest.utf8.count >= 20, rest.utf8.count <= 36, rest.first?.isNumber == true,
        let date = Moment.read(String(rest))
      {
        at = date
        rest = ""
      }
      // What was written over, as a bar that fills does, is its last state.
      if let last = rest.lastIndex(of: "\r") {
        let after = rest[rest.index(after: last)...]
        rest = after.isEmpty ? rest[..<last] : after
        if let again = rest.lastIndex(of: "\r") { rest = rest[rest.index(after: again)...] }
      }
      var kind = Line.Kind.plain
      for (mark, its) in Self.marks where rest.hasPrefix(mark) {
        rest = rest.dropFirst(mark.count)
        kind = its
      }
      if rest == "##[endgroup]" || rest == "::endgroup::" { continue }
      let pieces = Self.pieces(rest, &style)
      let line = Line(id: lines.count, kind: kind, pieces: pieces, at: at)
      if kind == .error, said == nil { said = line.id }
      if said == nil, guessed == nil, Self.fails(line) { guessed = line.id }
      lines.append(line)
    }
    self.lines = lines
    error = said ?? guessed
  }
  private static let marks: [(String, Line.Kind)] = [
    ("##[group]", .heading), ("::group::", .heading), ("##[error]", .error), ("::error::", .error),
    ("##[warning]", .warning), ("::warning::", .warning), ("##[command]", .command),
    ("[command]", .command), ("##[section]", .heading),
  ]
  private static func fails(_ line: Line) -> Bool {
    if line.pieces.contains(where: { $0.colour == .red && $0.text.contains(where: \.isLetter) }) {
      return true
    }
    let text = line.text.drop { $0 == " " }
    return ["error", "FAIL", "Error:", "fatal:", "panic:"].contains { text.hasPrefix($0) }
  }

  /// Splits at ESC [ … m. Any other order of a terminal is left out.
  private static func pieces(_ line: Substring, _ style: inout Piece) -> [Piece] {
    guard line.utf8.contains(27) else {
      if line.isEmpty { return [] }
      var one = style
      one.text = String(line)
      return [one]
    }
    var out: [Piece] = []
    var text = ""
    let all = Array(line.unicodeScalars)
    func put() {
      guard !text.isEmpty else { return }
      var one = style
      one.text = text
      out.append(one)
      text = ""
    }
    var at = 0
    while at < all.count {
      guard all[at].value == 27 else {
        text.unicodeScalars.append(all[at])
        at += 1
        continue
      }
      at += 1
      guard at < all.count else { break }
      if all[at] == "]" {  // a title or a link: to its end
        while at < all.count, all[at].value != 7, all[at].value != 27 { at += 1 }
        if at + 1 < all.count, all[at].value == 27, all[at + 1] == "\\" { at += 1 }
        at += 1
        continue
      }
      guard all[at] == "[" else {
        at += 1
        continue
      }
      at += 1
      var numbers = ""
      while at < all.count, !(0x40...0x7E).contains(all[at].value) {
        numbers.unicodeScalars.append(all[at])
        at += 1
      }
      guard at < all.count else { break }
      if all[at] == "m" {
        put()
        turn(
          &style,
          numbers.split(omittingEmptySubsequences: false) { $0 == ";" || $0 == ":" }.map {
            Int($0) ?? 0
          })
      }
      at += 1
    }
    put()
    return out
  }
  private static let colours: [Colour] = [
    .black, .red, .green, .yellow, .blue, .magenta, .cyan, .white,
  ]
  private static func turn(_ style: inout Piece, _ codes: [Int]) {
    var at = 0
    while at < codes.count {
      let code = codes[at]
      at += 1
      switch code {
      case 0: style = Piece(text: "")
      case 1: style.isBold = true
      case 2: style.isFaint = true
      case 22: (style.isBold, style.isFaint) = (false, false)
      case 30...37: (style.colour, style.isBright) = (colours[code - 30], false)
      case 90...97: (style.colour, style.isBright) = (colours[code - 90], true)
      case 39: (style.colour, style.isBright) = (nil, false)
      case 38, 48:
        guard at < codes.count else { return }
        let isLetters = code == 38
        if codes[at] == 5, at + 1 < codes.count {
          if isLetters { (style.colour, style.isBright) = near(codes[at + 1]) }
          at += 2
        } else if codes[at] == 2, at + 3 < codes.count {
          if isLetters {
            (style.colour, style.isBright) = near(codes[at + 1], codes[at + 2], codes[at + 3])
          }
          at += 4
        } else {
          return
        }
      default: break
      }
    }
  }
  /// One of 256, as the nearest of the eight: those the app has in light and in dark.
  private static func near(_ n: Int) -> (Colour?, Bool) {
    switch n {
    case 0..<8: return (colours[n], false)
    case 8..<16: return (colours[n - 8], true)
    case 16..<232:
      let it = n - 16
      func level(_ x: Int) -> Int { x == 0 ? 0 : 55 + x * 40 }
      return near(level(it / 36), level(it / 6 % 6), level(it % 6))
    default: return (nil, false)
    }
  }
  private static func near(_ r: Int, _ g: Int, _ b: Int) -> (Colour?, Bool) {
    let most = max(r, g, b)
    guard most - min(r, g, b) > 40 else { return (nil, false) }
    let half = most * 6 / 10
    let index = (r >= half ? 1 : 0) | (g >= half ? 2 : 0) | (b >= half ? 4 : 0)
    return (colours[index], most > 200)
  }

  /// The lines that have it, whatever the size of the letters.
  public func find(_ text: String) -> [Int] {
    let text = text.trimmingCharacters(in: .whitespaces)
    guard !text.isEmpty else { return [] }
    return lines.filter { $0.text.range(of: text, options: .caseInsensitive) != nil }.map(\.id)
  }
  /// As it is shared: without colours and moments.
  public var plain: String { lines.map(\.text).joined(separator: "\n") }
}
