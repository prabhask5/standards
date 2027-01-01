import SwiftUI

/// How large the screen is, and how much of it the clock takes.
struct ScreenSize: Equatable {
  var width = 402.0
  var height = 874.0
  var top = 59.0
  var bottom = 34.0
}
extension EnvironmentValues {
  @Entry var screen = ScreenSize()
  /// Which page of the way this is.
  @Entry var leaf = 0
  /// Whether the page is the one that is looked at. What moves on and on rests otherwise.
  @Entry var seen = true
  /// Whether VoiceOver reads the page: not one that lies under another, a sheet or the lock.
  @Entry var isHeard = true
  /// How much of the screen the keyboard takes.
  @Entry var keyboard = 0.0
  /// A field that is typed into is brought over the keyboard.
  @Entry var reveal = Reveal()
}

/// What the round button at a page's right has.
struct PageChoice: Identifiable {
  let words: String
  let sign: String
  let act: () -> Void
  var id: String { words }
  init(_ words: String, _ sign: String, act: @escaping () -> Void) {
    (self.words, self.sign, self.act) = (words, sign, act)
  }
}

/// Brings a field over the keyboard. It is the same as long as the page is.
struct Reveal: Equatable {
  var leaf = -1
  var way: ScrollViewProxy?
  static func == (a: Reveal, b: Reveal) -> Bool { a.leaf == b.leaf }
  func callAsFunction(_ field: Namespace.ID) {
    guard let way else { return }
    Task {
      // (the keyboard is on its way)
      try? await Task.sleep(for: .milliseconds(280))
      withAnimation(.smooth(duration: 0.25)) { way.scrollTo(field, anchor: .center) }
    }
  }
}

/// A page: what stands at its top, its title on the picture's lower edge, and its parts. It scrolls; its title goes
/// into the bar at the top, and the bar at the bottom gets small.
struct Page<Hero: View, Under: View, Content: View>: View {
  let title: String
  var sub: Text?
  /// As high as the picture is; 0 without one.
  var high = 0.0
  /// It is read for the first time: its own shape is there, and a train over it.
  var reads = false
  /// Pulled down, it is read again.
  var again: (() async -> Void)?
  /// What the round button at the right has.
  var more: [PageChoice] = []
  let hero: Hero
  let under: Under
  let content: Content

  @Environment(Desk.self) private var desk
  @Environment(\.leaf) private var leaf
  @Environment(\.keyboard) private var keyboard
  @Environment(\.screen) private var screen
  @Environment(\.dynamicTypeSize) private var type
  @Environment(\.isHeard) private var isHeard
  @State private var at = ScrollPosition(edge: .top)
  @State private var scrolled = 0.0
  @State private var isUnder = false

  init(
    _ title: String, sub: Text? = nil, high: Double = 0, reads: Bool = false,
    more: [PageChoice] = [], again: (() async -> Void)? = nil,
    @ViewBuilder hero: () -> Hero, @ViewBuilder under: () -> Under,
    @ViewBuilder content: () -> Content
  ) {
    (self.title, self.sub, self.high, self.reads) = (title, sub, high, reads)
    (self.more, self.again) = (more, again)
    (self.hero, self.under, self.content) = (hero(), under(), content())
  }

  private var goesBack: Bool {
    !Place.roots.contains(desk.leaves.first { $0.id == leaf }?.place ?? .home)
  }
  private var picture: Double { high == 0 ? 0 : type.isAccessibilitySize ? 230 : high }

  var body: some View {
    ScrollViewReader { way in
      scroll.environment(\.reveal, Reveal(leaf: leaf, way: way))
    }
  }

  private var scroll: some View {
    ScrollView {
      VStack(alignment: .leading, spacing: 0) {
        if picture > 0 {
          hero
            .frame(maxWidth: .infinity).frame(height: picture)
            .visualEffect { view, g in
              let y = -g.frame(in: .scrollView).minY
              return view.offset(y: y > 0 ? y * 0.7 : 0)
            }
        }
        VStack(alignment: .leading, spacing: 0) {
          head
          content
        }
        .padding(.top, picture > 0 ? -40 : goesBack ? 116 : 68)
        .frame(maxWidth: .infinity, alignment: .leading)
        .readsOver(reads)
      }
      .padding(.bottom, max(126, keyboard + 30))
      // (hidden from outside the scroll view, its rows would still be read aloud)
      .accessibilityHidden(!isHeard)
    }
    .scrollPosition($at)
    .scrollIndicators(.hidden)
    .scrollDismissesKeyboard(.interactively)
    .ignoresSafeArea(.container)
    .onScrollGeometryChange(for: Double.self) {
      $0.contentOffset.y + $0.contentInsets.top
    } action: {
      desk.scrolled(leaf, from: $0, to: $1)
      let under = $1 > (picture > 0 ? picture - 60 : 40)
      if under != isUnder { withAnimation(.easeOut(duration: 0.25)) { isUnder = under } }
    }
    .onChange(of: desk.toTop) {
      if desk.top.id == leaf { withAnimation(.easeOut(duration: 0.35)) { at.scrollTo(edge: .top) } }
    }
    .refreshable { await again?() }
    .background { Paint.ground.ignoresSafeArea() }
    .overlay(alignment: .top) { bar.accessibilityHidden(!isHeard) }
  }

  private var head: some View {
    VStack(alignment: .leading, spacing: 6) {
      Text(title).type(type.isAccessibilitySize ? 26 : 32, 780).tracking(-0.48)
        .foregroundStyle(Paint.ink)
        .contentTransition(.numericText())
        .accessibilityAddTraits(.isHeader)
      if let sub { sub.type(15).foregroundStyle(Paint.soft).lineSpacing(3) }
      under
    }
    .fixedSize(horizontal: false, vertical: true)
    .padding(.horizontal, 20)
    .padding(.bottom, 16)
  }

  /// The way back, the title once it has gone up, and what else there is.
  private var bar: some View {
    HStack(spacing: 10) {
      if goesBack {
        RoundKey("chevron.left", "Back") { desk.back() }.accessibilityIdentifier("back")
      } else {
        Color.clear.frame(width: 44, height: 44)
      }
      Text(title).type(16, 700).foregroundStyle(Paint.ink).lineLimit(1)
        .frame(maxWidth: .infinity)
        .opacity(isUnder ? 1 : 0).offset(y: isUnder ? 0 : 8)
        .accessibilityHidden(true)
      if more.isEmpty {
        Color.clear.frame(width: 44, height: 44)
      } else {
        Menu {
          ForEach(more) { one in
            Button(one.words, systemImage: one.sign) {
              Feel.play(.tick, .relay)
              one.act()
            }
          }
        } label: {
          Image(systemName: "ellipsis").font(.system(size: 19, weight: .semibold))
            .foregroundStyle(Paint.ink)
            .frame(width: 44, height: 44).contentShape(.circle)
        }
        .glassEffect(.regular.tint(Glass.round).interactive(), in: .circle)
        .accessibilityLabel("More of it")
      }
    }
    .padding(.horizontal, 16)
    .padding(.top, 62)
    .padding(.bottom, 10)
    .background {
      LinearGradient(
        stops: [.init(color: Paint.ground, location: 0.55), .init(color: .clear, location: 1)],
        startPoint: .top, endPoint: .bottom
      )
      .opacity(isUnder ? 0.94 : 0)
      .allowsHitTesting(false)
    }
    .ignoresSafeArea()
  }
}

extension Page where Hero == EmptyView {
  init(
    _ title: String, sub: Text? = nil, reads: Bool = false, more: [PageChoice] = [],
    again: (() async -> Void)? = nil, @ViewBuilder under: () -> Under,
    @ViewBuilder content: () -> Content
  ) {
    self.init(
      title, sub: sub, reads: reads, more: more, again: again, hero: { EmptyView() }, under: under,
      content: content)
  }
}
extension Page where Hero == EmptyView, Under == EmptyView {
  init(
    _ title: String, sub: Text? = nil, reads: Bool = false, more: [PageChoice] = [],
    again: (() async -> Void)? = nil, @ViewBuilder content: () -> Content
  ) {
    self.init(
      title, sub: sub, reads: reads, more: more, again: again, hero: { EmptyView() },
      under: { EmptyView() }, content: content)
  }
}
extension Page where Under == EmptyView {
  init(
    _ title: String, sub: Text? = nil, high: Double, reads: Bool = false, more: [PageChoice] = [],
    again: (() async -> Void)? = nil, @ViewBuilder hero: () -> Hero,
    @ViewBuilder content: () -> Content
  ) {
    self.init(
      title, sub: sub, high: high, reads: reads, more: more, again: again, hero: hero,
      under: { EmptyView() }, content: content)
  }
}
