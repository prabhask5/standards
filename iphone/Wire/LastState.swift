import Foundation

/// The last answers of a server that runs things, to open with and to show in gray with no signal. They are about the
/// owner's server: no backup has them, and they go when the token is no good any more.
public actor LastState {
  public struct Kept: Codable, Equatable, Sendable {
    public let body: Data
    public let etag: String?
    /// When the server said it.
    public let at: Date
    /// Which it is: the name of a file has room for the beginning of a long one alone.
    let key: String
  }

  private let folder: URL
  private let every: Duration
  private var held: [String: Kept] = [:]
  private var unwritten: Set<String> = []
  private var writing: Task<Void, Never>?

  /// Written at most once in `every`: a server may say how it is each second.
  public init(in folder: URL, every: Duration = .seconds(5)) {
    self.folder = folder
    self.every = every
  }

  public func keep(_ body: Data, etag: String? = nil, for key: String, at: Date = Date()) {
    held[key] = Kept(body: body, etag: etag, at: at, key: key)
    unwritten.insert(key)
    guard writing == nil else { return }
    writing = Task { [every] in
      try? await Task.sleep(for: every)
      self.write()
    }
  }

  public func last(_ key: String) -> Kept? {
    if let it = held[key] { return it }
    guard let data = try? Data(contentsOf: place(key)),
      let it = try? PropertyListDecoder().decode(Kept.self, from: data), it.key == key
    else { return nil }
    held[key] = it
    return it
  }

  /// At once: the app goes out of sight.
  public func write() {
    writing?.cancel()
    writing = nil
    guard !unwritten.isEmpty else { return }
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    #if canImport(Darwin)
      var here = folder
      var about = URLResourceValues()
      about.isExcludedFromBackup = true
      try? here.setResourceValues(about)
    #endif
    for key in Array(unwritten) {
      guard let kept = held[key], let data = try? PropertyListEncoder().encode(kept) else {
        continue
      }
      #if os(iOS)
        let how: Data.WritingOptions = [.atomic, .completeFileProtection]
      #else
        let how: Data.WritingOptions = .atomic
      #endif
      if (try? data.write(to: place(key), options: how)) != nil { unwritten.remove(key) }
    }
  }

  public func forgetAll() {
    writing?.cancel()
    writing = nil
    held = [:]
    unwritten = []
    try? FileManager.default.removeItem(at: folder)
  }

  private func place(_ key: String) -> URL {
    let sum = key.utf8.reduce(UInt64(0xcbf2_9ce4_8422_2325)) {
      ($0 ^ UInt64($1)) &* 0x100_0000_01b3
    }
    let begins = key.utf8.prefix(60).map { String(format: "%02x", $0) }.joined()
    return folder.appendingPathComponent(begins + "-" + String(sum, radix: 16))
  }
}
