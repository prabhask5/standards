import SwiftUI

// What every page is made of. Words come as they are; nothing here knows the server.

/// The tints of glass, by night and by day.
enum Glass {
  static let bar = Paint.two(0x182828, 0xf8fcf9).opacity(0.66)
  static let round = Paint.two(0x263a3a, 0xfafdfb).opacity(0.48)
  static let sheet = Paint.two(0x162323, 0xf6faf7).opacity(0.88)
}

// MARK: Buttons

/// A button. While its request is on its way it says so by itself from 120 ms on, and takes no second press; where it
/// cannot be pressed it says why.
struct Key: View {
  enum Style { case plain, main, danger, word, wordDanger }

  let words: String
  var style = Style.plain
  var small = false
  var sign: String?
  /// What it says while it works.
  var doing: String?
  var works = false
  /// Why it cannot be pressed.
  var off: String?
  let action: () -> Void

  @Environment(Desk.self) private var desk
  @State private var refused = 0
  @State private var came = ContinuousClock.now

  init(
    _ words: String, _ style: Style = .plain, small: Bool = false, sign: String? = nil,
    doing: String? = nil, works: Bool = false, off: String? = nil, action: @escaping () -> Void
  ) {
    (self.words, self.style, self.small, self.sign) = (words, style, small, sign)
    (self.doing, self.works, self.off, self.action) = (doing, works, off, action)
  }

  private var isWord: Bool { style == .word || style == .wordDanger }

  var body: some View {
    Button {
      guard !works, ContinuousClock.now - came > .milliseconds(350) else { return }
      if let off {
        refused += 1
        return desk.says(why: off)
      }
      Feel.play(.tap, .relay)
      action()
    } label: {
      HStack(spacing: 7) {
        if let sign {
          Image(systemName: sign).font(.system(size: small ? 13 : 16, weight: .semibold))
        }
        Text(words).multilineTextAlignment(.center)
      }
      .type(isWord ? 14 : small ? 14.5 : 16, isWord ? 640 : 680)
      .worksAs(doing ?? words, works)
      .foregroundStyle(ink)
      .padding(.horizontal, isWord ? 2 : small ? 14 : 20)
      .padding(.vertical, small ? 6 : 10)
      .frame(minWidth: isWord ? nil : small ? 78 : nil, minHeight: small ? 36 : 48)
      .frame(maxWidth: small || isWord ? nil : .infinity)
      .contentShape(.rect.inset(by: small || isWord ? -5 : 0))
    }
    .buttonStyle(KeyLook(style: style))
    .opacity(off != nil && !works ? 0.45 : 1)
    .shakes(refused)
    .onChange(of: words) { came = .now }
    .accessibilityLabel(words)
    .accessibilityValue(works ? doing ?? "at work" : "")
    .accessibilityHint(off ?? "")
  }

  private var ink: Color {
    switch style {
    case .main: Paint.pressInk
    case .danger, .wordDanger: Paint.danger
    case .word: Paint.link
    case .plain: Paint.ink
    }
  }
}

private struct KeyLook: ButtonStyle {
  let style: Key.Style
  func makeBody(configuration: Configuration) -> some View {
    Group {
      switch style {
      case .word, .wordDanger: configuration.label
      case .main:
        configuration.label.glassEffect(
          .regular.tint(Paint.press.opacity(0.93)).interactive(), in: .capsule)
      default:
        configuration.label.glassEffect(.regular.tint(Glass.round).interactive(), in: .capsule)
      }
    }
    .scaleEffect(configuration.isPressed ? 1.035 : 1)
    .animation(Move.pressed, value: configuration.isPressed)
  }
}

struct RoundKey: View {
  let sign: String
  let name: String
  let action: () -> Void
  init(_ sign: String, _ name: String, action: @escaping () -> Void) {
    (self.sign, self.name, self.action) = (sign, name, action)
  }
  var body: some View {
    Button(action: action) {
      Image(systemName: sign).font(.system(size: 19, weight: .semibold))
        .foregroundStyle(Paint.ink)
        .frame(width: 44, height: 44).contentShape(.circle)
    }
    .buttonStyle(Pops())
    .glassEffect(.regular.tint(Glass.round).interactive(), in: .circle)
    .accessibilityLabel(name)
  }
}

/// A round thing pops under the finger.
struct Pops: ButtonStyle {
  var most = 1.12
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .scaleEffect(configuration.isPressed ? most : 1)
      .animation(Move.pressed, value: configuration.isPressed)
  }
}

/// Buttons beside each other, each as wide; under each other where they do not fit.
struct Keys<Content: View>: View {
  @ViewBuilder let content: Content
  @Environment(\.dynamicTypeSize) private var type
  init(@ViewBuilder content: () -> Content) { self.content = content() }
  var body: some View {
    GlassEffectContainer(spacing: 10) {
      let way =
        type.isAccessibilitySize
        ? AnyLayout(VStackLayout(spacing: 10)) : AnyLayout(HStackLayout(spacing: 10))
      way { content }
    }
  }
}

// MARK: Boxes and rows

/// A box with rows, a line between each two.
struct Box<Content: View>: View {
  let content: Content
  init(@ViewBuilder content: () -> Content) { self.content = content() }
  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      Group(subviews: content) { all in
        ForEach(Array(all.enumerated()), id: \.element.id) { at, one in
          one.overlay(alignment: .top) {
            if at > 0 { Paint.rule.frame(height: 1).padding(.leading, 16) }
          }
          .transition(.shuntsOff)
        }
      }
    }
    .frame(maxWidth: .infinity, alignment: .leading)
    .background(Paint.card.opacity(0.88))
    .clipShape(.rect(cornerRadius: 24, style: .continuous))
    .padding(.horizontal, 14)
  }
}

/// What stands in a box and is no row.
struct Inset<Content: View>: View {
  var spacing = 10.0
  @ViewBuilder let content: Content
  init(spacing: Double = 10, @ViewBuilder content: () -> Content) {
    (self.spacing, self.content) = (spacing, content())
  }
  var body: some View {
    VStack(alignment: .leading, spacing: spacing) { content }
      .padding(16)
      .frame(maxWidth: .infinity, alignment: .leading)
  }
}

/// A row: its first line, quiet ones, its state, and what stands at its right. With `go` all of it is pressed.
struct Row<Lead: View, State: View, End: View>: View {
  let title: String
  var mono = false
  let lines: [String]
  let go: (() -> Void)?
  let lead: Lead
  let state: State
  let end: End
  @Environment(\.dynamicTypeSize) private var type

  init(
    _ title: String, _ lines: [String] = [], mono: Bool = false, go: (() -> Void)? = nil,
    @ViewBuilder lead: () -> Lead, @ViewBuilder state: () -> State, @ViewBuilder end: () -> End
  ) {
    (self.title, self.lines, self.mono, self.go) = (title, lines.filter { !$0.isEmpty }, mono, go)
    (self.lead, self.state, self.end) = (lead(), state(), end())
  }

  var body: some View {
    let large = type.isAccessibilitySize
    let way =
      large
      ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10))
      : AnyLayout(HStackLayout(alignment: .center, spacing: 12))
    way {
      if let go {
        Button(action: go) { words }.buttonStyle(Gives())
      } else {
        words
      }
      HStack(spacing: 8) {
        end
        if go != nil, End.self == EmptyView.self || large {
          Image(systemName: "chevron.right").font(.system(size: 13, weight: .semibold))
            .foregroundStyle(Paint.idle).accessibilityHidden(true)
        }
      }
      .type(13.5).foregroundStyle(Paint.soft)
    }
    .padding(.leading, 16).padding(.trailing, 14).padding(.vertical, 12)
    .frame(maxWidth: .infinity, minHeight: 60, alignment: .leading)
  }

  private var words: some View {
    HStack(spacing: 12) {
      lead
      VStack(alignment: .leading, spacing: 3) {
        Group {
          if mono { Text(title).mono(14.5, 600) } else { Text(title).type(16, 640) }
        }
        .foregroundStyle(Paint.ink)
        ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
          Text(line).type(13.5, 400).foregroundStyle(Paint.soft)
        }
        if State.self != EmptyView.self { state.padding(.top, 3) }
      }
      .multilineTextAlignment(.leading)
      .frame(maxWidth: .infinity, alignment: .leading)
      .fixedSize(horizontal: false, vertical: true)
    }
    .contentShape(.rect)
  }
}

extension Row where Lead == EmptyView {
  init(
    _ title: String, _ lines: [String] = [], mono: Bool = false, go: (() -> Void)? = nil,
    @ViewBuilder state: () -> State, @ViewBuilder end: () -> End
  ) {
    self.init(
      title, lines, mono: mono, go: go, lead: { EmptyView() }, state: state, end: end)
  }
}
extension Row where Lead == EmptyView, State == EmptyView {
  init(
    _ title: String, _ lines: [String] = [], mono: Bool = false, go: (() -> Void)? = nil,
    @ViewBuilder end: () -> End
  ) {
    self.init(
      title, lines, mono: mono, go: go, lead: { EmptyView() }, state: { EmptyView() }, end: end)
  }
}
extension Row where Lead == EmptyView, End == EmptyView {
  init(
    _ title: String, _ lines: [String] = [], mono: Bool = false, go: (() -> Void)? = nil,
    @ViewBuilder state: () -> State
  ) {
    self.init(
      title, lines, mono: mono, go: go, lead: { EmptyView() }, state: state, end: { EmptyView() })
  }
}
extension Row where Lead == EmptyView, State == EmptyView, End == EmptyView {
  init(
    _ title: String, _ lines: [String] = [], mono: Bool = false, go: (() -> Void)? = nil
  ) {
    self.init(
      title, lines, mono: mono, go: go, lead: { EmptyView() }, state: { EmptyView() },
      end: { EmptyView() })
  }
}

/// What gives way under the finger and looks like what it is.
struct Gives: ButtonStyle {
  func makeBody(configuration: Configuration) -> some View {
    configuration.label
      .opacity(configuration.isPressed ? 0.7 : 1)
      .scaleEffect(configuration.isPressed ? 0.985 : 1)
      .animation(Move.pressed, value: configuration.isPressed)
  }
}

/// A part of a page: its heading, what stands at its right, a line under it, and what it has.
struct Part<End: View, Content: View>: View {
  let title: String
  let line: String?
  let end: End
  let content: Content
  init(
    _ title: String, _ line: String? = nil, @ViewBuilder end: () -> End,
    @ViewBuilder content: () -> Content
  ) {
    (self.title, self.line, self.end, self.content) = (title, line, end(), content())
  }
  var body: some View {
    VStack(alignment: .leading, spacing: 9) {
      HStack(alignment: .firstTextBaseline, spacing: 10) {
        Text(title).type(19, 740).foregroundStyle(Paint.ink).accessibilityAddTraits(.isHeader)
        Spacer(minLength: 0)
        end.type(14).foregroundStyle(Paint.soft)
      }
      .padding(.horizontal, 20)
      content
      if let line, !line.isEmpty { Foot(line) }
    }
    .padding(.top, 22)
  }
}
extension Part where End == EmptyView {
  init(_ title: String, _ line: String? = nil, @ViewBuilder content: () -> Content) {
    self.init(title, line, end: { EmptyView() }, content: content)
  }
}

/// A quiet line under something. Links in it (`[Settings](/settings/github)`) lead to pages of the app.
struct Foot: View {
  let words: String
  init(_ words: String) { self.words = words }
  var body: some View {
    Linked(words).type(14, 400).foregroundStyle(Paint.soft).lineSpacing(3)
      .fixedSize(horizontal: false, vertical: true)
      .padding(.horizontal, 20)
  }
}

/// Text with `code` and links in it.
struct Linked: View {
  let words: String
  init(_ words: String) { self.words = words }
  var body: some View { Text(Self.made(words)).tint(Paint.link) }
  static func made(_ words: String) -> AttributedString {
    (try? AttributedString(
      markdown: words, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
      ?? AttributedString(words)
  }
}

/// Nothing is there, and why.
struct Nothing: View {
  let title: String
  let words: String?
  init(_ title: String, _ words: String? = nil) { (self.title, self.words) = (title, words) }
  var body: some View {
    Box {
      VStack(alignment: .leading, spacing: 5) {
        Text(title).type(16, 640).foregroundStyle(Paint.ink)
        if let words { Linked(words).type(15, 400).foregroundStyle(Paint.soft).lineSpacing(3) }
      }
      .padding(16)
      .frame(maxWidth: .infinity, alignment: .leading)
      .fixedSize(horizontal: false, vertical: true)
    }
  }
}

/// Why something is as it is, with a lock before it.
struct Why: View {
  let words: String
  init(_ words: String) { self.words = words }
  var body: some View {
    HStack(alignment: .firstTextBaseline, spacing: 7) {
      Image(systemName: "lock.fill").font(.system(size: 12, weight: .semibold))
      Linked(words.hasSuffix(".") ? words : words + ".").type(14)
    }
    .foregroundStyle(Paint.soft)
    .frame(maxWidth: .infinity, alignment: .leading)
    .padding(.horizontal, 20)
  }
}

/// The panel of glass at the top of a run, a test, a machine.
struct Deck<Content: View>: View {
  @ViewBuilder let content: Content
  init(@ViewBuilder content: () -> Content) { self.content = content() }
  var body: some View {
    VStack(alignment: .leading, spacing: 14) { content }
      .padding(16)
      .frame(maxWidth: .infinity, alignment: .leading)
      .glassEffect(.regular.tint(Glass.round), in: .rect(cornerRadius: 30, style: .continuous))
      .padding(.horizontal, 14)
  }
}
/// How it stands: the large lamp, its word and a line.
struct Stand: View {
  let lamp: Lamp
  var words: String?
  let line: String
  init(_ lamp: Lamp, _ words: String? = nil, _ line: String) {
    (self.lamp, self.words, self.line) = (lamp, words, line)
  }
  var body: some View {
    HStack(spacing: 15) {
      BigLamp(lamp)
      VStack(alignment: .leading, spacing: 3) {
        Status(lamp, words)
        if !line.isEmpty { Text(line).type(13.5).foregroundStyle(Paint.soft).monospacedDigit() }
      }
      .fixedSize(horizontal: false, vertical: true)
    }
  }
}

// MARK: Choices

/// A filter: a pill of glass that opens a menu.
struct Pill<Value: Hashable>: View {
  let all: [(value: Value, words: String)]
  @Binding var value: Value
  let name: String
  init(_ name: String, _ all: [(Value, String)], _ value: Binding<Value>) {
    self.name = name
    self.all = all.map { ($0.0, $0.1) }
    _value = value
  }
  var body: some View {
    Menu {
      Picker(name, selection: $value) {
        ForEach(all, id: \.value) { Text($0.words).tag($0.value) }
      }
    } label: {
      HStack(spacing: 6) {
        Text(all.first { $0.value == value }?.words ?? name).lineLimit(1)
        Image(systemName: "chevron.down").font(.system(size: 11, weight: .bold))
      }
      .type(14.5, 640).foregroundStyle(Paint.ink)
      .padding(.horizontal, 14).frame(minHeight: 36)
      .contentShape(.capsule.inset(by: -4))
    }
    .glassEffect(.regular.tint(Glass.round).interactive(), in: .capsule)
    .onChange(of: value) { Feel.play(.tick, .relay) }
    .accessibilityLabel(name)
    .accessibilityValue(all.first { $0.value == value }?.words ?? "")
  }
}

/// Filters in a line that goes sideways where they do not fit.
struct Pills<Content: View>: View {
  @ViewBuilder let content: Content
  init(@ViewBuilder content: () -> Content) { self.content = content() }
  var body: some View {
    ScrollView(.horizontal) {
      GlassEffectContainer(spacing: 10) { HStack(spacing: 10) { content } }
        .padding(.horizontal, 20).padding(.vertical, 6)
    }
    .scrollIndicators(.hidden)
    .scrollClipDisabled()
    .padding(.bottom, 10)
  }
}

/// One of a few.
struct Segments<Value: Hashable>: View {
  let all: [(value: Value, words: String)]
  @Binding var value: Value
  @Namespace private var plate
  @Environment(\.dynamicTypeSize) private var type
  init(_ all: [(Value, String)], _ value: Binding<Value>) {
    self.all = all.map { ($0.0, $0.1) }
    _value = value
  }
  var body: some View {
    if type.isAccessibilitySize {
      Pill("Show", all.map { ($0.value, $0.words) }, $value).padding(.horizontal, 20)
    } else {
      HStack(spacing: 0) {
        ForEach(all, id: \.value) { one in
          let on = one.value == value
          Button {
            guard !on else { return }
            Feel.play(.tick, .relay)
            withAnimation(Move.choice) { value = one.value }
          } label: {
            Text(one.words).type(14.5, 640).lineLimit(1).minimumScaleFactor(0.75)
              .foregroundStyle(on ? Paint.ink : Paint.soft)
              .frame(maxWidth: .infinity, minHeight: 34)
              .background {
                if on {
                  Capsule().fill(Paint.two(0x35494a, 0xffffff))
                    .matchedGeometryEffect(id: "on", in: plate)
                }
              }
              .contentShape(.rect)
          }
          .buttonStyle(.plain)
          .accessibilityAddTraits(on ? .isSelected : [])
        }
      }
      .padding(3)
      .glassEffect(.regular.tint(Glass.round), in: .capsule)
      .padding(.horizontal, 16)
    }
  }
}

/// A switch. It turns at the press; while the server is asked a light runs under it, and where it refused it turns back.
struct Turn: View {
  let name: String
  let on: Bool
  var works = false
  var off: String?
  let turn: (Bool) -> Void
  @Environment(Desk.self) private var desk
  @State private var meant: Bool?
  @State private var refused = 0
  init(
    _ name: String, _ on: Bool, works: Bool = false, off: String? = nil,
    turn: @escaping (Bool) -> Void
  ) {
    (self.name, self.on, self.works, self.off, self.turn) = (name, on, works, off, turn)
  }
  var body: some View {
    let now = works ? meant ?? on : on
    Button {
      guard !works else { return }
      if let off {
        refused += 1
        return desk.says(why: off)
      }
      Feel.play(.tap, .lever)
      meant = !on
      turn(!on)
    } label: {
      ZStack(alignment: now ? .trailing : .leading) {
        Capsule().fill(now ? Paint.clear : Paint.off)
        Capsule().fill(.white).frame(width: 38, height: 26)
          .shadow(color: .black.opacity(0.25), radius: 2, y: 1)
          .padding(2)
      }
      .frame(width: 62, height: 30)
      .waitsBelow(works)
      .padding(.vertical, 7)
      .contentShape(.rect)
    }
    .buttonStyle(.plain)
    .animation(.spring(response: 0.2, dampingFraction: 0.5), value: now)
    .shakes(refused)
    .opacity(off == nil || works ? 1 : 0.45)
    .accessibilityLabel(name)
    .accessibilityValue(works ? "at work" : on ? "on" : "off")
    .accessibilityHint(off ?? "")
    .accessibilityAddTraits(.isToggle)
  }
}

/// A number with less and more.
struct Steps<Value: Strideable & Comparable>: View where Value.Stride: SignedNumeric {
  let name: String
  @Binding var value: Value
  let by: Value.Stride
  let within: ClosedRange<Value>
  let words: (Value) -> String
  var body: some View {
    HStack(spacing: 0) {
      side("minus", less: true)
      Text(words(value)).type(15, 680).monospacedDigit().foregroundStyle(Paint.ink)
        .frame(minWidth: 44).contentTransition(.numericText())
      side("plus", less: false)
    }
    .glassEffect(.regular.tint(Glass.round), in: .capsule)
    .accessibilityElement()
    .accessibilityLabel(name)
    .accessibilityValue(words(value))
    .accessibilityAdjustableAction { step($0 == .decrement) }
  }
  private func side(_ sign: String, less: Bool) -> some View {
    let end = less ? value <= within.lowerBound : value >= within.upperBound
    return Button {
      step(less)
    } label: {
      Image(systemName: sign).font(.system(size: 14, weight: .bold)).foregroundStyle(Paint.ink)
        .frame(width: 42, height: 40).contentShape(.rect)
    }
    .buttonStyle(Pops())
    .disabled(end).opacity(end ? 0.35 : 1)
  }
  private func step(_ less: Bool) {
    let new = value.advanced(by: less ? -by : by)
    let kept = min(max(new, within.lowerBound), within.upperBound)
    guard kept != value else { return }
    Feel.play(.tick, .key)
    withAnimation(Move.choice) { value = kept }
  }
}

/// Something to type into, under its name.
struct Entry: View {
  let name: String
  let hint: String
  @Binding var text: String
  var secret = false
  var mono = false
  var lines = 1
  var says: String?
  var wrong: String?
  var done: () -> Void = {}
  @FocusState private var types: Bool
  @Environment(\.reveal) private var reveal
  @Namespace private var place

  var body: some View {
    VStack(alignment: .leading, spacing: 7) {
      Text(name).type(14, 620).foregroundStyle(Paint.soft)
      Group {
        if secret {
          SecureField("", text: $text, prompt: prompt)
        } else {
          TextField("", text: $text, prompt: prompt, axis: lines > 1 ? .vertical : .horizontal)
            .lineLimit(lines...max(lines, lines + 4))
        }
      }
      .font(mono ? .system(.body, design: .monospaced) : Letters.font(17, 500))
      .foregroundStyle(Paint.ink).tint(Paint.link)
      .autocorrectionDisabled(secret || mono)
      .textInputAutocapitalization(secret || mono ? .never : .sentences)
      .focused($types)
      .submitLabel(.done)
      .onSubmit(done)
      .padding(.horizontal, 16).padding(.vertical, lines > 1 ? 12 : 4)
      .frame(minHeight: 50)
      .background(Paint.card.opacity(0.88), in: .rect(cornerRadius: 18, style: .continuous))
      .overlay {
        RoundedRectangle(cornerRadius: 18, style: .continuous)
          .strokeBorder(wrong == nil ? Paint.rule : Paint.danger, lineWidth: wrong == nil ? 1 : 2)
      }
      .accessibilityLabel(name)
      if let wrong {
        Text(wrong).type(14, 600).foregroundStyle(Paint.danger)
      } else if let says {
        Text(says).type(13.5).foregroundStyle(Paint.soft)
      }
    }
    .padding(.horizontal, 20).padding(.bottom, 16)
    .id(place)
    .onChange(of: types) { if types { reveal(place) } }
  }
  private var prompt: Text { Text(hint).foregroundStyle(Paint.idle) }
}

/// A line to take along, with its copy button.
struct Copied: View {
  let words: String
  let name: String
  /// It stays on this iPhone's own clipboard, and goes from it after two minutes.
  let secret: Bool
  @Environment(Desk.self) private var desk
  init(_ words: String, _ name: String, secret: Bool = false) {
    (self.words, self.name, self.secret) = (words, name, secret)
  }
  var body: some View {
    HStack(spacing: 8) {
      Text(words).mono(13).foregroundStyle(Paint.ink).lineLimit(2).truncationMode(.middle)
        .frame(maxWidth: .infinity, alignment: .leading)
      Button {
        desk.copy(words, secret: secret)
      } label: {
        Image(systemName: "doc.on.doc").font(.system(size: 16, weight: .semibold))
          .foregroundStyle(Paint.ink).frame(width: 44, height: 44).contentShape(.rect)
      }
      .buttonStyle(Pops())
      .accessibilityLabel(name)
    }
    .padding(.leading, 16).padding(.trailing, 4).padding(.vertical, 3)
    .background(Paint.sunk, in: .rect(cornerRadius: 18, style: .continuous))
  }
}

/// What a program said, on its own ground.
struct Output: View {
  let words: String
  var lines: Int?
  init(_ words: String, lines: Int? = nil) { (self.words, self.lines) = (words, lines) }
  var body: some View {
    Text(words).mono(12.5).foregroundStyle(Paint.ink).lineSpacing(3).lineLimit(lines)
      .textSelection(.enabled)
      .frame(maxWidth: .infinity, alignment: .leading)
      .padding(.horizontal, 13).padding(.vertical, 11)
      .background(Paint.sunk, in: .rect(cornerRadius: 14, style: .continuous))
  }
}

/// A page's own shape while it is read for the first time: words as bars.
struct Waiting: View {
  var rows = 5
  var body: some View {
    Box {
      ForEach(0..<rows, id: \.self) { i in
        Row(
          ["Something that is read", "A little longer than that one", "One more of them"][i % 3],
          ["and the line under it"]
        ) { Text("Some state") }
      }
    }
    .redacted(reason: .placeholder)
    .accessibilityHidden(true)
  }
}
