import Foundation

// How a `Holding` and its records stand in the file. By hand: Codable takes ten times as long to read them, and the
// first screen waits for it. A record that says something this version does not know is no record: `Shelf` puts the
// file aside. What is added later is read with a value for where it is missing.

extension Change {
  var json: JSON {
    [
      "id": .text(id), "kind": .text(kind), "body": body, "at": .double(at.timeIntervalSince1970),
      "touches": .list(
        touches.map {
          ["t": .text($0.table), "r": .text($0.row), "f": $0.fields.map(JSON.object) ?? .null]
        }
      ),
    ]
  }
  init?(json: JSON) {
    guard let id = json["id"]?.text, let kind = json["kind"]?.text, let body = json["body"],
      let at = json["at"]?.number, let list = json["touches"]?.list
    else { return nil }
    let touches = list.compactMap { one -> Touch? in
      guard let table = one["t"]?.text, let row = one["r"]?.text else { return nil }
      return Touch(table, row, one["f"]?.object)
    }
    guard touches.count == list.count else { return nil }
    self.init(id: id, kind: kind, body: body, touches: touches, at: Date(timeIntervalSince1970: at))
  }
}

extension Holding.Base {
  static func json(_ rows: [String: [String: Row]]) -> JSON {
    .object(rows.mapValues { .object($0.mapValues(JSON.object)) })
  }
  static func rows(_ json: JSON?) -> [String: [String: Row]]? {
    guard let tables = json?.object else { return nil }
    var out: [String: [String: Row]] = [:]
    for (name, table) in tables {
      guard let rows = table.object else { return nil }
      out[name] = rows.compactMapValues(\.object)
    }
    return out
  }
  var json: JSON { ["rows": Self.json(rows), "marks": .object(marks)] }
  init?(json: JSON) {
    guard let rows = Self.rows(json["rows"]), let marks = json["marks"]?.object else { return nil }
    self.init(rows: rows, marks: marks)
  }
}

extension Holding {
  var json: JSON {
    [
      "base": base.json,
      "next": next.map { ["base": $0.base.json, "shown": .bool($0.isShown)] } ?? .null,
      "step": .int(Int64(step)),
      "waiting": .list(waiting.map(\.json)),
      "landed": .list(landed.map { ["c": $0.change.json, "s": .int(Int64($0.step))] }),
      "refused": .list(
        refused.map { ["c": $0.change.json, "code": .text($0.code), "message": .text($0.message)] }),
    ]
  }
  init?(json: JSON) {
    guard let base = json["base"].flatMap(Base.init(json:)), let step = json["step"]?.int,
      let waiting = json["waiting"]?.list, let landed = json["landed"]?.list,
      let refused = json["refused"]?.list
    else { return nil }
    self.init()
    self.base = base
    self.step = Int(step)
    if let next = json["next"], !next.isNull {
      guard let base = next["base"].flatMap(Base.init(json:)), let shown = next["shown"]?.bool
      else {
        return nil
      }
      self.next = Next(base: base, isShown: shown)
    }
    self.waiting = waiting.compactMap(Change.init(json:))
    self.landed = landed.compactMap { one in
      guard let change = one["c"].flatMap(Change.init(json:)), let step = one["s"]?.int else {
        return nil
      }
      return Landed(change: change, step: Int(step))
    }
    self.refused = refused.compactMap { one in
      guard let change = one["c"].flatMap(Change.init(json:)) else { return nil }
      return Refused(
        change: change, code: one["code"]?.text ?? "", message: one["message"]?.text ?? "")
    }
    guard self.waiting.count == waiting.count, self.landed.count == landed.count,
      self.refused.count == refused.count
    else { return nil }
  }
}

extension Holding.Entry {
  var json: JSON {
    switch self {
    case .whole(let it): ["whole": it.json]
    case .arrived(let page):
      [
        "arrived": [
          "asked": .int(Int64(page.asked.step)), "anew": .bool(page.anew),
          "last": .bool(page.isLast),
          "first": .bool(page.isFirst),
          "rows": Holding.Base.json(page.rows), "marks": .object(page.marks),
          "gone": .object(page.gone.mapValues { .list($0.map(JSON.text)) }),
        ]
      ]
    case .did(let change): ["did": change.json]
    case .taken(let id): ["taken": .text(id)]
    case .refused(let id, let code, let message):
      ["refused": ["id": .text(id), "code": .text(code), "message": .text(message)]]
    case .seen(let id): ["seen": .text(id)]
    }
  }

  init?(json: JSON) {
    guard let (name, it) = json.object?.first, json.object?.count == 1 else { return nil }
    switch name {
    case "whole":
      guard let holding = Holding(json: it) else { return nil }
      self = .whole(holding)
    case "arrived":
      guard let asked = it["asked"]?.int, let anew = it["anew"]?.bool, let last = it["last"]?.bool,
        let first = it["first"]?.bool,
        let rows = Holding.Base.rows(it["rows"]), let marks = it["marks"]?.object,
        let gone = it["gone"]?.object
      else { return nil }
      self = .arrived(
        Arrival(
          asked: .init(step: Int(asked), life: nil), anew: anew, isFirst: first, isLast: last,
          rows: rows,
          gone: gone.mapValues { ($0.list ?? []).compactMap(\.text) }, marks: marks))
    case "did":
      guard let change = Change(json: it) else { return nil }
      self = .did(change)
    case "taken":
      guard let id = it.text else { return nil }
      self = .taken(id)
    case "refused":
      guard let id = it["id"]?.text else { return nil }
      self = .refused(id, code: it["code"]?.text ?? "", message: it["message"]?.text ?? "")
    case "seen":
      guard let id = it.text else { return nil }
      self = .seen(id)
    default: return nil
    }
  }
}
