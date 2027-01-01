import Core
import SwiftUI
import Wire

/// The first screen: where the dashboard is, and the token it gave. Each that is right brings the train nearer.
struct ConnectPage: View {
  /// It is connected, and the page behind may come.
  let opens: () -> Void
  @Environment(Desk.self) private var desk
  @State private var approach = Approach()
  @State private var address = ""
  @State private var token = ""
  @State private var saysAddress = Says.hint("Where your dashboard is.")
  @State private var saysToken = Says.hint("Made there under Settings, API tokens.")
  @State private var found: Door.Found?
  @State private var away = false
  @State private var sinks = false
  @Environment(\.keyboard) private var keyboard
  @Environment(\.screen) private var screen
  @FocusState private var at: Field?
  private enum Field { case address, token }
  private enum Says: Equatable {
    case hint(String)
    case asks(String)
    case right(String)
    case wrong(String)
  }
  private let door: Door
  init(door: Door = Door(), opens: @escaping () -> Void) { (self.door, self.opens) = (door, opens) }

  var body: some View {
    ZStack(alignment: .bottom) {
      RailwayScreen(.door, approach: approach).ignoresSafeArea()
        .onTapGesture { at = nil }
      Fits(most: screen.height - max(10, keyboard + 8) - 62 - 44) {
        VStack(alignment: .leading, spacing: 16) {
          Text("standards").type(32, 780).tracking(-0.48).accessibilityAddTraits(.isHeader)
          field("Address", "standards.example.com", $address, .address, saysAddress)
          field("Token", "st_…", $token, .token, saysToken)
        }
      }
      .foregroundStyle(Paint.ink)
      .padding(22)
      .glassEffect(.regular.tint(Glass.sheet), in: .rect(cornerRadius: 42, style: .continuous))
      .padding(.horizontal, 10).padding(.bottom, max(10, keyboard + 8))
      .offset(y: sinks ? 620 : 0)
      .animation(Move.leave, value: sinks)
    }
    .opacity(away ? 0 : 1)
    .onChange(of: address) {
      found = nil
      saysAddress = .hint("Where your dashboard is.")
    }
    .onChange(of: token) { saysToken = .hint("Made there under Settings, API tokens.") }
    .onChange(of: at) { was, _ in
      guard let was else { return }
      Task { await was == .address ? looks() : tries() }
    }
  }

  private func field(
    _ name: String, _ hint: String, _ text: Binding<String>, _ which: Field, _ says: Says
  ) -> some View {
    let isWrong = if case .wrong = says { true } else { false }
    return VStack(alignment: .leading, spacing: 7) {
      Text(name).type(14, 620).foregroundStyle(Paint.soft)
      HStack(spacing: 8) {
        TextField("", text: text, prompt: Text(hint).foregroundStyle(Paint.idle))
          .keyboardType(which == .address ? .URL : .asciiCapable)
          .mono(15).privacySensitive(which == .token)
          .textInputAutocapitalization(.never).autocorrectionDisabled()
          .focused($at, equals: which)
          .submitLabel(which == .address ? .next : .go)
          .onSubmit {
            // (asked again, also where nothing was changed since the last answer)
            if which == .token { Task { await tries() } }
            at = which == .address ? .token : nil
          }
          .padding(.horizontal, 16).frame(minHeight: 50)
          .background(Paint.sunk.opacity(0.7), in: .rect(cornerRadius: 18, style: .continuous))
          .overlay {
            RoundedRectangle(cornerRadius: 18, style: .continuous)
              .strokeBorder(isWrong ? Paint.danger : Paint.rule, lineWidth: isWrong ? 2 : 1)
          }
          .accessibilityLabel(name)
        Key("Paste", small: true) {
          guard let it = UIPasteboard.general.string else { return }
          text.wrappedValue = it.trimmingCharacters(in: .whitespacesAndNewlines)
          Task {
            // (the change clears what was said before)
            await Task.yield()
            await which == .address ? looks() : tries()
          }
        }
        .accessibilityLabel("Paste the \(name.lowercased())")
      }
      Group {
        switch says {
        case .hint(let words): Text(words).type(13.5).foregroundStyle(Paint.soft)
        case .asks(let words): Status(.running, words)
        case .right(let words): Status(.passed, words)
        case .wrong(let words): Status(.failed, words)
        }
      }
      .frame(minHeight: 20, alignment: .leading)
    }
  }

  /// As the address is left. The token is not sent yet, so a wrong address never sees it.
  private func looks() async {
    let typed = address
    guard !typed.isEmpty, found == nil, saysAddress != .asks("Asking it…") else { return }
    saysAddress = .asks("Asking it…")
    do {
      let it = try await door.look(at: typed)
      guard typed == address else { return }
      found = it
      saysAddress = .right("It is a standards dashboard")
      Feel.play(.tick, .joint)
      approach.near(1, of: 2)
      await tries()
    } catch {
      guard typed == address else { return }
      saysAddress = .wrong(error.words)
      Feel.play(.error, .stop)
      approach.near(0, of: 2)
    }
  }

  private func tries() async {
    let typed = token
    guard !typed.isEmpty, saysToken != .asks("Trying it…"), !sinks else { return }
    guard let found else { return await looks() }
    saysToken = .asks("Trying it…")
    do {
      let account = try await door.ask(found, token: typed)
      guard typed == token else { return }
      guard await desk.dash.enter(account, found.instance) else {
        saysToken = .wrong("This iPhone could not keep it.")
        return Feel.play(.error, .stop)
      }
      at = nil
      saysToken = .right("It opens")
      approach.near(2, of: 2)
      try? await Task.sleep(for: .milliseconds(400))
      sinks = true
      await approach.isRight()
      token = ""
      opens()
      withAnimation(.easeOut(duration: 0.5)) { away = true }
    } catch {
      guard typed == token else { return }
      if error.isToken {
        saysToken = .wrong(error.words)
      } else {
        saysToken = .hint("Made there under Settings, API tokens.")
        saysAddress = .wrong(error.words)
      }
      Feel.play(.error, .stop)
    }
  }
}
