import Foundation

// The shapes of the railway: triangles in plain numbers. No Metal here, so that any machine can build and look at them.

typealias V3 = SIMD3<Float>
typealias V4 = SIMD4<Float>

nonisolated func dot3(_ a: V3, _ b: V3) -> Float { (a * b).sum() }
nonisolated func cross3(_ a: V3, _ b: V3) -> V3 {
  V3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x)
}
nonisolated func unit3(_ a: V3) -> V3 {
  let l = dot3(a, a).squareRoot()
  return l > 1e-9 ? a / l : V3(0, 1, 0)
}

/// Four columns, as a shader has them.
nonisolated struct Mat: Sendable {
  var x = V4(1, 0, 0, 0)
  var y = V4(0, 1, 0, 0)
  var z = V4(0, 0, 1, 0)
  var w = V4(0, 0, 0, 1)

  static func * (a: Mat, b: Mat) -> Mat { Mat(x: a * b.x, y: a * b.y, z: a * b.z, w: a * b.w) }
  static func * (m: Mat, v: V4) -> V4 {
    let a = m.x * v.x + m.y * v.y
    let b = m.z * v.z + m.w * v.w
    return a + b
  }
  func turn(_ n: V3) -> V3 {
    let v = x * n.x + y * n.y + z * n.z
    return V3(v.x, v.y, v.z)
  }
  func place(_ p: V3) -> V3 {
    let v = self * V4(p.x, p.y, p.z, 1)
    return V3(v.x, v.y, v.z)
  }

  static func moved(_ x: Float, _ y: Float, _ z: Float) -> Mat { Mat(w: V4(x, y, z, 1)) }
  static func moved(_ p: V3) -> Mat { moved(p.x, p.y, p.z) }
  static func sized(_ x: Float, _ y: Float, _ z: Float) -> Mat {
    Mat(x: V4(x, 0, 0, 0), y: V4(0, y, 0, 0), z: V4(0, 0, z, 0))
  }
  static func aboutX(_ a: Float) -> Mat {
    let (c, s) = (cosf(a), sinf(a))
    return Mat(y: V4(0, c, s, 0), z: V4(0, -s, c, 0))
  }
  static func aboutY(_ a: Float) -> Mat {
    let (c, s) = (cosf(a), sinf(a))
    return Mat(x: V4(c, 0, -s, 0), z: V4(s, 0, c, 0))
  }
  static func aboutZ(_ a: Float) -> Mat {
    let (c, s) = (cosf(a), sinf(a))
    return Mat(x: V4(c, s, 0, 0), y: V4(-s, c, 0, 0))
  }
  /// What an eye at `eye` sees that looks at `to`.
  static func sees(_ eye: V3, _ to: V3) -> Mat {
    let z = unit3(eye - to)
    let x = unit3(cross3(V3(0, 1, 0), z))
    let y = cross3(z, x)
    return Mat(
      x: V4(x.x, y.x, z.x, 0), y: V4(x.y, y.y, z.y, 0), z: V4(x.z, y.z, z.z, 0),
      w: V4(-dot3(x, eye), -dot3(y, eye), -dot3(z, eye), 1))
  }
}

/// What a thing is made of. The number is the shader's.
nonisolated enum RailStuff: UInt8, CaseIterable, Sendable {
  case ground, bed, wood, iron, tree, tree2, wall, roof
  case body, cream, windscreen, window, post, shade, headlight, taillight, red, white, steel, black
  /// Three that have the colours of their own signal.
  case arm, chevron, lamp
  case yellow, rose
  /// Wood that falls into its place in the opening.
  case sleeper
}

/// 16 bytes: where, and the direction it faces with what it is made of.
nonisolated struct RailCorner: Sendable {
  var x: Float, y: Float, z: Float
  var faces: UInt32

  init(_ p: V3, _ n: V3, _ stuff: RailStuff) {
    (x, y, z) = (p.x, p.y, p.z)
    func byte(_ v: Float) -> UInt32 {
      UInt32(UInt8(bitPattern: Int8(max(-127, min(127, (v * 127).rounded())))))
    }
    faces = byte(n.x) | byte(n.y) << 8 | byte(n.z) << 16 | UInt32(stuff.rawValue) << 24
  }
}

/// A part of a scene's corners that is drawn at once.
nonisolated struct RailPatch: Sendable {
  var start = 0
  var count = 0
}

nonisolated enum Numbers {
  static func clamp(_ x: Double, _ a: Double = 0, _ b: Double = 1) -> Double { min(b, max(a, x)) }
  static func mix(_ a: Double, _ b: Double, _ t: Double) -> Double { a + (b - a) * t }
  static func ss(_ a: Double, _ b: Double, _ x: Double) -> Double {
    let t = clamp((x - a) / (b - a))
    return t * t * (3 - 2 * t)
  }
  /// To 1, with one small overshoot.
  static func back(_ t: Double) -> Double {
    let u = clamp(t) - 1
    return 1 + 2.4 * u * u * u + 1.4 * u * u
  }
  static func rnd(_ a: Double, _ b: Double = 0) -> Double {
    let v = sin(a * 127.1 + b * 311.7) * 43758.5453
    return v - v.rounded(.down)
  }
  static func wrap(_ a: Double, _ n: Double) -> Double {
    let m = a.truncatingRemainder(dividingBy: n)
    return m < 0 ? m + n : m
  }
}

/// A line of the railway: where it is at x.
typealias RailWay = @Sendable (Double) -> V3

/// Shapes, one after the other.
nonisolated struct Solids: Sendable {
  private(set) var corners: [RailCorner] = []
  private var base = Mat()
  typealias P2 = SIMD2<Float>

  /// What is made in `make` stands there.
  mutating func at(_ m: Mat, _ make: (inout Solids) -> Void) {
    let before = base
    base = base * m
    make(&self)
    base = before
  }
  mutating func patch(_ make: (inout Solids) -> Void) -> RailPatch {
    let start = corners.count
    make(&self)
    return RailPatch(start: start, count: corners.count - start)
  }

  private mutating func add(_ p: V3, _ n: V3, _ s: RailStuff) {
    corners.append(RailCorner(base.place(p), unit3(base.turn(n)), s))
  }
  mutating func flat(_ a: V3, _ b: V3, _ c: V3, _ s: RailStuff, up: Bool = false) {
    var n = cross3(b - a, c - a)
    guard dot3(n, n) > 1e-12 else { return }
    n = unit3(n)
    if up, n.y < 0 { n = -n }
    for p in [a, b, c] { add(p, n, s) }
  }
  private mutating func quad(
    _ a: V3, _ b: V3, _ c: V3, _ d: V3, _ na: V3, _ nb: V3, _ nc: V3, _ nd: V3, _ s: RailStuff
  ) {
    add(a, na, s)
    add(b, nb, s)
    add(c, nc, s)
    add(a, na, s)
    add(c, nc, s)
    add(d, nd, s)
  }

  mutating func box(
    _ w: Float, _ h: Float, _ d: Float, _ x: Float = 0, _ y: Float = 0, _ z: Float = 0,
    _ s: RailStuff
  ) {
    let (a, b, c) = (w / 2, h / 2, d / 2)
    let m = V3(x, y, z)
    for (n, u, v) in [
      (V3(1, 0, 0), V3(0, b, 0), V3(0, 0, c)), (V3(0, 1, 0), V3(0, 0, c), V3(a, 0, 0)),
      (V3(0, 0, 1), V3(a, 0, 0), V3(0, b, 0)),
    ] {
      let out = n * V3(a, b, c)
      for k: Float in [1, -1] {
        let o = m + out * k
        quad(o - u - v, o + u - v, o + u + v, o - u + v, n * k, n * k, n * k, n * k, s)
      }
    }
  }

  // MARK: drawn out of an outline

  static func rounded(_ w: Float, _ h: Float, _ r: Float, steps: Int = 5) -> [P2] {
    var all: [P2] = []
    for (c, a, b) in [
      (P2(w, 0), P2(w - r, 0), P2(w, r)), (P2(w, h), P2(w, h - r), P2(w - r, h)),
      (P2(0, h), P2(r, h), P2(0, h - r)), (P2(0, 0), P2(0, r), P2(r, 0)),
    ] {
      for i in 0...steps {
        let t = Float(i) / Float(steps)
        let u = 1 - t
        let (p, q) = (a * (u * u), c * (2 * u * t))
        all.append(p + q + b * (t * t))
      }
    }
    return all
  }

  /// An outline (counter-clockwise, without a dent) with depth, its edges rounded by `edge` (outwards by `out`).
  mutating func drawn(
    _ line: [P2], depth: Float, edge: Float = 0, out: Float = 0, rounds: Int = 4, caps: Bool = true,
    _ s: RailStuff
  ) {
    // one and the same point twice has no direction
    var points: [P2] = []
    for p in line {
      if let q = points.last, ((p - q) * (p - q)).sum() < 1e-8 { continue }
      points.append(p)
    }
    if let a = points.first, let b = points.last, ((a - b) * (a - b)).sum() < 1e-8 {
      points.removeLast()
    }
    let n = points.count
    guard n > 2 else { return }
    let sides = (0..<n).map { i -> P2 in
      let d = points[(i + 1) % n] - points[i]
      let l = (d * d).sum().squareRoot()
      return P2(d.y, -d.x) / l
    }
    /// Where the corner i goes when all sides go out by one, and where each of its two sides faces.
    let corner = (0..<n).map { i -> (P2, P2, P2) in
      let a = sides[(i + n - 1) % n]
      let b = sides[i]
      let k = (a * b).sum()
      let m = (a + b) / max(0.3, 1 + k)
      guard k > 0.72 else { return (m, a, b) }
      let l = (m * m).sum().squareRoot()
      return (m, m / l, m / l)
    }
    var rings: [(out: Float, z: Float, flat: Float, side: Float)] = []
    if edge > 0 {
      for i in 0...rounds {
        let a = Float(i) / Float(rounds) * .pi / 2
        rings.append((out * sinf(a), -depth / 2 + edge * (1 - cosf(a)), -cosf(a), sinf(a)))
      }
    } else {
      rings.append((0, -depth / 2, 0, 1))
    }
    rings += rings.reversed().map { ($0.out, -$0.z, -$0.flat, $0.side) }
    for (r, q) in zip(rings, rings.dropFirst()) {
      for i in 0..<n {
        let j = (i + 1) % n
        let (a, b) = (points[i], points[j])
        func p(_ c: P2, _ k: Int, _ o: Float, _ z: Float) -> V3 {
          let v = c + corner[k].0 * o
          return V3(v.x, v.y, z)
        }
        func f(_ d: P2, _ x: Float, _ y: Float) -> V3 { V3(d.x * y, d.y * y, x) }
        quad(
          p(a, i, r.out, r.z), p(b, j, r.out, r.z), p(b, j, q.out, q.z), p(a, i, q.out, q.z),
          f(corner[i].2, r.flat, r.side), f(corner[j].1, r.flat, r.side),
          f(corner[j].1, q.flat, q.side), f(corner[i].2, q.flat, q.side), s)
      }
    }
    guard caps else { return }
    for k: Float in [-1, 1] {
      for i in 1..<n - 1 {
        for p in [points[0], points[i], points[i + 1]] {
          add(V3(p.x, p.y, k * depth / 2), V3(0, 0, k), s)
        }
      }
    }
  }

  // MARK: turned on a lathe

  /// Turned about y: a line of (how far out, how high).
  mutating func turned(
    _ line: [P2], around: Int, smooth: Bool = false, turn: Float = 0, _ s: RailStuff
  ) {
    let faces = zip(line, line.dropFirst()).map { a, b -> P2 in
      let d = b - a
      let l = (d * d).sum().squareRoot()
      return l > 0 ? P2(d.y, -d.x) / l : P2(0, 1)
    }
    func unit(_ p: P2) -> P2 {
      let l = (p * p).sum().squareRoot()
      return l > 0 ? p / l : p
    }
    for (i, face) in faces.enumerated() {
      let a = line[i]
      let b = line[i + 1]
      let na = smooth && i > 0 ? unit(faces[i - 1] + face) : face
      let nb = smooth && i < faces.count - 1 ? unit(face + faces[i + 1]) : face
      for k in 0..<around {
        let one = Float(k) / Float(around) * 2 * .pi + turn
        let two = Float(k + 1) / Float(around) * 2 * .pi + turn
        // few sides are meant to be seen as sides
        let middle = (one + two) / 2
        func at(_ p: P2, _ t: Float) -> V3 { V3(p.x * sinf(t), p.y, p.x * cosf(t)) }
        func to(_ p: P2, _ t: Float) -> V3 { at(p, around < 7 ? middle : t) }
        quad(
          at(a, one), at(a, two), at(b, two), at(b, one), to(na, one), to(na, two), to(nb, two),
          to(nb, one), s)
      }
    }
  }
  /// Around y, from -h/2 to h/2.
  mutating func drum(
    _ top: Float, _ bottom: Float, _ h: Float, around: Int, turn: Float = 0, _ s: RailStuff
  ) {
    turned(
      [P2(0, -h / 2), P2(bottom, -h / 2), P2(top, h / 2), P2(0, h / 2)], around: around,
      turn: turn, s)
  }
  mutating func ball(_ r: Float, around: Int, rows: Int, _ s: RailStuff) {
    turned(
      (0...rows).map { i in
        let a = (Float(i) / Float(rows) - 0.5) * .pi
        return P2(max(0, r * cosf(a)), r * sinf(a))
      }, around: around, smooth: true, s)
  }
  /// Twenty faces.
  mutating func crystal(_ s: RailStuff) {
    let g: Float = (1 + Float(5).squareRoot()) / 2
    let p = [
      V3(-1, g, 0), V3(1, g, 0), V3(-1, -g, 0), V3(1, -g, 0), V3(0, -1, g), V3(0, 1, g),
      V3(0, -1, -g), V3(0, 1, -g), V3(g, 0, -1), V3(g, 0, 1), V3(-g, 0, -1), V3(-g, 0, 1),
    ].map(unit3)
    let faces = [
      0, 11, 5, 0, 5, 1, 0, 1, 7, 0, 7, 10, 0, 10, 11, 1, 5, 9, 5, 11, 4, 11, 10, 2, 10, 7, 6, 7, 1,
      8, 3, 9, 4, 3, 4, 2, 3, 2, 6, 3, 6, 8, 3, 8, 9, 4, 9, 5, 2, 4, 11, 6, 2, 10, 8, 6, 7, 9, 8, 1,
    ]
    for i in stride(from: 0, to: faces.count, by: 3) {
      flat(p[faces[i]], p[faces[i + 1]], p[faces[i + 2]], s)
    }
  }
}

// MARK: - the train and the signal

nonisolated extension Solids {
  static let wide: Float = 4.2
  /// From the front of one coach to the front of the next.
  static let long = 12.4

  /// The nose: a curve of four points, and where it goes.
  private static func nose(_ t: Float) -> (P2, P2) {
    let (a, b, c, d) = (P2(12, 1.3), P2(11.4, 3.2), P2(10.4, 4.1), P2(8.6, 4.1))
    let u = 1 - t
    let one = a * (u * u * u) + b * (3 * u * u * t)
    let two = c * (3 * u * t * t) + d * (t * t * t)
    let go = (b - a) * (3 * u * u) + (c - b) * (6 * u * t) + (d - c) * (3 * t * t)
    return (one + two, go / (go * go).sum().squareRoot())
  }

  /// A coach, its back at x = 0.
  mutating func coach(first: Bool) {
    var side: [P2] = [P2(0, 0)]
    if first {
      side.append(P2(11.7, 0))
      for i in 1...4 {
        let t = Float(i) / 4
        let u = 1 - t
        let (p, q) = (P2(11.7, 0) * (u * u), P2(12, 0.1) * (2 * u * t))
        side.append(p + q + P2(12, 0.5) * (t * t))
      }
      for i in 0...14 { side.append(Self.nose(Float(i) / 14).0) }
    } else {
      side += [P2(11.6, 0), P2(11.6, 4.1)]
    }
    side.append(P2(0, 4.1))
    at(.moved(0, 1.15, 0)) { $0.drawn(side, depth: Self.wide, edge: 0.42, out: 0.336, .body) }
    for z: Float in [1, -1] {
      for i in 0..<(first ? 4 : 5) {
        at(.moved(0.95 + Float(i) * 2.05, 3.05, z * (Self.wide / 2 + 0.01))) {
          $0.drawn(Self.rounded(1.45, 1.35, 0.22, steps: 3), depth: 0.06, .window)
        }
      }
    }
    box(first ? 11.7 : 11.6, 0.34, Self.wide + 0.1, 5.85, 2.1, 0, .cream)
    box(10.6, 0.16, 2.2, 5.3, 5.36, 0, .cream)
    box(10.8, 0.7, 3, 5.8, 0.95, 0, .black)
    guard first else {
      for z: Float in [1.3, -1.3] { box(0.12, 0.5, 0.5, -0.36, 2, z, .taillight) }
      return
    }
    box(0.5, 0.5, 3.6, 12.1, 1.05, 0, .black)
    // the windscreen lies on the curve of the nose
    at(.moved(0, 1.15, 0)) { s in
      let all = (0...10).map { i -> (P2, P2) in
        let (p, q) = Self.nose(0.2 + 0.54 * Float(i) / 10)
        return (p, p + P2(q.y, -q.x) * 0.42)
      }
      for (a, b) in zip(all, all.dropFirst()) {
        let d = b.1 - a.1
        let n = unit3(V3(d.y, -d.x, 0))
        s.quad(
          V3(a.1.x, a.1.y, -1.5), V3(b.1.x, b.1.y, -1.5), V3(b.1.x, b.1.y, 1.5),
          V3(a.1.x, a.1.y, 1.5), n, n, n, n, .windscreen)
        for z: Float in [-1.5, 1.5] {
          let n = V3(0, 0, z > 0 ? 1 : -1)
          s.quad(
            V3(a.0.x, a.0.y, z), V3(b.0.x, b.0.y, z), V3(b.1.x, b.1.y, z), V3(a.1.x, a.1.y, z), n,
            n, n, n, .windscreen)
        }
      }
    }
    for z: Float in [1.35, -1.35] {
      at(.moved(12.02, 1.75, z)) { $0.ball(0.34, around: 12, rows: 8, .headlight) }
    }
  }
  static let axles: [Float] = [1.9, 3.7, 8, 9.8]

  mutating func wheels() {
    for z: Float in [1, -1] {
      at(.moved(0, 0, z * 1.35) * .aboutX(.pi / 2)) { $0.drum(0.8, 0.8, 0.28, around: 20, .black) }
      box(1.25, 0.18, 0.08, 0, 0, z * 1.52, .steel)
      box(0.18, 1.25, 0.08, 0, 0, z * 1.52, .steel)
    }
    at(.aboutX(.pi / 2)) { $0.drum(0.16, 0.16, 2.7, around: 8, .black) }
  }
  /// The light in front of it, from x = 0 to 26. Only where it is counts.
  mutating func beam() {
    turned([P2(0.35, 0), P2(1.366, 8.667), P2(2.383, 17.333), P2(3.4, 26)], around: 24, .white)
  }

  mutating func post() {
    box(0.84, 5.5, 0.6, 0, 2.75, 0, .post)
    box(0.32, 5.5, 0.66, 0.26, 2.75, 0, .shade)
    at(.moved(0, 0.48, 0)) { $0.drum(0.42, 0.86, 0.96, around: 4, turn: .pi / 4, .shade) }
    at(.moved(0, 6.95, 0)) { $0.drum(0.001, 0.34, 0.9, around: 4, turn: .pi / 4, .shade) }
    at(.moved(0, 5.5, 0.62) * .aboutX(.pi / 2)) { $0.drum(1, 1, 0.5, around: 28, .shade) }
    at(.moved(0, 5.5, 0.86) * .sized(1, 1, 0.55)) { $0.ball(0.62, around: 20, rows: 12, .lamp) }
  }
  /// It turns about where it is at home: (0, 5.5, 0.42) of the post.
  mutating func arm() {
    at(.moved(-0.42, -0.72, 0.11)) {
      $0.drawn(
        Self.rounded(5.9, 1.44, 0.24), depth: 0.32, edge: 0.05, out: 0.05, rounds: 2, .arm)
    }
    for k: Float in [1, -1] {
      let p = [P2(0, 0.72 * k), P2(0.68, 0.72 * k), P2(0.24, 0), P2(-0.44, 0)]
      at(.moved(4.3, 0, 0.29)) {
        $0.drawn(k > 0 ? p.reversed() : p, depth: 0.1, .chevron)
      }
    }
  }
}

// MARK: - what stands and lies around

nonisolated extension Solids {
  mutating func rails(_ way: RailWay, _ from: Double, _ to: Double, step: Double = 1.9) {
    let n = Int(((to - from) / step).rounded(.up))
    for i in 0..<n {
      let p = way(from + Double(i) * step)
      let q = way(from + Double(i) * step + 0.5)
      at(.moved(p.x, p.y - 0.42, p.z) * .aboutY(atan2f(-(q.z - p.z), q.x - p.x))) {
        $0.box(0.9, 0.28, 4.6, 0, 0, 0, .sleeper)
      }
    }
    strip(way, from, to, 0, 5.6, -0.44, 0.7, .bed)
    strip(way, from, to, 1.35, 0.26, 0.02, 0.32, .iron)
    strip(way, from, to, -1.35, 0.26, 0.02, 0.32, .iron)
  }
  private mutating func strip(
    _ way: RailWay, _ from: Double, _ to: Double, _ off: Float, _ w: Float, _ y: Float, _ h: Float,
    _ s: RailStuff
  ) {
    let n = Int(((to - from) / 2.4).rounded(.up))
    let foot: Float = h > 0.5 ? 0.8 : 0
    let line: [(Float, Float)] = [
      (off - w / 2 - foot, y - h), (off - w / 2, y), (off + w / 2, y), (off + w / 2 + foot, y - h),
    ]
    func ring(_ i: Int) -> (V3, V3) {
      let x = Numbers.mix(from, to, Double(i) / Double(n))
      let p = way(x)
      let d = way(x + 0.2) - p
      return (p, unit3(V3(-d.z, 0, d.x)))
    }
    var a = ring(0)
    for i in 1...n {
      let b = ring(i)
      for (one, two) in zip(line, line.dropFirst()) {
        func at(_ r: (V3, V3), _ l: (Float, Float)) -> V3 { r.0 + r.1 * l.0 + V3(0, l.1, 0) }
        let (p, q, r, t) = (at(a, one), at(a, two), at(b, two), at(b, one))
        var n = unit3(cross3(q - p, t - p))
        let out = a.1 * ((one.0 + two.0) / 2 - off) + V3(0, 0.001, 0)
        if dot3(n, one.1 == two.1 ? V3(0, 1, 0) : out) < 0 { n = -n }
        quad(p, q, r, t, n, n, n, n, s)
      }
      a = b
    }
  }

  /// Each: x, z, how large.
  mutating func trees(_ list: [(Double, Double, Double)], up: Float = 0) {
    for (i, t) in list.enumerated() {
      let (x, z, k) = (Float(t.0), Float(t.1), Float(t.2))
      let i = Double(i)
      let turn =
        Mat.aboutX(Float(Numbers.rnd(i))) * .aboutY(Float(Numbers.rnd(i, 2) * 6))
        * .aboutZ(Float(Numbers.rnd(i, 3)))
      at(.moved(x, 1.9 * k - 0.9 + up, z) * turn * .sized(1.5 * k, 1.7 * k, 1.5 * k)) {
        $0.crystal(.tree)
      }
      at(.moved(x + 0.7 * k, 3 * k - 0.9 + up, z + 0.3) * turn * .sized(k, 1.1 * k, k)) {
        $0.crystal(.tree2)
      }
      at(.moved(x, 0.2 + up, z) * .sized(k, k, k)) { $0.drum(0.16, 0.24, 1.6, around: 5, .wood) }
    }
  }

  mutating func land(
    _ w: Double, _ d: Double, _ hills: Double, _ flat: (Double, Double) -> Double
  ) {
    let n = 56
    var all: [V3] = []
    all.reserveCapacity((n + 1) * (n + 1))
    for j in 0...n {
      for i in 0...n {
        let x = (Double(i) / Double(n) - 0.5) * w
        let z = (Double(j) / Double(n) - 0.5) * d
        let wave = sin(x * 0.05 + 1) * 2.4 + sin(z * 0.07 + x * 0.03) * 2.2
        let y = -1.15 + hills * flat(x, z) * (wave + Numbers.rnd(Double(all.count)) * 0.7 + 2.6)
        all.append(V3(Float(x), Float(y), Float(z)))
      }
    }
    for j in 0..<n {
      for i in 0..<n {
        let a = j * (n + 1) + i
        let b = a + n + 1
        self.flat(all[a], all[b], all[a + 1], .ground, up: true)
        self.flat(all[b], all[b + 1], all[a + 1], .ground, up: true)
      }
    }
  }

  mutating func house(_ k: Float, _ x: Float, _ z: Float) {
    at(.moved(x, -1, z) * .sized(k, k, k)) { s in
      s.box(8, 3.4, 5.4, 0, 1.7, 0, .wall)
      s.at(.moved(0, 3.3, 0) * .aboutY(.pi / 2)) {
        $0.drawn([P2(-3.4, 0), P2(3.4, 0), P2(0, 2.1)], depth: 9, .roof)
      }
      for x: Float in [-2.6, 0, 2.6] { s.box(1.2, 1.5, 0.1, x, 1.8, 2.72, .window) }
      s.box(1, 1.6, 1, 2, 5, -1, .roof)
    }
  }
  mutating func lampPost(_ x: Float, _ z: Float) {
    at(.moved(x, -1, z)) { s in
      s.box(0.18, 4.6, 0.18, 0, 2.3, 0, .black)
      s.box(1.3, 0.16, 0.16, 0.5, 4.6, 0, .black)
      s.at(.moved(1, 4.4, 0)) { $0.ball(0.3, around: 8, rows: 6, .window) }
    }
  }
}
