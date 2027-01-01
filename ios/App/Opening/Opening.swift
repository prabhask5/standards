import SwiftUI

/// The opening: the line is laid, the signal clears, the train comes past, and one flies up to where Home is seen from.
/// It lies over Home, edge to edge, and its last frame is Home's own picture.
struct Opening: View {
  let lines: [Railway.Line]
  /// How high Home's picture is.
  let picture: CGFloat
  /// It begins to fade, and Home's parts come in.
  let ends: () -> Void
  /// It is gone.
  let done: () -> Void

  @State private var film: Glide?
  @State private var fades = false
  @State private var over = false
  @State private var plays: Task<Void, Never>?
  @Environment(\.accessibilityReduceMotion) private var still

  init(
    lines: [Railway.Line], picture: CGFloat = 330, ends: @escaping () -> Void,
    done: @escaping () -> Void
  ) {
    (self.lines, self.picture, self.ends, self.done) = (lines, picture, ends, done)
  }

  /// How long it is, and what is heard and felt in it.
  static let long = 2.6
  private static let marks: [(at: Double, haptic: Haptic?, sound: Sound)] = [
    (0.08, .tick, .joint), (0.39, .tap, .latch), (0.75, .thud, .lever), (0.83, nil, .bell),
    (1.3, .rise, .by), (2.42, .success, .glass),
  ]

  var body: some View {
    ZStack {
      // the sky, until the first frame is there
      Paint.two(0x1e3438, 0xd6e6e4)
      if let film {
        RailPane(
          picture: .lines(lines), runs: true, still: false, fades: false, scale: 2, film: film,
          hero: picture)
      }
    }
    .ignoresSafeArea()
    .opacity(fades ? 0 : 1)
    .contentShape(Rectangle())
    .onTapGesture { finish() }
    .allowsHitTesting(!fades)
    .accessibilityLabel("standards")
    .accessibilityAddTraits(.isButton)
    .accessibilityHint("Ends the opening")
    .task { await begin() }
    .onDisappear { plays?.cancel() }
  }

  private func begin() async {
    guard film == nil, !over else { return }
    Feel.ready()
    guard !still, Motion.frozen == nil, await RailWorks.shared?.ready(.lines) != nil, !over else {
      return finish()
    }
    // so that the first train stands in the last frame where it is on Home
    Motion.set(4.5)
    let began = Motion.now
    film = Glide(from: 0, to: 1, began: began, long: Self.long, curve: .straight)
    plays = Task {
      for mark in Self.marks {
        try? await Task.sleep(for: .seconds(max(0, began + mark.at - Motion.now)))
        if Task.isCancelled { return }
        Feel.play(mark.haptic, mark.sound)
      }
      try? await Task.sleep(for: .seconds(max(0, began + Self.long - Motion.now)))
      if !Task.isCancelled { finish() }
    }
    // the other pictures are built meanwhile
    await RailWorks.prepare()
  }

  /// Its last frame at once, and then Home.
  private func finish() {
    guard !over else { return }
    over = true
    plays?.cancel()
    if film != nil { film = .at(1) }
    ends()
    guard film != nil else { return done() }
    withAnimation(.easeOut(duration: 0.38)) {
      fades = true
    } completion: {
      done()
    }
  }
}
