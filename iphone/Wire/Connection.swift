import Foundation

#if canImport(FoundationNetworking)
  import FoundationNetworking
#endif

/// What a server says it is, before there is a token (`GET /api/v1/instance`).
public struct Instance: Decodable, Equatable, Sendable {
  public let name: String
  public let version: String
  public let apiVersion: Int
  public let configured: Bool

  enum CodingKeys: String, CodingKey {
    case name, version, configured
    case apiVersion = "api_version"
  }
}

/// Why an address cannot be used, for under its field.
public enum NotThisOne: Error, Equatable, Sendable {
  /// It is another app's server.
  case another(name: String)
  /// Something in front of it answers instead: `/api` has to be open.
  case gate
  /// It was not set up yet, which is done in a browser.
  case notSetUp
  /// Its API is newer than the app understands.
  case tooNew
  /// Nothing of this kind is there.
  case nothing
  case trouble(Trouble)
}

/// The address, the token, and every request that is made with them.
public struct Connection: Sendable {
  public struct Limits: Sendable {
    public var read = Duration.seconds(30)
    public var act = Duration.seconds(90)
    public init() {}
  }

  public let address: Address
  public let token: String?
  public let transport: any Transport
  public let limits: Limits

  public init(
    address: Address, token: String?, transport: any Transport, limits: Limits = Limits()
  ) {
    self.address = address
    self.token = token
    self.transport = transport
    self.limits = limits
  }

  /// Whether this is the app's own server. Asked without the token, so that a wrong address never sees it.
  public func instance(of app: String, understands: Int = 1) async throws(NotThisOne) -> Instance {
    let bare = Connection(address: address, token: nil, transport: transport, limits: limits)
    let found: Instance
    do throws(Trouble) {
      found = try await bare.read("instance", as: Instance.self)
    } catch {
      switch error {
      case .gate, .signedOut: throw .gate
      case .refused(let no) where no.status == 403: throw .gate
      case .notUnderstood, .notKept, .refused: throw .nothing
      default: throw .trouble(error)
      }
    }
    guard found.name == app else { throw .another(name: found.name) }
    guard found.apiVersion <= understands else { throw .tooNew }
    guard found.configured else { throw .notSetUp }
    return found
  }

  /// What is there now, or nil when it is still what `etag` stood for.
  public func read(_ path: String, _ query: [String: String] = [:], etag: String?)
    async throws(Trouble) -> (body: Data, etag: String?)?
  {
    var request = request("GET", path, query)
    if let etag { request.setValue(etag, forHTTPHeaderField: "If-None-Match") }
    let reply = try await send(request, limit: limits.read, changes: false)
    return reply.status == 304 ? nil : (reply.body, reply.headers["etag"])
  }

  public func read<Value: Decodable>(
    _ path: String, _ query: [String: String] = [:], as type: Value.Type
  ) async throws(Trouble) -> Value {
    let reply = try await send(request("GET", path, query), limit: limits.read, changes: false)
    return try Self.understood(reply.body, as: type)
  }

  /// Does something. Where no answer came it says `unanswered`, unless the request surely never left.
  @discardableResult
  public func act(
    _ method: String, _ path: String, _ query: [String: String] = [:], body: Data? = nil
  ) async throws(Trouble) -> Data {
    var request = request(method, path, query)
    if let body {
      request.httpBody = body
      request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    }
    return try await send(request, limit: limits.act, changes: true).body
  }

  public func act<Value: Decodable>(
    _ method: String, _ path: String, _ query: [String: String] = [:], sending: some Encodable,
    as type: Value.Type
  ) async throws(Trouble) -> Value {
    guard let body = try? JSONEncoder().encode(sending) else { throw .notUnderstood }
    return try Self.understood(await act(method, path, query, body: body), as: type)
  }

  // MARK: What all of them share

  func request(_ method: String, _ path: String, _ query: [String: String] = [:]) -> URLRequest {
    var request = URLRequest(url: address.url(path, query))
    request.httpMethod = method
    request.setValue("application/json", forHTTPHeaderField: "Accept")
    if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
    return request
  }

  private func send(_ request: URLRequest, limit: Duration, changes: Bool) async throws(Trouble)
    -> Reply
  {
    let transport = transport
    let reply: Reply
    do {
      reply = try await within(limit) { try await transport.answer(request) }
    } catch {
      throw Self.trouble(of: error, changes: changes)
    }
    guard (200..<300).contains(reply.status) || reply.status == 304 else {
      throw .of(status: reply.status, headers: reply.headers, body: reply.body, now: Date())
    }
    if Trouble.isPage(reply.headers) { throw .gate }
    return reply
  }

  static func understood<Value: Decodable>(_ body: Data, as type: Value.Type) throws(Trouble)
    -> Value
  {
    guard let value = try? JSONDecoder().decode(type, from: body) else { throw .notUnderstood }
    return value
  }

  /// Which of them it was, of what URLSession throws.
  static func trouble(of error: any Error, changes: Bool) -> Trouble {
    switch (error as? URLError)?.code {
    case .notConnectedToInternet, .dataNotAllowed, .internationalRoamingOff, .callIsActive:
      .noSignal
    case .cannotFindHost, .cannotConnectToHost, .dnsLookupFailed, .secureConnectionFailed,
      .serverCertificateUntrusted, .serverCertificateHasBadDate, .serverCertificateNotYetValid,
      .serverCertificateHasUnknownRoot, .appTransportSecurityRequiresSecureConnection:
      .notAnswering  // it never left
    default: changes ? .unanswered : .notAnswering
    }
  }
}

// So that no log and no crash report has the token.
extension Connection: CustomStringConvertible, CustomDebugStringConvertible, CustomReflectable {
  public var description: String { "Connection(\(address.name))" }
  public var debugDescription: String { description }
  public var customMirror: Mirror { Mirror(self, children: ["address": address.name]) }
}

struct TookTooLong: Error {}

/// The answer, or `TookTooLong` once the time is over; what was asked is called off then.
func within<Value: Sendable>(
  _ limit: Duration, _ work: @escaping @Sendable () async throws -> Value
) async throws -> Value {
  try await withThrowingTaskGroup(of: Value.self) { group in
    group.addTask { try await work() }
    group.addTask {
      try await Task.sleep(for: limit)
      throw TookTooLong()
    }
    defer { group.cancelAll() }
    guard let first = try await group.next() else { throw TookTooLong() }
    return first
  }
}
