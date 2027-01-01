import Foundation
import Synchronization

#if canImport(Glibc)
  import Glibc
#else
  import Darwin
#endif

/// (In a type that has an `open` of its own the system's has no name.)
private func systemOpen(_ path: String, _ how: Int32, _ mode: mode_t) -> Int32 {
  open(path, how, mode)
}

public typealias Row = [String: JSON]

/// Something the owner did, that is shown at once and sent when it can be.
public struct Change: Equatable, Sendable, Identifiable {
  /// Made on the iPhone, and sent with it: sending it twice does it once.
  public let id: String
  /// The app's own word for it, by which it knows how to send it.
  public let kind: String
  /// What is sent.
  public let body: JSON
  /// What it does to the rows, only the fields it changed. Changes to one row go in their order, and wait for each
  /// other: a row this one needs and does not change (the place of a thought) is touched with no fields.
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
  /// The moment a pull began. It is good until the shelf is cleared: what belongs to who was signed in before comes
  /// too late then.
  public struct Asked: Equatable, Sendable {
    let step: Int
    let life: UUID?
  }

  /// What `Shelf.asks()` gave before the first page was asked for.
  public let asked: Asked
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
    asked: Asked, anew: Bool = false, isFirst: Bool, isLast: Bool,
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

  /// The change with this id, wherever it is by now.
  func knows(_ id: String) -> Change? {
    (waiting + landed.map(\.change) + refused.map(\.change)).first { $0.id == id }
  }

  /// The rows as they are shown.
  public func rows(_ table: String) -> [String: Row] {
    var all = base.rows[table] ?? [:]
    for change in landed.map(\.change) + waiting {
      for touch in change.touches where touch.table == table {
        if touch.fields?.isEmpty == true { continue }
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
      let there = landed.filter { $0.step <= page.asked.step }
      touched.formUnion(there.flatMap { $0.change.touches.map(\.table) })
      landed.removeAll { $0.step <= page.asked.step }
    }
    return touched
  }
}

/// A file of the shelf's that is not used and was not thrown away. It stays, and is named at every opening, until it can
/// be read or the shelf is cleared.
public struct Aside: Equatable, Sendable {
  public enum Why: String, Equatable, Sendable {
    /// A newer version of the app wrote it, and `Shelf.putAside(at:)` was asked for.
    case newer
    /// A part of it cannot be read. Everything else of it is on the shelf.
    case damaged
  }
  public let why: Why
  public let file: URL
  /// What was never sent and is in this file alone, as far as it can be read.
  public let waiting: [Change]
  /// What was not taken, and nobody looked at yet.
  public let refused: [Holding.Refused]
}

/// Keeps a `Holding` in a file: each change is one record at its end, written before it is shown, so that whatever ends
/// the app, what was typed is there. A record that was cut off at the end is dropped with nothing else: nobody was told
/// that it is kept.
///
/// **A file has one shelf.** `open` gives the one there is, wherever in the app it is asked for; another process is
/// refused. Widgets, share sheets and intents that run by themselves use `Standards.shared` or ask the server.
public actor Shelf {
  public enum Wrong: Error, Equatable, Sendable {
    /// A newer version of the app wrote the file. It is as it was, and every opening says so, until this app is newer
    /// or the owner wants to go on without it (`putAside(at:)`). `waiting` was never sent and `refused` not looked at,
    /// as far as they can be read.
    case newer(waiting: [Change], refused: [Holding.Refused])
    /// Another process has it open.
    case inUse
    /// Another change has this id already.
    case sameID(String)
    /// It is nested deeper than what is read again.
    case tooDeep
    /// The shelf was cleared since that pull began.
    case tooLate
  }

  static let mark = Data("shelf\u{1}".utf8)

  /// What lies beside the file, of now and of before. After damage the next pull has no marks to go on from, and begins
  /// anew.
  public private(set) var aside: [Aside]

  private let file: URL
  private let lock: Lock
  private var handle: FileHandle
  private var end: UInt64
  private var holding: Holding
  /// The size of the file when it was last written anew.
  private var fresh: UInt64
  /// Another one for each who is signed in.
  private var life = UUID()
  private var listeners: [Int: AsyncStream<Set<String>>.Continuation] = [:]
  private var count = 0
  private var isBroken = false
  /// It is written anew once it is this large, and three times what counts.
  private let large: Int
  /// How often it was, since it was opened.
  private(set) var timesAnew = 0
  /// Up to here it is one record, or nothing at all.
  var sizeAnew: Int { Int(fresh) }
  private struct Box {
    weak var outbox: Outbox?
  }
  private var boxes: [Box] = []

  /// Everything that is in memory now. A value: it stays as it was while the shelf goes on.
  public var now: Holding { holding }

  // MARK: One file, one shelf

  private struct Weak {
    weak var shelf: Shelf?
  }
  private static let open = Mutex<[String: Weak]>([:])

  /// The shelf of this file: the one that is open, or a new one.
  public static func open(at file: URL) throws -> Shelf { try open(at: file, large: 1_000_000) }

  static func open(at file: URL, large: Int) throws -> Shelf {
    let folder = file.deletingLastPathComponent()
    try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    let file = folder.resolvingSymlinksInPath().appendingPathComponent(file.lastPathComponent)
    return try open.withLock { all in
      if let there = all[file.path]?.shelf { return there }
      all = all.filter { $0.value.shelf != nil }
      let new = try Shelf(file, Lock(file), large)
      all[file.path] = Weak(shelf: new)
      return new
    }
  }

  /// Goes on without a file that a newer version of the app wrote: it is kept beside, named in `aside` at every opening,
  /// and what waits in it comes back as soon as it can be read.
  public static func putAside(at file: URL) throws {
    guard FileManager.default.fileExists(atPath: file.path) else { return }
    let lock = try Lock(file)
    try withExtendedLifetime(lock) {
      try FileManager.default.moveItem(at: file, to: beside(file, .newer))
    }
  }

  /// Held for as long as somebody has it; the system lets it go when the process ends, however it ends.
  private final class Lock: Sendable {
    private let descriptor: Int32

    init(_ file: URL) throws {
      let at = file.appendingPathExtension("lock").path
      descriptor = systemOpen(at, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
      guard descriptor >= 0 else { throw CocoaError(.fileWriteUnknown) }
      // (One of this process that is just going away may still have it for a moment.)
      for time in 0..<40 {
        if flock(descriptor, LOCK_EX | LOCK_NB) == 0 { return }
        if time < 39 { usleep(5000) }
      }
      // (`deinit` closes it: twice would close what somebody else has opened since)
      throw Wrong.inUse
    }
    deinit { close(descriptor) }
  }

  private init(_ file: URL, _ lock: Lock, _ large: Int) throws {
    self.file = file
    self.large = large
    self.lock = lock
    let data: Data
    do {
      data = try Data(contentsOf: file)
    } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
      data = Data()  // and only then it is a new one: what cannot be read now may be read later
    }
    let read = Read(data)
    if read.isNewer {
      throw Wrong.newer(waiting: read.holding.waiting, refused: read.holding.refused)
    }
    var found = read.holding
    var good = read.end
    if data.isEmpty {
      try Self.mark.write(to: file, options: .atomic)
      good = Self.mark.count
      Self.protect(file)
    } else if !read.isWhole {
      found.next = nil
      found.base.marks = [:]
      // Without room for a new file the old one goes on behind its damage, and is read like this again.
      good = (try? Self.replace(file, found, keeps: true)) ?? data.count
    }
    // Those a newer version wrote and this app can read by now: what waited there waits here, before what was done since.
    // (the oldest comes first in the end)
    for one in Self.around(file).reversed() where one.why == .newer {
      // it stays, and is named
      guard let data = try? Data(contentsOf: one.file), !data.isEmpty else { continue }
      let there = Read(data)
      var all = found
      all.refused.insert(
        contentsOf: there.holding.refused.filter { all.knows($0.change.id) == nil }, at: 0)
      all.waiting.insert(
        contentsOf: there.holding.waiting.filter { all.knows($0.id) == nil }, at: 0)
      guard !there.isNewer, let end = try? Self.replace(file, all) else { continue }
      (found, good) = (all, end)
      if there.isWhole {
        try? FileManager.default.removeItem(at: one.file)
      } else {
        try? FileManager.default.moveItem(at: one.file, to: Self.beside(file, .damaged))
      }
    }
    handle = try FileHandle(forUpdating: file)
    try handle.truncate(atOffset: UInt64(good))
    try handle.seekToEnd()
    holding = found
    end = UInt64(good)
    fresh = UInt64(good)
    aside = Self.around(file)
  }

  private static func syncFolder(of file: URL) {
    let folder = systemOpen(file.deletingLastPathComponent().path, O_RDONLY, 0)
    guard folder >= 0 else { return }
    fsync(folder)
    close(folder)
  }

  /// A file with what counts alone takes the place of this one at a stroke, which keeps another name where it is damaged.
  private static func replace(_ file: URL, _ holding: Holding, keeps: Bool = false) throws -> Int {
    let whole = whole(holding)
    let new = file.appendingPathExtension("new")
    do {
      try whole.write(to: new)
      protect(new)
      let written = try FileHandle(forUpdating: new)
      try written.synchronize()
      try written.close()
      if keeps, link(file.path, beside(file, .damaged).path) != 0 {
        throw CocoaError(.fileWriteUnknown)
      }
      if rename(new.path, file.path) != 0 { throw CocoaError(.fileWriteUnknown) }
    } catch {
      try? FileManager.default.removeItem(at: new)
      throw error
    }
    syncFolder(of: file)  // the new name counts before anything it stands for is removed
    return whole.count
  }

  /// Before a pull: what is taken from now on may not be in it.
  public func asks() -> Arrival.Asked { .init(step: holding.step, life: life) }

  public func arrived(_ page: Arrival) throws {
    guard page.asked.life == life else { throw Wrong.tooLate }
    try keep(.arrived(page))
  }
  /// Doing the same change twice does it once. Another one under an id that was used is refused.
  public func did(_ change: Change) throws {
    if let known = holding.knows(change.id) {
      guard known == change else { throw Wrong.sameID(change.id) }
      return
    }
    try keep(.did(change))
  }
  public func seen(refused id: String) throws { try keep(.seen(id)) }

  // MARK: Its outbox

  /// What sends what waits here. It belongs to who is signed in now: `clear()` ends it for good, and it never sees a
  /// change of whoever comes after.
  ///
  /// There is one: asked again, this gives the one that is there, with what it was made with. So `send` reads the token
  /// each time, for a new one after `signedIn()`.
  ///
  /// `most` go at once, 1 for a server that takes each by itself. `drained` is called when something was taken and
  /// nothing more can be sent now. Sending goes on while it runs, and it is called once more after it where there was
  /// more.
  public func outbox(
    most: Int, first: Duration = .seconds(1), longest: Duration = .seconds(30),
    send: @escaping Outbox.Send, drained: @escaping Outbox.Drained = { _ in }
  ) -> Outbox {
    if let there = boxes.lazy.compactMap(\.outbox).first { return there }
    let new = Outbox(self, life, most, first, longest, send, drained)
    boxes.removeAll { $0.outbox == nil }
    boxes.append(Box(outbox: new))
    return new
  }

  /// `asks()` for that life, or nil where it is over.
  func asks(in life: UUID) -> Arrival.Asked? { life == self.life ? asks() : nil }

  /// Nil where that life is over.
  func waiting(in life: UUID) -> [Change]? { life == self.life ? holding.waiting : nil }

  /// What became of a change of that life; of another life's nothing is written down.
  func settle(_ id: String, _ answer: Outbox.Answer, in life: UUID) throws {
    guard life == self.life, holding.waiting.contains(where: { $0.id == id }) else { return }
    switch answer {
    case .taken: try keep(.taken(id))
    case .refused(let no): try keep(.refused(id, code: no.code, message: no.message))
    }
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

  /// Signed out: nothing of it stays, also not what lies aside. A pull that began before comes too late, and an
  /// outbox of before ends: ask for a new one.
  public func clear() throws {
    let tables = Set(holding.base.rows.keys)
      .union((holding.waiting + holding.landed.map(\.change)).flatMap { $0.touches.map(\.table) })
    // (before the file: if the app ended in between, what waits in them would come back to whoever signs in next)
    for one in aside {
      do { try FileManager.default.removeItem(at: one.file) } catch CocoaError.fileNoSuchFile {}
      aside.removeAll { $0 == one }
    }
    Self.syncFolder(of: file)
    try rewrite(Holding())
    holding = Holding()
    life = UUID()
    for outbox in boxes.compactMap(\.outbox) { Task { await outbox.ends() } }
    boxes = []
    tell(tables)
  }

  // MARK: The file

  /// For a test: the disk is full.
  func breaks(_ now: Bool) { isBroken = now }

  private func keep(_ entry: Holding.Entry) throws {
    let json = entry.json
    // (`whole` nests it deeper)
    guard !json.isDeeper(than: JSON.deepest - 8) else { throw Wrong.tooDeep }
    let record = Self.framed(json.data)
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
    if end > max(fresh * 3, UInt64(large)), (try? rewrite(holding)) == nil {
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
    Self.syncFolder(of: file)
    try? handle.close()
    handle = new
    end = UInt64(whole.count)
    fresh = end
    timesAnew += 1
  }

  /// All that can be read of a file.
  private struct Read {
    var holding = Holding()
    /// Where the last record ends that can be read.
    var end = mark.count
    /// Nothing between them is lost. (One that is cut off at the end was being written as the app ended.)
    var isWhole = true
    /// A newer version wrote it: another number at its beginning, or something whole that is not understood.
    var isNewer = false

    init(_ data: Data) {
      guard !data.isEmpty else { return }
      if !data.starts(with: mark) {
        isWhole = false
        isNewer = data.count >= mark.count && data.starts(with: mark.dropLast())
      }
      var at = mark.count
      while at < data.count {
        if let (body, next) = Shelf.record(in: data, at: at), !body.isEmpty {
          if at != end { isWhole = false }
          if let entry = JSON(parsing: body).flatMap(Holding.Entry.init(json:)) {
            _ = holding.take(entry)
          } else {
            isNewer = true
          }
          at = next
          end = next
        } else {
          if at == end, Shelf.isComplete(in: data, at: at) { isWhole = false }
          at += 1  // the next one begins somewhere after it
        }
      }
    }
  }

  private static func beside(_ file: URL, _ why: Aside.Why) -> URL {
    var to = file.appendingPathExtension(why.rawValue)
    var n = 1
    while FileManager.default.fileExists(atPath: to.path) {
      n += 1
      to = file.appendingPathExtension("\(why.rawValue)-\(n)")
    }
    return to
  }

  /// Everything that `beside` ever named.
  private static func around(_ file: URL) -> [Aside] {
    let folder = file.deletingLastPathComponent()
    let names = (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []
    let inOrder = names.sorted { $0.compare($1, options: .numeric) == .orderedAscending }
    return inOrder.compactMap { name in
      for why in [Aside.Why.newer, .damaged]
      where name == "\(file.lastPathComponent).\(why.rawValue)"
        || name.hasPrefix("\(file.lastPathComponent).\(why.rawValue)-")
      {
        let at = folder.appendingPathComponent(name)
        // (all that could be read of a damaged one is on the shelf)
        let there = why == .newer ? Read((try? Data(contentsOf: at)) ?? Data()).holding : Holding()
        return Aside(why: why, file: at, waiting: there.waiting, refused: there.refused)
      }
      return nil
    }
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
  fileprivate static func isComplete(in data: Data, at start: Int) -> Bool {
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
