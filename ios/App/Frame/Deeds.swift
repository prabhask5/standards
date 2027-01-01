import Core
import SwiftUI
import Wire

// How something is pressed: asked first where nothing takes it back, with the passcode where it needs one, waited for,
// and then said what came of it.

/// A question before it is done.
struct Sure {
  let title: String
  let line: String
  let verb: String
  init(_ title: String, _ line: String, _ verb: String) {
    (self.title, self.line, self.verb) = (title, line, verb)
  }
}

extension Desk {
  /// Why nothing can be asked of the server now.
  var far: String? { dash.canAsk ? nil : dash.whyNot ?? "Your server isn’t answering" }

  /// Presses it. What it did is said above the bar, unless it is `quiet`: then the page itself shows it.
  func press<A>(
    _ deed: Deed<A>, sure: Sure? = nil, quiet: Bool = false,
    then: (@MainActor (A) -> Void)? = nil, undo: (() -> Void)? = nil
  ) {
    if let far { return says(why: far) }
    let done = quiet ? nil : deed.done
    guard let sure else {
      return begin(deed, done: done, undo: undo, then: then)
    }
    asks(sure.title, sure.line, sure.verb) { [weak self] in
      self?.begin(deed, done: done, undo: undo, then: then)
    }
  }

  private func begin<A>(
    _ deed: Deed<A>, done: String?, undo: (() -> Void)?, then: (@MainActor (A) -> Void)?
  ) {
    if deed.needsPasscode, deed.passcode == nil {
      return proves(deed, done: done, undo: undo, then: then)
    }
    Task {
      finish(await dash.press(deed), of: deed, done: done, undo: undo, then: then)
    }
  }

  private func finish<A>(
    _ outcome: Outcome<A>, of deed: Deed<A>, done: String?, undo: (() -> Void)?,
    then: (@MainActor (A) -> Void)?
  ) {
    switch outcome {
    case .done(let answer):
      if done != nil { Feel.play(.success, .bell) }
      if let done {
        if let undo {
          said.say(.undo(done, run: { undo() }))
        } else {
          self.done(done)
        }
      }
      then?(answer)
    case .needsPasscode: proves(deed, done: done, undo: undo, then: then)
    case .busy, .signedOut: break
    default:
      fails(
        outcome,
        again: { [weak self] in
          guard let self else { return }
          finish(await dash.press(deed), of: deed, done: done, undo: undo, then: then)
        })
    }
  }

  /// What is said where it was not done.
  func fails<A>(_ outcome: Outcome<A>, again: (@MainActor @Sendable () async -> Void)? = nil) {
    switch outcome {
    case .refused(let why): refused(why, again: again)
    case .moved(let why): refused(why)
    case .wait(let seconds):
      refused("Too many wrong tries. Again in \(Say.clock(Double(seconds))).")
    case .late:
      // it is never sent twice by itself: the page was read again, and shows how it stands
      Feel.play(.warning, .stop)
      said.say(
        .stays(
          "No answer yet.", about: "It may be done all the same. Look before you try again.",
          key: "bad", button: again.map { Messages.Button("Again", run: $0) }))
    case .noSignal: says(why: "There is no signal")
    case .notAnswering: says(why: "Your server isn’t answering")
    case .older:
      refused(
        "Your dashboard does not do that for an app yet. Its web page does.",
        again: { [weak self] in self?.safari(self?.top.place.path ?? "/") })
    case .wrongPasscode: refused("Not that one.")
    case .done, .busy, .needsPasscode, .signedOut: break
    }
  }

  /// The dashboard's passcode, in a sheet, for this one request. It is sent once and kept nowhere.
  private func proves<A>(
    _ deed: Deed<A>, done: String?, undo: (() -> Void)?, then: (@MainActor (A) -> Void)?
  ) {
    prove { [weak self] passcode, ends in
      guard let self else { return nil }
      let outcome = await dash.press(deed.with(passcode: passcode))
      switch outcome {
      case .wrongPasscode: return .wrong
      case .wait(let seconds): return .rests(Date().addingTimeInterval(Double(seconds)))
      default:
        ends()
        finish(outcome, of: deed, done: done, undo: undo, then: then)
        return nil
      }
    }
  }

  enum NotThat {
    case wrong
    case rests(Date)
  }
  /// `look` says what was wrong with what was typed, or closes the sheet.
  func prove(_ look: @escaping (_ passcode: String, _ ends: () -> Void) async -> NotThat?) {
    let digits = dash.page(.session).value?.digits ?? 6
    weak var mine: Ask?
    let ask = Ask(
      "The dashboard’s passcode", "It is asked each time, and not kept on this iPhone.",
      digits: max(digits, 6)
    ) { [weak self] typed in
      // one that was called off sends nothing
      guard let self, let ask = mine, case .keypad(let it) = over, it.id == ask.id, !ask.isAsking
      else { return }
      ask.isAsking = true
      let wrong = await look(typed) { self.ends(ask) }
      ask.isAsking = false
      switch wrong {
      case .wrong:
        Feel.play(.error, .brake)
        ask.typing.fail()
      case .rests(let until):
        Feel.play(.error, .brake)
        ask.typing.fail("")
        ask.typing.rests = until
      case nil: break
      }
    }
    mine = ask
    asks(.keypad(ask))
    Task {
      // how many digits it has may be known only now
      await dash.page(.session).read()
      if let digits = dash.page(.session).value?.digits, digits >= 6, ask.typing.count == 0 {
        ask.typing.digits = digits
      }
      if let wait = dash.page(.session).value?.wait, wait > 0 {
        ask.typing.rests = Date().addingTimeInterval(Double(wait))
      }
    }
  }

  // MARK: Away from the app

  /// A page of the dashboard, or any other address, in Safari.
  func safari(_ path: String) {
    guard
      let url = path.hasPrefix("/")
        ? dash.address.flatMap { URL(string: path, relativeTo: $0.origin)?.absoluteURL }
        : URL(string: path),
      ["https", "http", "itms-services"].contains(url.scheme ?? "")
    else { return }
    UIApplication.shared.open(url)
  }

  /// The share sheet of iOS, with a file.
  func shares(_ file: URL) {
    let sheet = UIActivityViewController(activityItems: [file], applicationActivities: nil)
    let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first
    scene?.keyWindow?.rootViewController?.present(sheet, animated: true)
  }

  /// Whatever a text links to: a page of the app where there is one, else Safari.
  func follow(_ url: URL) {
    if url.scheme == nil { return go(Place(path: url.absoluteString)) }
    let parts = url.pathComponents.filter { $0 != "/" }
    if url.host() == dash.address?.origin.host() {
      let place = Place(path: url.path() + (url.query().map { "?" + $0 } ?? ""))
      if case .missing = place {} else { return go(place) }
    }
    if url.host() == "github.com", parts.count >= 4, let number = Int(parts[3]), parts[2] == "pull"
    {
      return go(.pull("\(parts[0])/\(parts[1])", number))
    }
    if url.host() == "github.com", parts.count >= 5, parts[2] == "actions", parts[3] == "runs",
      let number = Int(parts[4])
    {
      return go(.run("\(parts[0])/\(parts[1])", number))
    }
    UIApplication.shared.open(url)
  }
}

/// A button that does one thing on the server.
struct Do<A: Decodable & Sendable>: View {
  let words: String
  var style = Key.Style.plain
  var small = false
  var sign: String?
  let deed: Deed<A>
  var sure: Sure?
  var off: String?
  var quiet = false
  var undo: (() -> Void)?
  var then: (@MainActor (A) -> Void)?
  @Environment(Desk.self) private var desk

  init(
    _ words: String, small: Bool = false, sign: String? = nil, _ deed: Deed<A>, sure: Sure? = nil,
    off: String? = nil, quiet: Bool = false, then: (@MainActor (A) -> Void)? = nil,
    undo: (() -> Void)? = nil
  ) {
    self.init(
      words, .plain, small: small, sign: sign, deed, sure: sure, off: off, quiet: quiet, then: then,
      undo: undo)
  }
  init(
    _ words: String, _ style: Key.Style, small: Bool = false, sign: String? = nil,
    _ deed: Deed<A>, sure: Sure? = nil, off: String? = nil, quiet: Bool = false,
    then: (@MainActor (A) -> Void)? = nil, undo: (() -> Void)? = nil
  ) {
    (self.words, self.style, self.small, self.sign) = (words, style, small, sign)
    (self.deed, self.sure, self.off, self.quiet) = (deed, sure, off, quiet)
    (self.undo, self.then) = (undo, then)
  }

  var body: some View {
    Key(
      words, style, small: small, sign: sign, doing: deed.doing, works: desk.dash.shows(deed.key),
      off: off ?? desk.far
    ) {
      guard !desk.dash.isAtWork(deed.key) else { return }
      desk.press(deed, sure: sure, quiet: quiet, then: then, undo: undo)
    }
  }
}

/// A switch that asks the server.
struct Flip<A: Decodable & Sendable>: View {
  let name: String
  let on: Bool
  let deed: (Bool) -> Deed<A>
  /// Asked before it is turned this way.
  var sure: ((Bool) -> Sure?)?
  @Environment(Desk.self) private var desk
  init(
    _ name: String, _ on: Bool, sure: ((Bool) -> Sure?)? = nil,
    deed: @escaping (Bool) -> Deed<A>
  ) {
    (self.name, self.on, self.sure, self.deed) = (name, on, sure, deed)
  }
  var body: some View {
    let works = desk.dash.shows(deed(!on).key) || desk.dash.shows(deed(on).key)
    Turn(name, on, works: works, off: desk.far) { new in
      desk.press(deed(new), sure: sure?(new))
    }
  }
}

// MARK: Reading

extension View {
  /// The page is shown: what it holds is read, and again as the live line names it.
  func holds<A>(_ page: Core.Page<A>) -> some View { modifier(Holds(page: page)) }
}
private struct Holds<A: Decodable & Sendable>: ViewModifier {
  let page: Core.Page<A>
  @State private var held: Core.Page<A>?
  func body(content: Content) -> some View {
    content
      .onAppear { take() }
      .onChange(of: ObjectIdentifier(page)) { take() }
      .onDisappear {
        held?.letGo()
        held = nil
      }
  }
  private func take() {
    guard held !== page else { return }
    page.hold()
    held?.letGo()
    held = page
  }
}

/// What stands where nothing was read yet: why, and once more. Nothing while it is on its way: `Waiting` is there.
struct NotRead<A: Decodable & Sendable>: View {
  let page: Core.Page<A>
  var rows = 5
  var body: some View {
    if let wrong = page.wrong, page.value == nil {
      VStack(spacing: 14) {
        Nothing(wrong)
        Key("Try again", doing: "Asking…", works: page.isReading) { Task { await page.read() } }
          .padding(.horizontal, 14)
      }
    } else if page.value == nil {
      Waiting(rows: rows)
    }
  }
}
