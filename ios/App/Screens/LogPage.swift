import Core
import SwiftUI

/// What a job wrote, line by line. It opens at its end. Only the lines on the screen exist.
struct LogPage: View {
  let repo: String
  let id: Int
  let job: Int
  let name: String
  @Environment(Desk.self) private var desk
  @Environment(\.screen) private var screen
  @State private var lines: [LogText.Line] = []
  @State private var isReady = false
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
          ShareLink(item: LogFile(name: "\(short(repo)) \(id) \(name).txt", text: text), preview: SharePreview("\(name), log")) {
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
      if isReady, !lines.isEmpty {
        if page.value?.cut == true {
          Foot("Only its end: the log is longer than what GitHub gives out at once.").padding(.bottom, 8)
        }
        list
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
      guard let text = page.value?.text else { return }
      let new = await LogText.read(text)
      let isFirst = lines.isEmpty
      lines = new
      isReady = true
      if isFirst { place.scrollTo(edge: .bottom) }
    }
    .task(id: [find, "\(lines.count)"]) {
      try? await Task.sleep(for: .milliseconds(120))
      guard !Task.isCancelled else { return }
      let now = find
      found = now.count < 2 ? [] : await LogText.find(now, in: lines)
      at = 0
      if let first = found.first { place.scrollTo(id: first, anchor: .center) }
    }
  }

  private var list: some View {
    ScrollView {
      LazyVStack(alignment: .leading, spacing: 0) {
        ForEach(lines) { line in
          HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(line.id + 1)").font(.system(size: 10.5, design: .monospaced))
              .foregroundStyle(Paint.soft).frame(width: 40, alignment: .trailing)
              .accessibilityHidden(true)
            Text(line.text).font(.system(size: 12.5, design: .monospaced))
              .foregroundStyle(line.isError ? Paint.danger : Paint.ink)
              .textSelection(.enabled)
              .frame(maxWidth: .infinity, alignment: .leading)
          }
          .padding(.vertical, 1.5).padding(.trailing, 14)
          .background(
            found.indices.contains(at) && found[at] == line.id
              ? Paint.caution.opacity(0.35) : found.contains(line.id) ? Paint.caution.opacity(0.14) : .clear)
        }
      }
      .scrollTargetLayout()
      .padding(.bottom, 180)
    }
    .scrollPosition($place)
    .defaultScrollAnchor(.bottom, for: .initialOffset)
    .overlay(alignment: .bottom) { tools.padding(.bottom, 98) }
  }

  private var tools: some View {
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
        if let error = lines.last(where: \.isError) {
          RoundKey("exclamationmark.triangle", "To the error") {
            Feel.play(.tick, .relay)
            withAnimation(Move.into) { place.scrollTo(id: error.id, anchor: .center) }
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

nonisolated enum LogText {
  struct Line: Identifiable, Sendable {
    let id: Int
    let text: String
    let isError: Bool
  }
  /// Without the moments GitHub writes before each line, and without colours for a terminal.
  @concurrent static func read(_ text: String) async -> [Line] {
    let moment = #/^\u{FEFF}?\d{4}-\d\d-\d\dT[\d:.]+Z ?/#
    let colour = #/\u{1B}\[[0-9;]*[A-Za-z]/#
    return text.split(separator: "\n", omittingEmptySubsequences: false).enumerated().map { i, raw in
      var line = raw.replacing(moment, with: "").replacing(colour, with: "")
      let isError = line.hasPrefix("##[error]")
      for word in ["##[error]", "##[group]", "##[endgroup]", "##[warning]", "##[command]"]
      where line.hasPrefix(word) { line = line.dropFirst(word.count) }
      return Line(id: i, text: String(line), isError: isError)
    }
  }
  @concurrent static func find(_ words: String, in lines: [Line]) async -> [Int] {
    lines.filter { $0.text.localizedCaseInsensitiveContains(words) }.map(\.id)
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
