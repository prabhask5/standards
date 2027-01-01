import Core
import SwiftUI

/// What somebody wrote at GitHub, as it was meant: headings, lists, code, tables, pictures. Links to what the app has
/// open here.
struct WrittenView: View {
  let html: String
  @State private var text: Written?
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      ForEach(text?.blocks ?? []) { BlockView(block: $0) }
      if let notes = text?.footnotes, !notes.isEmpty {
        Paint.rule.frame(height: 1)
        ForEach(notes) { note in
          HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("\(note.id)").type(13, 650).foregroundStyle(Paint.soft)
            VStack(alignment: .leading, spacing: 8) {
              ForEach(note.blocks) { BlockView(block: $0) }
            }
          }
        }
      }
    }
    .frame(maxWidth: .infinity, alignment: .leading)
    .task(id: html) { text = await Self.read(html) }
  }
  @concurrent private static func read(_ html: String) async -> Written { Written(html: html) }
}

private struct BlockView: View {
  let block: Core.Block

  var body: some View {
    switch block.what {
    case .heading(let n, let line):
      LineView(line: line, size: n < 3 ? 18 : 16, weight: 720).padding(.top, 4)
        .accessibilityAddTraits(.isHeader)
    case .paragraph(let line, let manner):
      LineView(line: line, size: manner == .caption ? 13.5 : 15.5, weight: 400)
    case .list(let list):
      VStack(alignment: .leading, spacing: 6) {
        ForEach(Array(list.items.enumerated()), id: \.element.id) { i, item in
          HStack(alignment: .firstTextBaseline, spacing: 9) {
            if let done = item.isDone {
              Image(systemName: done ? "checkmark.circle.fill" : "circle")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(done ? Paint.clear : Paint.idle)
                .accessibilityLabel(done ? "Done" : "Not done")
            } else {
              Text(list.start.map { "\($0 + i)." } ?? "•").type(15, 600).foregroundStyle(Paint.soft)
                .monospacedDigit()
            }
            BlocksView(blocks: item.blocks)
          }
        }
      }
    case .terms(let terms):
      ForEach(terms) { term in
        VStack(alignment: .leading, spacing: 4) {
          ForEach(Array(term.names.enumerated()), id: \.offset) {
            LineView(line: $0.element, weight: 680)
          }
          BlocksView(blocks: term.blocks)
        }
      }
    case .quote(let blocks):
      BlocksView(blocks: blocks).padding(.leading, 13)
        .overlay(alignment: .leading) { Capsule().fill(Paint.rule).frame(width: 3) }
        .foregroundStyle(Paint.soft)
    case .code(let code):
      ScrollView(.horizontal) { Text(code).mono(12.5).textSelection(.enabled).padding(13) }
        .scrollIndicators(.hidden)
        .background(Paint.sunk, in: .rect(cornerRadius: 14, style: .continuous))
    case .picture(let image): WrittenPicture(image: image)
    case .table(let table): TableView(table: table)
    case .fold(let title, let blocks, let isOpen):
      Fold(title: title, blocks: blocks, isOpen: isOpen)
    case .box(_, let blocks):
      BlocksView(blocks: blocks).padding(13)
        .background(Paint.caution.opacity(0.12), in: .rect(cornerRadius: 14, style: .continuous))
    case .rule: Paint.rule.frame(height: 1)
    }
  }
}

/// (the way from a block to those in it goes through this one)
private struct BlocksView: View {
  let blocks: [Core.Block]
  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      ForEach(blocks) { AnyView(BlockView(block: $0)) }
    }
    .frame(maxWidth: .infinity, alignment: .leading)
  }
}

private struct Fold: View {
  let title: Core.Line
  let blocks: [Core.Block]
  @State var isOpen: Bool
  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      Button {
        Feel.play(.tick, .relay)
        withAnimation(Move.gap) { isOpen.toggle() }
      } label: {
        HStack(spacing: 8) {
          Image(systemName: "chevron.right").font(.system(size: 12, weight: .bold))
            .rotationEffect(.degrees(isOpen ? 90 : 0))
          LineView(line: title, weight: 620)
        }
        .frame(minHeight: 44).contentShape(.rect)
      }
      .buttonStyle(Gives())
      .accessibilityValue(isOpen ? "open" : "closed")
      if isOpen { BlocksView(blocks: blocks).padding(.leading, 20) }
    }
  }
}

private struct TableView: View {
  let table: Core.Block.Table
  var body: some View {
    ScrollView(.horizontal) {
      Grid(alignment: .topLeading, horizontalSpacing: 18, verticalSpacing: 0) {
        ForEach(table.rows) { row in
          GridRow {
            ForEach(row.cells) { cell in
              VStack(alignment: .leading, spacing: 4) {
                ForEach(cell.blocks) { AnyView(BlockView(block: $0)) }
              }
              .fontWeight(cell.isHead ? .semibold : nil)
              .frame(maxWidth: 240, alignment: .leading)
              .fixedSize(horizontal: true, vertical: true)
              .padding(.vertical, 8)
              .gridCellColumns(max(cell.columns, 1))
            }
          }
          Divider().overlay(Paint.rule)
        }
      }
    }
    .scrollIndicators(.hidden)
  }
}

/// Words in a row.
private struct LineView: View {
  let line: Core.Line
  var size = 15.5
  var weight = 400
  @ScaledMetric(relativeTo: .body) private var one = 1.0
  var body: some View {
    Text(made).lineSpacing(4).tint(Paint.link)
      .multilineTextAlignment(line.side == .centre ? .center : .leading)
      .frame(maxWidth: .infinity, alignment: line.side == .centre ? .center : .leading)
      .fixedSize(horizontal: false, vertical: true)
  }
  private var made: AttributedString {
    var all = AttributedString()
    for run in line.runs {
      var it = AttributedString(run.image?.says ?? run.text)
      let size = run.style.contains(.small) ? size * 0.85 : size
      it.font =
        run.style.contains(.code)
        ? .system(size: size * 0.9 * one, design: .monospaced)
        : Letters.font(size * one, run.style.contains(.bold) ? 700 : weight)
      if run.style.contains(.italic) { it.inlinePresentationIntent = .emphasized }
      if run.style.contains(.struck) { it.strikethroughStyle = .single }
      if run.style.contains(.underlined) { it.underlineStyle = .single }
      if run.style.contains(.code) { it.backgroundColor = Paint.sunk }
      if run.style.contains(.high) { it.baselineOffset = 5 }
      if run.style.contains(.low) { it.baselineOffset = -3 }
      if case .away(let url) = run.link { it.link = url }
      all.append(it)
    }
    return all
  }
}

/// A picture of the text: the dashboard's own with the token. One that lies elsewhere is not asked for, and says so.
private struct WrittenPicture: View {
  let image: Core.Block.Image
  @Environment(Desk.self) private var desk
  var body: some View {
    VStack(alignment: .leading, spacing: 6) {
      if image.source.hasPrefix("/api/v1/") {
        Seen(image.source, says: image.says, wide: image.width, high: image.height)
          .frame(maxHeight: 420)
          .clipShape(.rect(cornerRadius: 12, style: .continuous))
      } else if let url = URL(string: image.source) {
        Button {
          desk.follow(url)
        } label: {
          Label(image.says.isEmpty ? "A picture at GitHub" : image.says, systemImage: "photo")
            .type(14, 620).foregroundStyle(Paint.link).frame(minHeight: 44)
        }
      }
      if let caption = image.caption { LineView(line: caption, size: 13.5) }
    }
  }
}

/// A picture of the dashboard's, asked for with the token. `every`: again and again while it is seen, as an iPhone of
/// the Mac's is.
struct Seen: View {
  let source: String
  let says: String
  var every: Duration?
  private let shape: Double?
  @Environment(Desk.self) private var desk
  @Environment(\.seen) private var isFront
  @Environment(\.displayScale) private var scale
  @State private var picture: UIImage?
  @State private var wrong = false
  @State private var visible = false

  init(
    _ source: String, says: String, wide: Double? = nil, high: Double? = nil, every: Duration? = nil
  ) {
    (self.source, self.says, self.every) = (source, says, every)
    shape = if let wide, let high, high > 0 { wide / high } else { nil }
  }

  var body: some View {
    ZStack {
      if let picture {
        Image(uiImage: picture).resizable().scaledToFit()
      } else {
        Paint.sunk.aspectRatio(shape ?? (every == nil ? 1.6 : 0.46), contentMode: .fit)
          .overlay {
            if wrong {
              Text("It cannot be read").type(13).foregroundStyle(Paint.soft)
            }
          }
          .waitsBelow(!wrong)
      }
    }
    .accessibilityElement()
    .accessibilityLabel(says)
    .accessibilityAddTraits(.isImage)
    .onScrollVisibilityChange(threshold: 0.01) { visible = $0 }
    .task(id: [source, "\(visible && isFront)"]) { await reads() }
  }

  private func reads() async {
    guard visible, isFront, picture == nil || every != nil else { return }
    repeat {
      if let data = try? await desk.dash.data(at: source), let new = await Self.made(data) {
        picture = new
        wrong = false
      } else if picture == nil, !Task.isCancelled {
        wrong = true
      }
      guard let every else { return }
      try? await Task.sleep(for: every)
    } while !Task.isCancelled
  }
  @concurrent private static func made(_ data: Data) async -> UIImage? {
    // (opened here, and not as it is drawn; never larger than a phone is)
    await UIImage(data: data)?.byPreparingForDisplay()
  }
}
