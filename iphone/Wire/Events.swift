import Foundation

/// One event of a stream (`text/event-stream`).
public struct ServerEvent: Equatable, Sendable {
  public let name: String
  public let data: Data
  public let id: String?

  public init(name: String, data: Data, id: String? = nil) {
    self.name = name
    self.data = data
    self.id = id
  }
}

/// Makes events of bytes, however they were cut on the way: a line, a letter of several bytes and `\r\n` may each be
/// in two pieces.
public struct EventParser: Sendable {
  /// More than this without an end is no event of ours.
  public static let most = 16 * 1024 * 1024

  private var line: [UInt8] = []
  private var name = ""
  private var data: [UInt8] = []
  private var hasData = false
  private var id: String?
  private var afterReturn = false
  private var isFirst = true

  public init() {}

  public struct TooLong: Error {}

  public mutating func take(_ piece: Data) throws(TooLong) -> [ServerEvent] {
    var out: [ServerEvent] = []
    for byte in piece {
      if byte == 0x0A, afterReturn {
        afterReturn = false
        continue
      }
      afterReturn = byte == 0x0D
      if byte == 0x0A || byte == 0x0D {
        if let event = endOfLine() { out.append(event) }
      } else {
        line.append(byte)
        if line.count + data.count > Self.most { throw TooLong() }
      }
    }
    return out
  }

  private mutating func endOfLine() -> ServerEvent? {
    defer { line.removeAll(keepingCapacity: true) }
    if isFirst {
      isFirst = false
      if line.starts(with: [0xEF, 0xBB, 0xBF]) { line.removeFirst(3) }
    }
    guard !line.isEmpty else {
      defer {
        name = ""
        data.removeAll(keepingCapacity: true)
        hasData = false
      }
      return hasData
        ? ServerEvent(name: name.isEmpty ? "message" : name, data: Data(data), id: id) : nil
    }
    guard line[0] != 0x3A else { return nil }  // ": beat"
    let colon = line.firstIndex(of: 0x3A)
    var value = colon.map { line[($0 + 1)...] } ?? []
    if value.first == 0x20 { value = value.dropFirst() }
    switch String(decoding: line[..<(colon ?? line.endIndex)], as: UTF8.self) {
    case "event": name = String(decoding: value, as: UTF8.self)
    case "data":
      if hasData { data.append(0x0A) }
      data.append(contentsOf: value)
      hasData = true
    case "id" where !value.contains(0): id = String(decoding: value, as: UTF8.self)
    default: break
    }
    return nil
  }
}
