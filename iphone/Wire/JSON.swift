import Foundation

/// JSON as it came. What the app does not know of a row stays in it and is never lost on the way back.
public enum JSON: Hashable, Sendable {
  case null
  case bool(Bool)
  case int(Int64)
  case double(Double)
  case text(String)
  case list([JSON])
  case object([String: JSON])

  public subscript(_ key: String) -> JSON? {
    if case .object(let all) = self { all[key] } else { nil }
  }
  public var text: String? { if case .text(let it) = self { it } else { nil } }
  public var int: Int64? { if case .int(let it) = self { it } else { nil } }
  public var bool: Bool? { if case .bool(let it) = self { it } else { nil } }
  public var list: [JSON]? { if case .list(let it) = self { it } else { nil } }
  public var object: [String: JSON]? { if case .object(let it) = self { it } else { nil } }
  public var isNull: Bool { self == .null }
}

extension JSON: Codable {
  public init(from decoder: any Decoder) throws {
    let one = try decoder.singleValueContainer()
    if one.decodeNil() {
      self = .null
    } else if let it = try? one.decode(String.self) {
      self = .text(it)
    } else if let it = try? one.decode(Bool.self) {
      self = .bool(it)
    } else if let it = try? one.decode(Int64.self) {
      self = .int(it)
    } else if let it = try? one.decode(Double.self) {
      self = .double(it)
    } else if let it = try? one.decode([String: JSON].self) {
      self = .object(it)
    } else {
      self = .list(try one.decode([JSON].self))
    }
  }

  public func encode(to encoder: any Encoder) throws {
    var one = encoder.singleValueContainer()
    switch self {
    case .null: try one.encodeNil()
    case .bool(let it): try one.encode(it)
    case .int(let it): try one.encode(it)
    case .double(let it): try one.encode(it)
    case .text(let it): try one.encode(it)
    case .list(let it): try one.encode(it)
    case .object(let it): try one.encode(it)
    }
  }
}

// (Not by `nil`: `flag ? json : nil` would then be `.null` and not nothing.)
extension JSON: ExpressibleByStringLiteral, ExpressibleByIntegerLiteral,
  ExpressibleByBooleanLiteral, ExpressibleByArrayLiteral, ExpressibleByDictionaryLiteral
{
  public init(stringLiteral value: String) { self = .text(value) }
  public init(integerLiteral value: Int64) { self = .int(value) }
  public init(booleanLiteral value: Bool) { self = .bool(value) }
  public init(arrayLiteral elements: JSON...) { self = .list(elements) }
  public init(dictionaryLiteral elements: (String, JSON)...) {
    self = .object(Dictionary(elements, uniquingKeysWith: { $1 }))
  }
}
