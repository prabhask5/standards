import Foundation

// One picture as a list of what is to be drawn. No Metal here either.

nonisolated enum RailTint {
  /// As light, not as it is written.
  static func linear(_ hex: UInt32) -> V3 {
    func one(_ v: UInt32) -> Float {
      let c = Float(v & 0xff) / 255
      return c <= 0.04045 ? c / 12.92 : powf((c + 0.055) / 1.055, 2.4)
    }
    return V3(one(hex >> 16), one(hex >> 8), one(hex))
  }
  static let red = linear(0xe0574b)
  static let green = linear(0x3fbf7f)
  static let passed = linear(0x4cc284)
  static let failed = linear(0xf2796f)
  static let runs = linear(0x8bbcf0)
  static let queued = linear(0xe8c65a)
  static let held = linear(0xe8a63c)
  static let none = linear(0x70807b)
  static let noneArm = linear(0x8a9893)
  static let amber = linear(0xffd96a)
  static let beam = linear(0xfff0bd)
  static let post = linear(0xffd98a)
  static let spark = linear(0xffb45e)

  static func mix(_ a: V3, _ b: V3, _ t: Double) -> V3 { a + (b - a) * Float(Numbers.clamp(t)) }
}

/// Night or day.
nonisolated struct RailLight: Sendable {
  var skyTop: V3, sky: V3, mist: V3
  var above: V3, below: V3, sun: V3
  var glow: Double, beam: Double
  var stars: Float
  /// For each `RailStuff`: its colour and how rough it is, its own light and how much of a metal it is.
  var stuffs: [(colour: V4, light: V4)]

  static let night = RailLight(dark: true)
  static let day = RailLight(dark: false)

  init(dark: Bool) {
    func c(_ night: UInt32, _ day: UInt32) -> V3 { RailTint.linear(dark ? night : day) }
    skyTop = c(0x0f1a1f, 0xa9cfd8)
    sky = c(0x2c4a4d, 0xeaf3ec)
    mist = c(0x243d40, 0xd9e8e2) * (dark ? 2.1 : 1.25)
    above = c(0x9cc4d2, 0xf4fbff) * (dark ? 0.8 : 0.62)
    below = c(0x23423c, 0x86a68f) * (dark ? 0.8 : 0.62)
    sun = c(0xc6def0, 0xffedc8) * (dark ? 1.15 : 1.3)
    glow = dark ? 1 : 0.3
    beam = dark ? 0.13 : 0.05
    stars = dark ? 1 : 0
    stuffs = RailStuff.allCases.map { s in
      func colourIs(_ c: V3, _ rough: Float = 0.95, _ metal: Float = 0.04, _ own: V3 = .zero)
        -> (colour: V4, light: V4)
      { (V4(c.x, c.y, c.z, rough), V4(own.x, own.y, own.z, metal)) }
      func h(_ x: UInt32) -> V3 { RailTint.linear(x) }
      switch s {
      case .ground: return colourIs(c(0x2a4a43, 0x9cc0a8))
      case .bed: return colourIs(c(0x56625b, 0xc8c2b1))
      case .wood, .sleeper: return colourIs(c(0x7a6248, 0x8f7a5e))
      case .iron: return colourIs(c(0x93a59e, 0x66756f), 0.3, 0.75)
      case .tree: return colourIs(c(0x2f5f52, 0x4d8a6d))
      case .tree2: return colourIs(c(0x46786a, 0x6aa582))
      case .wall: return colourIs(c(0x8b9d95, 0xf3f1e6))
      case .roof: return colourIs(c(0x27423d, 0xb3563f))
      case .body: return colourIs(h(0x1c6153), 0.28, 0.15)
      case .cream: return colourIs(h(0xe9f0ec), 0.4)
      case .windscreen: return colourIs(h(0x0c1b1c), 0.12, 0.5)
      case .window: return colourIs(h(0xf7e3ae), 0.62, 0.04, h(0xffcf73) * (dark ? 1.15 : 0.12))
      case .post: return colourIs(h(0xc9dad2), 0.5)
      case .shade: return colourIs(h(0x8fb0a4), 0.5)
      case .headlight: return colourIs(h(0xfff6cf), 0.62, 0.04, h(0xfff2c4) * (dark ? 2.4 : 1.1))
      case .taillight: return colourIs(h(0x7a1d16), 0.62, 0.04, h(0xff3b2a) * 1.6)
      case .red: return colourIs(h(0xc2402f), 0.62)
      case .white: return colourIs(h(0xfafcfa), 0.62)
      case .steel: return colourIs(h(0xb9c7c1), 0.25, 0.85)
      case .black: return colourIs(h(0x1a2623), 0.5, 0.3)
      case .arm: return colourIs(h(0xffffff), 0.38, 0.05)
      case .chevron: return colourIs(h(0xffffff), 0.4)
      case .lamp: return colourIs(h(0xffffff), 1, 0)
      case .yellow: return colourIs(h(0xe8c65a), 1, 0)
      case .rose: return colourIs(h(0xd98a7c), 1, 0)
      }
    }
  }
}

/// One thing where it stands. `own`: the arm's colour. `lamp`: its light, and how bright; for a train how far its lights
/// are on.
nonisolated struct RailCell {
  var at = Mat()
  var own = V4.zero
  var lamp = V4.zero
}
/// A soft light that always faces the eye: where and how wide, its colour and how strong.
nonisolated struct RailPuff {
  var at: V4
  var light: V4
}

nonisolated struct RailBatch {
  var start: Int32, count: Int32, first: Int32, many: Int32
  var casts: Bool
}

/// Where one looks from.
nonisolated struct RailEye {
  var at = V3(0, 10, 40)
  var to = V3.zero
  var degrees = 30.0
  /// What is seen is so wide and so high…
  var wide = 1.0
  var high = 1.0
  /// … and the part of it that is drawn begins so far up and is so high.
  var up = 0.0
  var all: Double?

  /// Places in the land to places in the picture, as Metal has them: depth from 0 to 1.
  var whole: Mat { lens * .sees(at, to) }
  var lens: Mat {
    let near = 0.5
    let far = 420.0
    let t = near * tan(degrees * .pi / 360)
    let w = 2 * t * wide / high
    let top = t + 2 * t * up / high
    let h = 2 * t * (all ?? high) / high
    let bottom = top - h
    return Mat(
      x: V4(Float(2 * near / w), 0, 0, 0), y: V4(0, Float(2 * near / h), 0, 0),
      z: V4(0, Float((top + bottom) / h), Float(far / (near - far)), -1),
      w: V4(0, 0, Float(near * far / (near - far)), 0))
  }
}

/// What a scene is made of, built once.
nonisolated struct Scenery: Sendable {
  var solids = Solids()
  var first = RailPatch(), coach = RailPatch(), wheels = RailPatch(), beam = RailPatch(),
    post = RailPatch(), arm = RailPatch()
  /// Lies there, and throws no shadow.
  var lies = RailPatch()
  /// Stands there, and does.
  var stands = RailPatch()
  /// What moves in this scene alone.
  var own: [RailPatch] = []
  var lampPosts: [V3] = []

  init() {
    first = solids.patch { $0.coach(first: true) }
    coach = solids.patch { $0.coach(first: false) }
    wheels = solids.patch { $0.wheels() }
    beam = solids.patch { $0.at(.aboutZ(-.pi / 2)) { $0.beam() } }
    post = solids.patch { $0.post() }
    arm = solids.patch { $0.arm() }
  }
  mutating func lampPost(_ s: inout Solids, _ x: Float, _ z: Float) {
    s.lampPost(x, z)
    lampPosts.append(V3(x + 1, 3.3, z))
  }
}

/// The one list a renderer keeps. It is filled anew for each picture, in room that is there already.
nonisolated final class RailShot {
  static let cellsMost = 160, puffsMost = 160
  private(set) var sheets: ContiguousArray<RailBatch> = []
  private(set) var cellCount = 0, puffCount = 0
  private let cells: UnsafeMutablePointer<RailCell>
  private let puffs: UnsafeMutablePointer<RailPuff>

  var eye = RailEye()
  var sunAt = V3(-30, 52, 34), sunTo = V3.zero
  /// Half the width of what the shadows are drawn for.
  var shade: Float = 46
  var near: Float = 60, far: Float = 170
  /// The opening's own clock, while its sleepers fall. After that a large number.
  var falls: Float = 1e6
  var look = RailLight.night

  private struct Rake {
    var way: RailWay, front: Double, on: Double, coaches: Int, roll: Double?
  }
  private struct Mast { var at: Mat, up: Double, arm: V3, lamp: V3, lit: Double, size: Double }
  private var rakes: ContiguousArray<Rake> = []
  private var masts: ContiguousArray<Mast> = []

  init() {
    cells = .allocate(capacity: Self.cellsMost)
    puffs = .allocate(capacity: Self.puffsMost)
    sheets.reserveCapacity(48)
    rakes.reserveCapacity(12)
    masts.reserveCapacity(12)
  }
  deinit {
    cells.deallocate()
    puffs.deallocate()
  }
  var allCells: UnsafeBufferPointer<RailCell> {
    UnsafeBufferPointer(start: cells, count: cellCount)
  }
  var allPuffs: UnsafeBufferPointer<RailPuff> {
    UnsafeBufferPointer(start: puffs, count: puffCount)
  }
  /// Each light in front of a train.
  private(set) var beams = 0..<0

  func begin(dark: Bool) {
    sheets.removeAll(keepingCapacity: true)
    rakes.removeAll(keepingCapacity: true)
    masts.removeAll(keepingCapacity: true)
    (cellCount, puffCount, beams) = (0, 0, 0..<0)
    look = dark ? .night : .day
    falls = 1e6
    shade = 46
    eye = RailEye()
  }

  private func cell(_ c: RailCell) {
    guard cellCount < Self.cellsMost else { return }
    (cells + cellCount).initialize(to: c)
    cellCount += 1
  }
  func puff(_ p: V3, _ size: Double, _ light: V3, _ strong: Double) {
    guard puffCount < Self.puffsMost, strong > 0.004 else { return }
    (puffs + puffCount).initialize(
      to: RailPuff(
        at: V4(p.x, p.y, p.z, Float(size)), light: V4(light.x, light.y, light.z, Float(strong))))
    puffCount += 1
  }
  private func sheet(_ p: RailPatch, from first: Int, casts: Bool) {
    guard p.count > 0, cellCount > first else { return }
    sheets.append(
      RailBatch(
        start: Int32(p.start), count: Int32(p.count), first: Int32(first),
        many: Int32(cellCount - first), casts: casts))
  }
  /// One thing that stands somewhere.
  func put(_ p: RailPatch, _ m: Mat = Mat(), casts: Bool = true, lamp: V4 = .zero) {
    let first = cellCount
    cell(RailCell(at: m, lamp: lamp))
    sheet(p, from: first, casts: casts)
  }
  /// A train of so many coaches, its front at `front` along the way. `on`: how far its lights are on.
  func train(
    _ way: @escaping RailWay, _ front: Double, on: Double = 1, coaches: Int = 2, roll: Double? = nil
  ) { rakes.append(Rake(way: way, front: front, on: on, coaches: coaches, roll: roll)) }

  /// `up`: 0 at stop, 1 at clear. `lit`: how bright, for a lamp that breathes.
  func signal(
    _ at: Mat, up: Double, arm: V3, lamp: V3, lit: Double = 1, size: Double = 1
  ) { masts.append(Mast(at: at, up: up, arm: arm, lamp: lamp, lit: lit, size: size)) }

  /// After all trains and signals were named.
  func end(_ scene: Scenery) {
    put(scene.lies, casts: false)
    put(scene.stands)
    for p in scene.lampPosts {
      puff(p, 4.2, RailTint.post, Numbers.mix(0.12, 0.8, look.glow))
    }
    // the same thing of all trains at once
    coaches(scene.first) { $0 == 0 }
    coaches(scene.coach) { $0 > 0 }
    let first = cellCount
    for r in rakes {
      let turn = Mat.aboutZ(Float(-(r.front / 0.8).truncatingRemainder(dividingBy: 2 * .pi)))
      for i in 0..<r.coaches {
        let m = place(r, i)
        for x in Solids.axles { cell(RailCell(at: m * .moved(x, 0.8, 0) * turn)) }
      }
    }
    sheet(scene.wheels, from: first, casts: true)
    for r in rakes where r.on > 0.02 {
      let m = place(r, 0)
      for z: Float in [1.35, -1.35] {
        puff(
          m.place(V3(12.5, 1.8, z)), 5 * Numbers.mix(0.6, 1, look.glow), RailTint.beam,
          Numbers.clamp(r.on) * Numbers.mix(0.45, 1, look.glow))
      }
    }
    masts(scene.post) { $0.at }
    masts(scene.arm) { $0.at * .moved(0, 5.5, 0.42) * .aboutZ(Float($0.up * 0.62)) }
    for s in masts {
      let wide = Numbers.mix(5, 8.4, s.lit) * s.size * Numbers.mix(0.6, 1, look.glow)
      puff(
        s.at.place(V3(0, 5.5, 1.3)), wide, s.lamp,
        Numbers.mix(0.22, 0.62, s.lit) * Numbers.mix(0.6, 1, look.glow))
    }
    // last, because they are drawn for themselves
    let from = cellCount
    for r in rakes where r.on > 0.02 {
      let light = V4(RailTint.beam.x, RailTint.beam.y, RailTint.beam.z, Float(look.beam * r.on))
      cell(RailCell(at: place(r, 0) * .moved(12, 1.8, 0) * .aboutZ(0.02), lamp: light))
    }
    beams = from..<cellCount
  }
  private func coaches(_ p: RailPatch, _ which: (Int) -> Bool) {
    let first = cellCount
    for r in rakes {
      for i in 0..<r.coaches where which(i) {
        cell(RailCell(at: place(r, i), lamp: V4(0, 0, 0, Float(r.on))))
      }
    }
    sheet(p, from: first, casts: true)
  }
  private func masts(_ p: RailPatch, _ at: (Mast) -> Mat) {
    let first = cellCount
    for s in masts {
      cell(
        RailCell(
          at: at(s), own: V4(s.arm.x, s.arm.y, s.arm.z, 1),
          lamp: V4(s.lamp.x, s.lamp.y, s.lamp.z, Float(0.55 + s.lit * 0.55))))
    }
    sheet(p, from: first, casts: true)
  }
  /// Both ends of a coach stand on the line.
  private func place(_ r: Rake, _ i: Int) -> Mat {
    let s = r.front - Double(i) * Solids.long
    let p = r.way(s)
    let q = r.way(s - 11.6)
    let m = Mat.moved(q) * .aboutY(atan2f(-(p.z - q.z), p.x - q.x))
    guard let roll = r.roll else { return m }
    return m * .aboutX(Float(sin(roll - Double(i) * 0.6) * 0.012))
  }

  /// What the sun sees: places in the land to places in its picture.
  var sunWhole: Mat {
    let (n, f) = (Float(1), Float(170))
    let box = Mat(
      x: V4(1 / shade, 0, 0, 0), y: V4(0, 1 / shade, 0, 0), z: V4(0, 0, 1 / (n - f), 0),
      w: V4(0, 0, n / (n - f), 1))
    return box * .sees(sunAt, sunTo)
  }
}
