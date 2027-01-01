import Foundation
import Observation
import Wire

/// The app's side of one dashboard: what was read of it, kept current over one line, and everything that can be asked
/// of it.
@MainActor @Observable
public final class Dashboard {
  /// What the whole app shows.
  public enum Stage: Equatable, Sendable {
    /// No dashboard yet, or none any more.
    case connect
    /// Nothing is kept, and the first answer is on its way.
    case reading
    /// Nothing is kept, and there is no signal or no answer: `reach` says which.
    case nothing
    case open
  }
  /// What is worth a word out of the Dynamic Island.
  public enum News: Equatable, Sendable {
    case noSignal
    case notAnswering
    case back
    /// The token was stopped. Everything that was kept is gone, and `stage` is `connect`.
    case closedTheDoor
    /// Something new needs the owner.
    case needs(Need)
  }
  /// How long things take; shorter in a test.
  public struct Pace: Sendable {
    public var live = Live.Rules(lookWithout: .seconds(30))
    public var limits = Connection.Limits()
    public var write = Duration.seconds(5)
    /// Names that come within this are read once.
    public var gather = Duration.milliseconds(50)
    /// What was pressed is shown as done once its pages were read again, or after this.
    public var settle = Duration.seconds(6)
    public init() {}
  }
  /// So many answers are kept.
  static let most = 60

  public private(set) var stage = Stage.connect
  public private(set) var address: Address?
  public private(set) var instance: ServerInstance?
  public private(set) var reach = Reach.State.unknown
  /// The live line is open.
  public private(set) var isLive = false
  /// When the server said anything last.
  public private(set) var lastWord: Date?
  /// Since when what is shown is old.
  public private(set) var oldSince: Date?

  /// What is shown may not be how it is: everything paler.
  public var isOld: Bool { reach == .noSignal || reach == .notAnswering }
  /// The server can be asked for something now. Else `whyNot` says why, for under what was pressed.
  public var canAsk: Bool { stage == .open && !isOld }
  public var whyNot: String? {
    switch reach {
    case .noSignal: "There is no signal"
    case .notAnswering: "Your server isn’t answering"
    default: nil
    }
  }

  @ObservationIgnored public var onNews: (@MainActor (News) -> Void)?
  /// The token is gone: the app forgets whatever else it kept of this server.
  @ObservationIgnored public var onForget: (@MainActor () -> Void)?
  /// What the widgets show is another: they are to be drawn again.
  @ObservationIgnored public var onGlance: (@MainActor () -> Void)?
  /// What the live line named, for what glows and for an activity that is followed.
  @ObservationIgnored public var onChange: (@MainActor ([String]) -> Void)?

  @ObservationIgnored let transport: any Transport
  @ObservationIgnored let vault: any Vault
  @ObservationIgnored let pace: Pace
  @ObservationIgnored let last: LastState
  @ObservationIgnored private let folder: URL
  @ObservationIgnored private let presses = Presses()
  /// What was pressed and is not over, by key.
  private var mine: Set<String> = []

  @ObservationIgnored private(set) var connection: Connection?
  /// Another number once the server is another, or none: whatever was asked before is nobody's.
  @ObservationIgnored private(set) var life = 0
  @ObservationIgnored private var live: Live?
  @ObservationIgnored private var listening: Task<Void, Never>?
  @ObservationIgnored private var reached = Reach()
  @ObservationIgnored private var hasSignal = true
  @ObservationIgnored private var pages: [String: any AnyPage] = [:]
  @ObservationIgnored private var gathered: Set<String> = []
  @ObservationIgnored private var gathering: Task<Void, Never>?
  @ObservationIgnored private var needed: Set<String>?
  @ObservationIgnored private var glanced: Glance?

  /// `folder` is the app's own and in no backup; `vault` is what the app and its widgets share.
  public init(
    transport: any Transport = Network(), vault: any Vault, folder: URL, pace: Pace = Pace()
  ) {
    self.transport = transport
    self.vault = vault
    self.pace = pace
    self.folder = folder
    last = LastState(in: folder, every: pace.write)
  }

  // MARK: Begin and end

  /// At the start of the app: with the server that is kept, and what was read of it.
  public func start() async {
    guard connection == nil, let account = Account.kept(in: vault) else { return }
    Self.tidy(folder)
    await begin(account)
  }
  /// A server that `Door` let the app in to. False when the phone could not keep it.
  public func enter(_ account: Account, _ it: ServerInstance) async -> Bool {
    guard account.keep(in: vault) else { return false }
    clear()
    await last.forgetAll()
    instance = it
    await begin(account)
    return true
  }

  private func begin(_ account: Account) async {
    life += 1
    let mine = life
    let one = Connection(
      address: account.address, token: account.token, transport: transport, limits: pace.limits)
    connection = one
    address = account.address
    stage = .reading
    reached = Reach()
    if let kept = await last.last("home"), let it = await understood(kept.body, as: Home.self),
      life == mine
    {
      needed = Set(it.needs.map(\.id))
      oldSince = kept.at
      stage = .open
    }
    guard life == mine else { return }
    // These two are in the bar on every page.
    page(.home).hold()
    page(.pulls).hold()
    page(.instance).hold()
    listen(one)
    if !hasSignal { heard(reached.signal(false, now: Date())) }
  }

  /// *Disconnect this iPhone*, and what a stopped token does: nothing of this server stays on the phone. The token
  /// itself goes on until it is stopped (`Deed.signOut`).
  public func forget() {
    Account.forget(in: vault)
    life += 1
    let line = live
    live = nil
    listening?.cancel()
    connection = nil
    address = nil
    stage = .connect
    clear()
    Task { [last] in
      await line?.stop()
      await last.forgetAll()
    }
    onForget?()
  }
  private func clear() {
    pages = [:]
    gathering?.cancel()
    gathering = nil
    gathered = []
    needed = nil
    glanced = nil
    instance = nil
    isLive = false
    lastWord = nil
    oldSince = nil
    reach = .unknown
    vault.set(nil, for: Glance.key)
  }
  private func closed() {
    guard connection != nil else { return }
    forget()
    onNews?(.closedTheDoor)
  }

  /// The newest sixty answers stay on the phone.
  private static func tidy(_ folder: URL) {
    let files = FileManager.default
    guard
      let all = try? files.contentsOfDirectory(
        at: folder, includingPropertiesForKeys: [.contentModificationDateKey])
    else { return }
    let dated = all.map {
      (
        $0,
        (try? $0.resourceValues(forKeys: [.contentModificationDateKey]))?
          .contentModificationDate ?? .distantPast
      )
    }
    for (old, _) in dated.sorted(by: { $0.1 > $1.1 }).dropFirst(most) {
      try? files.removeItem(at: old)
    }
  }

  // MARK: What iOS says

  /// The app is in front, or is not any more. Out of sight the line is let go after 30 seconds.
  public func sight(_ inFront: Bool) {
    Task { [live, last] in
      await live?.sight(inFront)
      if !inFront { await last.write() }
    }
  }
  /// The phone has signal, or has none (`Signal` says it).
  public func signal(_ has: Bool) {
    hasSignal = has
    guard connection != nil else { return }
    heard(reached.signal(has, now: Date()))
    if has { tryNow() }
  }
  /// *Try now*.
  public func tryNow() {
    Task { [live] in await live?.now() }
    readShown()
  }

  // MARK: The line

  private func listen(_ one: Connection) {
    let line = Live(one, rules: pace.live)
    live = line
    let mine = life
    listening = Task { [weak self] in
      for await word in await line.words() {
        guard let self, self.life == mine else { return }
        self.hears(word)
      }
    }
  }
  private struct Told: Decodable { let names: [String] }

  private func hears(_ word: Live.Word) {
    let news = reached.heard(word, now: Date())
    switch word {
    case .ready(let data):
      isLive = true
      lastWord = Date()
      let version = JSON(reading: data)?["version"]?.text
      if let version, let had = instance?.version, had != version {
        Task { await page(.instance).read() }
      }
      heard(news)
      readShown()
    case .change(let data):
      lastWord = Date()
      guard let told = try? JSONDecoder().decode(Told.self, from: data) else { return }
      gather(told.names)
    case .lost, .resting:
      isLive = false
      heard(news)
    case .signedOut: closed()
    case .look: if !isLive { readShown() }
    case .connecting, .other: break
    }
  }
  private func heard(_ news: Reach.News?) {
    if reach != reached.state { reach = reached.state }
    oldSince = isOld ? oldSince ?? lastWord ?? page(.home).at : nil
    switch news {
    case .noSignal:
      if stage == .reading { stage = .nothing }
      onNews?(.noSignal)
    case .notAnswering:
      if stage == .reading { stage = .nothing }
      onNews?(.notAnswering)
    case .back: onNews?(.back)
    case .signedOut: closed()
    case nil: break
    }
  }

  private func gather(_ names: [String]) {
    gathered.formUnion(names)
    guard gathering == nil else { return }
    gathering = Task {
      try? await Task.sleep(for: pace.gather)
      guard !Task.isCancelled else { return }
      let names = gathered.sorted()
      gathered = []
      gathering = nil
      for page in pages.values { page.hears(names) }
      onChange?(names)
    }
  }
  private func readShown() { for page in pages.values { page.hears(["all"]) } }

  // MARK: Pages

  /// The same object for the same ask.
  public func page<Answer>(_ ask: Ask<Answer>) -> Page<Answer> {
    if let it = pages[ask.key] as? Page<Answer> { return it }
    if pages.count >= Self.most {
      let old = pages.filter { !$0.value.isHeld }.min { $0.value.used < $1.value.used }
      if let old { pages[old.key] = nil }
    }
    let new = Page(ask, of: self)
    pages[ask.key] = new
    return new
  }

  /// A page was read. What is in front of everything follows from Home.
  func answered() {
    lastWord = Date()
    if let it = page(.instance).value, it != instance { instance = it }
    guard let home = page(.home).value else { return }
    if stage != .open { stage = .open }
    let needs = Set(home.needs.map(\.id))
    if let needed, needed != needs {
      for one in home.needs where !needed.contains(one.id) { onNews?(.needs(one)) }
    }
    needed = needs
    glance(home)
  }
  func failed(_ why: Trouble) {
    switch why {
    case .signedOut: closed()
    case .refused:  // it is there, and says why
      if stage != .open, page(.home).code != nil { stage = .open }
    case .noSignal:
      heard(reached.signal(false, now: Date()))
      if hasSignal { Task { [live] in await live?.now() } }
    default: if stage == .reading, page(.home).wrong != nil { stage = .nothing }
    }
  }

  private func glance(_ home: Home) {
    let new = Glance(home, at: Date())
    if let glanced, new.looksLike(glanced), new.at.timeIntervalSince(glanced.at) < 60 { return }
    let isAnother = glanced.map { !new.looksLike($0) } ?? true
    glanced = new
    new.keep(in: vault)
    if isAnother { onGlance?() }
  }

  // MARK: Presses

  /// It is at work: it takes no second press.
  public func isAtWork(_ key: String) -> Bool { mine.contains(key) }
  /// The same from 120 ms on: its word and the train.
  public func shows(_ key: String) -> Bool { presses.shows(key) }

  /// Does it once, and never sends it twice by itself. It comes back when what the app shows has what it did.
  public func press<Answer>(_ deed: Deed<Answer>) async -> Outcome<Answer> {
    guard connection != nil else { return .signedOut }
    if reach == .noSignal { return .noSignal }
    if reach == .notAnswering { return .notAnswering }
    if deed.needsPasscode {
      if instance?.proof?.contains("passcode") == false { return .older }
      if deed.passcode == nil { return .needsPasscode }
    }
    guard mine.insert(deed.key).inserted else { return .busy }
    while presses.isBusy(deed.key) { try? await Task.sleep(for: .milliseconds(20)) }
    return await withCheckedContinuation { ends in
      presses.press(deed.key) {
        let outcome = await self.send(deed)
        self.mine.remove(deed.key)
        ends.resume(returning: outcome)
      }
    }
  }

  private func send<Answer>(_ deed: Deed<Answer>) async -> Outcome<Answer> {
    guard let connection else { return .signedOut }
    let mine = life
    do throws(Trouble) {
      let data = try await connection.act(deed.method, deed.path, deed.query, body: deed.sent)
      guard life == mine else { return .signedOut }
      if deed.ends {
        forget()
        return .signedOut
      }
      guard let answer = await understood(data, as: Answer.self) else {
        await settle(deed.names)
        return .late
      }
      guard life == mine else { return .signedOut }
      deed.puts?(answer, self)
      await settle(deed.names)
      return .done(answer)
    } catch {
      guard life == mine else { return .signedOut }
      switch error {
      case .signedOut:
        closed()
        return .signedOut
      case .noSignal: return .noSignal
      case .notAnswering: return .notAnswering
      case .wait(let seconds, let no):
        if no.status == 429 { return .wait(Int(seconds.rounded(.up))) }
        return .refused(no.message.isEmpty ? "No answer came." : Say.sentence(no.message))
      case .refused(let no):
        switch no.code {
        case "needs_proof": return .needsPasscode
        case "wrong_passcode": return .wrongPasscode
        case "browser_only": return .older
        case "moved_on":
          await settle(deed.names)
          return .moved(Say.sentence(no.message))
        default:
          if no.status == 404 || no.status == 409 || no.status >= 500 { await settle(deed.names) }
          return .refused(no.message.isEmpty ? "It was not done." : Say.sentence(no.message))
        }
      case .unanswered, .gate, .notUnderstood, .notKept:
        // It may be done all the same: what is shown next is how it stands.
        await settle(deed.names)
        return .late
      }
    }
  }

  /// What is shown of it is read again, before the button is a button again.
  private func settle(_ names: [String]) async {
    guard !names.isEmpty else { return }
    let shown = pages.values.filter(\.isHeld)
    for page in pages.values { page.hears(names) }
    let reading = Task { for page in shown where !Task.isCancelled { await page.settled() } }
    let limit = Task {
      try? await Task.sleep(for: pace.settle)
      reading.cancel()
    }
    await reading.value
    limit.cancel()
  }

  // MARK: What is no page

  /// A picture, an icon, a file that was kept: whatever an answer names as `/api/v1/…`, with the token. Nothing is
  /// asked of any other server.
  public func data(at source: String) async throws(Trouble) -> Data {
    guard let connection else { throw .signedOut }
    guard let path = Self.path(source) else { throw .notUnderstood }
    let mine = life
    do throws(Trouble) {
      let it = try await connection.read(path.0, path.1, etag: nil)
      guard life == mine, let it else { throw .signedOut }
      return it.body
    } catch {
      if error == .signedOut, life == mine { closed() }
      throw error
    }
  }
  static func path(_ source: String) -> (String, [String: String])? {
    guard let parts = URLComponents(string: source), parts.host == nil, parts.scheme == nil,
      parts.percentEncodedPath.hasPrefix("/api/v1/")
    else { return nil }
    let path = String(parts.percentEncodedPath.dropFirst(8))
    guard !path.split(separator: "/").contains(where: { $0 == ".." || $0 == "." }) else {
      return nil
    }
    let query = (parts.queryItems ?? []).map { ($0.name, $0.value ?? "") }
    return (path, Dictionary(query, uniquingKeysWith: { $1 }))
  }

  /// What is asked without a button: an iPhone's address for notifications, and the test of it.
  public func ask(_ method: String, _ path: String, _ body: JSON? = nil) async throws(Trouble)
    -> JSON
  {
    guard let connection else { throw .signedOut }
    let mine = life
    let data: Data?
    do throws(Trouble) {
      data =
        method == "GET"
        ? try await connection.read(path, etag: nil)?.body
        : try await connection.act(
          method, path, body: body.flatMap { try? JSONEncoder().encode($0) })
    } catch {
      if error == .signedOut, life == mine { closed() }
      throw error
    }
    return data.flatMap(JSON.init(reading:)) ?? .null
  }
}

extension JSON {
  init?(reading data: Data) {
    guard let it = try? JSONDecoder().decode(JSON.self, from: data) else { return nil }
    self = it
  }
}
