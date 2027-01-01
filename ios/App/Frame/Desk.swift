import Core
import Foundation
import Observation
import SwiftUI
import UniformTypeIdentifiers
import Wire

/// What is on the screen and over it: where one is, what is asked, what is said. Every page has it from the environment.
@MainActor @Observable
final class Desk {
  let dash: Dashboard
  let lock: Lock
  let choices: Choices
  let ringer: Ringer
  init(_ dash: Dashboard, lock: Lock, choices: Choices, ringer: Ringer) {
    (self.dash, self.lock, self.choices, self.ringer) = (dash, lock, choices, ringer)
  }

  // MARK: Where one is

  struct Leaf: Identifiable, Equatable {
    let id: Int
    let place: Place
  }
  /// Each place of the bar has a way back of its own, and is as it was left.
  private var ways: [Place: [Leaf]] = [:]
  private(set) var root = Place.home
  private(set) var leaves: [Leaf] = [Leaf(id: 0, place: .home)]
  var top: Leaf { leaves[leaves.count - 1] }
  /// The last change was from place to place: then nothing slides.
  private(set) var isTurn = true
  /// Counts the taps on the place one is at: the page goes to its top.
  private(set) var toTop = 0
  /// Counts the times everything came anew: out of the opening, the lock, or Connect.
  private(set) var arrivals = 0
  func arrives() { arrivals += 1 }
  @ObservationIgnored private var next = 1
  private func leaf(_ place: Place) -> Leaf {
    next += 1
    return Leaf(id: next, place: place)
  }

  func go(_ place: Place) {
    guard place != top.place else { return }
    if Place.roots.contains(place) { return turn(to: place) }
    Feel.play(.tap, .latch)
    closes()
    isTurn = false
    isSmall = false
    withAnimation(Move.into) { leaves.append(leaf(place)) }
  }

  /// A place of the bar or of its menu.
  func turn(to place: Place) {
    Feel.play(.tick, .relay)
    closes()
    isSmall = false
    guard place != root else {
      guard leaves.count > 1 else {
        toTop += 1
        return
      }
      isTurn = false
      return withAnimation(Move.out) { leaves.removeLast(leaves.count - 1) }
    }
    ways[root] = leaves
    isTurn = true
    root = place
    withAnimation(Move.turn) { leaves = ways[place] ?? [leaf(place)] }
  }

  func back(byHand: Bool = false) {
    Feel.play(.tap, .latch)
    isTurn = false
    isSmall = false
    guard leaves.count > 1 else {
      // it was opened from outside: to where it belongs
      let parent = top.place.parent
      root = parent.root
      return withAnimation(Move.out) { leaves = [leaf(parent)] }
    }
    withAnimation(byHand ? Move.out : Move.out) { _ = leaves.removeLast() }
  }

  /// From a notification, a widget, a link, or the icon.
  func open(path: String) {
    let place = Place(path: path)
    closes()
    guard place != top.place else { return }
    if Place.roots.contains(place) { return turn(to: place) }
    if root != place.root {
      ways[root] = leaves
      root = place.root
      leaves = [leaf(place.root)]
    }
    go(place)
  }

  /// Everything from its beginning: another server, or none.
  func begins() {
    (over, choosing) = (nil, nil)
    ways = [:]
    replaces(.home)
  }

  /// A page in place of all, without a movement: the steps of the demo.
  func replaces(_ place: Place) {
    root = place.root
    isTurn = true
    leaves = Place.roots.contains(place) ? [leaf(place)] : [leaf(place.root), leaf(place)]
  }

  // MARK: The bar

  private(set) var isSmall = false
  func scrolled(_ id: Int, from: Double, to: Double) {
    guard id == top.id, abs(to - from) > 0.5 else { return }
    let small =
      to > from ? to > 60 && (isSmall || to - from > 1) : to < 60 ? false : isSmall && from - to < 2
    if small != isSmall { withAnimation(Move.bar) { isSmall = small } }
  }
  func grows() { if isSmall { withAnimation(Move.bar) { isSmall = false } } }

  // MARK: What is asked over a page

  enum Over: Identifiable {
    case sure(Question)
    case keypad(Ask)
    case sheet(Sheet)
    var id: UUID {
      switch self {
      case .sure(let it): it.id
      case .keypad(let it): it.id
      case .sheet(let it): it.id
      }
    }
  }
  /// What is done only after a yes.
  struct Question: Identifiable {
    let id = UUID()
    let title: String
    let line: String
    let verb: String
    var yes: () -> Void = {}
  }
  /// The dashboard's passcode, typed for one thing and kept nowhere.
  @MainActor final class Ask: Identifiable {
    let id = UUID()
    let title: String
    let line: String
    let typing: Typing
    let look: @MainActor (String) async -> Void
    /// What was typed is on its way.
    var isAsking = false
    init(
      _ title: String, _ line: String, digits: Int,
      look: @escaping @MainActor (String) async -> Void
    ) {
      (self.title, self.line, self.look) = (title, line, look)
      typing = Typing(digits: digits)
    }
  }
  /// Anything else that comes up as a sheet.
  struct Sheet: Identifiable {
    let id = UUID()
    var title: String?
    let content: AnyView
    init(_ title: String? = nil, @ViewBuilder content: () -> some View) {
      self.title = title
      self.content = AnyView(content())
    }
  }
  private(set) var over: Over?

  func asks(_ it: Over) {
    Feel.play(.tap, .glass)
    withAnimation(Move.sheet) { over = it }
  }
  func asks(_ title: String, _ line: String, _ verb: String, yes: @escaping () -> Void) {
    asks(.sure(Question(title: title, line: line, verb: verb, yes: yes)))
  }
  /// *Stay*, a tap beside it, pulled down, or another page comes. A passcode that is on its way with its request cannot
  /// be called off any more: the sheet stays until there is an answer.
  @discardableResult func closes() -> Bool {
    guard let it = over else { return true }
    if case .keypad(let ask) = it, ask.isAsking { return false }
    withAnimation(Move.leave) { over = nil }
    return true
  }
  /// The answer is there.
  func ends(_ ask: Ask) {
    ask.isAsking = false
    if case .keypad(let it) = over, it.id == ask.id { closes() }
  }
  /// Who is connected, shown with the passcode, for as long as its pages are open.
  var agents: [AgentLine]?
  /// Something is on the screen that no picture of the app switcher may have.
  var hidesInSwitcher = false
  /// Widgets, activities and shortcuts.
  @ObservationIgnored weak var outside: Outside?
  /// A passcode is being chosen, over everything.
  var choosing: Chooses?
  enum Chooses: Identifiable {
    case lock, lockOff, dashboard
    var id: Self { self }
  }
  /// *See the opening again* was pressed so many times.
  var film = 0

  // MARK: What is said

  /// What one did, above the bar.
  let said = Messages()
  /// What arrives, out of the Dynamic Island.
  let isle = Isle()

  func done(_ words: String) { said.say(.done(words)) }
  func copy(_ text: String, secret: Bool = false) {
    if secret {
      UIPasteboard.general.setItems(
        [[UTType.plainText.identifier: text]],
        options: [.localOnly: true, .expirationDate: Date.now.addingTimeInterval(120)])
    } else {
      UIPasteboard.general.string = text
    }
    Feel.play(.tap, .relay)
    done("Copied.")
  }
  /// Why something cannot be pressed.
  func says(why: String) {
    Feel.play(.warning, .latch)
    let ends = why.hasSuffix(".") || why.hasSuffix("?")
    said.say(.says(ends ? why : why + ".", key: "why"))
  }
  func refused(_ sentence: String, again: (@MainActor @Sendable () async -> Void)? = nil) {
    Feel.play(.error, .stop)
    said.say(
      .stays(
        "That was not done.", about: sentence.isEmpty ? "Nothing was changed." : sentence,
        key: "bad", button: again.map { Messages.Button("Try again", run: $0) }))
  }
}

/// The board's movements.
nonisolated enum Move {
  private static func ios(_ seconds: Double) -> Animation {
    .timingCurve(0.32, 0.72, 0, 1, duration: seconds)
  }
  static let into = ios(0.48)
  static let out = ios(0.4)
  static let turn = Animation.easeOut(duration: 0.24)
  static let bar = Animation.spring(response: 0.245, dampingFraction: 0.82)
  static let lens = Animation.spring(response: 0.25, dampingFraction: 0.5)
  static let pressed = Animation.spring(response: 0.16, dampingFraction: 0.5)
  static let sheet = Animation.spring(response: 0.29, dampingFraction: 0.82)
  static let leave = Animation.timingCurve(0.4, 0, 1, 1, duration: 0.28)
  static let message = Animation.spring(response: 0.25, dampingFraction: 0.5)
  static let isle = Animation.spring(response: 0.27, dampingFraction: 0.82)
  static let choice = Animation.spring(response: 0.225, dampingFraction: 0.5)
  static let gap = ios(0.46)
}
