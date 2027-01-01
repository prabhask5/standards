import Foundation

/// The public address of the owner's server, made of whatever was typed or pasted.
public struct Address: Hashable, Codable, Sendable {
  /// Scheme, host and port, and nothing after them: `https://notes.example.com`.
  public let origin: URL

  public enum Wrong: Error, Equatable, Sendable {
    case empty
    case notAnAddress
    /// Only https: the token goes with every request.
    case notSafe
  }

  /// `notes.example.com`, `https://notes.example.com/settings?x=1` and ` HTTPS://Notes.Example.com/ ` are one address.
  /// Plain http is taken for this computer's own alone, for tests in the Simulator.
  public init(typed: String) throws(Wrong) {
    var text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !text.isEmpty else { throw .empty }
    if text.range(of: "://") == nil { text = "https://" + text }
    guard let parts = URLComponents(string: text), let scheme = parts.scheme?.lowercased(),
      let host = parts.host?.lowercased(), !host.isEmpty, parts.user == nil, parts.password == nil,
      !host.contains(where: \.isWhitespace)
    else { throw .notAnAddress }
    let own = ["localhost", "127.0.0.1", "::1", "[::1]"].contains(host)
    guard own || host.contains(".") else { throw .notAnAddress }
    guard scheme == "https" || scheme == "http" else { throw .notAnAddress }
    guard scheme == "https" || own else { throw .notSafe }
    var clean = URLComponents()
    clean.scheme = scheme
    clean.host = host
    if let port = parts.port, port != (scheme == "https" ? 443 : 80) { clean.port = port }
    guard let url = clean.url else { throw .notAnAddress }
    origin = url
  }

  /// What stands in Settings: `notes.example.com`.
  public var name: String {
    (origin.host() ?? "") + (origin.port.map { ":\($0)" } ?? "")
  }

  /// `url("sync/pull", ["since": "7"])` is `…/api/v1/sync/pull?since=7`. `path` is written by the app; an id in it
  /// goes through `Address.part`.
  public func url(_ path: String, _ query: [String: String] = [:]) -> URL {
    var parts = URLComponents(url: origin, resolvingAgainstBaseURL: false) ?? URLComponents()
    parts.percentEncodedPath = "/api/v1/" + path
    if !query.isEmpty {
      // (URLComponents leaves a plus as it is, and servers read it as a space: a time has one.)
      parts.percentEncodedQuery = query.sorted { $0.key < $1.key }
        .map { Self.part($0.key) + "=" + Self.part($0.value) }.joined(separator: "&")
    }
    return parts.url ?? origin
  }

  /// One part of a path or a query, whatever is in it.
  public static func part(_ text: String) -> String {
    let safe = CharacterSet(
      charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
    return text.addingPercentEncoding(withAllowedCharacters: safe) ?? ""
  }
}
