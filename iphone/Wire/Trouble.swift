import Foundation

/// Everything that can go wrong between the app and its server, by what the app does about it.
public enum Trouble: Error, Equatable, Sendable {
  /// The iPhone has no signal. Nothing was sent.
  case noSignal
  /// There is signal, and the server was not reached or did not answer in time. Nothing was done.
  case notAnswering
  /// Something was to be done and no answer came: it may be done all the same.
  case unanswered
  /// 401: the token is not known, or was stopped.
  case signedOut
  /// 429 and 503 with a time: no sooner than this many seconds from now.
  case wait(seconds: Double, Refusal)
  /// The server said no.
  case refused(Refusal)
  /// A page or a redirect where JSON should be: a sign-in stands in front of `/api`.
  case gate
  /// What came is not what the app understands, or not its server's word: a proxy says 404 while a server is replaced.
  case notUnderstood
  /// The iPhone could not write it down: its disk is full, say.
  case notKept

  public struct Refusal: Equatable, Sendable {
    public let status: Int
    /// A word to act on.
    public let code: String
    /// A sentence to show.
    public let message: String

    public init(status: Int, code: String, message: String) {
      self.status = status
      self.code = code
      self.message = message
    }
  }

  /// Whether the same thing may work later. What is final leaves a queue.
  public var isPassing: Bool {
    switch self {
    case .noSignal, .notAnswering, .unanswered, .wait, .gate, .notUnderstood, .notKept: true
    case .refused(let no): no.status >= 500 || no.status == 408 || no.status == 425
    case .signedOut: false
    }
  }

  /// An answer came, and it is neither the server's last word nor a time to wait: something in this very request may be
  /// what it cannot take.
  var isAnswered: Bool {
    switch self {
    case .gate, .notUnderstood: true
    case .refused: isPassing
    default: false
    }
  }

  /// The error of an answer that is none of 2xx or 304. **Only the server's own word is final**, in the one shape its
  /// errors have: whatever a proxy in front of it says instead may be over in a moment.
  static func of(status: Int, headers: [String: String], body: Data, now: Date) -> Trouble {
    struct Envelope: Decodable {
      struct Inner: Decodable {
        let code: String
        let message: String?
      }
      let error: Inner
    }
    let said = try? JSONDecoder().decode(Envelope.self, from: body).error
    let refusal = Refusal(status: status, code: said?.code ?? "", message: said?.message ?? "")
    let after = seconds(headers["retry-after"], now: now)
    if status == 429 { return .wait(seconds: after ?? 5, refusal) }
    if status == 503, let after { return .wait(seconds: after, refusal) }
    if said != nil { return status == 401 ? .signedOut : .refused(refusal) }
    // (Basic auth says 401 in plain text, others 403: somebody stands in front and asks who it is.)
    if (300..<400).contains(status) || [401, 403].contains(status)
      || isPage(headers) && status < 500
    {
      return .gate
    }
    return .notUnderstood
  }

  static func isPage(_ headers: [String: String]) -> Bool {
    headers["content-type"]?.lowercased().hasPrefix("text/html") == true
  }

  /// `Retry-After` as a number of seconds or as a date, at most an hour: a mistake there does not stop the app for good.
  static func seconds(_ text: String?, now: Date) -> Double? {
    guard let text = text?.trimmingCharacters(in: .whitespaces) else { return nil }
    if let number = Double(text), number.isFinite { return min(max(number, 0), 3600) }
    let form = DateFormatter()
    form.locale = Locale(identifier: "en_US_POSIX")
    form.timeZone = TimeZone(identifier: "GMT")
    form.dateFormat = "EEE, dd MMM yyyy HH:mm:ss zzz"
    return form.date(from: text).map { min(max($0.timeIntervalSince(now), 0), 3600) }
  }
}
