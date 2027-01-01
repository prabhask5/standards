import Foundation

// The pictures: where everything is at a time. All numbers are the board's.

/// The time, and what hands and answers have done.
nonisolated struct RailMoment: Sendable {
  /// The clock of all pictures, in seconds.
  var t = 0.0
  /// The same as a date, for a run that knows since when it runs.
  var date = Date.timeIntervalSinceReferenceDate
  /// Seconds since this picture came.
  var since = 100.0
  var dark = true
  var wide = 402.0, high = 330.0
  /// The opening, 0 to 1, and how much of its height is Home's picture.
  var film: Double?
  var hero = 1.0
  var lever = 0.0, go = 0.0
  var near = 0.0, right = 0.0, wrong = 0.0
}

nonisolated private func ss(_ a: Double, _ b: Double, _ x: Double) -> Double { Numbers.ss(a, b, x) }
nonisolated private func mix(_ a: Double, _ b: Double, _ t: Double) -> Double {
  Numbers.mix(a, b, t)
}
nonisolated private func clamp(_ x: Double, _ a: Double = 0, _ b: Double = 1) -> Double {
  Numbers.clamp(x, a, b)
}
nonisolated private func rnd(_ a: Double, _ b: Double = 0) -> Double { Numbers.rnd(a, b) }
nonisolated private func v(_ x: Double, _ y: Double, _ z: Double) -> V3 {
  V3(Float(x), Float(y), Float(z))
}
nonisolated private func mix(_ a: V3, _ b: V3, _ t: Double) -> V3 { a + (b - a) * Float(t) }

/// The six sceneries.
nonisolated enum RailScene: Int, CaseIterable, Sendable {
  case lines, pull, door, ride, lost, broke, yard

  init(_ picture: Railway) {
    switch picture {
    case .lines: self = .lines
    case .pull: self = .pull
    case .door: self = .door
    case .ride: self = .ride
    case .lost: self = .lost
    case .broke: self = .broke
    case .yard: self = .yard
    }
  }

  // MARK: built once

  func build() -> Scenery {
    var s = Scenery()
    // (taken out while it grows, so that nothing is copied)
    var solids = s.solids
    s.solids = Solids()
    switch self {
    case .lines: RailLines.build(&s, &solids)
    case .pull: RailPoints.build(&s, &solids)
    case .door: RailDoor.build(&s, &solids)
    case .ride: RailRide.build(&s, &solids)
    case .lost, .broke: RailEnd.build(&s, &solids, lost: self == .lost)
    case .yard: RailYard.build(&s, &solids)
    }
    s.solids = solids
    return s
  }
}

nonisolated extension Railway {
  /// Fills the list with this picture at this moment.
  func draw(_ m: RailMoment, past: LinesPast, _ scene: Scenery, _ shot: RailShot) {
    shot.begin(dark: m.dark)
    switch self {
    case .lines(let lines): RailLines.draw(lines, m, past, scene, shot)
    case .pull(let state): RailPoints.draw(state, m, scene, shot)
    case .door: RailDoor.draw(m, scene, shot)
    case .ride: RailRide.draw(m, scene, shot)
    case .lost, .broke: RailEnd.draw(m, lost: self == .lost, scene, shot)
    case .yard(let bays, let waits): RailYard.draw(bays, waits, m, scene, shot)
    }
    shot.end(scene)
  }
}

// MARK: - one line for each repository, or for each suite of a run

/// Where each line was when it last changed, so that it goes on from there.
nonisolated final class LinesPast {
  fileprivate struct One {
    var state: Railway.State
    var changed = -100.0
    var at = 0.0, up = 0.0
    var fromAt = 0.0, fromUp = 0.0
  }
  fileprivate var all: ContiguousArray<One> = []
}

nonisolated enum RailLines {
  static let most = 6
  static let gap = 11.0
  static let ways: [RailWay] = (0..<most).map { i in
    let z = -Double(i) * gap
    let turn = Double(i) * 0.15
    return { x in v(x, 0, z + sin(x * 0.028 + turn) * 3.2 * Numbers.ss(-10, 60, abs(x))) }
  }

  fileprivate static func build(_ s: inout Scenery, _ g: inout Solids) {
    s.lies = g.patch {
      $0.land(420, 320, 1.6) { _, z in z > -20 ? ss(70, 130, z) : ss(8, 26, -z - 46) }
    }
    s.stands = g.patch { g in
      g.trees(
        (0..<90).map { i in
          let i = Double(i)
          let far = Int(i) % 3 > 0
          return (
            rnd(i) * 230 - 100, far ? -64 - rnd(i, 5) * 60 : 13 + rnd(i, 4) * 26,
            0.9 + rnd(i, 3) * 1.3
          )
        })
      g.house(1.25, -22, -60)
      g.house(1, 30, -63)
      g.house(1.3, 58, -60)
      for x: Float in [-34, -8, 18, 44] { s.lampPost(&g, x, 5.4) }
    }
    s.own = ways.map { way in g.patch { $0.rails(way, -120, 150) } }
  }

  /// A train that runs comes, waits for nobody, and is soon back at the left. `t` in seconds.
  static let round = 15.0
  static func runs(_ t: Double, _ i: Int) -> Double {
    let u = Numbers.wrap(t + 3 + Double(i) * 47 / 9, round)
    // 9 a second up to its signal, then faster and faster, out of the picture
    guard u > 7.2 else { return -56 + u * 9 }
    let w = u - 7.2
    return 8.8 + w * 9 + w * w * 1.5
  }

  static func eye(_ n: Int, _ wide: Double, _ high: Double) -> RailEye {
    let tall = high / wide
    let k = Double(n)
    return RailEye(
      at: v(-27, 38 + k * 4, 36 + k * 3),
      to: v(7, 0.5, -(k - 1) * gap / 2 - 9 + (tall > 1.2 ? 8 : 0)),
      degrees: mix(26, 31, clamp((k - 3) / 3)) * clamp(tall * 1.06, 1, 1.6), wide: wide, high: high)
  }
  private static func breathes(_ t: Double) -> V3 { v(sin(t * 0.17) * 1.1, sin(t * 0.13) * 0.5, 0) }
  private static func mast(_ i: Int) -> V3 {
    let p = ways[i](15 - Double(i) * 1.4)
    return V3(p.x, -1, p.z - 3.6)
  }
  /// Where the name of a line stands in a picture of this size, in points from its upper left.
  static func plate(_ i: Int, of n: Int, _ t: Double, _ wide: Double, _ high: Double)
    -> SIMD2<Double>
  {
    var eye = eye(max(1, n), wide, high)
    eye.at += breathes(t)
    let p = mast(min(i, most - 1)) + V3(0, 5.5 * 1.02 + 1.9, 0)
    let c = eye.whole * V4(p.x, p.y, p.z, 1)
    guard c.w > 0 else { return .zero }
    return SIMD2(
      (Double(c.x / c.w) / 2 + 0.5) * wide, (0.5 - Double(c.y / c.w) / 2) * high)
  }

  fileprivate static func draw(
    _ all: [Railway.Line], _ m: RailMoment, _ past: LinesPast, _ scene: Scenery, _ shot: RailShot
  ) {
    let n = min(all.count, most)
    let high = m.high * m.hero
    let t = m.t
    let film = m.film.map { min(1, $0) } ?? 1
    let ms = film * 3600
    let filming = film < 1
    var home = eye(max(1, n), m.wide, high)
    var rock = breathes(t)
    (shot.near, shot.far) = (70, 185)
    if past.all.count > n { past.all.removeLast(past.all.count - n) }
    for i in 0..<n {
      let line = all[i]
      let here = !filming || ms > 1500
      if i == 0 || here { shot.put(scene.own[i], casts: false) }
      var up = line.state == .passed ? 1 : line.state == .standards ? 0.45 : 0
      var at: Double
      let k = Double(i)
      var goes = line.progress
      if let began = line.began, let whole = line.whole, whole > 0 {
        goes = min(0.96, max(0, (m.date - began.timeIntervalSinceReferenceDate) / whole))
      }
      switch line.state {
      case .running:
        if let goes {
          at = mix(-44, 8.5, clamp(goes))
        } else {
          at = runs(t, i)
          // it goes by its signal, which clears for it
          up = ss(-22, -12, at) * (1 - ss(44, 58, at))
        }
      case .passed: at = line.progress.map { mix(17, 130, ss(0, 1, $0)) } ?? 48 + k * 6
      case .failed, .standards: at = 10.6 - k * 1.4 - (line.progress ?? 0) * 30
      case .queued, .cancelled, .none: at = -9 - k * 2
      }
      // one that has changed goes on from where it was
      if past.all.count <= i {
        past.all.append(.init(state: line.state, at: at, up: up, fromAt: at, fromUp: up))
      }
      if past.all[i].state != line.state {
        past.all[i].state = line.state
        past.all[i].changed = t
        past.all[i].fromAt = past.all[i].at
        past.all[i].fromUp = past.all[i].up
      }
      let old = past.all[i]
      let ago = t - old.changed
      if ago >= 0, ago < 2.4 {
        up = old.fromUp + (up - old.fromUp) * Numbers.back(ago / 0.38)
        // a train never drives backwards: one that is past its place comes anew
        if old.fromAt <= at { at = mix(old.fromAt, at, ss(0, 1, ago / 2.4)) }
      }
      past.all[i].at = at
      past.all[i].up = up

      if here {
        let lit =
          line.state == .running
          ? 0.5 + 0.5 * sin(t * 2.6 + k) : line.state == .failed ? 0.75 + 0.25 * sin(t * 5) : 0.7
        shot.signal(
          .moved(mast(i)) * .aboutY(-0.5) * .sized(1.02, 1.02, 1.02), up: up,
          arm: arm(line.state, up), lamp: lamp(line.state), lit: lit, size: 1.02)
      }
      if filming, i == 0 {
        // the film's own train, which is Home's in the end
        if ms > 1080 {
          let f = 1 - pow(1 - clamp((ms - 1080) / 2400), 1.9)
          var front = mix(-150, 48, f)
          if line.train, at > 20 { front = mix(front, at, ss(0.72, 1, film)) }
          shot.train(ways[0], front)
        }
      } else if line.train, here {
        let on =
          line.state == .queued ? 0.12 : line.state == .failed ? (sin(t * 7) > 0 ? 1 : 0.5) : 1
        shot.train(ways[i], at, on: on)
      }
    }
    if filming {
      opening(ms, t, &home, m, high, shot)
      rock *= Float(ss(0.8, 1, film))
    }
    home.at += rock
    home.all = m.high
    shot.eye = home
    shot.sunAt = V3(home.to.x - 30, 52, home.to.z + 34)
    shot.sunTo = home.to
  }

  private static func lamp(_ s: Railway.State) -> V3 {
    switch s {
    case .passed: RailTint.passed
    case .failed: RailTint.failed
    case .running: RailTint.runs
    case .queued: RailTint.queued
    case .standards: RailTint.held
    case .cancelled, .none: RailTint.none
    }
  }
  private static func arm(_ s: Railway.State, _ up: Double) -> V3 {
    switch s {
    case .passed, .failed, .running, .queued: RailTint.mix(RailTint.red, RailTint.green, up)
    case .standards: RailTint.held
    case .cancelled, .none: RailTint.noneArm
    }
  }

  // The film: the line is laid, the signal goes up and clears, the train comes past the lens, and one flies up with it
  // to where Home is seen from. `ms` is its own clock: the whole of it is played in 2.6 s.
  private static func opening(
    _ ms: Double, _ t: Double, _ home: inout RailEye, _ m: RailMoment, _ high: Double,
    _ shot: RailShot
  ) {
    let at = ways[0](0)
    if ms < 2500 {
      let up = Numbers.back((ms - 340) / 420)
      let bounce = (ms - 1290) / 70
      let clear = ss(980, 1240, ms) + 0.14 * exp(-bounce * bounce)
      let lit = ms > 1060 ? 1 + 1.6 * exp(-(ms - 1060) / 260) : 0.5
      if ms > 340 {
        shot.signal(
          .moved(at.x - 1.9, -0.1, 3.4) * .sized(1, Float(max(0.001, up)), 1), up: clear * 0.48,
          arm: RailTint.mix(RailTint.red, RailTint.green, ss(1000, 1180, ms)),
          lamp: ms > 1060 ? RailTint.passed : RailTint.amber, lit: min(1.6, lit))
      }
    }
    shot.falls = Float(ms)
    let front = mix(-150, 48, 1 - pow(1 - clamp((ms - 1080) / 2400), 1.9))
    func whole(_ d: Double) -> Double {
      2 * atan(tan(d * .pi / 360) * high / m.high) * 180 / .pi
    }
    let a = ss(1000, 1640, ms)
    let z = ss(1900, 3560, ms)
    let e = 1 - pow(1 - z, 2.2)
    var p = mix(v(0.9, 3.4, 41), v(16, 2.4, 11), a)
    var to = mix(v(0.9, 3.1, 0), v(-14, 2.4, 0), a)
    let by = (front - 16) / 16
    let shake = ms > 1080 ? 1.2 * exp(-by * by) : 0
    p.y += Float(sin(ms * 0.09) * 0.16 * shake)
    to.y += Float(sin(ms * 0.071 + 1) * 0.2 * shake)
    p = mix(p, home.at, e)
    p.x += Float(sin(e * .pi) * 13)
    p.y += Float(sin(e * .pi) * 5)
    shot.near = Float(mix(34, 70, ss(1500, 2900, ms)))
    shot.far = Float(mix(74, 185, ss(1300, 3000, ms)))
    home.at = p
    home.to = mix(to, home.to, ss(0, 0.8, e))
    home.degrees = mix(mix(whole(26), whole(48), a), home.degrees, e)
    home.up = (m.high - high) / 2 * (1 - e)
  }
}

// MARK: - a branch joins main

nonisolated private enum RailPoints {
  static let main: RailWay = { x in v(x, 0, 0) }
  static let branch: RailWay = { x in v(x, 0, 15 * (1 - Numbers.ss(0, 1, (x + 34) / 40))) }
  static let both: RailWay = { x in x > 6 ? main(x) : branch(x) }

  static func build(_ s: inout Scenery, _ g: inout Solids) {
    s.lies = g.patch {
      $0.land(400, 300, 1.5) { _, z in ss(6, 24, z > 0 ? z - 15 : -z) }
      $0.rails(main, -130, 190)
      $0.rails(branch, -130, 6)
    }
    s.stands = g.patch { g in
      g.box(2.2, 0.7, 1.6, -3, -0.7, 5.6, .black)
      g.trees(
        (0..<70).map { i in
          let k = Double(i)
          return (
            rnd(k) * 220 - 90, i % 2 > 0 ? -12 - rnd(k, 4) * 50 : 26 + rnd(k, 5) * 20,
            0.9 + rnd(k, 3) * 1.3
          )
        })
      g.house(1.2, 20, -12)
      s.lampPost(&g, -12, 7)
    }
    s.own = [
      g.patch {
        $0.box(9, 0.3, 0.24, 4.5, 0.06, 1.3, .steel)
        $0.box(9, 0.3, 0.24, 4.5, 0.06, -1.3, .steel)
      },
      g.patch {
        $0.box(0.34, 4, 0.34, 0, 2, 0, .steel)
        $0.at(.moved(0, 4.2, 0)) { $0.ball(0.62, around: 14, rows: 10, .red) }
      },
    ]
  }

  static func draw(_ state: Railway.Pull, _ m: RailMoment, _ scene: Scenery, _ shot: RailShot) {
    let g = m.go
    let merged = state == .merged
    let stands = merged && g <= 0
    let ok = state == .ready || g > 0 || merged
    let thrown = merged ? 1 : m.lever
    shot.put(
      scene.own[0], .moved(-4, 0, 0) * .aboutY(Float(mix(0.055, -0.02, ss(0.15, 0.8, thrown)))),
      casts: false)
    shot.put(scene.own[1], .moved(-3, -0.8, 5.6) * .aboutZ(Float(mix(0.62, -0.62, thrown))))
    let up = stands ? 1 : g > 0 ? Numbers.back(g / 0.16) : 0
    let lamp: V3 =
      up > 0.5
      ? RailTint.passed
      : ok
        ? RailTint.queued
        : state == .failing
          ? RailTint.failed
          : state == .waiting ? RailTint.runs : state == .closed ? RailTint.none : RailTint.held
    shot.signal(
      .moved(-26, -1, 19.5) * .aboutY(-0.6) * .sized(1.2, 1.2, 1.2), up: up,
      arm: RailTint.mix(RailTint.red, RailTint.green, up), lamp: lamp,
      lit: 0.6 + 0.4 * sin(m.t * 2.4),
      size: 1.2)
    let f = stands ? 1 : clamp((g - 0.14) / 0.86)
    if state != .closed {
      shot.train(both, -29 + f * f * (stands ? 70 : 150), on: ok ? 1 : 0.35)
    }
    let k = ss(0.1, 1, f) * (stands ? 0.55 : 1)
    shot.eye = RailEye(
      at: v(-52 + k * 30 + sin(m.t * 0.2) * 0.8, 25 - k * 7, 48 - k * 6),
      to: v(-13 + k * 38, 0.5, 5 - k * 5), degrees: 25 * clamp(m.high / m.wide * 1.15, 1, 2),
      wide: m.wide, high: m.high)
    (shot.near, shot.far) = (64, 170)
    shot.sunAt = V3(-40, 52, 36)
    shot.sunTo = v(-10 + k * 30, 0, 0)
  }
}

// MARK: - the lock: a train comes down the line towards one

nonisolated private enum RailDoor {
  static let way: RailWay = { x in v(sin(-x * 0.012) * 9 * Numbers.ss(20, 190, -x), 0, x) }

  static func build(_ s: inout Scenery, _ g: inout Solids) {
    s.lies = g.patch {
      $0.land(420, 460, 2.4) { x, _ in ss(9, 34, abs(x)) }
      $0.rails(way, -240, 40)
    }
    s.stands = g.patch { g in
      g.trees(
        (0..<80).map { i in
          let k = Double(i)
          return (
            (i % 2 > 0 ? 1 : -1) * (13 + rnd(k) * 40), -rnd(k, 3) * 210, 1 + rnd(k, 5) * 1.5
          )
        })
      for i in 0..<6 { s.lampPost(&g, -6.4, -20 - Float(i) * 30) }
    }
  }

  static func draw(_ m: RailMoment, _ scene: Scenery, _ shot: RailShot) {
    let right = m.right
    let z = right > 0 ? mix(-34, 62, pow(right, 2.2)) : mix(-178, -34, m.near)
    shot.train(way, z, coaches: 3)
    let up = right > 0 ? Numbers.back(right / 0.22) : 0
    shot.signal(
      .moved(7.2, -1, -40) * .aboutY(0.12) * .sized(-1.5, 1.5, 1.5), up: up,
      arm: RailTint.mix(RailTint.red, RailTint.green, up),
      lamp: up > 0.5 ? RailTint.passed : RailTint.failed,
      lit: m.wrong > 0 ? 1 : 0.6 + 0.3 * sin(m.t * 2), size: 1.5)
    if m.wrong > 0, m.wrong < 1 {
      for i in 0..<90 {
        let k = Double(i)
        let l = Numbers.wrap(rnd(k) + m.wrong * 3, 1)
        let side = i % 2 > 0 ? 1.4 : -1.4
        shot.puff(
          v(
            side * (1 + l * (1.2 + rnd(k, 2))), 0.1 + l * 2.4 * rnd(k, 3) - l * l * 1.8,
            z - 3 - rnd(k, 4) * 8 + l * 7), 0.5, RailTint.spark, 1 - m.wrong)
      }
    }
    let shake = right > 0 ? sin(right * 90) * 0.12 * ss(0.55, 0.85, right) : 0
    let wide = clamp(m.wide / m.high, 0.5, 1.6)
    shot.eye = RailEye(
      at: v(mix(3.1, 3.6, ss(0.5, 1, right)), 3.6 + shake, 21),
      to: v(0.4, mix(4.1, -5.4, clamp((m.high / m.wide - 1.4) / 0.7)) + shake, -40),
      degrees: mix(34, 26, clamp((wide - 0.5) / 1.1)) * 1.05, wide: m.wide, high: m.high)
    shot.shade = 60
    (shot.near, shot.far) = (60, 250)
    shot.sunAt = V3(-34, 50, 20)
    shot.sunTo = V3(0, 0, -30)
  }
}

// MARK: - under way: while the whole app waits

nonisolated private enum RailRide {
  static let way: RailWay = { x in v(x, 0, 0) }

  static func build(_ s: inout Scenery, _ g: inout Solids) {
    s.lies = g.patch { $0.land(420, 240, 1.5) { _, z in ss(8, 34, -z) * 0.9 } }
    s.own = [
      g.patch { $0.rails(way, -100, 104, step: 2) },
      g.patch { g in
        g.trees(
          (0..<46).map { i in
            let k = Double(i)
            return (
              rnd(k) * 200 - 100, i % 4 > 0 ? -15 - rnd(k, 2) * 45 : 9 + rnd(k, 4) * 6,
              i % 4 > 0 ? 0.9 + rnd(k, 3) * 1.4 : 0.42
            )
          })
        g.house(1.2, -30, -17)
      },
      g.patch {
        $0.box(0.34, 11, 0.34, 0, 4.5, 0, .wood)
        $0.box(0.22, 0.22, 4, 0, 9, 0, .wood)
        $0.box(0.22, 0.22, 3, 0, 8, 0, .wood)
      },
    ]
  }

  static func draw(_ m: RailMoment, _ scene: Scenery, _ shot: RailShot) {
    let t = m.t
    let gone = t * 34
    shot.put(scene.own[0], .moved(Float(-Numbers.wrap(gone, 2)), 0, 0), casts: false)
    for i in 0..<2 {
      shot.put(
        scene.own[1], .moved(Float(200 - Numbers.wrap(gone + Double(i) * 200, 400)), 0, 0))
    }
    for i in 0..<7 {
      shot.put(
        scene.own[2], .moved(Float(95 - Numbers.wrap(gone + Double(i) * 28, 196)), -1, -5.6))
    }
    let x = 80 - Numbers.wrap(gone, 170)
    let up = 1 - ss(24, 46, x)
    shot.signal(
      .moved(Float(x), -1, -4.6) * .aboutY(-0.55) * .sized(1.15, 1.15, 1.15), up: up,
      arm: RailTint.mix(RailTint.red, RailTint.green, up),
      lamp: up > 0.5 ? RailTint.passed : RailTint.failed,
      lit: 0.8, size: 1.15)
    shot.train(
      { a in way(a - gone + 14) }, gone, coaches: 3, roll: t * 3.1)
    let n = m.high / m.wide
    shot.eye = RailEye(
      at: v(22 + sin(t * 0.3) * 3, 7 + n * 5, 40 + n * 7), to: v(2, 2 + n * 1.2, -3),
      degrees: n > 1.6 ? 28 : 28 * clamp(n * 1.2, 0.8, 1.5), wide: m.wide, high: m.high)
    (shot.near, shot.far) = (60, 170)
    shot.sunAt = V3(-26, 50, 34)
    shot.sunTo = .zero
  }
}

// MARK: - the end of the line, and a tree across it

nonisolated private enum RailEnd {
  static let way: RailWay = { x in v(x, 0, 0) }

  static func build(_ s: inout Scenery, _ g: inout Solids, lost: Bool) {
    s.lies = g.patch { g in
      g.land(420, 260, 1.5) { _, z in ss(9, 34, -z) }
      g.rails(way, -120, lost ? 13 : 120)
      guard lost else { return }
      for (k, stuff) in [RailStuff.yellow, .rose, .white].enumerated() {
        for i in 0..<26 {
          let (i, k) = (Double(i), Double(k))
          g.at(
            .moved(
              v(17 + rnd(i, k) * 24, -0.1 + rnd(i, k + 7) * 0.5, -8 + rnd(i, k + 3) * 18))
          ) { $0.ball(0.22, around: 6, rows: 5, stuff) }
        }
      }
    }
    s.stands = g.patch { g in
      g.trees(
        (0..<60).map { i in
          let k = Double(i)
          return (
            rnd(k) * 180 - 90, i % 3 > 0 ? -16 - rnd(k, 2) * 40 : 9 + rnd(k, 4) * 9,
            i % 3 > 0 ? 0.9 + rnd(k, 3) * 1.3 : 0.42
          )
        })
      guard lost else { return }
      g.at(.moved(13, 0, 0)) { b in
        for z: Float in [1.5, -1.5] {
          b.box(0.5, 4.2, 0.5, 0, 1.6, z, .iron)
          b.box(3.2, 0.4, 0.4, 1.3, 1.2, z, .iron)
        }
        b.box(0.7, 1.3, 5, -0.1, 3, 0, .red)
        b.box(0.74, 1.32, 0.9, -0.1, 3, 0, .white)
      }
    }
    s.own = [
      g.patch { g in
        if lost {
          g.at(.sized(1.25, 0.9, 0.8)) { $0.ball(0.5, around: 10, rows: 8, .black) }
          g.at(.moved(0.6, 0.42, 0)) { $0.ball(0.32, around: 8, rows: 6, .black) }
          g.at(.moved(1, 0.4, 0) * .aboutZ(-.pi / 2)) {
            $0.drum(0.001, 0.1, 0.4, around: 5, .black)
          }
          g.box(0.8, 0.1, 0.4, -0.8, 0.1, 0, .black)
        } else {
          g.at(.moved(0, 1.7, -1) * .aboutX(.pi / 2)) { $0.drum(0.75, 1.15, 17, around: 9, .wood) }
          g.trees([(0, 9, 2.1), (1.6, 7, 1.6), (-1.7, 8, 1.5)])
        }
      }
    ]
  }

  static func draw(_ m: RailMoment, lost: Bool, _ scene: Scenery, _ shot: RailShot) {
    let t = m.t
    let e = clamp(m.since / 3.4)
    let come = 1 - (1 - e) * (1 - e) * (1 - e)
    if lost {
      shot.train(way, mix(-46, 11.4, come))
      let h = Numbers.wrap(m.since, 5.2)
      let hop = h > 3.6 && h < 4.1 ? sin((h - 3.6) / 0.5 * .pi) : 0
      let turn = -0.4 + ss(3.6, 3.95, h) * 0.9 - ss(5.0, 5.2, h) * 0.9
      let looks = ss(1.6, 1.7, h) * (1 - ss(1.9, 2, h)) * -0.5
      shot.put(
        scene.own[0],
        .moved(v(13, 4.2 + hop * 1.4, 0)) * .aboutY(Float(turn)) * .aboutZ(Float(looks))
      )
    } else {
      // once it stands, nothing moves but the crown
      shot.train(way, mix(-52, 8, come), on: e < 1 && sin(m.since * 4) < 0 ? 0.35 : 1)
      let d = ss(0.12, 0.3, e)
      let b = (e - 0.34) / 0.05
      shot.signal(
        .moved(6, -1, -5) * .aboutY(-0.5) * .sized(1.15, 1.15, 1.15),
        up: 1 - d - 0.12 * exp(-b * b), arm: RailTint.mix(RailTint.green, RailTint.red, d),
        lamp: d > 0.5 ? RailTint.failed : RailTint.passed, lit: 0.9, size: 1.15)
      shot.put(
        scene.own[0],
        .moved(16, 0, 0) * .aboutX(Float(sin(t * 1.4) * 0.012)) * .aboutY(0.28))
    }
    let n = m.high / m.wide
    shot.eye = RailEye(
      at: v(-13 + sin(t * 0.2), 11 + n * 5, 42 + n * 9), to: v(5, 1.4, 0),
      degrees: 27 * clamp(n * 1.25, 0.85, 1.5), wide: m.wide, high: m.high)
    (shot.near, shot.far) = (60, 170)
    shot.sunAt = V3(-26, 50, 34)
    shot.sunTo = .zero
  }
}

// MARK: - the yard of the machines

nonisolated private enum RailYard {
  static let ways: [RailWay] = (0..<5).map { i in
    let z = Double(i - 2) * 8
    return { x in v(x, 0, z * Numbers.ss(-60, -8, x)) }
  }

  static func build(_ s: inout Scenery, _ g: inout Solids) {
    s.lies = g.patch { g in
      g.land(400, 300, 1.5) { _, z in ss(20, 40, abs(z)) }
      for (i, way) in ways.enumerated() { g.rails(way, i == 2 ? -130 : -58, 60) }
    }
    s.stands = g.patch { g in
      for i in 0..<5 {
        let z = Float(i - 2) * 8
        g.box(26, 0.5, 8, 25, 8.4, z, i % 2 > 0 ? .roof : .wall)
        g.box(0.5, 9, 0.5, 12.4, 4, z - 4, .iron)
      }
      g.box(0.5, 9, 0.5, 12.4, 4, 20, .iron)
      g.box(1, 9.4, 40, 38, 4, 0, .wall)
      g.trees(
        (0..<40).map { i in
          let k = Double(i)
          return (
            rnd(k) * 180 - 90, i % 2 > 0 ? -34 - rnd(k, 2) * 30 : 32 + rnd(k, 4) * 20,
            1 + rnd(k, 3)
          )
        })
    }
    s.own = [g.patch { $0.ball(0.5, around: 12, rows: 8, .lamp) }]
  }

  static func draw(
    _ bays: [Railway.Bay], _ waits: Bool, _ m: RailMoment, _ scene: Scenery, _ shot: RailShot
  ) {
    for i in 0..<5 {
      let bay = i < bays.count ? bays[i] : nil
      if let bay, bay != .free {
        let on = bay == .works ? 1 : bay == .idle ? 0.3 : 0.0
        let back = bay == .comes ? -26 + min(26, m.since * 8) : 0
        shot.train(ways[i], 9 + back, on: on, coaches: 1)
      }
      let light: V3 =
        switch bay {
        case .works: RailTint.runs
        case .idle, .asleep: RailTint.none
        case .comes: RailTint.queued
        case .free, nil: RailTint.passed
        }
      let at = v(12.2, 8.9, Double(i - 2) * 8)
      shot.put(
        scene.own[0], .moved(at), casts: false, lamp: V4(light.x, light.y, light.z, 1))
      shot.puff(
        at, 5, light,
        (bay == .works ? 0.7 + 0.3 * sin(m.t * 2.6 + Double(i)) : 0.6) * mix(0.5, 1, shot.look.glow)
      )
    }
    if waits { shot.train(ways[2], -46, on: 0.2, coaches: 1) }
    let n = m.high / m.wide
    shot.eye = RailEye(
      at: v(-44 + sin(m.t * 0.15), 28, 40), to: v(4, 1, 0),
      degrees: 34 * clamp(n * 1.3, 0.9, 1.6), wide: m.wide, high: m.high)
    (shot.near, shot.far) = (74, 180)
    shot.sunAt = V3(-34, 52, 34)
    shot.sunTo = .zero
  }
}
