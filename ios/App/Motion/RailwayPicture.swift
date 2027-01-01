import QuartzCore
import SwiftUI

/// Something that moves a picture from outside: a hand, or an answer. It wakes the picture as it begins.
class Mover {
  fileprivate var wake: [ObjectIdentifier: () -> Void] = [:]
  fileprivate func moves(_ now: Double) -> Bool { false }
  fileprivate func fill(_ m: inout RailMoment, _ now: Double) {}
  fileprivate func wakes() { for w in wake.values { w() } }
  /// A value that goes there at once where nothing may move.
  fileprivate func glide(
    _ from: Double, _ to: Double, _ long: Double, _ curve: Glide.Curve
  ) -> Glide {
    let still = UIAccessibility.isReduceMotionEnabled || Motion.frozen != nil
    return still
      ? .at(to) : Glide(from: from, to: to, began: Motion.now, long: long, curve: curve)
  }
}

/// The lever and the points in the picture of a pull request: one value for both.
@Observable
final class Junction: Mover {
  private(set) var hand = Glide.at(0)
  private(set) var goes = Glide.at(0)
  private(set) var landed = -10.0

  /// A finger holds it there.
  func hold(_ v: Double) {
    hand = .at(min(1, max(0, v)))
    wakes()
  }
  /// It goes there by itself.
  func moves(to v: Double, in long: Double, _ curve: Glide.Curve) {
    hand = glide(lever(Motion.now), v, long, curve)
    wakes()
  }
  func lands() {
    landed = Motion.now
    wakes()
  }
  /// The answer is there: the arm clears, and the train takes the points onto main. 2.7 s.
  func throwIt() {
    if hand.to != 1 { moves(to: 1, in: 0.26, .out) }
    goes = glide(0, 1, 2.7, .straight)
    wakes()
    Feel.play(.success, .bells)
    guard goes.long > 0 else { return }
    Task {
      try? await Task.sleep(for: .milliseconds(500))
      Feel.play(.by)
    }
  }
  /// As it was, for another pull request.
  func again() {
    (hand, goes) = (.at(0), .at(0))
    wakes()
  }

  func lever(_ now: Double) -> Double { hand.value(now) }
  /// The knob, which shakes a little as it lands.
  func knob(_ now: Double) -> Double {
    let t = (now - landed) / 0.26
    guard t >= 0, t < 1, hand.to == 1 else { return lever(now) }
    return 1 - sin(t * .pi * 2) * 0.03 * (1 - t)
  }
  override fileprivate func moves(_ now: Double) -> Bool {
    !hand.ends(before: now) || !goes.ends(before: now)
  }
  override fileprivate func fill(_ m: inout RailMoment, _ now: Double) {
    m.lever = lever(now)
    m.go = goes.value(now)
    // all the way through, it is the picture of what is merged
    if goes.to == 1 { m.go = max(0.001, m.go) }
  }
}

/// The train that comes nearer on the lock and on the first screen. It plays its own sounds.
final class Approach: Mover {
  private var near = Glide.at(0), right = Glide.at(0), wrong = Glide.at(1)

  /// So many digits of so many: nearer with each.
  func near(_ n: Int, of all: Int, sounds: Bool = true) {
    let to = all > 0 ? min(1, Double(n) / Double(all)) : 0
    if sounds, n > 0 { Feel.play(.tick, .key) }
    comes(to, 0.42)
  }
  /// Face ID looks: it comes by itself.
  func faceLooks() {
    near = glide(near.value(Motion.now), 0.8, 1.5, .out)
    wakes()
  }
  private func comes(_ to: Double, _ long: Double) {
    near = glide(near.value(Motion.now), to, long, .out)
    wakes()
  }
  /// It brakes, with sparks, in front of a red signal, and goes back.
  func isWrong() {
    wrong = glide(0, 1, 0.9, .straight)
    comes(0, near.to > 0.75 && near.long > 1 ? 1.1 : 0.42)
    Feel.play(.error, .brake)
  }
  /// The signal clears, and it comes past the lens. Returns as it has gone by, after 1.35 s.
  func isRight() async {
    if near.value(Motion.now) < 0.99 {
      comes(1, 0.26)
      if near.long > 0 { try? await Task.sleep(for: .milliseconds(260)) }
    }
    Feel.play(.thud, .lever)
    right = glide(0, 1, 1.35, .straight)
    wakes()
    guard right.long > 0 else { return Feel.play(.success, .bells) }
    try? await Task.sleep(for: .milliseconds(250))
    Feel.play(.success, .bells)
    try? await Task.sleep(for: .milliseconds(170))
    Feel.play(.by)
    try? await Task.sleep(for: .milliseconds(930))
  }
  /// Far away again.
  func again() {
    (near, right, wrong) = (.at(0), .at(0), .at(1))
    wakes()
  }

  override fileprivate func moves(_ now: Double) -> Bool {
    !near.ends(before: now) || !right.ends(before: now) || !wrong.ends(before: now)
  }
  override fileprivate func fill(_ m: inout RailMoment, _ now: Double) {
    m.near = near.value(now)
    m.right = right.value(now)
    m.wrong = wrong.value(now)
  }
}

extension EnvironmentValues {
  /// Pictures stand: a sheet or another page lies over them.
  @Entry var railwayStands = false
}
extension View {
  /// For a page with a sheet over it, or one that is not in front.
  func railwayStands(_ stands: Bool) -> some View { environment(\.railwayStands, stands) }
}

// MARK: - the picture at the top of a page

/// The railway at the top of a page. `plate` is the name over the signal of a line.
struct RailwayPicture<Plate: View>: View {
  private let picture: Railway
  private let height: CGFloat
  private let junction: Junction?
  private let plate: (Int) -> Plate
  private let plates: Int
  @Environment(\.accessibilityReduceMotion) private var still
  @Environment(\.railwayStands) private var stands
  @Environment(\.scenePhase) private var phase
  @State private var seen = true

  init(
    _ picture: Railway, height: CGFloat, junction: Junction? = nil,
    @ViewBuilder plate: @escaping (Int) -> Plate
  ) {
    (self.picture, self.height, self.junction, self.plate) = (picture, height, junction, plate)
    if case .lines(let all) = picture {
      plates = min(all.count, RailLines.most)
    } else {
      plates = 0
    }
  }

  private var runs: Bool { seen && !stands && phase == .active }

  var body: some View {
    RailPane(picture: picture, runs: runs, still: still, fades: true, mover: junction)
      .frame(height: height)
      .accessibilityHidden(true)
      .overlay {
        if plates > 0, Plate.self != EmptyView.self {
          TimelineView(
            .animation(minimumInterval: 1 / 30, paused: !runs || still || Motion.spares)
          ) { _ in
            Plates(t: still || Motion.spares ? Motion.stands : Motion.now) {
              ForEach(0..<plates, id: \.self) { plate($0) }
            }
          }
        }
      }
      .onScrollVisibilityChange(threshold: 0.02) { seen = $0 }
  }

  private struct Plates: Layout {
    var t: Double
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
      proposal.replacingUnspecifiedDimensions()
    }
    func placeSubviews(
      in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()
    ) {
      let n = subviews.count
      for (i, view) in subviews.enumerated() {
        let size = view.sizeThatFits(.init(width: bounds.width - 16, height: nil))
        let p = RailLines.plate(i, of: n, t, bounds.width, bounds.height)
        // (none stands under the clock: what has no room there is in the list below)
        let x = max(8, min(bounds.width - 8 - size.width, p.x - size.width / 2 + 6))
        view.place(
          at: CGPoint(x: bounds.minX + x, y: p.y < 82 ? -1000 : bounds.minY + p.y - 28),
          anchor: .topLeading,
          proposal: ProposedViewSize(size))
      }
    }
  }
}

extension RailwayPicture where Plate == EmptyView {
  init(_ picture: Railway, height: CGFloat, junction: Junction? = nil) {
    self.init(picture, height: height, junction: junction) { _ in EmptyView() }
  }
}

extension View {
  /// A picture goes at less than a third of its page's way. `scrolled`: how far the page has gone.
  func slides(by scrolled: CGFloat) -> some View { offset(y: max(0, scrolled) * 0.3) }
}

/// A picture that fills the screen: the lock, the first screen, the first reading.
struct RailwayScreen: View {
  let picture: Railway
  var approach: Approach?
  @Environment(\.accessibilityReduceMotion) private var still
  @Environment(\.scenePhase) private var phase

  init(_ picture: Railway, approach: Approach? = nil) {
    (self.picture, self.approach) = (picture, approach)
  }

  var body: some View {
    RailPane(
      picture: picture, runs: phase != .background, still: still, fades: false, mover: approach,
      scale: 2
    )
    .ignoresSafeArea()
    .accessibilityHidden(true)
  }
}

// MARK: - what it is drawn on

struct RailPane: UIViewRepresentable {
  var picture: Railway
  var runs: Bool
  var still: Bool
  var fades: Bool
  var mover: Mover?
  /// Pixels for each point.
  var scale = 1.5
  /// The opening, and how high Home's picture is in it.
  var film: Glide?
  var hero: CGFloat?

  func makeUIView(context: Context) -> Pane { Pane() }
  func updateUIView(_ view: Pane, context: Context) {
    view.take(self, dark: context.environment.colorScheme == .dark)
  }
  static func dismantleUIView(_ view: Pane, coordinator: ()) { view.ends() }

  final class Pane: UIView {
    override class var layerClass: AnyClass { CAMetalLayer.self }
    private var what: RailPane?
    private var dark = true
    private var link: CADisplayLink?
    private var room = RailWorks.Room()
    private var came: Double?
    private var fps = 0
    /// Something changed that a picture which stands has not shown yet.
    private var owes = true

    private final class Turns {
      weak var pane: Pane?
      @objc func turn(_ link: CADisplayLink) {
        guard let pane else { return link.invalidate() }
        pane.turn(link.targetTimestamp)
      }
    }

    override init(frame: CGRect) {
      super.init(frame: frame)
      isUserInteractionEnabled = false
      isOpaque = false
      guard let metal = layer as? CAMetalLayer else { return }
      metal.device = RailWorks.shared?.device
      metal.pixelFormat = .bgra8Unorm
      metal.colorspace = CGColorSpace(name: CGColorSpace.sRGB)
      metal.isOpaque = false
      metal.framebufferOnly = true
      metal.allowsNextDrawableTimeout = true
    }
    required init?(coder: NSCoder) { nil }

    func take(_ new: RailPane, dark: Bool) {
      let old = what
      what = new
      self.dark = dark
      if old.map({ RailScene($0.picture) }) != RailScene(new.picture) {
        came = nil
        let scene = RailScene(new.picture)
        Task { [weak self] in
          await RailWorks.shared?.ready(scene)
          self?.wakes()
        }
      }
      if old?.mover !== new.mover {
        old?.mover?.wake[ObjectIdentifier(self)] = nil
        new.mover?.wake[ObjectIdentifier(self)] = { [weak self] in self?.wakes() }
      }
      if old?.scale != new.scale { setNeedsLayout() }
      wakes()
    }
    private func wakes() {
      owes = true
      link?.isPaused = !(what?.runs ?? false)
    }

    override func didMoveToWindow() {
      super.didMoveToWindow()
      guard window != nil else { return stops() }
      guard link == nil, RailWorks.shared != nil else { return }
      let turns = Turns()
      turns.pane = self
      let link = CADisplayLink(target: turns, selector: #selector(Turns.turn))
      link.add(to: .main, forMode: .common)
      self.link = link
      fps = 0
      wakes()
    }
    override func layoutSubviews() {
      super.layoutSubviews()
      guard let metal = layer as? CAMetalLayer else { return }
      let scale = what?.scale ?? 1.5
      metal.contentsScale = scale
      let size = CGSize(
        width: (bounds.width * scale).rounded(), height: (bounds.height * scale).rounded())
      if metal.drawableSize != size, size.width > 0, size.height > 0 { metal.drawableSize = size }
      wakes()
    }
    private func stops() {
      link?.invalidate()
      link = nil
    }
    func ends() {
      stops()
      what?.mover?.wake[ObjectIdentifier(self)] = nil
      what = nil
    }

    /// How many a second it needs now. Nothing: it stands.
    private func wants(_ now: Double, _ what: RailPane) -> Int {
      if what.film != nil || what.mover?.moves(now) == true { return 120 }
      if what.still || Motion.spares || Motion.frozen != nil { return 0 }
      switch what.picture {
      case .lines(let all):
        return all.contains { $0.train && $0.state == .running && $0.began == nil } ? 60 : 30
      case .ride: return 60
      case .door, .pull: return 30
      case .lost, .broke: return now - (came ?? now) < 3.6 ? 60 : 30
      case .yard(let all, _): return all.contains(.comes) ? 60 : 30
      }
    }

    private func turn(_ time: CFTimeInterval) {
      guard let what, what.runs, let works = RailWorks.shared, bounds.width > 0,
        let metal = layer as? CAMetalLayer, UIApplication.shared.applicationState != .background
      else {
        link?.isPaused = true
        return
      }
      guard works.has(RailScene(what.picture)) != nil else { return }
      let now = Motion.at(time)
      var wanted = wants(now, what)
      guard wanted > 0 || owes else {
        link?.isPaused = true
        return
      }
      if works.old || ProcessInfo.processInfo.thermalState.rawValue >= 2 {
        wanted = min(60, wanted)
      }
      if wanted != fps, wanted > 0 {
        fps = wanted
        let f = Float(wanted)
        link?.preferredFrameRateRange = CAFrameRateRange(
          minimum: min(30, f), maximum: f, preferred: f)
      }
      let began = came ?? now
      came = began
      let stands = what.still || Motion.spares || Motion.frozen != nil
      var m = RailMoment()
      m.t = stands && what.film == nil ? (Motion.frozen ?? Motion.stands) : now
      m.since = stands ? 100 : now - began
      m.dark = dark
      (m.wide, m.high) = (bounds.width, bounds.height)
      if let film = what.film {
        m.film = film.value(now)
        m.hero = (what.hero ?? bounds.height) / bounds.height
      }
      what.mover?.fill(&m, now)
      let drew = works.draw(what.picture, m, fades: what.fades, in: room) {
        metal.nextDrawable().map { ($0.texture, $0) }
      }
      if drew { owes = false }
    }
  }
}
