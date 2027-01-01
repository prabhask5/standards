import Core
import SwiftUI
import UniformTypeIdentifiers

/// What a job wrote, line by line. It opens at its end. Only the lines on the screen exist.
struct LogPage: View {
  let repo: String
  let id: Int
  let job: Int
  let name: String
  @Environment(Desk.self) private var desk
  @Environment(\.screen) private var screen
  @Environment(\.keyboard) private var keyboard
  @Environment(\.isHeard) private var isHeard
  @State private var log: LogText?
  @State private var find = ""
  @State private var found: [Int] = []
  @State private var at = 0
  @State private var place = ScrollPosition(idType: Int.self)
  @FocusState private var types: Bool

  var body: some View {
    let page = desk.dash.page(.log(repo, id, job: job))
    VStack(spacing: 0) {
      HStack(spacing: 10) {
        RoundKey("chevron.left", "Back") { desk.back() }.accessibilityIdentifier("back")
        Text("\(name), log").type(16, 700).foregroundStyle(Paint.ink).lineLimit(1)
          .frame(maxWidth: .infinity)
          .accessibilityAddTraits(.isHeader)
        if let text = page.value?.text, !text.isEmpty {
          ShareLink(
            item: LogFile(name: "\(short(repo)) \(id) \(name).txt", text: text),
            preview: SharePreview("\(name), log")
          ) {
            Image(systemName: "square.and.arrow.up").font(.system(size: 18, weight: .semibold))
              .foregroundStyle(Paint.ink).frame(width: 44, height: 44)
          }
          .glassEffect(.regular.tint(Glass.round).interactive(), in: .circle)
          .accessibilityLabel("Share the log")
        } else {
          Color.clear.frame(width: 44, height: 44)
        }
      }
      .padding(.horizontal, 16).padding(.top, screen.top + 3).padding(.bottom, 10)
      if let log, !log.lines.isEmpty {
        if log.isCut {
          Foot("Only its end: the log is longer than what GitHub gives out at once.").padding(
            .bottom, 8)
        }
        list(log)
      } else if page.value?.text.isEmpty == true || page.isGone {
        VStack(spacing: 14) {
          Nothing("There is no log", "GitHub has none of this job, or keeps it no longer.")
          Key("Try again", doing: "Asking…", works: page.isReading) { Task { await page.read() } }
            .padding(.horizontal, 14)
        }
        Spacer()
      } else {
        NotRead(page: page, rows: 9).readsOver(page.wrong == nil)
        Spacer()
      }
    }
    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
    .background(Paint.ground)
    .ignoresSafeArea(.container)
    .holds(page)
    .task(id: page.at) {
      guard let value = page.value else { return }
      let isFirst = log == nil
      log = await LogText.read(value)
      if isFirst { place.scrollTo(edge: .bottom) }
    }
    .task(id: [find, "\(log?.lines.count ?? 0)"]) {
      try? await Task.sleep(for: .milliseconds(120))
      guard !Task.isCancelled else { return }
      let now = find
      found = now.count < 2 ? [] : log?.find(now) ?? []
      at = 0
      if let first = found.first { place.scrollTo(id: first, anchor: .center) }
    }
  }

  private func list(_ log: LogText) -> some View {
    ScrollView {
      LazyVStack(alignment: .leading, spacing: 0) {
        ForEach(log.lines) { line in
          HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(line.id + 1)").font(.system(size: 10.5, design: .monospaced))
              .foregroundStyle(Paint.soft).frame(width: 40, alignment: .trailing)
              .accessibilityHidden(true)
            written(line).font(.system(size: 12.5, design: .monospaced))
              .textSelection(.enabled)
              .frame(maxWidth: .infinity, alignment: .leading)
          }
          .padding(.vertical, 1.5).padding(.trailing, 14)
          .background(
            found.indices.contains(at) && found[at] == line.id
              ? Paint.caution.opacity(0.35)
              : found.contains(line.id) ? Paint.caution.opacity(0.14) : .clear)
        }
      }
      .scrollTargetLayout()
      .padding(.bottom, 180)
      .accessibilityHidden(!isHeard)
    }
    .scrollPosition($place)
    .defaultScrollAnchor(.bottom, for: .initialOffset)
    .overlay(alignment: .bottom) { tools(log).padding(.bottom, max(98, keyboard + 12)) }
  }

  private func written(_ line: LogText.Line) -> Text {
    switch line.kind {
    case .error: Text(line.text).foregroundStyle(Paint.danger)
    case .warning: Text(line.text).foregroundStyle(Paint.caution)
    case .heading: Text(line.text).bold().foregroundStyle(Paint.ink)
    case .command: Text(line.text).foregroundStyle(Paint.link)
    case .plain: line.pieces.reduce(Text(verbatim: "")) { Text("\($0)\($1.look)") }
    }
  }

  private func tools(_ log: LogText) -> some View {
    GlassEffectContainer(spacing: 10) {
      HStack(spacing: 10) {
        HStack(spacing: 6) {
          Image(systemName: "magnifyingglass").foregroundStyle(Paint.soft)
          TextField("", text: $find, prompt: Text("Find").foregroundStyle(Paint.soft))
            .type(15, 500).autocorrectionDisabled().textInputAutocapitalization(.never)
            .focused($types).submitLabel(.search)
            .onSubmit { next() }
            .accessibilityLabel("Find in the log")
          if find.count > 1 {
            Button(action: next) {
              Text(found.isEmpty ? "None" : "\(at + 1) of \(found.count)").type(13, 650)
                .monospacedDigit().foregroundStyle(Paint.link).frame(minHeight: 44)
            }
            .disabled(found.isEmpty)
            .accessibilityHint("The next one")
          }
        }
        .padding(.horizontal, 14).frame(height: 46)
        .glassEffect(.regular.tint(Glass.sheet).interactive(), in: .capsule)
        if let error = log.error {
          RoundKey("exclamationmark.triangle", "To the error") {
            Feel.play(.tick, .relay)
            withAnimation(Move.into) { place.scrollTo(id: error, anchor: .center) }
          }
        }
        RoundKey("arrow.down.to.line", "To the end") {
          Feel.play(.tick, .relay)
          withAnimation(Move.into) { place.scrollTo(edge: .bottom) }
        }
      }
    }
    .padding(.horizontal, 16)
  }
  private func next() {
    guard !found.isEmpty else { return }
    Feel.play(.tick, .relay)
    at = (at + 1) % found.count
    withAnimation(Move.into) { place.scrollTo(id: found[at], anchor: .center) }
  }
}

/// A terminal's eight colours, which can be read by night and by day.
extension LogText.Piece {
  var look: Text {
    let it = isBold ? Text(text).bold() : Text(text)
    return it.foregroundStyle(paint.opacity(isFaint ? 0.65 : 1))
  }
  private var paint: Color {
    switch colour {
    case .red: Paint.danger
    case .green: Paint.clear
    case .yellow: Paint.caution
    case .blue: Paint.link
    case .magenta: Paint.word
    case .cyan: Paint.type
    default: Paint.ink
    }
  }
}

/// The log as a file, for the share sheet.
nonisolated struct LogFile: Transferable {
  let name: String
  let text: String
  static var transferRepresentation: some TransferRepresentation {
    DataRepresentation(exportedContentType: .plainText) { Data($0.text.utf8) }
      .suggestedFileName { $0.name }
  }
}
