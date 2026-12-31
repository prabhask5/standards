import Foundation

/// Where the token is kept. In the app it is `Standards.shared`, the keychain that the app has together with its
/// widgets and its share sheet (App/Vault+Standards.swift); in a test, memory.
public protocol Vault: Sendable {
  func data(for key: String) -> Data?
  @discardableResult func set(_ data: Data?, for key: String) -> Bool
}

/// The two things an app is told: where, and with what.
public struct Account: Codable, Equatable, Sendable {
  public static let key = "account"

  public let address: Address
  public let token: String

  public init(address: Address, token: String) {
    self.address = address
    self.token = token
  }

  /// A pasted token, without the spaces and the `Bearer` that come along; nil when it cannot be one of this app's.
  public static func token(typed: String, begins prefix: String) -> String? {
    var text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    if text.lowercased().hasPrefix("bearer ") {
      text = text.dropFirst(7).trimmingCharacters(in: .whitespaces)
    }
    let fine = text.unicodeScalars.allSatisfy { $0.value > 0x20 && $0.value < 0x7F }
    return text.hasPrefix(prefix) && text.count > prefix.count && fine ? text : nil
  }

  public static func kept(in vault: some Vault) -> Account? {
    vault.data(for: key).flatMap { try? JSONDecoder().decode(Account.self, from: $0) }
  }
  @discardableResult public func keep(in vault: some Vault) -> Bool {
    guard let data = try? JSONEncoder().encode(self) else { return false }
    return vault.set(data, for: Self.key)
  }
  @discardableResult public static func forget(in vault: some Vault) -> Bool {
    vault.set(nil, for: key)
  }
}

// So that no log and no crash report has it.
extension Account: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
  public var description: String { "Account(\(address.name))" }
  public var debugDescription: String { description }
  public var customMirror: Mirror { Mirror(self, children: ["address": address.name]) }
}
