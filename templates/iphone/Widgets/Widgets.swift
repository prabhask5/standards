import Standards
import SwiftUI
import WidgetKit

@main
struct Widgets: WidgetBundle {
  var body: some Widget { Newest() }
}

/// What was written last, as the app left it in the shared store under "newest".
struct Newest: Widget {
  var body: some WidgetConfiguration {
    StaticConfiguration(kind: "newest", provider: Provider()) { entry in
      Text(entry.text)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .containerBackground(.background, for: .widget)
    }
    .configurationDisplayName("Newest")
    .description("What you wrote last.")
    .supportedFamilies([.systemSmall, .systemMedium])
  }
}

nonisolated struct Entry: TimelineEntry {
  let date: Date
  let text: String
}

nonisolated struct Provider: TimelineProvider {
  private var now: Entry {
    Entry(date: Date(), text: Standards.shared.value(String.self, for: "newest") ?? "Nothing yet")
  }

  func placeholder(in context: Context) -> Entry { Entry(date: Date(), text: "Water the fern") }

  func getSnapshot(in context: Context, completion: @escaping (Entry) -> Void) { completion(now) }

  func getTimeline(in context: Context, completion: @escaping (Timeline<Entry>) -> Void) {
    completion(Timeline(entries: [now], policy: .never))
  }
}
