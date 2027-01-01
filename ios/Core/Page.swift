import Foundation
import Observation
import Wire

/// One answer of the dashboard, for whoever shows it: what was kept of it at once, then what is, and again whenever the
/// live line names it, for as long as somebody holds it.
///
///     let page = dashboard.page(.pull("alex/harbor", 41))
///     .onAppear { page.hold() }.onDisappear { page.letGo() }
@MainActor @Observable
public final class Page<Answer: Decodable & Sendable> {
  @ObservationIgnored public let ask: Ask<Answer>

  public private(set) var value: Answer?
  /// When the server last said that it is so.
  public private(set) var at: Date?
  /// An answer is on its way.
  public private(set) var isReading = false
  /// 404: it is not here any more.
  public private(set) var isGone = false
  /// Why the last read gave nothing, as a sentence. What was read before stays in `value`.
  public private(set) var wrong: String?
  /// The server's word for it: `no_github`.
  public private(set) var code: String?

  @ObservationIgnored private weak var board: Dashboard?
  @ObservationIgnored private var etag: String?
  @ObservationIgnored private var holds = 0
  @ObservationIgnored fileprivate var isStale = true
  @ObservationIgnored private var hasLooked = false
  /// Counts what was put here by hand: a read that began before it knows less.
  @ObservationIgnored private var turn = 0
  @ObservationIgnored private var again = false
  @ObservationIgnored fileprivate var task: Task<Void, Never>?
  @ObservationIgnored var used = ContinuousClock.now

  init(_ ask: Ask<Answer>, of board: Dashboard) {
    self.ask = ask
    self.board = board
  }

  public var isHeld: Bool { holds > 0 }
  /// It is shown. As many `letGo` as `hold`.
  public func hold() {
    holds += 1
    used = .now
    if holds == 1, isStale || board?.isLive != true { begin() }
  }
  public func letGo() {
    holds = max(holds - 1, 0)
    used = .now
  }

  /// Asks now, and comes back with the answer, or without one. Whoever asks while it is asked gets a newer one.
  public func read() async {
    begin()
    while let task { await task.value }
  }

  /// The answer to what was pressed is how it is now.
  public func put(_ new: Answer) {
    turn += 1
    value = new
    at = Date()
    etag = nil
    (wrong, code, isGone) = (nil, nil, false)
    if task != nil { again = true }
  }

  fileprivate func begin() {
    guard task == nil else {
      again = true
      return
    }
    guard board?.connection != nil else { return }
    isReading = true
    task = Task { [weak self] in
      repeat {
        self?.again = false
        await self?.readOnce()
      } while self?.again == true && !Task.isCancelled
      self?.isReading = false
      self?.task = nil
    }
  }

  private func readOnce() async {
    guard let board, let connection = board.connection else { return }
    let life = board.life
    isStale = false
    if !hasLooked {
      hasLooked = true
      if ask.isKept, value == nil, let kept = await board.last.last(ask.key) {
        let it = await understood(kept.body, as: Answer.self)
        guard board.life == life else { return }
        if let it, value == nil {
          value = it
          at = kept.at
          etag = kept.etag
        }
      }
    }
    let turn = turn
    var limits = connection.limits
    if let more = ask.limit { limits.read = max(more, limits.read) }
    let one = Connection(
      address: connection.address, token: connection.token, transport: connection.transport,
      limits: limits)
    do throws(Trouble) {
      let came = try await one.read(ask.path, ask.query, etag: value == nil ? nil : etag)
      guard board.life == life else { return }
      let now = Date()
      guard let came else {
        if turn == self.turn { finds(now) }
        if ask.isKept, let kept = await board.last.last(ask.key), board.life == life {
          await board.last.keep(kept.body, etag: kept.etag, for: ask.key, at: now)
        }
        board.answered()
        return
      }
      guard let it = await understood(came.body, as: Answer.self) else { throw .notUnderstood }
      guard board.life == life else { return }
      guard turn == self.turn else {
        again = true
        return
      }
      value = it
      etag = came.etag
      finds(now)
      if ask.isKept, came.body.count < 1_000_000 {
        await board.last.keep(came.body, etag: came.etag, for: ask.key, at: now)
      }
      board.answered()
    } catch {
      guard board.life == life else { return }
      isStale = true
      fails(error)
      board.failed(error)
    }
  }

  private func finds(_ now: Date) {
    at = now
    if wrong != nil { wrong = nil }
    if code != nil { code = nil }
    if isGone { isGone = false }
  }

  private func fails(_ why: Trouble) {
    code = nil
    switch why {
    case .refused(let no) where no.status == 404:
      isGone = true
      value = nil
      etag = nil
      wrong = Say.sentence(no.message)
    case .refused(let no), .wait(_, let no):
      code = no.code
      wrong = no.message.isEmpty ? "No answer came." : Say.sentence(no.message)
    case .noSignal: wrong = "There is no signal."
    case .signedOut: wrong = nil
    case .notUnderstood where value == nil:
      wrong = "The answer is not one this app understands."
    default: wrong = "No answer came."
    }
  }
}

/// What the dashboard does with a page whatever it holds.
@MainActor protocol AnyPage: AnyObject {
  var isHeld: Bool { get }
  var used: ContinuousClock.Instant { get }
  /// The live line named something: read again where it is shown, else the next time it is.
  func hears(_ names: [String])
  func read() async
  /// Comes back once nothing is on its way.
  func settled() async
}
extension Page: AnyPage {
  func settled() async {
    while task != nil, !Task.isCancelled { try? await Task.sleep(for: .milliseconds(15)) }
  }
  func hears(_ names: [String]) {
    guard ask.concerns(names) else { return }
    isStale = true
    if isHeld { begin() }
  }
}

/// A list with filters: while the next one is asked for, the one before stays, paler.
@MainActor @Observable
public final class Filtered<Answer: Decodable & Sendable> {
  public private(set) var page: Page<Answer>
  private var before: Answer?
  @ObservationIgnored private let board: Dashboard
  @ObservationIgnored private var isHeld = false

  public init(_ board: Dashboard, _ ask: Ask<Answer>) {
    self.board = board
    page = board.page(ask)
  }
  /// What to show.
  public var value: Answer? { page.value ?? (page.isGone ? nil : before) }
  /// What is shown is still of the filter before.
  public var isAsking: Bool { page.value == nil && before != nil && page.isReading }

  public func turn(to ask: Ask<Answer>) {
    guard ask != page.ask else { return }
    before = value
    let old = page
    page = board.page(ask)
    if isHeld {
      page.hold()
      old.letGo()
    }
  }
  public func hold() {
    guard !isHeld else { return }
    isHeld = true
    page.hold()
  }
  public func letGo() {
    guard isHeld else { return }
    isHeld = false
    page.letGo()
  }
}

/// *What happened* on the Mac, ten at a time. The first page is live. An older one stands still, and all of them are
/// counted from the one moment that the first page named, never from this iPhone's clock.
@MainActor @Observable
public final class MacHistory {
  public private(set) var page: Page<MacLog>
  public private(set) var repo = ""
  /// The next one is not there yet: a second press does nothing.
  public var isTurning: Bool { coming != nil }
  private var coming: Page<MacLog>?
  private var froms: [Int] = []
  @ObservationIgnored private var until: String?
  @ObservationIgnored private let board: Dashboard
  @ObservationIgnored private var isHeld = false

  public init(_ board: Dashboard) {
    self.board = board
    page = board.page(.macLog())
  }
  public var isFirst: Bool { froms.isEmpty }
  public var canGoOlder: Bool { page.value?.next != nil && !isTurning && board.canAsk }
  public var canGoNewer: Bool { !froms.isEmpty && !isTurning && board.canAsk }

  public func older() async {
    guard canGoOlder, let now = page.value, let next = now.next else { return }
    if froms.isEmpty { until = now.until }
    if await turn(to: .macLog(repo: repo, from: next, until: until)) { froms.append(next) }
  }
  public func newer() async {
    guard canGoNewer else { return }
    let before = froms.dropLast()
    if await turn(to: .macLog(repo: repo, from: before.last, until: before.isEmpty ? nil : until)) {
      froms = Array(before)
    }
  }
  public func newest() async {
    guard canGoNewer else { return }
    if await turn(to: .macLog(repo: repo)) { froms = [] }
  }
  public func only(_ repo: String) async {
    guard repo != self.repo, !isTurning else { return }
    if await turn(to: .macLog(repo: repo)) { (self.repo, froms) = (repo, []) }
  }

  private func turn(to ask: Ask<MacLog>) async -> Bool {
    let new = board.page(ask)
    coming = new
    defer { coming = nil }
    new.hold()
    await new.read()
    guard new.value != nil else {
      new.letGo()
      return false
    }
    let old = page
    page = new
    if isHeld { old.letGo() } else { new.letGo() }
    return true
  }
  public func hold() {
    guard !isHeld else { return }
    isHeld = true
    page.hold()
  }
  public func letGo() {
    guard isHeld else { return }
    isHeld = false
    page.letGo()
  }
}

/// Read away from the main thread: a list of runs is long.
@concurrent func understood<Value: Decodable & Sendable>(_ body: Data, as type: Value.Type) async
  -> Value?
{ try? JSONDecoder().decode(type, from: body) }
