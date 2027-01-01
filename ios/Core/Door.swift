import Foundation
import Wire

/// *Connect*: whether an address is a dashboard's, and whether it knows the token. What is wrong is said in a sentence
/// for under the field. Nothing is kept until `Dashboard.enter`.
public struct Door: Sendable {
  public struct Found: Sendable, Equatable {
    public let address: Address
    public let instance: ServerInstance
  }
  /// Why it does not go on, as it is shown.
  public struct No: Error, Equatable, Sendable {
    public let words: String
    /// It is the token's field that it stands under.
    public var isToken = false
  }

  private let transport: any Transport
  private let limits: Connection.Limits

  public init(transport: any Transport = Network(), within limit: Duration = .seconds(10)) {
    self.transport = transport
    var limits = Connection.Limits()
    limits.read = limit
    self.limits = limits
  }

  /// As the address' field is left. The token is not sent, so a wrong address never sees it.
  public func look(at typed: String) async throws(No) -> Found {
    let address: Address
    do throws(Address.Wrong) { address = try Address(typed: typed) } catch {
      throw No(words: error == .notSafe ? "It has to begin with https." : "That is no address.")
    }
    let bare = Connection(address: address, token: nil, transport: transport, limits: limits)
    do throws(NotThisOne) {
      _ = try await bare.instance(of: "standards")
    } catch {
      switch error {
      case .another, .nothing: throw No(words: "This is something else’s address.")
      case .gate:
        throw No(words: "Something in front of it answers instead. Leave /api open there.")
      case .tooNew: throw No(words: "This dashboard is newer than the app. Update the app.")
      case .notSetUp:
        throw No(words: "This dashboard has no passcode yet. Open it in a browser first.")
      case .trouble(.noSignal): throw No(words: "There is no signal.")
      case .trouble: throw No(words: "Nothing answers there.")
      }
    }
    do throws(Trouble) {
      return Found(
        address: address, instance: try await bare.read("instance", as: ServerInstance.self))
    } catch {
      throw No(words: error == .noSignal ? "There is no signal." : "Nothing answers there.")
    }
  }

  /// As the token is typed or pasted: what is wrong with it already, or nil.
  public static func wrong(token typed: String) -> String? {
    let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    if text.isEmpty || "st_".hasPrefix(text) || "bearer ".hasPrefix(text.lowercased()) {
      return nil
    }
    return Account.token(typed: text, begins: "st_") == nil ? beginning : nil
  }
  private static let beginning = "A token of standards begins with st_."

  /// *Connect*. What comes back goes to `Dashboard.enter`.
  public func ask(_ found: Found, token typed: String) async throws(No) -> Account {
    guard let token = Account.token(typed: typed, begins: "st_") else {
      throw No(words: Self.beginning, isToken: true)
    }
    let one = Connection(address: found.address, token: token, transport: transport, limits: limits)
    do throws(Trouble) {
      _ = try await one.read("home", etag: nil)
    } catch {
      switch error {
      case .signedOut: throw No(words: "That token opens nothing here.", isToken: true)
      case .noSignal: throw No(words: "There is no signal.")
      case .gate:
        throw No(words: "Something in front of it answers instead. Leave /api open there.")
      // It knows the token, and GitHub is another matter: Home says what is missing.
      case .refused: break
      default: throw No(words: "Nothing answers there.")
      }
    }
    return Account(address: found.address, token: token)
  }
}
