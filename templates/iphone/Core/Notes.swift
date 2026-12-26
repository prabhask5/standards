import Foundation
import Observation

/// One thing written down.
public struct Note: Codable, Equatable, Identifiable, Sendable {
  public let id: UUID
  public let text: String
  public let written: Date

  public init(id: UUID = UUID(), text: String, written: Date = Date()) {
    self.id = id
    self.text = text
    self.written = written
  }
}

/// All of them, the newest first, in one file on the iPhone.
@Observable
public final class Notes {
  public private(set) var all: [Note]
  private let file: URL?

  /// Those of a file, which need not be there yet.
  public init(at file: URL) {
    self.file = file
    let data = try? Data(contentsOf: file)
    all = data.flatMap { try? JSONDecoder().decode([Note].self, from: $0) } ?? []
  }

  /// These, kept nowhere: for the demo and the tests.
  public init(_ all: [Note] = []) {
    self.all = all
    file = nil
  }

  /// What is left of a text without the space around it, or nil when that is nothing.
  public static func clean(_ text: String) -> String? {
    let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
    return words.isEmpty ? nil : words
  }

  /// False when there was nothing to keep.
  public func add(_ text: String, now: Date = Date()) -> Bool {
    guard let words = Self.clean(text) else { return false }
    all.insert(Note(text: words, written: now), at: 0)
    keep()
    return true
  }

  public func remove(at places: IndexSet) {
    for place in places.sorted(by: >) { all.remove(at: place) }
    keep()
  }

  private func keep() {
    guard let file, let data = try? JSONEncoder().encode(all) else { return }
    try? data.write(to: file, options: .atomic)
  }
}
