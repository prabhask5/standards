import Foundation

/// What a picture of the railway shows. Plain values: a picture is drawn from one of these and the time.
nonisolated enum Railway: Equatable, Sendable {
  /// One line for each repository, or for each suite of a run. At most six are drawn.
  case lines([Line])
  /// A pull request: its train waits on the branch. What the lever does to it comes through a `Junction`.
  case pull(Pull)
  /// The lock and the first screen: a train comes nearer. How near comes through an `Approach`.
  case door
  /// The whole app waits: the train runs through the land.
  case ride
  /// Nothing is there: the end of the line, and a bird. It drives up once, and stands.
  case lost
  /// A page broke: a tree across the line.
  case broke
  /// The machines: up to five bays, and whether somebody waits outside.
  case yard([Bay], waits: Bool)

  enum State: Equatable, Sendable {
    case passed, failed, running, queued, standards, cancelled, none
  }

  struct Line: Equatable, Sendable {
    var state: State
    /// How far a suite is, 0 to 1, for a page that knows it. Without it a train that runs goes round and round.
    var progress: Double?
    /// The same from a clock: since when it runs, and how long all of it takes. The train then moves by itself.
    var began: Date?
    var whole: TimeInterval?
    /// A repository without CI has a signal and no train.
    var train: Bool

    init(
      _ state: State, progress: Double? = nil, began: Date? = nil, whole: TimeInterval? = nil,
      train: Bool = true
    ) {
      (self.state, self.progress, self.began, self.whole, self.train) = (
        state, progress, began, whole, train
      )
    }
  }

  enum Pull: Equatable, Sendable {
    /// It can be merged.
    case ready
    /// CI runs, or GitHub is checking.
    case waiting
    /// CI failed, or it conflicts.
    case failing
    /// Held up by standards, behind its base, or a review is due.
    case standards
    case merged, closed
  }

  enum Bay: Equatable, Sendable {
    case works, idle, asleep, comes, free
  }
}

/// A value on its way from one place to another, from the time alone. It can be asked for at any time.
nonisolated struct Glide: Equatable, Sendable {
  enum Curve: Equatable, Sendable { case straight, out, into, soft }
  var from = 0.0
  var to = 0.0
  var began = 0.0
  var long = 0.0
  var curve = Curve.out

  static func at(_ value: Double) -> Glide { Glide(from: value, to: value) }

  func value(_ now: Double) -> Double {
    guard long > 0, now < began + long else { return to }
    let t = max(0, (now - began) / long)
    let e: Double
    switch curve {
    case .straight: e = t
    case .out: e = 1 - (1 - t) * (1 - t) * (1 - t)
    case .into: e = t * t * t
    case .soft: e = t * t * (3 - 2 * t)
    }
    return from + (to - from) * e
  }
  func ends(before now: Double) -> Bool { now >= began + long }
}
