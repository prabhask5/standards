import Foundation

extension JSON {
  public var number: Double? {
    switch self {
    case .int(let it): Double(it)
    case .double(let it): it
    default: nil
    }
  }

  /// Reads a whole text of JSON (RFC 8259), or nil when it is none.
  public init?(parsing data: Data) {
    let found = data.withUnsafeBytes { bytes -> JSON? in
      var reader = Reader(bytes: bytes)
      guard let it = reader.value(depth: 0) else { return nil }
      reader.space()
      return reader.at == bytes.count ? it : nil
    }
    guard let found else { return nil }
    self = found
  }

  /// It as text.
  public var data: Data {
    var out: [UInt8] = []
    write(to: &out)
    return Data(out)
  }

  /// No deeper than what is read again.
  static let deepest = 256
  func isDeeper(than most: Int) -> Bool {
    guard most > 0 else { return true }
    return switch self {
    case .list(let all): all.contains { $0.isDeeper(than: most - 1) }
    case .object(let all): all.values.contains { $0.isDeeper(than: most - 1) }
    default: false
    }
  }

  private func write(to out: inout [UInt8]) {
    switch self {
    case .null: out += "null".utf8
    case .bool(let it): out += (it ? "true" : "false").utf8
    case .int(let it): out += String(it).utf8
    case .double(let it): out += (it.isFinite ? "\(it)" : "null").utf8
    case .text(let it): Self.write(it, to: &out)
    case .list(let all):
      out.append(0x5B)
      for (n, it) in all.enumerated() {
        if n > 0 { out.append(0x2C) }
        it.write(to: &out)
      }
      out.append(0x5D)
    case .object(let all):
      out.append(0x7B)
      var isFirst = true
      for (key, it) in all {
        if !isFirst { out.append(0x2C) }
        isFirst = false
        Self.write(key, to: &out)
        out.append(0x3A)
        it.write(to: &out)
      }
      out.append(0x7D)
    }
  }

  private static func write(_ text: String, to out: inout [UInt8]) {
    out.append(0x22)
    for byte in text.utf8 {
      switch byte {
      case 0x22, 0x5C: out += [0x5C, byte]
      case 0..<0x20: out += String(format: "\\u%04x", byte).utf8
      default: out.append(byte)
      }
    }
    out.append(0x22)
  }

  private struct Reader {
    let bytes: UnsafeRawBufferPointer
    var at = 0

    init(bytes: UnsafeRawBufferPointer) { self.bytes = bytes }

    var next: UInt8? { at < bytes.count ? bytes[at] : nil }

    mutating func space() {
      while let it = next, it == 0x20 || it == 0x0A || it == 0x0D || it == 0x09 { at += 1 }
    }
    mutating func takes(_ byte: UInt8) -> Bool {
      guard next == byte else { return false }
      at += 1
      return true
    }
    mutating func takes(word: StaticString) -> Bool {
      let count = word.utf8CodeUnitCount
      guard at + count <= bytes.count,
        memcmp(bytes.baseAddress! + at, word.utf8Start, count) == 0
      else { return false }
      at += count
      return true
    }

    mutating func value(depth: Int) -> JSON? {
      guard depth < JSON.deepest else { return nil }
      space()
      switch next {
      case 0x7B:
        at += 1
        var all: [String: JSON] = [:]
        space()
        if takes(0x7D) { return .object(all) }
        while true {
          space()
          guard let key = text() else { return nil }
          space()
          guard takes(0x3A), let it = value(depth: depth + 1) else { return nil }
          all[key] = it
          space()
          if takes(0x7D) { return .object(all) }
          guard takes(0x2C) else { return nil }
        }
      case 0x5B:
        at += 1
        var all: [JSON] = []
        space()
        if takes(0x5D) { return .list(all) }
        while true {
          guard let it = value(depth: depth + 1) else { return nil }
          all.append(it)
          space()
          if takes(0x5D) { return .list(all) }
          guard takes(0x2C) else { return nil }
        }
      case 0x22: return text().map(JSON.text)
      case 0x74: return takes(word: "true") ? .bool(true) : nil
      case 0x66: return takes(word: "false") ? .bool(false) : nil
      case 0x6E: return takes(word: "null") ? .null : nil
      default: return number()
      }
    }

    mutating func digits() -> Bool {
      let from = at
      while let it = next, it >= 0x30, it <= 0x39 { at += 1 }
      return at > from
    }

    mutating func number() -> JSON? {
      let from = at
      _ = takes(0x2D)
      if !takes(0x30), !digits() { return nil }
      var isWhole = true
      if takes(0x2E) {
        isWhole = false
        guard digits() else { return nil }
      }
      if next == 0x65 || next == 0x45 {
        isWhole = false
        at += 1
        if next == 0x2B || next == 0x2D { at += 1 }
        guard digits() else { return nil }
      }
      let text = String(decoding: bytes[from..<at], as: UTF8.self)
      if isWhole, let it = Int64(text) { return .int(it) }
      guard let it = Double(text), it.isFinite else { return nil }
      // (2.0 and 2e0 are 2, as Foundation has them.)
      return Int64(exactly: it).map(JSON.int) ?? .double(it)
    }

    mutating func text() -> String? {
      guard takes(0x22) else { return nil }
      let from = at
      while let it = next, it != 0x22, it != 0x5C, it >= 0x20 { at += 1 }
      if next == 0x22 {  // nearly every one has nothing to undo
        defer { at += 1 }
        return String(validating: bytes[from..<at], as: UTF8.self)
      }
      var out = Array(bytes[from..<at])
      while let it = next {
        at += 1
        switch it {
        case 0x22: return String(validating: out, as: UTF8.self)
        case 0..<0x20: return nil
        case 0x5C:
          guard let what = next else { return nil }
          at += 1
          switch what {
          case 0x22, 0x5C, 0x2F: out.append(what)
          case 0x62: out.append(0x08)
          case 0x66: out.append(0x0C)
          case 0x6E: out.append(0x0A)
          case 0x72: out.append(0x0D)
          case 0x74: out.append(0x09)
          case 0x75:
            guard let letter = escaped() else { return nil }
            out += Array(String(letter).utf8)
          default: return nil
          }
        default: out.append(it)
        }
      }
      return nil
    }

    mutating func four() -> UInt32? {
      guard at + 4 <= bytes.count else { return nil }
      var out: UInt32 = 0
      for byte in bytes[at..<(at + 4)] {
        guard let digit = Character(UnicodeScalar(byte)).hexDigitValue, byte < 0x80 else {
          return nil
        }
        out = out << 4 | UInt32(digit)
      }
      at += 4
      return out
    }

    /// After `\u`: one letter, of two of them where it is beyond the first 65,536.
    mutating func escaped() -> Unicode.Scalar? {
      guard let one = four() else { return nil }
      guard (0xD800..<0xDC00).contains(one) else {
        return Unicode.Scalar(one) ?? "\u{FFFD}"  // half of a pair, as JavaScript may write it
      }
      let here = at
      if takes(0x5C), takes(0x75), let two = four(), (0xDC00..<0xE000).contains(two) {
        return Unicode.Scalar(0x10000 + (one - 0xD800) << 10 + (two - 0xDC00))
      }
      at = here
      return "\u{FFFD}"
    }
  }
}
