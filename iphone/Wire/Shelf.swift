import Foundation

#if canImport(Glibc)
  import Glibc
#endif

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
  /// The first page of its pull. One before it that was cut off is forgotten then.
  public let isFirst: Bool
  /// Its pull begins anew: whatever is not in it is gone. Said of each of its pages. Its marks count from the last page
  /// on, so that one that was cut off is asked for anew.
  public let anew: Bool
  /// No page comes after it.
  public let isLast: Bool
  public let rows: [String: [String: Row]]
  public let gone: [String: [String]]
  /// Cursors and whatever else belongs to exactly this state.
  public let marks: Row

  public init(
    asked: Int, anew: Bool = false, isFirst: Bool = true, isLast: Bool = true,
    rows: [String: [String: Row]] = [:],
    gone: [String: [String]] = [:], marks: Row = [:]
  ) {
    self.asked = asked
    self.isFirst = isFirst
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

    mutating func take(_ page: Arrival) {
      for (table, new) in page.rows { rows[table, default: [:]].merge(new) { $1 } }
      for (table, ids) in page.gone { for id in ids { rows[table]?[id] = nil } }
    }
  }
  struct Next: Equatable, Sendable {
    var base = Base()
    let isShown: Bool
  }
  struct Landed: Equatable, Sendable {
    let change: Change
    let step: Int
  }

  /// The server's word.
  var base = Base()
  /// A pull that begins anew, until its last page. What is shown stays meanwhile, but where there was nothing: then its
  /// rows are shown as they come, and only its marks wait here.
  var next: Next?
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
    if page.isFirst { next = page.anew ? Next(isShown: base.rows.isEmpty) : nil }
    if var new = next, page.anew {
      new.base.marks.merge(page.marks) { $1 }
      if new.isShown { base.take(page) } else { new.base.take(page) }
      next = page.isLast ? nil : new
      if page.isLast {
        touched.formUnion(base.rows.keys)
        base = Base(rows: new.isShown ? base.rows : new.base.rows, marks: new.base.marks)
      } else if !new.isShown {
        return []
      }
    } else if page.anew {
      return []  // its first page never came: it is asked for anew
    } else {
      base.take(page)
      base.marks.merge(page.marks) { $1 }
    }
    if page.isLast {
      let there = landed.filter { $0.step <= page.asked }
      touched.formUnion(there.flatMap { $0.change.touches.map(\.table) })
      landed.removeAll { $0.step <= page.asked }
    }
    return touched
  }
}

/// Keeps a `Holding` in a file: each change is one record at its end, written before it is shown, so that whatever ends
/// the app, what was typed is there. A record that was cut off at the end is dropped with nothing else.
public actor Shelf {
  public enum Wrong: Error, Equatable, Sendable {
    /// A newer version of the app wrote it. It was put aside and is not written over.
    case newer(putAside: URL)
  }

  static let mark = Data("shelf\u{1}".utf8)

  /// The file as it was, where a part of it could not be read: what else was in it is here. The next pull has no marks
  /// to go on from, and begins anew.
  public nonisolated let damaged: URL?

  private let file: URL
  private var handle: FileHandle
  private var end: UInt64
  private var holding: Holding
  /// The size of the file when it was last written anew.
  private var fresh: UInt64
  private var listeners: [Int: AsyncStream<Set<String>>.Continuation] = [:]
  private var count = 0
  private var isBroken = false

  /// Everything that is in memory now. A value: it stays as it was while the shelf goes on.
  public var now: Holding { holding }

  public init(at file: URL) throws {
    let files = FileManager.default
    try files.createDirectory(
      at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    self.file = file
    var found = Holding()
    var good = 0
    var copy: URL?
    let data: Data
    do {
      data = try Data(contentsOf: file)
    } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
      data = Data()  // and only then it is a new one: what cannot be read now may be read later
    }
    if !data.isEmpty {
      guard data.starts(with: Self.mark) else { throw try Self.putAside(file) }
      let (entries, end, isWhole) =
        try Self.entries(in: data) ?? { throw try Self.putAside(file) }()
      for entry in entries { _ = found.take(entry) }
      good = end
      if !isWhole {
        let to = Self.beside(file, "damaged")
        try files.copyItem(at: file, to: to)
        copy = to
        found.next = nil
        found.base.marks = [:]
        try Self.whole(found).write(to: file, options: .atomic)
        good = try Data(contentsOf: file).count
      }
    }
    damaged = copy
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
    try rewrite(Holding())
    holding = Holding()
    tell(tables)
  }

  // MARK: The file

  /// For a test: the disk is full.
  func breaks(_ now: Bool) { isBroken = now }

  private func keep(_ entry: Holding.Entry) throws {
    let record = Self.framed(entry.json.data)
    if isBroken { throw CocoaError(.fileWriteOutOfSpace) }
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
    if end > max(fresh * 3, 1_000_000), (try? rewrite(holding)) == nil {
      fresh = end  // no room for a second one now: the file goes on as it is
    }
    tell(tables)
  }

  private func tell(_ tables: Set<String>) { for tap in listeners.values { tap.yield(tables) } }

  private static func whole(_ holding: Holding) -> Data {
    mark + framed(Holding.Entry.whole(holding).json.data)
  }

  /// The file anew, with what counts alone. The new one is whole and open before it takes the place of the old one: a
  /// handle of a file that is gone would take every change and keep none.
  private func rewrite(_ holding: Holding) throws {
    let whole = Self.whole(holding)
    let beside = file.appendingPathExtension("new")
    let new: FileHandle
    do {
      try whole.write(to: beside)
      Self.protect(beside)
      new = try FileHandle(forUpdating: beside)
      try new.seekToEnd()
      try new.synchronize()
      guard rename(beside.path, file.path) == 0 else { throw CocoaError(.fileWriteUnknown) }
    } catch {
      try? FileManager.default.removeItem(at: beside)
      throw error
    }
    try? handle.close()
    handle = new
    end = UInt64(whole.count)
    fresh = end
  }

  /// Every record there is, where the last one ends, and whether nothing between them was lost. One that is cut off at
  /// the end was being written as the app ended. Nil: only a newer version writes what is whole and not understood.
  private static func entries(in data: Data) throws -> ([Holding.Entry], Int, Bool)? {
    var (out, at, end, isWhole) = ([Holding.Entry](), mark.count, mark.count, true)
    while at < data.count {
      if let (body, next) = record(in: data, at: at), !body.isEmpty {
        guard let entry = JSON(parsing: body).flatMap(Holding.Entry.init(json:)) else { return nil }
        if at != end { isWhole = false }
        out.append(entry)
        at = next
        end = next
      } else {
        if at == end, isComplete(in: data, at: at) { isWhole = false }
        at += 1  // the next one begins somewhere after it
      }
    }
    return (out, end, isWhole)
  }

  private static func beside(_ file: URL, _ word: String) -> URL {
    var to = file.appendingPathExtension(word)
    var n = 1
    while FileManager.default.fileExists(atPath: to.path) {
      n += 1
      to = file.appendingPathExtension("\(word)-\(n)")
    }
    return to
  }

  private static func putAside(_ file: URL) throws -> Wrong {
    let to = beside(file, "newer")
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

  private static func number(in data: Data, at: Int) -> UInt32 {
    (0..<4).reduce(0) { $0 | UInt32(data[data.startIndex + at + $1]) << (8 * UInt32($1)) }
  }
  /// As many bytes as it says are there, whatever they are.
  private static func isComplete(in data: Data, at start: Int) -> Bool {
    start + 8 <= data.count && Int(number(in: data, at: start)) <= data.count - start - 8
  }
  static func record(in data: Data, at start: Int) -> (Data, Int)? {
    guard isComplete(in: data, at: start) else { return nil }
    let size = Int(number(in: data, at: start))
    let from = data.startIndex + start + 8
    let body = data[from..<(from + size)]
    return sum(body) == number(in: data, at: start + 4) ? (Data(body), start + 8 + size) : nil
  }

  private static let table: [UInt32] = (0..<256).map { n in
    (0..<8).reduce(UInt32(n)) { c, _ in c & 1 == 1 ? 0xEDB8_8320 ^ (c >> 1) : c >> 1 }
  }
  /// CRC-32, as zip has it.
  static func sum(_ data: Data) -> UInt32 {
    ~data.reduce(~UInt32(0)) { table[Int(($0 ^ UInt32($1)) & 0xFF)] ^ ($0 >> 8) }
  }
}
