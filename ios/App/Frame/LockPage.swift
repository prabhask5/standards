import Core
import SwiftUI

/// The locked app: a line that comes to one's eye, and the train on it nearer with each digit. Face ID looks first; the
/// keys come only when it does not know the face.
struct LockPage: View {
  let lock: Lock
  /// The opening still plays over it: Face ID looks once it is over.
  let waits: Bool
  /// The page behind may come.
  let opens: () -> Void
  let disconnect: () -> Void
  @Environment(\.scenePhase) private var phase
  @Environment(\.accessibilityReduceMotion) private var calm
  @State private var approach = Approach()
  @State private var typing = Typing()
  @State private var isOpening = false
  @State private var away = false
  @State private var misses = 0
  /// The keys stay away until Face ID has looked.
  @State private var hasLooked = false

  private var looks: Bool {
    lock.face == .looks || lock.face == .knew || lock.usesFace && lock.hasFace && !hasLooked
  }

  var body: some View {
    ZStack(alignment: .bottom) {
      RailwayScreen(.door, approach: approach).ignoresSafeArea()
      VStack(spacing: 4) {
        Keypad(
          typing: typing, spare: lock.usesFace && lock.hasFace ? "Face ID" : nil,
          spareSign: lock.usesFace && lock.hasFace ? "faceid" : nil
        ) {
          Feel.play(.tap, .relay)
          Task { await look() }
        } done: { typed in
          Task { await took(typed) }
        }
        Button("Disconnect this iPhone", action: disconnect)
          .type(15, 650).foregroundStyle(Paint.danger)
          .frame(minHeight: 44)
          .opacity(misses >= 5 ? 1 : 0)
          .disabled(misses < 5)
          .accessibilityHidden(misses < 5)
      }
      .padding(.bottom, 20)
      .offset(y: looks || isOpening ? 90 : 0)
      .opacity(looks || isOpening || waits ? 0 : 1)
      .allowsHitTesting(!looks && !isOpening)
      .accessibilityHidden(looks)
      .animation(calm ? .easeOut(duration: 0.2) : Move.into, value: looks)
      .animation(.easeOut(duration: 0.38), value: isOpening)
      if looks, !isOpening {
        Color.clear.contentShape(.rect)
          .onTapGesture {
            hasLooked = true
            lock.useKeys()
          }
          .accessibilityLabel("Face ID looks. Shows the keys.")
          .accessibilityAddTraits(.isButton)
      }
    }
    .opacity(away ? 0 : 1)
    .ignoresSafeArea()
    .task {
      typing.digits = lock.digits
      typing.rests = lock.rests
      await look()
    }
    .onChange(of: waits) { Task { await look() } }
    .onChange(of: phase) {
      if phase == .active, lock.face == .no { Task { await look() } }
    }
    .onChange(of: typing.count) {
      if !isOpening { approach.near(typing.count, of: typing.digits) }
    }
    .onChange(of: lock.face) { _, face in
      switch face {
      case .looks: approach.faceLooks()
      case .knew: Task { await goes() }
      case .failed:
        approach.isWrong()
        typing.says = "Not recognised."
        AccessibilityNotification.Announcement("Not recognised.").post()
      case .no: break
      }
    }
  }

  private func took(_ typed: String) async {
    switch await lock.enter(typed) {
    case .right: await goes()
    case .wrong:
      misses += 1
      approach.isWrong()
      typing.fail()
    case .rests:
      misses = 5
      approach.isWrong()
      typing.fail("")
      typing.rests = lock.rests
    }
  }

  private func look() async {
    guard lock.usesFace, phase == .active, !isOpening, !waits else { return }
    typing.clear()
    await lock.look("It opens standards.")
    hasLooked = true
  }

  private func goes() async {
    guard !isOpening else { return }
    isOpening = true
    await approach.isRight()
    opens()
    withAnimation(.easeOut(duration: calm ? 0.2 : 0.5)) { away = true }
    try? await Task.sleep(for: .milliseconds(calm ? 200 : 500))
    lock.opened()
  }
}

/// A passcode is chosen: first the one there is, where there is one, then a new one, then the same once more. For the
/// iPhone's own lock and for the dashboard.
struct ChoosePage: View {
  let what: Desk.Chooses
  let leaves: () -> Void
  @Environment(Desk.self) private var desk
  @Environment(\.screen) private var screen
  @State private var typing = Typing()
  @State private var step = Step2.new
  /// The dashboard's own, which goes with the new one.
  @State private var was: String?
  @State private var first: String?
  @State private var offers = false

  private enum Step2 { case now, new, again }
  private var isWeb: Bool { what == .dashboard }

  private var title: String {
    switch step {
    case .now: "The one you have"
    case .new: "Choose a passcode"
    case .again: "Once more"
    }
  }
  private var line: String {
    switch step {
    case .now: what == .lockOff ? "Then the lock is off." : "Then you choose the new one."
    case .new:
      isWeb
        ? "Six digits, or more. It opens the web app on every device."
        : "Six digits, or more. It is this iPhone’s own."
    case .again: "The same digits, to be sure."
    }
  }

  var body: some View {
    ZStack(alignment: .top) {
      Paint.ground.ignoresSafeArea()
      if offers {
        offer
      } else {
        VStack(spacing: 0) {
          VStack(spacing: 6) {
            Text(title).type(28, 780).accessibilityAddTraits(.isHeader)
            Text(line).type(15.5, 400).foregroundStyle(Paint.soft)
          }
          .multilineTextAlignment(.center)
          .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
          .frame(minHeight: 96, alignment: .top)
          Spacer(minLength: 16).frame(maxHeight: 46)
          Keypad(
            typing: typing,
            spare: step == .new && typing.digits < Lock.longest ? "Longer" : nil
          ) {
            Feel.play(.tick, .relay)
            withAnimation(Move.choice) { typing.digits += 1 }
          } done: { typed in
            Task { await took(typed) }
          }
          Spacer(minLength: 0)
        }
        .padding(.horizontal, 24).padding(.top, 128)
      }
    }
    .foregroundStyle(Paint.ink)
    .ignoresSafeArea()
    .overlay(alignment: .topLeading) {
      if !offers {
        RoundKey("chevron.left", "Back") {
          Feel.play(.tap, .latch)
          leaves()
        }
        .padding(.leading, 16).padding(.top, screen.top + 3)
      }
    }
    .onAppear {
      if isWeb || desk.lock.isOn {
        step = .now
        typing.digits =
          isWeb ? max(desk.dash.page(.session).value?.digits ?? 6, 6) : desk.lock.digits
        typing.rests = isWeb ? nil : desk.lock.rests
      }
    }
  }

  private func to(_ next: Step2, digits: Int, says: String = "") {
    typing.clear(says)
    typing.digits = digits
    withAnimation(.easeOut(duration: 0.2)) { step = next }
  }
  private func wrong(_ words: String = "Not that one.") {
    Feel.play(.error, .brake)
    typing.fail(words)
  }

  private func took(_ typed: String) async {
    switch step {
    case .now where isWeb:
      switch await desk.dash.press(Deed.checkPasscode.with(passcode: typed)) {
      case .done:
        was = typed
        to(.new, digits: 6)
      case .wrongPasscode: wrong()
      case .wait(let seconds):
        wrong("")
        typing.rests = Date().addingTimeInterval(Double(seconds))
      case .busy: typing.clear()
      case let other:
        leaves()
        desk.fails(other)
      }
    case .now:
      switch await desk.lock.enter(typed) {
      case .right:
        if what == .lockOff {
          desk.lock.switchOff()
          Feel.play(.success, .bell)
          desk.done("The lock is off.")
          leaves()
        } else {
          to(.new, digits: 6)
        }
      case .wrong: wrong()
      case .rests:
        wrong("")
        typing.rests = desk.lock.rests
      }
    case .new:
      first = typed
      to(.again, digits: typed.count)
    case .again:
      guard typed == first else {
        first = nil
        wrong()
        return to(.new, digits: typed.count, says: "Those were two different ones.")
      }
      if isWeb { await changes(typed) } else { await chooses(typed) }
    }
  }

  private func changes(_ typed: String) async {
    guard let was else { return leaves() }
    let outcome = await desk.dash.press(Deed.changePasscode(to: typed).with(passcode: was))
    leaves()
    if case .done = outcome {
      Feel.play(.success, .bell)
      desk.done("The dashboard’s passcode is changed.")
      await desk.dash.page(.session).read()
    } else {
      desk.fails(outcome)
    }
  }

  private func chooses(_ typed: String) async {
    let had = desk.lock.isOn
    guard await desk.lock.choose(typed) else {
      leaves()
      return desk.refused("This iPhone could not keep it.")
    }
    Feel.play(.success, .bell)
    if !had, desk.lock.hasFace, !desk.choices.wasOffered {
      withAnimation(.easeOut(duration: 0.2)) { offers = true }
    } else {
      desk.done(had ? "The passcode is changed." : "The lock is on.")
      leaves()
    }
  }

  private var offer: some View {
    VStack(spacing: 14) {
      Spacer()
      Image(systemName: "faceid").font(.system(size: 76, weight: .light)).accessibilityHidden(true)
      Text("Open with Face ID?").type(28, 780).accessibilityAddTraits(.isHeader)
      Text("Then it is asked first, and your passcode when it is not you, or it can’t see you.")
        .type(15.5, 400).foregroundStyle(Paint.soft)
      Spacer()
      Key("Use Face ID", .main) {
        desk.choices.wasOffered = true
        Task {
          let may = await desk.lock.useFace(true, why: "It opens standards.")
          desk.done(may ? "Face ID opens it now." : "The lock is on.")
          leaves()
        }
      }
      Key("Not now") {
        desk.choices.wasOffered = true
        desk.done("The lock is on.")
        leaves()
      }
    }
    .multilineTextAlignment(.center)
    .padding(.horizontal, 24).padding(.bottom, 36)
  }
}
