import Foundation

public typealias Row = [String: JSON]

/// Something the owner did, that is shown at once and sent when it can be.
public struct Change: Equatable, Sendable, Identifiable {
  /// Made on the iPhone, and sent with it: sending it twice does it once.
  public let id: String
  /// The app's own word for it, by which it knows how to send it.
  public let kind: String
  /// What is sent.
  public let body: JSON
  /// What it does to the rows, only the fields it changed.
  public let touches: [Touch]
  public let at: Date

  public struct Touch: Equatable, Sendable {
    public let table: String
    public let row: String
    /// Nil: the row goes.
    public let fields: Row?

    public init(_ table: String, _ row: String, _ fields: Row?) {
      self.table = table
      self.row = row
      self.fields = fields
    }
  }

  public init(id: String, kind: String, body: JSON, touches: [Touch], at: Date) {
    self.id = id
    self.kind = kind
    self.body = body
    self.touches = touches
    self.at = at
  }
}

/// A page of what the server has, as the app read it out of the answer.
public struct Arrival: Equatable, Sendable {
  /// What `Shelf.asks()` gave before the first page was asked for.
  public let asked: Int
  /// It begins anew: whatever is not in this pull is gone.
  public let anew: Bool
  /// No page comes after it.
  public let isLast: Bool
  public let rows: [String: [String: Row]]
  public let gone: [String: [String]]
  /// Cursors and whatever else belongs to exactly this state.
  public let marks: Row

  public init(
    asked: Int, anew: Bool = false, isLast: Bool = true, rows: [String: [String: Row]] = [:],
    gone: [String: [String]] = [:], marks: Row = [:]
  ) {
    self.asked = asked
    self.anew = anew
    self.isLast = isLast
    self.rows = rows
    self.gone = gone
    self.marks = marks
  }
}

/// What an app that keeps things holds, and the rules by which it changes. No file and no clock: `Shelf` has those.
///
/// There is what the server said, and over it what was done here. The first is changed by the server's word alone, so
/// that what it refuses goes back by itself, and what it took is shown until a pull that began afterwards has it.
public struct Holding: Equatable, Sendable {
  public struct Refused: Equatable, Sendable {
    public let change: Change
    public let code: String
    public let message: String
  }
  struct Base: Equatable, Sendable {
    var rows: [String: [String: Row]] = [:]
    var marks: Row = [:]
  }
  struct Landed: Equatable, Sendable {
    let change: Change
    let step: Int
  }

  /// The server's word.
  var base = Base()
  /// A pull that begins anew, until its last page: what is shown stays meanwhile.
  var next: Base?
  /// Not sent yet, in order.
  public internal(set) var waiting: [Change] = []
  /// Taken by the server, and not come back yet.
  var landed: [Landed] = []
  /// Not taken: what the owner wrote is kept until it was looked at.
  public internal(set) var refused: [Refused] = []
  var step = 0

  public init() {}

  public var marks: Row { base.marks }

  /// The rows as they are shown.
  public func rows(_ table: String) -> [String: Row] {
    var all = base.rows[table] ?? [:]
    for change in landed.map(\.change) + waiting {
      for touch in change.touches where touch.table == table {
        all[touch.row] = touch.fields.map { (all[touch.row] ?? [:]).merging($0) { $1 } }
      }
    }
    return all
  }

  enum Entry: Equatable, Sendable {
    case whole(Holding)
    case arrived(Arrival)
    case did(Change)
    case taken(String)
    case refused(String, code: String, message: String)
    /// The owner looked at what was refused, and put it away.
    case seen(String)
  }

  /// Which tables may look different now.
  mutating func take(_ entry: Entry) -> Set<String> {
    switch entry {
    case .whole(let it):
      self = it
      return Set(it.base.rows.keys)
    case .arrived(let page): return arrive(page)
    case .did(let change):
      guard !waiting.contains(where: { $0.id == change.id }) else { return [] }
      waiting.append(change)
      return Set(change.touches.map(\.table))
    case .taken(let id):
      guard let at = waiting.firstIndex(where: { $0.id == id }) else { return [] }
      step += 1
      landed.append(Landed(change: waiting.remove(at: at), step: step))
      return []  // it looks the same
    case .refused(let id, let code, let message):
      guard let at = waiting.firstIndex(where: { $0.id == id }) else { return [] }
      let change = waiting.remove(at: at)
      refused.append(Refused(change: change, code: code, message: message))
      return Set(change.touches.map(\.table))
    case .seen(let id):
      refused.removeAll { $0.change.id == id }
      return []
    }
  }

  private mutating func arrive(_ page: Arrival) -> Set<String> {
    var touched = Set(page.rows.keys).union(page.gone.keys)
    // (The very first pull is shown page by page: there is nothing to keep in its place.)
    if page.anew, next == nil, !base.rows.isEmpty { next = Base() }
    let aside = next != nil
    var to = next ?? base
    for (table, rows) in page.rows { to.rows[table, default: [:]].merge(rows) { $1 } }
    for (table, ids) in page.gone { for id in ids { to.rows[table]?[id] = nil } }
    to.marks.merge(page.marks) { $1 }
    if aside, !page.isLast {
      next = to
      return []
    }
    if aside {
      touched.formUnion(base.rows.keys)
      next = nil
    }
    base = to
    if page.isLast {
      let there = landed.filter { $0.step <= page.asked }
      touched.formUnion(there.flatMap { $0.change.touches.map(\.table) })
      landed.removeAll { $0.step <= page.asked }
    }
    return touched
  }
}

/// Keeps a `Holding` in a file: each change is one record at its end, written before it is shown, so that whatever ends
/// the app, what was typed is there. A record that was cut off is dropped with nothing else.
public actor Shelf {
  public enum Wrong: Error, Equatable, Sendable {
    /// A newer version of the app wrote it. It was put aside and is not written over.
    case newer(putAside: URL)
  }

  static let mark = Data("shelf\u{1}".utf8)

  private let file: URL
  private var handle: FileHandle
  private var end: UInt64
  private var holding: Holding
  /// The size of the file when it was last written anew.
  private var fresh: UInt64
  private var listeners: [Int: AsyncStream<Set<String>>.Continuation] = [:]
  private var count = 0

  /// Everything that is in memory now. A value: it stays as it was while the shelf goes on.
  public var now: Holding { holding }

  public init(at file: URL) throws {
    let files = FileManager.default
    try files.createDirectory(
      at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    self.file = file
    var found = Holding()
    var good = 0
    if let data = try? Data(contentsOf: file), !data.isEmpty {
      if data.starts(with: Self.mark) {
        good = Self.mark.count
        while let (record, next) = Self.record(in: data, at: good) {
          guard let entry = JSON(parsing: record).flatMap(Holding.Entry.init(json:)) else {
            // Whole, and not to be understood: only a newer version writes that.
            throw try Self.putAside(file)
          }
          _ = found.take(entry)
          good = next
        }
      } else {
        throw try Self.putAside(file)
      }
    }
    if good == 0 {
      try Self.mark.write(to: file, options: .atomic)
      good = Self.mark.count
      Self.protect(file)
    }
    handle = try FileHandle(forUpdating: file)
    try handle.truncate(atOffset: UInt64(good))
    try handle.seekToEnd()
    holding = found
    end = UInt64(good)
    fresh = UInt64(good)
  }

  /// Before a pull: what is taken from now on may not be in it.
  public func asks() -> Int { holding.step }

  public func arrived(_ page: Arrival) throws { try keep(.arrived(page)) }
  public func did(_ change: Change) throws { try keep(.did(change)) }
  public func seen(refused id: String) throws { try keep(.seen(id)) }
  func taken(_ id: String) throws { try keep(.taken(id)) }
  func refused(_ id: String, _ no: Trouble.Refusal) throws {
    try keep(.refused(id, code: no.code, message: no.message))
  }

  /// The tables that look different, each time some do; the empty set when only the queue changed.
  public func changes() -> AsyncStream<Set<String>> {
    let (stream, tap) = AsyncStream<Set<String>>.makeStream()
    count += 1
    let mine = count
    listeners[mine] = tap
    tap.onTermination = { _ in Task { await self.leaves(mine) } }
    return stream
  }
  private func leaves(_ one: Int) { listeners[one] = nil }

  /// Signed out: nothing of it stays.
  public func clear() throws {
    let tables = Set(holding.base.rows.keys)
    holding = Holding()
    try rewrite()
    tell(tables)
  }

  // MARK: The file

  private func keep(_ entry: Holding.Entry) throws {
    let record = Self.framed(entry.json.data)
    do {
      try handle.write(contentsOf: record)
      try handle.synchronize()
    } catch {
      try? handle.truncate(atOffset: end)  // the disk is full: nothing half written stays
      try? handle.seek(toOffset: end)
      throw error
    }
    end += UInt64(record.count)
    let tables = holding.take(entry)
    if end > max(fresh * 3, 1_000_000) { try? rewrite() }
    tell(tables)
  }

  private func tell(_ tables: Set<String>) { for tap in listeners.values { tap.yield(tables) } }

  /// The file anew, with what counts alone. The old one stays until the new one is whole.
  private func rewrite() throws {
    let whole = Self.mark + Self.framed(Holding.Entry.whole(holding).json.data)
    try whole.write(to: file, options: .atomic)
    Self.protect(file)
    let new = try FileHandle(forUpdating: file)
    try new.seekToEnd()
    try? handle.close()
    handle = new
    end = UInt64(whole.count)
    fresh = end
  }

  private static func putAside(_ file: URL) throws -> Wrong {
    var to = file.appendingPathExtension("newer")
    var n = 1
    while FileManager.default.fileExists(atPath: to.path) {
      n += 1
      to = file.appendingPathExtension("newer-\(n)")
    }
    try FileManager.default.moveItem(at: file, to: to)
    return .newer(putAside: to)
  }

  /// Readable while the iPhone is locked, once it was unlocked after a start: the app syncs in the background.
  private static func protect(_ file: URL) {
    #if os(iOS)
      try? FileManager.default.setAttributes(
        [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication],
        ofItemAtPath: file.path)
    #endif
  }

  static func framed(_ body: Data) -> Data {
    var out = Data(capacity: body.count + 8)
    for number in [UInt32(body.count), sum(body)] {
      withUnsafeBytes(of: number.littleEndian) { out.append(contentsOf: $0) }
    }
    return out + body
  }

  static func record(in data: Data, at start: Int) -> (Data, Int)? {
    func number(_ at: Int) -> UInt32 {
      (0..<4).reduce(0) { $0 | UInt32(data[data.startIndex + at + $1]) << (8 * UInt32($1)) }
    }
    guard start + 8 <= data.count else { return nil }
    let size = Int(number(start))
    guard size <= data.count - start - 8 else { return nil }
    let from = data.startIndex + start + 8
    let body = data[from..<(from + size)]
    return sum(body) == number(start + 4) ? (Data(body), start + 8 + size) : nil
  }

  private static let table: [UInt32] = (0..<256).map { n in
    (0..<8).reduce(UInt32(n)) { c, _ in c & 1 == 1 ? 0xEDB8_8320 ^ (c >> 1) : c >> 1 }
  }
  /// CRC-32, as zip has it.
  static func sum(_ data: Data) -> UInt32 {
    ~data.reduce(~UInt32(0)) { table[Int(($0 ^ UInt32($1)) & 0xFF)] ^ ($0 >> 8) }
  }
}
