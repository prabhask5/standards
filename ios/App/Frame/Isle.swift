import SwiftUI

/// What arrives while the app is open: it grows out of the Dynamic Island, black, and turns to glass.
@MainActor @Observable
final class Isle {
  struct News: Identifiable {
    /// Another one with the same key takes its place.
    let key: String
    let lamp: Lamp
    let title: String
    var words: String?
    var button: String?
    /// Seconds. Nil: until it is taken back or pressed.
    var stays: Double? = 4.2
    var act: (() -> Void)?
    var id: String { key }
  }
  private(set) var shown: News?
  private var line: [News] = []
  @ObservationIgnored private var timer: Task<Void, Never>?

  func say(_ news: News) {
    line.removeAll { $0.key == news.key }
    if let now = shown, now.key != news.key, now.stays == nil, now.button != nil {
      return line.append(news)
    }
    show(news)
  }
  func take(back key: String) {
    line.removeAll { $0.key == key }
    if shown?.key == key { goes() }
  }

  private func show(_ news: News) {
    timer?.cancel()
    withAnimation(Move.isle) { shown = news }
    AccessibilityNotification.Announcement(
      [news.title, news.words].compactMap { $0 }.joined(separator: ". ")
    ).post()
    guard let stays = news.stays else { return }
    timer = Task {
      try? await Task.sleep(for: .seconds(stays))
      if !Task.isCancelled { goes() }
    }
  }
  func goes() {
    timer?.cancel()
    withAnimation(Move.isle) { shown = nil }
    guard !line.isEmpty else { return }
    timer = Task {
      try? await Task.sleep(for: .milliseconds(420))
      if !Task.isCancelled, !line.isEmpty { show(line.removeFirst()) }
    }
  }
}

struct IsleView: View {
  let isle: Isle
  @Environment(\.screen) private var screen
  @Environment(\.accessibilityReduceMotion) private var calm
  @Environment(\.accessibilityReduceTransparency) private var solid
  @State private var isGlass = false

  var body: some View {
    let news = isle.shown
    let open = news != nil
    let shape = RoundedRectangle(cornerRadius: open ? 38 : 18, style: .continuous)
    ZStack {
      if let news {
        words(news).id(news.key + news.title)
          .transition(
            calm
              ? .opacity
              : .asymmetric(
                insertion: .modifier(active: Blurred(on: true), identity: Blurred(on: false))
                  .animation(.easeOut(duration: 0.3).delay(0.16)),
                removal: .opacity.animation(.easeOut(duration: 0.12))))
      }
    }
    .frame(
      width: open ? min(screen.width - 24, 420) : 124, height: open ? 98 : 36
    )
    .background {
      shape.fill(
        Color(uiColor: Paint.plain(isGlass ? 0x060e0e : 0x000000)).opacity(
          isGlass && !solid ? 0.62 : 1))
    }
    .glassEffect(isGlass && !solid ? .regular : .identity, in: shape)
    .clipShape(shape)
    .contentShape(shape)
    .onTapGesture { act() }
    .gesture(
      DragGesture(minimumDistance: 8).onEnded {
        if $0.translation.height < -12, news?.stays != nil { isle.goes() }
      }
    )
    .environment(\.colorScheme, .dark)
    .opacity(open ? 1 : 0)
    .padding(.top, 14)
    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    .ignoresSafeArea()
    .allowsHitTesting(open)
    .task(id: open) {
      guard open else {
        isGlass = false
        return
      }
      try? await Task.sleep(for: .milliseconds(420))
      if !Task.isCancelled { withAnimation(.easeOut(duration: 0.3)) { isGlass = true } }
    }
  }

  private func act() {
    guard let news = isle.shown else { return }
    Feel.play(.tap, .relay)
    if news.act == nil || news.stays != nil { isle.goes() }
    news.act?()
  }

  private func words(_ news: Isle.News) -> some View {
    HStack(spacing: 13) {
      LampDot(lamp: news.lamp, size: 13).padding(.leading, 8)
      VStack(alignment: .leading, spacing: 1) {
        Text(news.title).type(15.5, 680).lineLimit(1)
        if let words = news.words {
          Text(words).type(13).foregroundStyle(Paint.soft).lineLimit(1)
        }
      }
      .foregroundStyle(Paint.ink)
      .frame(maxWidth: .infinity, alignment: .leading)
      if let button = news.button {
        Button(button, action: act)
          .type(14, 700).foregroundStyle(Paint.pressInk)
          .padding(.horizontal, 15).frame(minHeight: 36)
          .background(Paint.press, in: .capsule)
          .buttonStyle(Pops(most: 1.05))
      }
    }
    .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    // (the cameras stand in its upper third: words begin under them)
    .padding(.horizontal, 16).padding(.top, 30)
    .accessibilityElement(children: .combine)
  }
}

/// Words come out of a blur.
private struct Blurred: ViewModifier {
  let on: Bool
  func body(content: Content) -> some View {
    content.blur(radius: on ? 6 : 0).scaleEffect(on ? 0.86 : 1).opacity(on ? 0 : 1)
  }
}
