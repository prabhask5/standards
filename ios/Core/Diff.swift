import Foundation

/// The changes of one file as lines with their numbers.
public struct Diff: Hashable, Sendable {
  public struct Line: Hashable, Identifiable, Sendable {
    public enum Kind: Hashable, Sendable { case same, added, removed, head, note }
    public let id: Int
    public let kind: Kind
    /// Its number before and after; nil where it has none.
    public let old: Int?
    public let new: Int?
    public let text: String
  }
  public let lines: [Line]
  /// As many letters as the longest line has, for how far it goes sideways.
  public let widest: Int
  /// It begins folded.
  public var isLong: Bool { lines.count > 400 }

  @concurrent public static func read(_ file: File) async -> Diff { Diff(file.patch) }

  public init(_ patch: String) {
    var lines: [Line] = []
    var (old, new, widest) = (0, 0, 0)
    for raw in patch.split(separator: "\n", omittingEmptySubsequences: false) {
      func put(_ kind: Line.Kind, _ old: Int?, _ new: Int?, _ text: Substring) {
        let text = text.replacingOccurrences(of: "\t", with: "    ")
        widest = max(widest, text.count)
        lines.append(Line(id: lines.count, kind: kind, old: old, new: new, text: text))
      }
      switch raw.first {
      case "@" where raw.hasPrefix("@@"):
        (old, new) = Self.begins(raw)
        put(.head, nil, nil, raw)
      case "+":
        put(.added, nil, new, raw.dropFirst())
        new += 1
      case "-":
        put(.removed, old, nil, raw.dropFirst())
        old += 1
      case "\\": put(.note, nil, nil, raw.dropFirst(2))
      case nil where lines.isEmpty: break
      default:
        put(.same, old, new, raw.dropFirst())
        old += 1
        new += 1
      }
    }
    self.lines = lines
    self.widest = widest
  }
  /// `@@ -12,7 +12,9 @@`
  private static func begins(_ head: Substring) -> (Int, Int) {
    var found = [1, 1]
    for part in head.split(separator: " ").dropFirst().prefix(2) {
      guard let sign = part.first, sign == "-" || sign == "+" else { continue }
      let number = part.dropFirst().prefix { $0.isNumber }
      found[sign == "-" ? 0 : 1] = Int(number) ?? 1
    }
    return (found[0], found[1])
  }
  /// Where a line of the file as it is now stands here: a finding names one.
  public func row(ofLine number: Int) -> Int? { lines.first { $0.new == number }?.id }
}
