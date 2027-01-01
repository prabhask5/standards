import SwiftUI

/// The lever that merges. A drag or a tap throws it; the points in the picture go with it.
struct Lever: View {
  enum State: Equatable { case ready, locked, merged }

  private let word: String
  private let state: State
  private let junction: Junction
  private let why: String?
  private let act: () async throws -> Void
  private let landed: () -> Void
  private let refused: (any Error) -> Void
  private let locked: () -> Void

  @SwiftUI.State private var thrown = false
  @SwiftUI.State private var works = false
  @SwiftUI.State private var moves = false
  @SwiftUI.State private var notch = 0
  @SwiftUI.State private var pulled = false
  @SwiftUI.State private var spent = false
  @SwiftUI.State private var jolts = 0
  @SwiftUI.State private var stills: Task<Void, Never>?
  @GestureState private var held = false
  @Environment(\.accessibilityReduceMotion) private var still
  @Environment(\.colorScheme) private var scheme

  /// `act` is what it is for: what it throws is a no. `landed`: 900 ms after a yes. `why`: what VoiceOver says of a
  /// lever that is locked.
  init(
    _ word: String = "Merge", _ state: State, junction: Junction, why: String? = nil,
    act: @escaping () async throws -> Void, landed: @escaping () -> Void = {},
    refused: @escaping (any Error) -> Void = { _ in }, locked: @escaping () -> Void = {}
  ) {
    (self.word, self.state, self.junction, self.why) = (word, state, junction, why)
    (self.act, self.landed, self.refused, self.locked) = (act, landed, refused, locked)
  }

  private var done: Bool { state == .merged }

  var body: some View {
    GeometryReader { space in
      let way = max(1, space.size.width - 68)
      TimelineView(.animation(paused: !moves)) { _ in
        let v = done ? 1 : junction.knob(Motion.now)
        plate(v, way)
      }
      .contentShape(Capsule())
      .gesture(pull(way))
    }
    .frame(height: 68)
    .modifier(Jolt(times: CGFloat(jolts)))
    .animation(still ? nil : .linear(duration: 0.24), value: jolts)
    .onChange(of: held) { _, now in if !now { lets() } }
    .onChange(of: state) { _, now in
      if now != .merged { thrown = false }
    }
    .accessibilityRepresentation {
      Button(done ? "Merged" : works ? "Merging…" : word) {
        if state == .ready { throwsIt(from: 0) }
      }
      .disabled(state != .ready || thrown)
      .accessibilityHint(why ?? "")
    }
  }

  // MARK: what one sees

  private func plate(_ v: Double, _ way: CGFloat) -> some View {
    let x = CGFloat(v) * way
    let colour =
      done
      ? Paint.merged
      : state == .locked ? Paint.two(0x66756f, 0x66756f) : Paint.two(0x4cc284, 0x4cc284)
    return ZStack(alignment: .leading) {
      if done {
        Paint.merged.opacity(0.32)
      } else {
        LinearGradient(
          colors: [.clear, Paint.clear.opacity(0.55)], startPoint: .leading, endPoint: .trailing
        )
        .opacity(max(0, min(1, v)))
      }
      slot
      // the rod comes up from below the plate
      UnevenRoundedRectangle(topLeadingRadius: 5, topTrailingRadius: 5)
        .fill(
          LinearGradient(
            stops: [
              .init(color: Paint.two(0x5e6d68, 0x5e6d68), location: 0),
              .init(color: Paint.two(0xeef5f2, 0xeef5f2), location: 0.38),
              .init(color: Paint.two(0x93a39d, 0x93a39d), location: 0.62),
              .init(color: Paint.two(0x4b5854, 0x4b5854), location: 1),
            ], startPoint: .leading, endPoint: .trailing)
        )
        .frame(width: 10, height: 34)
        .offset(x: 29 + x, y: 17)
      if works {
        GoingTrain(run: 1.15, from: 0, to: way - 36, width: 52, height: 12)
          .foregroundStyle(Paint.press)
          .offset(x: 30, y: -2)
          .transition(.opacity)
      }
      words
      knob(colour).offset(x: 7 + x)
    }
    .frame(height: 68)
    .clipShape(Capsule())
    .glassEffect(.regular.interactive(state == .ready), in: .capsule)
  }

  private var slot: some View {
    Capsule()
      .fill(
        Color.black.opacity(scheme == .dark ? 0.42 : 0.2)
          .shadow(.inner(color: .black.opacity(scheme == .dark ? 0.6 : 0.35), radius: 2, y: 2))
      )
      .overlay {
        if state == .ready, !thrown, !held, !still { Sheen() }
      }
      .clipShape(Capsule())
      .frame(height: 12)
      .padding(.horizontal, 34)
  }

  private var words: some View {
    let away = thrown || done
    return ZStack {
      Text(word)
        .opacity(away ? 0 : 1).offset(y: away ? -14 : 0)
      Text(done ? "Merged" : "Merging…")
        .opacity(away ? 1 : 0).offset(y: away ? 0 : 14)
    }
    .type(18, 740)
    .lineLimit(1)
    .minimumScaleFactor(0.5)
    .foregroundStyle(state == .locked ? Paint.idle : Paint.ink)
    .shadow(color: Paint.ground, radius: 4, y: 1)
    .frame(maxWidth: .infinity)
    .padding(.horizontal, 64)
    .offset(x: away ? -14 : 14)
    .animation(still ? nil : .easeOut(duration: 0.25), value: away)
  }

  private func knob(_ colour: Color) -> some View {
    Circle()
      .fill(
        RadialGradient(
          stops: [
            .init(color: colour.mix(with: .white, by: 0.22), location: 0),
            .init(color: colour, location: 0.55),
            .init(color: colour.mix(with: .black, by: 0.55), location: 1),
          ], center: UnitPoint(x: 0.5, y: 0.44), startRadius: 0, endRadius: 38)
      )
      .overlay {
        Circle().fill(
          RadialGradient(
            colors: [.white, .white.opacity(0)], center: UnitPoint(x: 0.34, y: 0.27),
            startRadius: 0, endRadius: 12))
      }
      .overlay {
        if state == .locked {
          Shackle().stroke(Paint.two(0x081210, 0x081210).opacity(0.6), lineWidth: 3)
            .frame(width: 20, height: 22)
        } else {
          ChevronMark().fill(Paint.two(0x061e14, 0x061e14).opacity(0.75))
            .frame(width: 24, height: 20)
        }
      }
      .frame(width: 54, height: 54)
      .shadow(color: .black.opacity(0.5), radius: 7, y: 6)
  }

  // MARK: what a hand does

  private func pull(_ way: CGFloat) -> some Gesture {
    DragGesture(minimumDistance: 0)
      .updating($held) { _, held, _ in held = true }
      .onChanged { touch in
        guard !done, !thrown, !spent else { return }
        if !pulled {
          pulled = true
          if state == .locked { return isLocked() }
          Feel.play(.tap, .latch)
          stills?.cancel()
          moves = true
        }
        guard state == .ready else { return }
        // heavy to begin with, and then a little ahead of the finger
        let x = touch.translation.width / way
        let v = min(1, max(0, x < 0.16 ? x * 0.55 : 0.088 + (x - 0.16) * 1.09))
        if abs(x) > 0.015 || v > 0 { junction.hold(v) }
        let n = Int(v * 9)
        if n != notch {
          notch = n
          Feel.play(.tick, .relay)
        }
        if v > 0.74 { throwsIt(from: v) }
      }
      .onEnded { touch in
        guard state == .ready, !thrown, !spent else { return }
        let v = junction.lever(Motion.now)
        if abs(touch.translation.width / way) <= 0.015, abs(touch.translation.height) < 12 {
          throwsIt(from: 0)
        } else if v > 0.5 {
          throwsIt(from: v)
        }
      }
  }
  /// The finger is gone, also when something else took it: back it goes, if it was not thrown.
  private func lets() {
    defer {
      (pulled, spent) = (false, false)
      notch = 0
    }
    guard pulled, !thrown, state == .ready else { return }
    Task {
      // (what the end of the gesture does comes first)
      guard !thrown else { return }
      Feel.play(.tap, .latch)
      junction.moves(to: 0, in: 0.34, .out)
      stillAfter(0.36)
    }
  }
  private func stillAfter(_ seconds: Double) {
    moves = true
    stills?.cancel()
    stills = Task {
      try? await Task.sleep(for: .seconds(seconds))
      if !Task.isCancelled { moves = false }
    }
  }
  private func isLocked() {
    Feel.play(.warning, .latch)
    jolts += 1
    locked()
  }

  private func throwsIt(from v: Double) {
    guard !thrown, state == .ready else { return }
    thrown = true
    // the same touch does not throw it twice, whatever the answer
    spent = held
    stills?.cancel()
    moves = true
    Task {
      if v <= 0 { Feel.play(.rise, .rise) }
      let long = v > 0 ? 0.17 : 0.42
      junction.moves(to: 1, in: long, .into)
      if !still { try? await Task.sleep(for: .seconds(long)) }
      Feel.play(.thud, .lever)
      junction.lands()
      jolts += 1
      withAnimation(.easeOut(duration: 0.15)) { works = true }
      stillAfter(0.3)
      let began = ContinuousClock.now
      do {
        try await act()
        // a train is never cut off half way
        try? await Task.sleep(until: began + .milliseconds(still ? 300 : 1150))
        works = false
        junction.throwIt()
        try? await Task.sleep(for: .milliseconds(still ? 100 : 900))
        landed()
      } catch {
        works = false
        Feel.play(.error, .stop)
        junction.moves(to: 0, in: 0.52, .soft)
        stillAfter(0.55)
        thrown = false
        refused(error)
      }
    }
  }
}

/// A light that goes along the slot, so that one sees which way.
private struct Sheen: View {
  var body: some View {
    GeometryReader { space in
      TimelineView(.animation(minimumInterval: 1 / 60)) { _ in
        let t = Numbers.wrap(Motion.now, 2.6) / 2.6 / 0.6
        LinearGradient(
          colors: [.clear, .white.opacity(0.4), .clear], startPoint: .leading, endPoint: .trailing
        )
        .frame(width: 80)
        .offset(x: -80 + (space.size.width + 160) * CGFloat(min(1, t * t)))
      }
    }
  }
}

private nonisolated struct ChevronMark: Shape {
  func path(in r: CGRect) -> Path {
    Path { p in
      for (i, q) in [(0, 0), (0.45, 0), (1, 0.5), (0.45, 1), (0, 1), (0.55, 0.5)].enumerated() {
        let at = CGPoint(x: r.minX + q.0 * r.width, y: r.minY + q.1 * r.height)
        if i == 0 { p.move(to: at) } else { p.addLine(to: at) }
      }
      p.closeSubpath()
    }
  }
}
private nonisolated struct Shackle: Shape {
  func path(in r: CGRect) -> Path {
    let body = CGRect(x: r.minX, y: r.minY + 9, width: r.width, height: r.height - 9)
    return Path { p in
      p.addRoundedRect(in: body, cornerSize: CGSize(width: 4, height: 4))
      p.move(to: CGPoint(x: r.minX + 4, y: body.minY))
      p.addLine(to: CGPoint(x: r.minX + 4, y: r.minY + 6))
      p.addArc(
        center: CGPoint(x: r.midX, y: r.minY + 6), radius: r.width / 2 - 4,
        startAngle: .degrees(180), endAngle: .degrees(0), clockwise: false)
      p.addLine(to: CGPoint(x: r.maxX - 4, y: body.minY))
    }
  }
}
/// The plate takes the blow: 4, -2, 0.
private struct Jolt: GeometryEffect {
  var times: CGFloat
  var animatableData: CGFloat {
    get { times }
    set { times = newValue }
  }
  nonisolated func effectValue(size: CGSize) -> ProjectionTransform {
    let t = Double(times - times.rounded(.down))
    let x = t <= 0 ? 0 : sin(t * .pi * 2) * 4 * (1 - t)
    return ProjectionTransform(CGAffineTransform(translationX: x, y: 0))
  }
}
