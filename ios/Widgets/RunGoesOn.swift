import ActivityKit
import SwiftUI
import WidgetKit

/// A run that is followed, in the Dynamic Island and on the Lock Screen: its line, and the train as far as it is.
struct RunGoesOn: Widget {
  var body: some WidgetConfiguration {
    ActivityConfiguration(for: StandardsActivityAttributes.self) { context in
      VStack(spacing: 12) {
        HStack(spacing: 12) {
          SignalSign(lamp: Lamp(context.state.state)).frame(width: 30, height: 36)
          Told(now: context.state)
          Count(now: context.state).type(17, 680)
        }
        Way2(now: context.state)
      }
      .padding(16)
      .foregroundStyle(Paint.ink)
      .environment(\.colorScheme, .dark)
      .activityBackgroundTint(Color(uiColor: Paint.plain(0x0f1718)).opacity(0.8))
      .widgetURL(Ways.url(context.attributes.url))
    } dynamicIsland: { context in
      let now = context.state
      let lamp = Lamp(now.state)
      return DynamicIsland {
        DynamicIslandExpandedRegion(.leading) {
          SignalSign(lamp: lamp).frame(width: 30, height: 38)
        }
        DynamicIslandExpandedRegion(.center) { Told(now: now) }
        DynamicIslandExpandedRegion(.trailing) {
          // (the corner is round: it would cut the last figure)
          Count(now: now).type(16, 680).padding(.trailing, 10).padding(.top, 6)
        }
        DynamicIslandExpandedRegion(.bottom) { Way2(now: now).padding(.top, 6) }
      } compactLeading: {
        Image(systemName: "tram.fill").foregroundStyle(lamp.colour)
      } compactTrailing: {
        Count(now: now).type(13, 680).frame(width: now.isOver ? 20 : 44)
      } minimal: {
        Image(systemName: now.state == "failed" ? "exclamationmark" : "tram.fill")
          .foregroundStyle(lamp.colour)
      }
      .widgetURL(Ways.url(context.attributes.url))
      .keylineTint(lamp.colour)
    }
  }
}

private struct Told: View {
  let now: StandardsActivityAttributes.ContentState
  var body: some View {
    VStack(alignment: .leading, spacing: 2) {
      Text(now.title).type(15, 680).lineLimit(1)
      if !now.text.isEmpty { Text(now.text).type(13).foregroundStyle(Paint.soft).lineLimit(1) }
    }
    .frame(maxWidth: .infinity, alignment: .leading)
  }
}

/// How long it runs, counted by iOS; at the end what became of it.
private struct Count: View {
  let now: StandardsActivityAttributes.ContentState
  var body: some View {
    Group {
      if now.isOver {
        Image(systemName: now.state == "passed" ? "checkmark" : "xmark")
          .foregroundStyle(Lamp(now.state).colour)
      } else if let began = now.startedAt {
        Text(Date(timeIntervalSince1970: Double(began)), style: .timer)
      }
    }
    .monospacedDigit().lineLimit(1).minimumScaleFactor(0.7).multilineTextAlignment(.trailing)
    .frame(maxWidth: 64, alignment: .trailing)
  }
}

private struct Way2: View {
  let now: StandardsActivityAttributes.ContentState
  var body: some View {
    let done = now.isOver ? 1 : min(max(now.done ?? 0.04, 0.04), 1)
    GeometryReader { room in
      ZStack(alignment: .leading) {
        Capsule().fill(Paint.ink.opacity(0.18)).frame(height: 4)
        Capsule().fill(Lamp(now.state).colour).frame(width: room.size.width * done, height: 4)
        Image(systemName: "tram.fill").font(.system(size: 14))
          .foregroundStyle(Lamp(now.state).colour)
          .offset(x: max(0, room.size.width * done - 16), y: -10)
      }
      .frame(maxHeight: .infinity, alignment: .bottom)
    }
    .frame(height: 24)
    .accessibilityElement()
    .accessibilityLabel("\(Int(done * 100)) percent done")
  }
}
