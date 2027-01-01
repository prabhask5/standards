import SwiftUI
import Wire

/// What one did, and what came of it: glass above the bar, one at a time. Pulled down it goes.
struct SaidView: View {
  let said: Messages
  /// How far over the lower edge.
  let over: Double
  @State private var pulled = 0.0
  @Environment(\.accessibilityReduceMotion) private var calm

  var body: some View {
    ZStack(alignment: .bottom) {
      if let it = said.shown {
        one(it)
          .id(it.key)
          .offset(y: pulled)
          .gesture(
            DragGesture(minimumDistance: 4)
              .onChanged {
                if pulled == 0 { said.hold() }
                pulled = max(-4, $0.translation.height)
                if pulled == 0 { pulled = 0.01 }
              }
              .onEnded { _ in
                let goes = pulled > 46
                said.letGo()
                if goes { said.putAway() }
                withAnimation(Move.message) { pulled = 0 }
              }
          )
          .transition(
            calm
              ? .opacity
              : .offset(y: 40).combined(with: .scale(scale: 0.9)).combined(with: .opacity))
      }
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
    .padding(.horizontal, 16)
    .padding(.bottom, over)
    .animation(
      said.shown == nil ? .easeIn(duration: 0.22) : Move.message, value: said.shown?.key
    )
    .ignoresSafeArea()
    .onChange(of: said.shown?.key) {
      pulled = 0
      guard let it = said.shown else { return }
      AccessibilityNotification.Announcement(
        [it.text, it.about].compactMap { $0 }.joined(separator: " ")
      ).post()
    }
  }

  private func one(_ it: Messages.Message) -> some View {
    HStack(spacing: 10) {
      if it.key == "bad" { Circle().fill(Paint.danger).frame(width: 10, height: 10) }
      VStack(alignment: .leading, spacing: 1) {
        Text(it.text).type(15, 650).foregroundStyle(Paint.ink)
        if let about = it.about { Text(about).type(13.5).foregroundStyle(Paint.soft) }
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      if let button = it.button {
        Button {
          Feel.play(.tap, .relay)
          said.pressButton()
        } label: {
          Text(button.label).type(15, 700).foregroundStyle(Paint.link)
            .worksAs(button.label == "Undo" ? "Undoing…" : button.label, said.isWorking)
            .padding(.horizontal, 14).frame(minHeight: 44).contentShape(.rect)
        }
        .buttonStyle(Pops(most: 1.05))
        .disabled(said.isWorking)
      }
    }
    .dynamicTypeSize(...DynamicTypeSize.accessibility2)
    .padding(.leading, 20).padding(.trailing, it.button == nil ? 20 : 6).padding(.vertical, 8)
    .frame(minHeight: 54)
    .overlay(alignment: .bottomLeading) { if it.button != nil { Left(said: said) } }
    .clipShape(.rect(cornerRadius: 27, style: .continuous))
    .glassEffect(
      .regular.tint(Glass.sheet).interactive(), in: .rect(cornerRadius: 27, style: .continuous))
  }

  /// The line of its time runs out, and stands still while it is held.
  private struct Left: View {
    let said: Messages
    @State private var part = 1.0
    var body: some View {
      Rectangle().fill(Paint.link).frame(height: 2.5)
        .scaleEffect(x: part, anchor: .leading)
        .opacity(said.goesAt == nil ? 0 : 1)
        .onChange(of: said.goesAt, initial: true) {
          guard let end = said.goesAt else { return }
          let left = max(0, (end - .now) / .seconds(1))
          part = min(1, left / 6)
          withAnimation(.linear(duration: left)) { part = 0 }
        }
        .accessibilityHidden(true)
    }
  }
}
