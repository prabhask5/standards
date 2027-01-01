import AppIntents
import Core
import Standards
import SwiftUI
import WidgetKit

@main
struct Widgets: WidgetBundle {
  var body: some Widget {
    MainWidget()
    NeedsWidget()
    LockWidget()
    RunGoesOn()
    OpenControl()
  }
}

nonisolated struct Moment2: TimelineEntry {
  let date: Date
  let it: Glance?
}

/// Asked again each half hour, and whenever the app has another state. One that is older is paler, with its age.
nonisolated struct Provider: TimelineProvider {
  func placeholder(in context: Context) -> Moment2 { Moment2(date: .now, it: nil) }
  func getSnapshot(in context: Context, completion: @escaping (Moment2) -> Void) {
    var it = Glance.kept(in: Standards.shared)
    #if STEPS
      if it == nil, context.isPreview { it = .invented }
    #endif
    completion(Moment2(date: .now, it: it))
  }
  func getTimeline(
    in context: Context, completion: @escaping @Sendable (Timeline<Moment2>) -> Void
  ) {
    Task {
      let it = await Glance.read(in: Standards.shared)
      var all = [Moment2(date: .now, it: it)]
      if let it { all.append(Moment2(date: max(.now, it.at) + Glance.old + 1, it: it)) }
      completion(Timeline(entries: all, policy: .after(.now + 1800)))
    }
  }
}

/// What holds for each of them: not connected, and too old.
private struct Shown<Content: View>: View {
  let at: Moment2
  @ViewBuilder let content: (Glance) -> Content
  var body: some View {
    Group {
      if let it = at.it {
        let old = it.isOld(at.date)
        content(it)
          .opacity(old ? 0.6 : 1)
          .overlay(alignment: .bottomTrailing) {
            if old {
              Text("as of \(it.at, style: .time)").font(.system(size: 10, weight: .medium))
                .foregroundStyle(Paint.soft)
            }
          }
      } else {
        Text("Connect standards in the app").type(14, 620).foregroundStyle(Paint.soft)
          .multilineTextAlignment(.center)
          .frame(maxWidth: .infinity, maxHeight: .infinity)
      }
    }
    .foregroundStyle(Paint.ink)
    .dynamicTypeSize(...DynamicTypeSize.xLarge)
    .containerBackground(for: .widget) { Paint.ground }
  }
}

extension Glance {
  fileprivate var sentence: String {
    needed == 0
      ? "The line is clear" : needed == 1 ? "One thing needs you" : "\(needed) things need you"
  }
  /// Red ones first.
  fileprivate var sorted: [Main] {
    mains.filter { $0.state == "failed" } + mains.filter { $0.state != "failed" }
  }
}

struct MainWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "main", provider: Provider()) { at in
      Shown(at: at) { it in
        VStack(alignment: .leading, spacing: 9) {
          Text("Main").type(15, 740)
          ForEach(it.sorted.prefix(3)) { one in
            HStack(spacing: 9) {
              SignalSign(lamp: Lamp(one.state)).frame(width: 22, height: 26)
              Text(one.repo.split(separator: "/").last.map(String.init) ?? one.repo).type(14.5, 620)
                .lineLimit(1)
            }
            .accessibilityElement()
            .accessibilityLabel("\(one.repo), \(Lamp(one.state).word)")
          }
          Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
      }
      .widgetURL(Ways.url("/"))
    }
    .configurationDisplayName("Main")
    .description("How main stands in your repositories, red ones first.")
    .supportedFamilies([.systemSmall])
  }
}

struct NeedsWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "needs", provider: Provider()) { NeedsView(at: $0) }
      .configurationDisplayName("What needs you")
      .description("With Merge on what is ready.")
      .supportedFamilies([.systemMedium, .systemLarge])
  }
}
private struct NeedsView: View {
  let at: Moment2
  @Environment(\.widgetFamily) private var family
  var body: some View {
    let isLarge = family == .systemLarge
    Shown(at: at) { it in
      VStack(alignment: .leading, spacing: 10) {
        HStack {
          Text(it.sentence).type(16, 740)
          Spacer()
          SignalSign(lamp: it.needed == 0 ? .passed : .failed).frame(width: 22, height: 26)
        }
        ForEach(it.needs.prefix(isLarge ? 4 : 2)) { row($0) }
        if isLarge {
          Spacer(minLength: 0)
          Text("Main").type(14, 740).foregroundStyle(Paint.soft)
          LazyVGrid(
            columns: [
              GridItem(.flexible(), alignment: .leading),
              GridItem(.flexible(), alignment: .leading),
            ],
            spacing: 8
          ) {
            ForEach(it.sorted.prefix(6)) { one in
              HStack(spacing: 8) {
                LampDot(lamp: Lamp(one.state))
                Text(one.repo.split(separator: "/").last.map(String.init) ?? one.repo)
                  .type(14, 600).lineLimit(1)
              }
            }
          }
        }
        if !isLarge { Spacer(minLength: 0) }
      }
    }
    .widgetURL(Ways.url("/"))
  }
  private func row(_ one: Glance.Line) -> some View {
    HStack(spacing: 10) {
      Link(destination: Ways.url(one.link) ?? URL(filePath: "/")) {
        VStack(alignment: .leading, spacing: 1) {
          Text(one.title).type(14.5, 640).foregroundStyle(Paint.ink).lineLimit(1)
          Text(one.text).type(12.5).foregroundStyle(Paint.soft).lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
      }
      if one.isReady, one.kind == "merge", let pull = one.pull, let commit = one.commit {
        Button(intent: MergeIt(one.repo, pull, commit)) {
          Text("Merge").type(13.5, 700).foregroundStyle(Paint.pressInk)
            .padding(.horizontal, 14).frame(height: 32).background(Paint.press, in: .capsule)
        }
        .buttonStyle(.plain)
      }
    }
  }
}

struct LockWidget: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "lock", provider: Provider()) { LockView(at: $0) }
      .configurationDisplayName("standards")
      .description("Whether the line is clear.")
      .supportedFamilies([.accessoryCircular, .accessoryRectangular, .accessoryInline])
  }
}
private struct LockView: View {
  let at: Moment2
  @Environment(\.widgetFamily) private var family
  var body: some View {
    let first = at.it?.needs.first
    Group {
      switch family {
      case .accessoryInline:
        Text(
          at.it == nil
            ? "standards" : first.map { "\($0.title): \(short($0.repo))" } ?? "The line is clear")
      case .accessoryCircular:
        ZStack {
          AccessoryWidgetBackground()
          VStack(spacing: 1) {
            SignalSign(lamp: first == nil ? .passed : .failed, plain: true)
              .frame(width: 22, height: 24)
            if let n = at.it?.needed, n > 0 { Text("\(n)").font(.system(size: 13, weight: .bold)) }
          }
        }
        .accessibilityElement().accessibilityLabel(at.it?.sentence ?? "standards")
      default:
        VStack(alignment: .leading, spacing: 1) {
          if let first {
            Text(first.title).font(.headline).lineLimit(1)
            Text(first.text).lineLimit(1)
            if let n = at.it?.needed, n > 1 { Text("\(n - 1) more").foregroundStyle(.secondary) }
          } else {
            Text(at.it == nil ? "Connect standards in the app" : "The line is clear").font(
              .headline)
          }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
      }
    }
    .containerBackground(for: .widget) { Color.clear }
    .widgetURL(Ways.url(first?.link ?? "/"))
  }
  private func short(_ repo: String) -> String {
    repo.split(separator: "/").last.map(String.init) ?? repo
  }
}

struct OpenControl: ControlWidget {
  var body: some ControlWidgetConfiguration {
    StaticControlConfiguration(kind: "open") {
      ControlWidgetButton(action: OpenPage("/")) {
        Label("Open standards", systemImage: "signpost.right.fill")
      }
    }
    .displayName("Open standards")
  }
}

#if STEPS
  extension Glance {
    /// What iOS' list of widgets shows in a build for trying, before there is a connection.
    fileprivate nonisolated static var invented: Glance? {
      let words = """
        {"at": \(Date.now.timeIntervalSinceReferenceDate), "needed": 3, "going": 1, "needs": [
        {"id": "1", "kind": "red", "repo": "alex/lantern", "title": "Main is red",
         "text": "The last run on the default branch failed.", "link": "/runs/alex/lantern/7670", "isReady": false},
        {"id": "2", "kind": "merge", "repo": "alex/harbor", "title": "Retries wait longer each time",
         "text": "Everything passed.", "link": "/pulls/alex/harbor/41", "pull": 41, "commit": "34a5e13", "isReady": true},
        {"id": "3", "kind": "person", "repo": "", "title": "Kim has a new iPhone",
         "text": "Their iPhone 18 Pro waits until you allow it.", "link": "/apps/people/person-2", "isReady": false}],
        "mains": [{"repo": "alex/atlas", "state": "passed"}, {"repo": "alex/lantern", "state": "failed"},
        {"repo": "alex/harbor", "state": "passed"}, {"repo": "alex/standards", "state": ""}]}
        """
      return try? JSONDecoder().decode(Glance.self, from: Data(words.utf8))
    }
  }
#endif
