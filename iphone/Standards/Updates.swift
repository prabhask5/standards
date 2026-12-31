import Foundation
import Observation

#if canImport(UIKit)
  import UIKit
#endif

/// Whether the app has a newer version, and when its signature ends. The app says both in its own look:
///
///     .task { await Updates.shared.check() }
///     if let newer = Updates.shared.newer { … Button("Install") { Updates.shared.install() } }
///
/// and nothing but that it is closed, where its owner shares it with somebody no longer:
///
///     if let owner = Updates.shared.closed { Closed(by: owner) }
@MainActor @Observable
public final class Updates {
  public static let shared = Updates()

  public struct Version: Codable, Equatable, Sendable {
    /// "1.6.0"
    public let version: String
    /// What is new, a line for each change.
    public let notes: [String]

    public init(version: String, notes: [String]) {
      self.version = version
      self.notes = notes
    }
  }

  /// The newer version, until the app called `shown()` for it.
  public private(set) var newer: Version?
  /// The day the app stops opening, from 14 days before.
  public private(set) var runsOut: Date?
  /// The owner's name, once the app is not shared with whoever has it any more: it shows that, and nothing else. It
  /// stays so until it is shared again. An app of the owner's own iPhones never closes.
  public private(set) var closed: String?
  /// True while `install()` asks for the link.
  public private(set) var installing = false

  private struct Answer: Decodable {
    let version: String
    let build: Int
    let notes: [String]?
    let install: URL?
    let page: URL?
    let closed: Bool?
    let by: String?
    let shared: Bool?
  }

  private var pretending = false
  private let remembered = UserDefaults.standard
  private static let hour: TimeInterval = 3600
  private static let notice: TimeInterval = 14 * 24 * 3600

  init() {
    runsOut = Self.ending(Standards.said("StandardsEnds"), now: Date())
    closed = remembered.string(forKey: Self.shut)
  }

  private static let shut = "standards.updates.closed"
  private static let lent = "standards.updates.shared"

  /// Asks what is newest, at most once an hour, and each time where the app is shared with
  /// somebody. For when the app opens or comes back; nothing happens without a connection.
  public func check() async {
    guard !pretending else { return }
    runsOut = Self.ending(Standards.said("StandardsEnds"), now: Date())
    let last = remembered.double(forKey: "standards.updates.asked")
    // (one that is shared asks each time, so that it closes when that ends; a closed one may be
    // shared again)
    guard
      closed != nil || remembered.bool(forKey: Self.lent)
        || abs(Date().timeIntervalSince1970 - last) >= Self.hour,
      let answer = await ask(install: false)
    else { return }
    remembered.set(Date().timeIntervalSince1970, forKey: "standards.updates.asked")
    closed = answer.closed == true ? answer.by ?? "" : nil
    remembered.set(closed, forKey: Self.shut)
    remembered.set(answer.shared == true, forKey: Self.lent)
    if closed != nil {
      newer = nil
      return
    }
    let new =
      answer.build > Standards.build
      && remembered.string(forKey: "standards.updates.shown") != answer.version
    // The same version again is a new signature: what it says is `runsOut`.
    newer =
      new && answer.version != Standards.version
      ? Version(version: answer.version, notes: answer.notes ?? []) : nil
  }

  /// The owner has seen the newer version: it is not said again.
  public func shown() {
    if !pretending, let newer { remembered.set(newer.version, forKey: "standards.updates.shown") }
    newer = nil
  }

  /// Installs the newest version: iOS asks, and puts it in the place of this one. Everything the app holds stays.
  public func install() {
    guard !pretending, !installing else { return }
    installing = true
    Task {
      let answer = await ask(install: true)
      installing = false
      if let at = answer?.install ?? answer?.page ?? page { await Self.open(at) }
    }
  }

  /// For the demo: says what it is told and asks nobody.
  public func pretend(newer: Version? = nil, runsOut: Date? = nil, closed: String? = nil) {
    pretending = true
    self.closed = closed
    self.newer = newer
    self.runsOut = runsOut
  }

  private var page: URL? {
    Standards.said("StandardsUpdates").flatMap(URL.init(string:))
      .map {
        $0.deletingLastPathComponent().deletingLastPathComponent().appending(
          path: "apps/\($0.lastPathComponent)")
      }
  }

  private func ask(install: Bool) async -> Answer? {
    guard let at = Standards.said("StandardsUpdates").flatMap(URL.init(string:)),
      let key = Standards.said("StandardsKey")
    else { return nil }
    var request = URLRequest(
      url: at, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 15)
    request.httpMethod = "POST"
    request.setValue("Bearer \(key)", forHTTPHeaderField: "authorization")
    request.setValue("application/json", forHTTPHeaderField: "content-type")
    let me: [String: Any] = [
      "build": Standards.build, "version": Standards.version, "install": install,
      "phone": Self.phone, "model": Self.model,
    ]
    request.httpBody = try? JSONSerialization.data(withJSONObject: me)
    guard let (data, response) = try? await URLSession.shared.data(for: request),
      (response as? HTTPURLResponse)?.statusCode == 200
    else { return nil }
    return try? JSONDecoder().decode(Answer.self, from: data)
  }

  /// The end of the signature when it is near, from the day it was signed until ("2027-12-26").
  static func ending(_ day: String?, now: Date) -> Date? {
    guard let day, let end = try? Date(day, strategy: .iso8601.year().month().day()) else {
      return nil
    }
    return end.timeIntervalSince(now) <= notice ? end : nil
  }

  /// "iPhone18,1"
  private static var model: String {
    #if targetEnvironment(simulator)
      return ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] ?? "simulator"
    #else
      var about = utsname()
      uname(&about)
      return withUnsafeBytes(of: &about.machine) {
        String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self)
      }
    #endif
  }

  #if canImport(UIKit)
    private static var phone: String { UIDevice.current.identifierForVendor?.uuidString ?? "" }

    @available(iOSApplicationExtension, unavailable)
    private static func open(_ link: URL) async {
      _ = await UIApplication.shared.open(link)
    }
  #else
    private static var phone: String { "" }

    private static func open(_ link: URL) async {}
  #endif
}
