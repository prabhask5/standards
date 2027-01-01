import Foundation
import Security
import Wire

/// A small store in the keychain the parts of an app share: the sign-in, what a widget shows, what the share sheet
/// hands over. An app group would do for more, but Apple lets nobody make one without a person on its site.
public struct Shared: Vault {
  /// The most one key holds.
  public static let limit = 1_000_000
  private static let service = "standards.shared"

  init() { Self.forgetWhatWasDeleted() }

  public func data(for key: String) -> Data? {
    var found: CFTypeRef?
    let asked = Self.item(key).merging([kSecReturnData: true, kSecMatchLimit: kSecMatchLimitOne]) {
      $1
    }
    return SecItemCopyMatching(asked as CFDictionary, &found) == errSecSuccess
      ? found as? Data : nil
  }

  /// Writes it, or removes it when it is nil. False when it is too large or the keychain refused.
  @discardableResult
  public func set(_ data: Data?, for key: String) -> Bool {
    guard let data else {
      let gone = SecItemDelete(Self.item(key) as CFDictionary)
      return gone == errSecSuccess || gone == errSecItemNotFound
    }
    guard data.count <= Self.limit else { return false }
    let what: [CFString: Any] = [kSecValueData: data]
    let changed = SecItemUpdate(Self.item(key) as CFDictionary, what as CFDictionary)
    if changed != errSecItemNotFound { return changed == errSecSuccess }
    // Readable while the iPhone is locked, for widgets and pushes, and on this iPhone alone.
    let new = Self.item(key).merging(what) { $1 }
      .merging([kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { $1 }
    return SecItemAdd(new as CFDictionary, nil) == errSecSuccess
  }

  /// Without this one, Swift takes `Data` that is not optional for something to encode, over and over.
  @discardableResult
  public func set(_ data: Data, for key: String) -> Bool { set(Optional(data), for: key) }

  public func value<Value: Decodable>(_ type: Value.Type, for key: String) -> Value? {
    data(for: key).flatMap { try? JSONDecoder().decode(type, from: $0) }
  }

  @discardableResult
  public func set<Value: Encodable>(_ value: Value, for key: String) -> Bool {
    guard let data = try? JSONEncoder().encode(value) else { return false }
    return set(data, for: key)
  }

  private static func item(_ key: String) -> [CFString: Any] {
    [kSecClass: kSecClassGenericPassword, kSecAttrService: service, kSecAttrAccount: key]
  }

  /// The keychain outlives an app that is deleted. One that is installed again begins with nothing, as it does with
  /// everything else. A file says that this app was here before: after a restart iOS may wake an app before the iPhone
  /// is unlocked, and its settings then read as empty. Whether a file is there can be told at any time.
  private static func forgetWhatWasDeleted() {
    guard Bundle.main.bundleURL.pathExtension == "app" else { return }
    let known = URL.applicationSupportDirectory.appending(path: "standards.shared.known")
    FirstStart.only(unless: known, wasHere: wasHereBeforeTheFile) {
      SecItemDelete(
        [kSecClass: kSecClassGenericPassword, kSecAttrService: service] as CFDictionary)
    }
  }

  /// Apps built with standards up to v2.4.0 said it in their settings. Nil before the first unlock, when no setting
  /// can be read: the keychain then takes nothing new that is readable only after it.
  private static func wasHereBeforeTheFile() -> Bool? {
    let tried: [CFString: Any] = [
      kSecClass: kSecClassGenericPassword, kSecAttrService: "standards.unlocked",
      kSecAttrAccount: "tried",
    ]
    SecItemDelete(tried as CFDictionary)
    let new = tried.merging([
      kSecValueData: Data(), kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
    ]) { $1 }
    guard SecItemAdd(new as CFDictionary, nil) == errSecSuccess else { return nil }
    SecItemDelete(tried as CFDictionary)
    return UserDefaults.standard.bool(forKey: "standards.shared.known")
  }
}
