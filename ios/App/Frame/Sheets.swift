import SwiftUI

/// What is asked over a page: a sheet of glass that is pulled down to say no.
struct Sheets: View {
  @Environment(Desk.self) private var desk
  @Environment(\.screen) private var screen
  @Environment(\.accessibilityReduceMotion) private var calm
  @Environment(\.accessibilityReduceTransparency) private var solid
  @State private var pulled = 0.0
  @State private var high = 400.0

  var body: some View {
    ZStack(alignment: .bottom) {
      if let over = desk.over {
        Color.black.opacity(0.42 * max(0, 1 - max(0, pulled) / high))
          .ignoresSafeArea()
          .onTapGesture { desk.closes() }
          .accessibilityHidden(true)
          .transition(.opacity)
        VStack(spacing: 0) {
          Capsule().fill(Paint.soft.opacity(0.55)).frame(width: 38, height: 5)
            .padding(.top, 10).padding(.bottom, 12)
            .frame(maxWidth: .infinity).contentShape(.rect)
            .gesture(pull)
          inside(over)
            .padding(.horizontal, 22).padding(.bottom, 26)
        }
        .frame(maxWidth: .infinity)
        .frame(maxHeight: min(790, screen.height - 70), alignment: .top)
        .fixedSize(horizontal: false, vertical: true)
        .foregroundStyle(Paint.ink)
        .clipShape(.rect(cornerRadius: 50, style: .continuous))
        .contentShape(.rect)
        .background(
          Glass.sheet.opacity(solid ? 1 : 0.5), in: .rect(cornerRadius: 50, style: .continuous)
        )
        .glassEffect(
          .regular.tint(Glass.sheet), in: .rect(cornerRadius: 50, style: .continuous)
        )
        .onGeometryChange(for: Double.self) {
          $0.size.height
        } action: {
          high = max($0, 1)
        }
        .padding(8)
        .offset(y: pulled > 0 ? pulled : pulled / 6)
        .gesture(pull)
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityAction(.escape) { desk.closes() }
        .id(over.id)
        .transition(calm ? .opacity : .move(edge: .bottom).combined(with: .offset(y: 30)))
      }
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
    .ignoresSafeArea(.container)
    .onChange(of: desk.over?.id) { pulled = 0 }
  }

  private var pull: some Gesture {
    DragGesture(minimumDistance: 6, coordinateSpace: .global)
      .onChanged { pulled = $0.translation.height }
      .onEnded {
        if $0.translation.height > high / 3 || $0.velocity.height > 500 {
          Feel.play(.tap, .latch)
          desk.closes()
        } else {
          withAnimation(Move.out) { pulled = 0 }
        }
      }
  }

  @ViewBuilder private func inside(_ over: Desk.Over) -> some View {
    switch over {
    case .sure(let it):
      VStack(alignment: .leading, spacing: 18) {
        Fits(most: screen.height - 420) { SheetWords(it.title, it.line) }
        Keys {
          Button {
            Feel.play(.thud, .lever)
            desk.closes()
            it.yes()
          } label: {
            Text(it.verb).type(16, 680).foregroundStyle(.white).padding(.horizontal, 10)
              .frame(maxWidth: .infinity, minHeight: 54).background(Paint.sure, in: .capsule)
          }
          .buttonStyle(Pops(most: 1.035))
          .accessibilityIdentifier("yes")
          Key("Stay") {
            Feel.play(.tap, .latch)
            desk.closes()
          }
        }
      }
    case .keypad(let ask):
      VStack(spacing: 6) {
        SheetWords(ask.title, ask.line, middle: true)
        Keypad(typing: ask.typing, off: desk.far.map { $0 + "." }) { typed in
          Task { await ask.look(typed) }
        }
      }
      // (larger than this the last row of keys would lie under the edge)
      .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
    case .sheet(let it):
      VStack(alignment: .leading, spacing: 14) {
        if let title = it.title { SheetWords(title, nil) }
        Fits(most: screen.height - 260) { it.content }
      }
    }
  }
}

/// In the largest text what does not fit is scrolled. In every other size it is as it is.
struct Fits<Content: View>: View {
  let most: Double
  @ViewBuilder let content: Content
  @Environment(\.dynamicTypeSize) private var type
  @State private var high = 0.0
  var body: some View {
    if type.isAccessibilitySize {
      ScrollView {
        content.onGeometryChange(for: Double.self) {
          $0.size.height
        } action: {
          high = $0
        }
      }
      .scrollDisabled(high <= most)
      .frame(height: min(max(high, 1), max(most, 120)))
    } else {
      content
    }
  }
}

struct SheetWords: View {
  let title: String
  let line: String?
  var middle = false
  init(_ title: String, _ line: String?, middle: Bool = false) {
    (self.title, self.line, self.middle) = (title, line, middle)
  }
  var body: some View {
    VStack(alignment: middle ? .center : .leading, spacing: 6) {
      Text(title).type(21, 760).foregroundStyle(Paint.ink).accessibilityAddTraits(.isHeader)
      if let line { Linked(line).type(15, 400).foregroundStyle(Paint.soft).lineSpacing(3) }
    }
    .multilineTextAlignment(middle ? .center : .leading)
    .frame(maxWidth: .infinity, alignment: middle ? .center : .leading)
    .fixedSize(horizontal: false, vertical: true)
  }
}
