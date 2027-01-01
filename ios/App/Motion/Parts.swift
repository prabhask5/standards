import SwiftUI

// What moves on a page, and the little train.

/// The train of every wait, 140 by 28. Its windows are open.
nonisolated struct TrainShape: Shape {
  func path(in r: CGRect) -> Path {
    var p = Path()
    for x in [0.0, 44] { p.addRect(CGRect(x: x, y: 2, width: 40, height: 18)) }
    p.move(to: CGPoint(x: 88, y: 2))
    p.addLine(to: CGPoint(x: 118, y: 2))
    p.addCurve(
      to: CGPoint(x: 140, y: 17), control1: CGPoint(x: 132, y: 2), control2: CGPoint(x: 138, y: 11))
    p.addLine(to: CGPoint(x: 140, y: 20))
    p.addLine(to: CGPoint(x: 88, y: 20))
    p.closeSubpath()
    var holes = Path()
    for x in [5.0, 16, 27, 49, 60, 71, 93, 104] {
      holes.addRect(CGRect(x: x, y: 6, width: 7, height: 6))
    }
    holes.move(to: CGPoint(x: 116, y: 6))
    holes.addLine(to: CGPoint(x: 120, y: 6))
    holes.addQuadCurve(to: CGPoint(x: 129, y: 12), control: CGPoint(x: 126, y: 7))
    holes.addLine(to: CGPoint(x: 116, y: 12))
    holes.closeSubpath()
    p = p.subtracting(holes)
    for x in [9.0, 31, 53, 75, 97, 122] {
      p.addEllipse(in: CGRect(x: x - 4, y: 19, width: 8, height: 8))
    }
    return p.applying(
      CGAffineTransform(translationX: r.minX, y: r.minY)
        .scaledBy(x: r.width / 140, y: r.height / 28))
  }
}

/// It goes from one place to another, again and again. From the time alone, so all that run go together.
struct GoingTrain: View {
  /// Seconds for one run.
  var run: Double
  var from: CGFloat
  var to: CGFloat
  var width: CGFloat
  var height: CGFloat
  @Environment(\.accessibilityReduceMotion) private var still
  @State private var came = Motion.now

  var body: some View {
    if still {
      TrainShape().frame(width: width, height: height).offset(x: (from + to) / 2)
    } else {
      TimelineView(.animation) { _ in
        let t = Numbers.wrap(Motion.now - came, run) / run
        TrainShape().frame(width: width, height: height).offset(x: from + (to - from) * t)
      }
    }
  }
}

/// A line of the railway, and a train along it: what a page shows above its shape while it is read.
private struct PassingTrain: View {
  var body: some View {
    GeometryReader { space in
      ZStack(alignment: .bottomLeading) {
        Track().stroke(Paint.rule, style: StrokeStyle(lineWidth: 1.5, dash: [5, 6]))
          .frame(height: 1.5)
        Rectangle().fill(Paint.idle).frame(height: 1.5).offset(y: -1.5)
        GoingTrain(run: 1.25, from: -66, to: space.size.width, width: 66, height: 13)
          .foregroundStyle(Paint.press).offset(y: -2)
      }
      .frame(maxHeight: .infinity, alignment: .bottom)
    }
    .frame(height: 15)
    .clipped()
  }
  private nonisolated struct Track: Shape {
    func path(in r: CGRect) -> Path {
      Path {
        $0.move(to: CGPoint(x: r.minX, y: r.midY))
        $0.addLine(to: CGPoint(x: r.maxX, y: r.midY))
      }
    }
  }
}

// MARK: - the lens

/// The large lamp of a run, a test, a machine: a ribbed lens.
struct BigLamp: View {
  let lamp: Lamp
  var size: CGFloat = 46
  init(_ lamp: Lamp, size: CGFloat = 46) { (self.lamp, self.size) = (lamp, size) }

  var body: some View {
    let colour = lamp.isHollow ? Paint.idle : lamp.colour
    let k = size / 46
    Circle()
      .fill(
        RadialGradient(
          stops: [
            .init(color: colour.mix(with: .white, by: 0.18), location: 0),
            .init(color: colour, location: 0.45),
            .init(color: colour.mix(with: .black, by: 0.55), location: 1),
          ], center: .center, startRadius: 0, endRadius: 32.5 * k)
      )
      .overlay {
        Canvas { context, size in
          let middle = CGPoint(x: size.width / 2, y: size.height / 2)
          for r in stride(from: 5 * k, to: size.width / 2, by: 5 * k) {
            context.stroke(
              Path(
                ellipseIn: CGRect(x: middle.x - r, y: middle.y - r, width: 2 * r, height: 2 * r)),
              with: .color(.white.opacity(0.17)), lineWidth: 1)
          }
        }
      }
      .overlay {
        Circle().fill(
          RadialGradient(
            colors: [.white.opacity(0.85), .white.opacity(0)],
            center: UnitPoint(x: 0.36, y: 0.28), startRadius: 0, endRadius: 7.5 * k))
      }
      .overlay {
        Circle().stroke(Color.black.opacity(0.35), lineWidth: 3 * k).blur(radius: 2 * k)
          .offset(y: -1.5 * k).clipShape(Circle())
      }
      .frame(width: size, height: size)
      .background {
        Circle().fill(Paint.ground.mix(with: Paint.two(0x7d8d87, 0x7d8d87), by: 0.4)).padding(
          -3 * k)
      }
      .background { Circle().fill(colour).padding(2 * k).blur(radius: 12 * k) }
      .animation(.easeOut(duration: 0.3), value: lamp)
      .accessibilityHidden(true)
  }
}

// MARK: - waits

extension View {
  /// On the words of a button: what it does, and a train under it, from 120 ms on.
  func worksAs(_ word: String, _ works: Bool) -> some View {
    modifier(WorksAs(word: word, works: works))
  }
  /// Under a switch or a field while it asks.
  func waitsBelow(_ works: Bool) -> some View { modifier(WaitsBelow(works: works)) }
  /// Over the shape of a page: a train along its top, and its light over the bars. It goes as the page is there.
  func readsOver(_ reads: Bool) -> some View { modifier(ReadsOver(reads: reads)) }
}

/// True from 120 ms after something began to work until it has ended.
private struct Late: ViewModifier {
  let works: Bool
  @Binding var shows: Bool
  func body(content: Content) -> some View {
    content.task(id: works) {
      if works {
        try? await Task.sleep(for: .milliseconds(120))
        if Task.isCancelled { return }
      }
      withAnimation(.easeOut(duration: 0.22)) { shows = works }
    }
  }
}

private struct WorksAs: ViewModifier {
  let word: String
  let works: Bool
  @State private var shows = false
  @Environment(\.accessibilityReduceMotion) private var still

  func body(content: Content) -> some View {
    content
      .opacity(shows ? 0 : 1)
      .offset(y: shows && !still ? -10 : 0)
      .overlay {
        Text(word).lineLimit(1).fixedSize()
          .opacity(shows ? 1 : 0)
          .offset(y: shows || still ? 0 : 10)
          .accessibilityHidden(!works)
      }
      .overlay(alignment: .bottom) {
        if shows, !still {
          GeometryReader { space in
            ZStack(alignment: .bottomLeading) {
              Capsule().frame(height: 1.5).opacity(0.35)
              GoingTrain(run: 1.1, from: -34, to: space.size.width, width: 34, height: 8)
                .offset(y: -1)
            }
            .frame(maxHeight: .infinity, alignment: .bottom)
            .clipped()
          }
          .frame(minWidth: 56)
          .frame(height: 9)
          .offset(y: 10)
          .transition(.opacity)
        }
      }
      .modifier(Late(works: works, shows: $shows))
      .allowsHitTesting(!works)
  }
}

private struct WaitsBelow: ViewModifier {
  let works: Bool
  @State private var shows = false
  @Environment(\.accessibilityReduceMotion) private var still

  func body(content: Content) -> some View {
    content
      .overlay(alignment: .bottom) {
        if shows {
          GeometryReader { space in
            let w = space.size.width
            if still {
              Capsule().fill(Paint.moving)
            } else {
              TimelineView(.animation) { _ in
                let t = 0.5 - 0.5 * cos(Motion.now / 0.9 * .pi)
                Capsule().fill(Paint.moving).frame(width: w * 0.4).offset(x: w * 0.6 * t)
              }
            }
          }
          .frame(height: 3)
          .padding(.horizontal, 8)
          .offset(y: 7)
          .transition(.opacity)
        }
      }
      .modifier(Late(works: works, shows: $shows))
  }
}

private struct ReadsOver: ViewModifier {
  let reads: Bool
  @State private var shows = false
  @Environment(\.accessibilityReduceMotion) private var still
  @Environment(\.colorScheme) private var scheme

  func body(content: Content) -> some View {
    content
      .overlay(alignment: .top) {
        if shows, !still {
          GeometryReader { space in
            let w = space.size.width
            ZStack(alignment: .topLeading) {
              PassingTrain().offset(y: -17)
              TimelineView(.animation) { _ in
                let t = Numbers.wrap(Motion.now, 1.25) / 1.25
                light.frame(width: 170, height: 620)
                  .offset(x: -66 + (w + 66) * t)
              }
              .frame(width: w, height: 620, alignment: .topLeading)
              .clipped()
            }
          }
          .allowsHitTesting(false)
          .accessibilityHidden(true)
          .transition(.opacity.animation(.easeOut(duration: 0.45).delay(0.1)))
        }
      }
      .modifier(Late(works: reads, shows: $shows))
  }
  private var light: some View {
    LinearGradient(
      colors: [
        .clear,
        scheme == .dark ? Paint.two(0xfff0bd, 0xfff0bd).opacity(0.22) : .white.opacity(0.75),
        .clear,
      ], startPoint: .leading, endPoint: .trailing
    )
    .clipShape(Cone())
  }
  private nonisolated struct Cone: Shape {
    func path(in r: CGRect) -> Path {
      Path {
        $0.move(to: CGPoint(x: r.minX, y: r.minY))
        $0.addLine(to: CGPoint(x: r.minX + r.width * 0.34, y: r.minY))
        $0.addLine(to: CGPoint(x: r.maxX, y: r.maxY))
        $0.addLine(to: CGPoint(x: r.minX + r.width * 0.3, y: r.maxY))
        $0.closeSubpath()
      }
    }
  }
}

// MARK: - a run's lines

/// Each suite as a train on its line, as long as it took, and the line of now.
struct RunWay: View {
  struct Suite: Equatable, Identifiable {
    var name: String
    var lamp: Lamp
    /// Seconds after the run began. No `to`: it runs, and grows by itself.
    var from: Double
    var to: Double?
    /// What stands at its right: how long it took.
    var words: String
    /// It was never begun: only its outline.
    var never = false
    var id: String { name }
  }
  let suites: [Suite]
  /// How long the whole picture is, in seconds.
  let whole: Double
  /// Since when it runs, while it does.
  var began: Date?
  @Environment(\.accessibilityReduceMotion) private var still

  init(_ suites: [Suite], whole: Double, began: Date? = nil) {
    (self.suites, self.whole, self.began) = (suites, max(1, whole), began)
  }

  var body: some View {
    TimelineView(.animation(minimumInterval: still ? 1 : 1 / 30, paused: began == nil)) { time in
      let now = began.map { time.date.timeIntervalSince($0) }
      Grid(alignment: .leading, horizontalSpacing: 8, verticalSpacing: 7) {
        ForEach(suites) { suite in
          GridRow {
            Text(suite.name).type(13).lineLimit(1).frame(maxWidth: 110, alignment: .leading)
            bar(suite, now)
            Text(suite.words).type(12.5).monospacedDigit().foregroundStyle(Paint.soft)
              .gridColumnAlignment(.trailing)
          }
          .frame(minHeight: 22)
          .accessibilityElement(children: .ignore)
          .accessibilityLabel("\(suite.name), \(suite.lamp.word), \(suite.words)")
        }
      }
    }
  }

  private func bar(_ suite: Suite, _ now: Double?) -> some View {
    Canvas { context, size in
      let w = size.width
      let a = min(1, max(0, suite.from / whole))
      let z = min(1, max(a, (suite.to ?? now ?? suite.from) / whole))
      context.fill(
        Path(CGRect(x: 0, y: 12.5, width: w, height: 2)), with: .color(Paint.rule))
      context.fill(
        Path(CGRect(x: 0, y: 12.5, width: w * a, height: 2)), with: .color(Paint.soft.opacity(0.55))
      )
      let body = CGRect(x: w * a, y: 2, width: max(5, w * (z - a)), height: 11)
      let shape = UnevenRoundedRectangle(
        topLeadingRadius: 3, bottomLeadingRadius: 3, bottomTrailingRadius: 3, topTrailingRadius: 7)
      let colour = suite.lamp.isHollow ? Paint.idle : suite.lamp.colour
      if suite.never {
        context.stroke(
          shape.path(in: body.insetBy(dx: 0.75, dy: 0.75)), with: .color(colour), lineWidth: 1.5)
      } else {
        context.fill(shape.path(in: body), with: .color(colour))
        var x = body.minX + 4
        while x + 4 <= body.maxX - 6 {
          context.fill(
            Path(CGRect(x: x, y: 5, width: 4, height: 4)), with: .color(.white.opacity(0.36)))
          x += 8
        }
      }
      if let now {
        context.fill(
          Path(CGRect(x: w * min(1, now / whole) - 0.75, y: 0, width: 1.5, height: size.height)),
          with: .color(Paint.moving.opacity(0.55)))
      }
    }
    .frame(height: 16)
    .frame(maxWidth: .infinity)
  }
}

/// How far the first reading is, with a train at the end of it.
struct LineToGo: View {
  let progress: Double
  @Environment(\.accessibilityReduceMotion) private var still
  init(_ progress: Double) { self.progress = min(1, max(0, progress)) }

  var body: some View {
    GeometryReader { space in
      let x = space.size.width * progress
      ZStack(alignment: .bottomLeading) {
        Capsule().fill(Paint.ink.opacity(0.18)).frame(height: 3)
        Capsule().fill(Paint.clear).frame(width: x, height: 3)
        TrainShape().foregroundStyle(Paint.press).frame(width: 65, height: 13)
          .offset(x: max(0, x - 60), y: -2)
      }
      .frame(maxHeight: .infinity, alignment: .bottom)
      .animation(still ? nil : .timingCurve(0.32, 0.72, 0, 1, duration: 0.6), value: progress)
    }
    .frame(height: 20)
    .accessibilityElement()
    .accessibilityLabel("Read so far")
    .accessibilityValue(progress.formatted(.percent.precision(.fractionLength(0))))
  }
}

/// The end of the line, small: where a list has nothing.
struct EndOfLine: View {
  var body: some View {
    Canvas { context, _ in
      func line(_ points: [(Double, Double)], _ colour: Color, _ wide: Double, dash: [CGFloat] = [])
      {
        var p = Path()
        p.addLines(points.map { CGPoint(x: $0.0, y: $0.1) })
        context.stroke(
          p, with: .color(colour),
          style: StrokeStyle(lineWidth: wide, lineCap: dash.isEmpty ? .round : .butt, dash: dash))
      }
      line([(0, 34), (112, 34)], Paint.idle, 2.5)
      line([(4, 39), (108, 39)], Paint.rule, 5, dash: [7, 10])
      line([(112, 34), (120, 12), (128, 34)], Paint.idle, 3)
      line([(120, 34), (120, 10)], Paint.idle, 3)
      context.fill(
        Path(roundedRect: CGRect(x: 110, y: 6, width: 20, height: 11), cornerRadius: 2),
        with: .color(Paint.danger))
      context.fill(
        Path(CGRect(x: 117, y: 6, width: 6, height: 11)),
        with: .color(Paint.two(0xfafcfa, 0xfafcfa)))
    }
    .frame(width: 148, height: 44)
    .accessibilityHidden(true)
  }
}

// MARK: - small movements

extension View {
  /// It shakes its head each time the number changes. 3 for what cannot be pressed, 14 for a wrong passcode.
  func shakes(_ times: Int, _ far: CGFloat = 3) -> some View {
    modifier(Shakes(times: times, far: far))
  }
  /// Home's parts as the opening ends: one after the other, from 46 below.
  func comesIn(_ nth: Int, _ there: Bool) -> some View { modifier(ComesIn(nth: nth, there: there)) }
}

private struct Shakes: ViewModifier {
  let times: Int
  let far: CGFloat
  @Environment(\.accessibilityReduceMotion) private var still
  func body(content: Content) -> some View {
    content.modifier(Wobble(t: CGFloat(times), far: still ? 0 : far))
      .animation(.linear(duration: far > 8 ? 0.5 : 0.3), value: times)
  }
  private struct Wobble: GeometryEffect {
    var t: CGFloat
    var far: CGFloat
    var animatableData: CGFloat {
      get { t }
      set { t = newValue }
    }
    nonisolated func effectValue(size: CGSize) -> ProjectionTransform {
      let u = t - t.rounded(.down)
      // -1, 0.86, -0.57, 0.36, 0
      let x = u <= 0 ? 0 : -sin(Double(u) * .pi * 4) * Double(1 - u * 0.8)
      return ProjectionTransform(CGAffineTransform(translationX: CGFloat(x) * far, y: 0))
    }
  }
}

private struct ComesIn: ViewModifier {
  let nth: Int
  let there: Bool
  @Environment(\.accessibilityReduceMotion) private var still
  func body(content: Content) -> some View {
    content
      .opacity(there || still ? 1 : 0)
      .offset(y: there || still ? 0 : 46)
      .animation(
        still ? nil : .timingCurve(0.2, 0.9, 0.25, 1, duration: 0.62).delay(Double(nth) * 0.045),
        value: there)
  }
}

/// A row that is done with: a little to the left, and then off to the right, above the others.
struct ShuntsOff: Transition {
  func body(content: Content, phase: TransitionPhase) -> some View {
    content
      .modifier(Leaves(t: phase == .didDisappear ? 1 : 0))
      .opacity(phase == .willAppear ? 0 : 1)
      .zIndex(phase == .didDisappear ? 2 : 0)
  }
  private struct Leaves: GeometryEffect {
    var t: Double
    var animatableData: Double {
      get { t }
      set { t = newValue }
    }
    nonisolated func effectValue(size: CGSize) -> ProjectionTransform {
      let back = Numbers.ss(0, 0.18, t) * -10
      let u = Numbers.clamp((t - 0.18) / 0.82)
      let x = back + u * u * (Double(size.width) * 1.08 + 10)
      return ProjectionTransform(CGAffineTransform(translationX: x, y: 0))
    }
  }
}
extension Transition where Self == ShuntsOff {
  static var shuntsOff: ShuntsOff { ShuntsOff() }
}

/// A thing grows a little under the finger. `by`: 1.035 for a button, 1.12 for a round one, 1.13 for a key.
struct Pressed: ButtonStyle {
  var by: CGFloat = 1.035
  @Environment(\.accessibilityReduceMotion) private var still
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .scaleEffect(configuration.isPressed && !still ? by : 1)
      .animation(.spring(response: 0.158, dampingFraction: 0.5), value: configuration.isPressed)
  }
}

// MARK: - from what the app knows

nonisolated extension Railway.State {
  init(_ lamp: Lamp) {
    self =
      switch lamp {
      case .passed, .ready, .merged, .fixed, .reviewed: .passed
      case .failed, .failing, .timedOut, .conflicts: .failed
      case .running, .checking, .stopping: .running
      case .queued, .held, .waiting: .queued
      case .standards: .standards
      case .cancelled: .cancelled
      default: .none
      }
  }
}
nonisolated extension Railway.Pull {
  init(_ lamp: Lamp) {
    self =
      switch lamp {
      case .ready: .ready
      case .merged: .merged
      case .closed: .closed
      case .failing, .failed, .conflicts: .failing
      case .waiting, .checking, .running, .draft: .waiting
      default: .standards
      }
  }
}
