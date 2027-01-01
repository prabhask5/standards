import Core
import SwiftUI

/// What a pull request changes, file by file.
struct FilesView: View {
  let pull: Pull
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.files(pull.repo, pull.number))
    Group {
      if let files = page.value {
        if files.isEmpty {
          Nothing(
            "It changes nothing",
            "Its branch has the same files as its base: everything in it was merged already, or taken back again."
          )
        } else {
          LazyVStack(spacing: 12) { ForEach(files) { FileView(file: $0, url: pull.url) } }
        }
      } else {
        NotRead(page: page)
      }
    }
    .holds(page)
  }
}

private struct FileView: View {
  let file: Core.File
  let url: String
  @Environment(Desk.self) private var desk
  @State private var isOpen: Bool
  @State private var lines: [Patch.Line] = []

  init(file: Core.File, url: String) {
    (self.file, self.url) = (file, url)
    _isOpen = State(initialValue: file.additions + file.deletions <= 400)
  }

  private var name: String {
    file.previousFilename.map { "\($0) → \(file.filename)" } ?? file.filename
  }

  var body: some View {
    Box {
      VStack(alignment: .leading, spacing: 0) {
        Button {
          guard !file.patch.isEmpty else { return }
          Feel.play(.tick, .relay)
          withAnimation(Move.gap) { isOpen.toggle() }
        } label: {
          HStack(spacing: 9) {
            if !file.patch.isEmpty {
              Image(systemName: "chevron.right").font(.system(size: 12, weight: .bold))
                .rotationEffect(.degrees(isOpen ? 90 : 0)).foregroundStyle(Paint.soft)
            }
            Text(name).mono(13, 600).foregroundStyle(Paint.ink).multilineTextAlignment(.leading)
              .frame(maxWidth: .infinity, alignment: .leading)
            Text("+\(file.additions)").type(13.5, 650).foregroundStyle(Paint.clear)
            Text("−\(file.deletions)").type(13.5, 650).foregroundStyle(Paint.danger)
          }
          .monospacedDigit()
          .padding(.horizontal, 14).frame(minHeight: 52).contentShape(.rect)
        }
        .buttonStyle(Gives())
        .accessibilityValue(isOpen ? "open" : "closed")
        if file.patch.isEmpty {
          VStack(alignment: .leading, spacing: 10) {
            Text(
              "GitHub shows no difference here: the file is binary, very large, or was only moved."
            )
            .type(14.5, 400).foregroundStyle(Paint.soft)
            Key("Open it on GitHub", small: true) { desk.safari(url + "/files") }
          }
          .padding([.horizontal, .bottom], 16)
        } else if isOpen {
          PatchView(lines: lines)
        }
      }
    }
    .task(id: isOpen ? file.patch : "") {
      if isOpen, lines.isEmpty { lines = await Patch.read(file.patch, name: file.filename) }
    }
  }
}

/// The line numbers stand, and the code goes sideways under them.
private struct PatchView: View {
  let lines: [Patch.Line]
  private let high = 20.0
  var body: some View {
    HStack(alignment: .top, spacing: 0) {
      LazyVStack(alignment: .trailing, spacing: 0) {
        ForEach(lines) { line in
          Text(line.number).font(.system(size: 11, design: .monospaced)).foregroundStyle(Paint.soft)
            .frame(width: 32, height: high, alignment: .trailing).padding(.trailing, 6)
            .background(back(line))
        }
      }
      .frame(width: 38)
      .accessibilityHidden(true)
      ScrollView(.horizontal) {
        LazyVStack(alignment: .leading, spacing: 0) {
          ForEach(lines) { line in
            Text(line.text).font(.system(size: 12.5, design: .monospaced))
              .lineLimit(1).fixedSize()
              .frame(height: high, alignment: .leading)
              .padding(.horizontal, 8)
              .frame(maxWidth: .infinity, alignment: .leading)
              .background(back(line))
          }
        }
        .frame(
          width: max(340, Double(lines.map(\.long).max() ?? 0) * 7.55 + 24), alignment: .leading)
      }
      .scrollIndicators(.hidden)
    }
    .padding(.bottom, 10)
  }
  private func back(_ line: Patch.Line) -> Color {
    switch line.kind {
    case .added: Paint.added
    case .removed: Paint.removed
    case .head: Paint.sunk
    case .same: .clear
    }
  }
}

/// A patch in lines, its code in colours. Made away from the main thread.
nonisolated enum Patch {
  enum Kind: Sendable { case added, removed, same, head }
  struct Line: Identifiable, Sendable {
    let id: Int
    let kind: Kind
    let number: String
    let text: AttributedString
    let long: Int
  }

  @concurrent static func read(_ patch: String, name: String) async -> [Line] {
    var (old, new) = (0, 0)
    var all: [Line] = []
    let hash = ["py", "sh", "yml", "yaml", "toml", "rb", "Dockerfile"].contains {
      name.hasSuffix($0)
    }
    for raw in patch.split(separator: "\n", omittingEmptySubsequences: false) {
      let first = raw.first
      if first == "@" {
        let n = raw.split(separator: " ").dropFirst().prefix(2).map {
          Int($0.dropFirst().split(separator: ",").first ?? "") ?? 0
        }
        if n.count == 2 { (old, new) = (n[0], n[1]) }
        var text = AttributedString(String(raw))
        text.foregroundColor = Paint.soft
        all.append(Line(id: all.count, kind: .head, number: "", text: text, long: raw.count))
        continue
      }
      let code = String(raw.dropFirst()).replacingOccurrences(of: "\t", with: "    ")
      let kind: Kind = first == "+" ? .added : first == "-" ? .removed : .same
      let number = first == "\\" ? "" : "\(kind == .removed ? old : new)"
      if first != "\\" {
        if kind != .added { old += 1 }
        if kind != .removed { new += 1 }
      }
      var text = AttributedString(kind == .added ? "+ " : kind == .removed ? "− " : "  ")
      text.foregroundColor = Paint.soft
      text.append(coloured(code, hash: hash))
      all.append(Line(id: all.count, kind: kind, number: number, text: text, long: code.count + 2))
    }
    return all
  }

  private static let words: Set<String> = [
    "let", "var", "const", "func", "fn", "def", "class", "struct", "enum", "impl", "trait", "pub",
    "public", "private", "static", "mut", "if", "else", "for", "while", "loop", "in", "of",
    "return", "match", "switch", "case", "default", "break", "continue", "import", "export", "from",
    "use", "mod", "package", "type", "interface", "extends", "implements", "new", "async", "await",
    "try", "catch", "throw", "throws", "guard", "self", "this", "super", "where", "as", "is", "not",
    "and", "or", "with", "lambda", "yield", "function", "range", "defer", "go", "select", "chan",
    "map", "protocol", "extension", "init", "do", "finally", "raise", "except", "pass", "elif",
  ]
  private static let values: Set<String> = [
    "true", "false", "nil", "null", "None", "True", "False", "undefined",
  ]

  /// Good enough for any language: its words, texts, numbers, names, types and remarks.
  static func coloured(_ code: String, hash: Bool) -> AttributedString {
    var out = AttributedString()
    let all = Array(code)
    var i = 0
    func put(_ from: Int, _ to: Int, _ colour: Color?) {
      var it = AttributedString(String(all[from..<to]))
      it.foregroundColor = colour ?? Paint.ink
      out.append(it)
    }
    while i < all.count {
      let c = all[i]
      let start = i
      if (c == "/" && i + 1 < all.count && all[i + 1] == "/") || (hash && c == "#") {
        put(start, all.count, Paint.soft)
        break
      } else if c == "\"" || c == "'" || c == "`" {
        i += 1
        while i < all.count, all[i] != c { i += all[i] == "\\" ? 2 : 1 }
        i = min(i + 1, all.count)
        // (one that does not end is an apostrophe, or a lifetime)
        if all[i - 1] != c || i - start < 2 {
          i = start + 1
          put(start, i, nil)
        } else {
          put(start, i, Paint.text)
        }
      } else if c.isNumber {
        while i < all.count, all[i].isHexDigit || all[i] == "_" || all[i] == "." || all[i] == "x" {
          i += 1
        }
        put(start, i, Paint.value)
      } else if c.isLetter || c == "_" {
        while i < all.count, all[i].isLetter || all[i].isNumber || all[i] == "_" { i += 1 }
        let word = String(all[start..<i])
        let calls = i < all.count && all[i] == "("
        put(
          start, i,
          words.contains(word)
            ? Paint.word
            : values.contains(word)
              ? Paint.value : c.isUppercase ? Paint.type : calls ? Paint.name : nil)
      } else {
        i += 1
        put(start, i, nil)
      }
    }
    return out
  }
}
