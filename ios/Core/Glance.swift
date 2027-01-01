import Foundation
import Wire

/// How things stand, small enough for the keychain that the app and its widgets share. Kept there by `Dashboard`, and
/// by a widget that asked for itself; gone with the token.
public struct Glance: Codable, Equatable, Sendable {
  public static let key = "glance"
  /// Older than this it is pale, with its age.
  public static let old: TimeInterval = 30 * 60

  public struct Line: Codable, Equatable, Identifiable, Sendable {
    public var id: String
    public var kind: String
    public var repo: String
    public var title: String
    public var text: String
    public var link: String
    /// What *Merge* merges, and nothing newer.
    public var pull: Int?
    public var commit: String?
    public var isReady: Bool
  }
  public struct Main: Codable, Equatable, Identifiable, Sendable {
    public var id: String { repo }
    public var repo: String
    public var state: String
    public var run: Int?
  }
  /// By this iPhone's clock.
  public var at: Date
  public var needs: [Line]
  public var needed: Int
  public var mains: [Main]
  public var going: Int

  public func isOld(_ now: Date = Date()) -> Bool { now.timeIntervalSince(at) > Self.old }

  public init(_ it: Home, at: Date = Date()) {
    self.at = at
    needed = it.needs.count
    needs = it.needs.prefix(8).map {
      Line(
        id: $0.id, kind: $0.kind, repo: $0.repo, title: $0.title, text: $0.text, link: $0.link,
        pull: $0.pull?.number, commit: $0.pull?.commit, isReady: $0.pull?.isReady == true)
    }
    mains = it.repos.filter(\.isWatched).prefix(12).map {
      Main(repo: $0.name, state: $0.main, run: $0.mainRun)
    }
    going = it.going.count
  }
  func looksLike(_ other: Glance) -> Bool {
    needs == other.needs && needed == other.needed && mains == other.mains && going == other.going
  }

  public static func kept(in vault: some Vault) -> Glance? {
    vault.data(for: key).flatMap { try? JSONDecoder().decode(Glance.self, from: $0) }
  }
  public func keep(in vault: some Vault) {
    if let data = try? JSONEncoder().encode(self) { vault.set(data, for: Self.key) }
  }

  private static func connection(_ vault: some Vault, _ transport: any Transport) -> (
    Account, Connection
  )? {
    guard let account = Account.kept(in: vault) else { return nil }
    var limits = Connection.Limits()
    limits.read = .seconds(8)
    limits.act = .seconds(25)
    return (
      account,
      Connection(
        address: account.address, token: account.token, transport: transport, limits: limits)
    )
  }
  /// For a widget whose time has come: how it stands now, or what is kept where no answer comes. It never forgets the
  /// server: that is the app's to do.
  public static func read(in vault: some Vault, transport: any Transport = Network()) async
    -> Glance?
  {
    let before = kept(in: vault)
    guard let (account, one) = connection(vault, transport) else { return nil }
    guard let (body, _) = try? await one.read("home", etag: nil),
      let home = await understood(body, as: Home.self)
    else { return before }
    guard Account.kept(in: vault) == account else { return nil }
    let now = Glance(home)
    now.keep(in: vault)
    return now
  }
  /// *Merge* from a widget or a notification, with the phone unlocked: that commit and no other. Nil where it is
  /// merged, else why it is not, as a sentence. It is sent once.
  public static func merge(
    repo: String, number: Int, commit: String, in vault: some Vault,
    transport: any Transport = Network()
  ) async -> String? {
    guard let (_, one) = connection(vault, transport) else { return "No dashboard is connected." }
    let body = try? JSONEncoder().encode(JSON.object(["commit": .text(commit)]))
    do throws(Trouble) {
      _ = try await one.act("POST", way("pulls", repo, "\(number)", "merge"), body: body)
      _ = await read(in: vault, transport: transport)
      return nil
    } catch {
      switch error {
      case .refused(let no), .wait(_, let no):
        return no.message.isEmpty ? "It was not merged." : Say.sentence(no.message)
      case .noSignal: return "There is no signal."
      case .signedOut: return "The token was stopped. Open the app."
      case .notAnswering: return "Your server isn’t answering."
      default: return "No answer came. Open the app to see whether it is merged."
      }
    }
  }
}
