import SwiftUI

/// What is typed on the keys, for the phone's own lock and for the dashboard. It stays in here, and is gone as soon as
/// it was looked at.
@MainActor @Observable
final class Typing {
  var digits: Int
  fileprivate(set) var typed = ""
  /// Under the dots.
  var says = ""
  fileprivate(set) var checking = false
  /// The keys rest until then.
  var rests: Date?
  /// Counts the wrong ones: each shakes the dots.
  fileprivate(set) var wrong = 0
  var count: Int { typed.count }

  init(digits: Int = 6) { self.digits = digits }

  func fail(_ words: String = "Not that one.") {
    wrong += 1
    clear(words)
  }
  func clear(_ words: String = "") {
    typed = ""
    checking = false
    says = words
  }
}

struct Keypad: View {
  let typing: Typing
  /// At the left of the 0: words, or Face ID's sign.
  var spare: String?
  var spareSign: String?
  var onSpare: () -> Void = {}
  /// Why no key is taken.
  var off: String?
  /// All digits are there. Whoever looks at them calls `fail` or goes away.
  let done: (String) -> Void
  @Environment(\.accessibilityReduceMotion) private var calm

  var body: some View {
    VStack(spacing: 0) {
      HStack(spacing: typing.digits > 8 ? 8 : 15) {
        ForEach(0..<typing.digits, id: \.self) { i in Dot(on: i < typing.count) }
      }
      .frame(height: 38)
      .shakes(typing.wrong, 14)
      .accessibilityElement()
      .accessibilityLabel("\(typing.count) of \(typing.digits) typed")
      Text(off ?? typing.says).type(14, 620).foregroundStyle(Paint.ink).monospacedDigit()
        .lineLimit(1).minimumScaleFactor(0.6)
        .frame(height: 22)
        .accessibilityIdentifier("tells")
      GlassEffectContainer(spacing: 10) {
        Grid(horizontalSpacing: 24, verticalSpacing: 13) {
          ForEach(0..<3, id: \.self) { line in
            GridRow { ForEach(1..<4, id: \.self) { key("\(line * 3 + $0)") } }
          }
          GridRow {
            if let spareSign {
              Button(action: onSpare) {
                Image(systemName: spareSign).font(.system(size: 26)).frame(width: 76, height: 76)
                  .contentShape(.circle)
              }
              .buttonStyle(Pops()).accessibilityLabel(spare ?? "")
            } else if let spare {
              word(spare, action: onSpare)
            } else {
              Color.clear.frame(width: 76, height: 1)
            }
            key("0")
            word("Delete") {
              guard !typing.typed.isEmpty, !typing.checking else { return }
              Feel.play(.tick, .key)
              typing.typed.removeLast()
            }
          }
        }
      }
      .padding(.top, 14)
    }
    .foregroundStyle(Paint.ink)
    .dynamicTypeSize(.large)
    .task(id: typing.rests) { await rest() }
  }

  private func key(_ digit: String) -> some View {
    let barred = typing.rests != nil || off != nil
    return Button {
      press(digit)
    } label: {
      Text(digit).type(30, 450).frame(width: 76, height: 76).contentShape(.circle)
    }
    .buttonStyle(Pops(most: 1.13))
    .glassEffect(.regular.tint(Glass.round).interactive(), in: .circle)
    .disabled(barred)
    .opacity(barred ? 0.36 : 1)
    .accessibilityIdentifier("key \(digit)")
  }

  private func press(_ digit: String) {
    guard !typing.checking, typing.typed.count < typing.digits else { return }
    typing.says = ""
    Feel.play(.tick, .key)
    typing.typed += digit
    guard typing.typed.count == typing.digits else { return }
    typing.checking = true
    let all = typing.typed
    Task {
      // the last dot is seen before anything else happens
      try? await Task.sleep(for: .milliseconds(160))
      done(all)
    }
  }

  private func word(_ words: String, action: @escaping () -> Void) -> some View {
    Button(action: action) {
      Text(words).type(15, 650).lineLimit(1).minimumScaleFactor(0.7)
        .frame(width: 76, height: 76).contentShape(.rect)
    }
    .buttonStyle(Pops())
  }

  /// *Too many wrong tries. Again in 0:30*, counting down.
  private func rest() async {
    guard let until = typing.rests else { return }
    while !Task.isCancelled {
      let left = Int(until.timeIntervalSinceNow.rounded(.up))
      guard left > 0 else {
        typing.rests = nil
        typing.says = ""
        return
      }
      typing.says =
        "Too many wrong tries. Again in \(left / 60):\(String(format: "%02d", left % 60))"
      try? await Task.sleep(for: .seconds(1))
    }
  }

  private struct Dot: View {
    let on: Bool
    @State private var large = false
    @Environment(\.accessibilityReduceMotion) private var calm
    var body: some View {
      Circle().strokeBorder(Paint.ink, lineWidth: 1.5)
        .background { Circle().fill(on ? Paint.ink : .clear) }
        .frame(width: 14, height: 14)
        .scaleEffect(large ? 1.45 : 1)
        .onChange(of: on) {
          guard on, !calm else { return }
          large = true
          withAnimation(.spring(response: 0.3, dampingFraction: 0.5)) { large = false }
        }
    }
  }
}
