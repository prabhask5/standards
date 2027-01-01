import Core
import SwiftUI

/// The places, on glass. It gets small while one reads on.
struct Bar: View {
  @Environment(Desk.self) private var desk
  @Environment(\.screen) private var screen
  @Environment(\.dynamicTypeSize) private var type
  @Environment(\.accessibilityReduceMotion) private var calm
  @Namespace private var glass
  /// The place a finger is over, while it goes along the bar.
  @State private var over: Int?

  private var isSmall: Bool { desk.isSmall && !type.isAccessibilitySize && !calm }
  private var at: Int { Place.tabs.firstIndex(of: desk.root) ?? 4 }

  var body: some View {
    HStack(spacing: 0) {
      if isSmall {
        Button {
          desk.grows()
        } label: {
          one(at).frame(width: 82, height: 54)
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Places")
      } else {
        ForEach(0..<5, id: \.self) { i in
          if i == 4 { more } else { place(i) }
        }
      }
    }
    .padding(.horizontal, isSmall ? 0 : 4)
    .frame(height: isSmall ? 54 : 64)
    .frame(maxWidth: isSmall ? 82 : .infinity)
    .contentShape(.capsule)
    .glassEffect(.regular.tint(Glass.bar).interactive(), in: .capsule)
    .simultaneousGesture(isSmall ? nil : along)
    .padding(.horizontal, 20)
    .padding(.bottom, isSmall ? 26 : 22)
    .frame(maxWidth: .infinity, alignment: .leading)
    .accessibilityElement(children: .contain)
    .accessibilityIdentifier("places")
  }

  private func place(_ i: Int) -> some View {
    Button {
      desk.turn(to: Place.tabs[i])
    } label: {
      one(i)
    }
    .buttonStyle(.plain)
    .accessibilityShowsLargeContentViewer { Label(names[i], systemImage: signs[i]) }
    .accessibilityLabel(names[i])
    .accessibilityValue(says(i))
    .accessibilityAddTraits(at == i ? .isSelected : [])
  }

  private var more: some View {
    Menu {
      ForEach(Place.more, id: \.self) { place in
        Button {
          desk.turn(to: place)
        } label: {
          Label(place.name, systemImage: sign(place))
          if let state = state(place) { Text(state) }
        }
      }
    } label: {
      one(4)
    }
    .menuOrder(.fixed)
    .accessibilityLabel("More")
    .accessibilityAddTraits(at == 4 ? .isSelected : [])
  }

  private func one(_ i: Int) -> some View {
    let on = (over ?? at) == i
    return VStack(spacing: 3) {
      Image(systemName: signs[i]).font(.system(size: 20, weight: .semibold))
        .frame(height: 24)
        .overlay(alignment: .topTrailing) { badge(i).offset(x: 13, y: -5) }
      if !isSmall, !type.isAccessibilitySize {
        Text(i == 4 && at == 4 ? desk.root.name : names[i]).type(10.5, 640).lineLimit(1)
          .minimumScaleFactor(0.7)
      }
    }
    .foregroundStyle(on ? Paint.ink : Paint.soft)
    .frame(maxWidth: .infinity, maxHeight: .infinity)
    .background {
      if on, !isSmall {
        Capsule().fill(Paint.ink.opacity(0.12)).padding(.vertical, 4)
          .scaleEffect(x: over == nil ? 1 : 1.1, y: over == nil ? 1 : 1.16)
          .matchedGeometryEffect(id: "lens", in: glass)
      }
    }
    .animation(calm ? nil : Move.lens, value: over ?? at)
    .contentShape(.rect)
  }

  /// A finger along the bar: the lens follows it, with a tick at each place.
  private var along: some Gesture {
    DragGesture(minimumDistance: 14)
      .onChanged {
        let wide = (screen.width - 48) / 5
        let now = min(max(Int(($0.location.x - 4) / wide), 0), 4)
        if over != now {
          if over != nil { Feel.play(.tick, .relay) }
          over = now
        }
      }
      .onEnded { _ in
        if let over, over < 4, over != at { desk.turn(to: Place.tabs[over]) }
        over = nil
      }
  }

  private let names = ["Home", "PRs", "Runs", "Tests", "More"]
  private let signs = [
    "house.fill", "arrow.triangle.pull", "tram.fill", "checklist", "ellipsis.circle.fill",
  ]
  private func sign(_ place: Place) -> String {
    switch place {
    case .metrics: "chart.xyaxis.line"
    case .repos: "shippingbox"
    case .apps: "iphone"
    case .machines: "server.rack"
    case .standards: "signpost.right"
    default: "gearshape"
    }
  }

  private var needs: Int { desk.dash.page(.home).value?.needs.count ?? 0 }
  private var open: Int { desk.dash.page(.pulls).value?.count ?? 0 }
  private func says(_ i: Int) -> String {
    i == 0 && needs > 0 ? "\(needs) need you" : i == 1 && open > 0 ? "\(open) open" : ""
  }
  private func state(_ place: Place) -> String? {
    switch place {
    case .apps:
      let n = desk.dash.page(.phones).value?.apps.count { $0.here?.newer == true } ?? 0
      return n > 0 ? "\(n) to install" : nil
    case .machines:
      guard let room = desk.dash.page(.machines).value else { return nil }
      let n = (room.linux.going + room.macos.going).count { $0.state == "works" }
      return n > 0 ? "\(n) at work" : nil
    default: return nil
    }
  }
  @ViewBuilder private func badge(_ i: Int) -> some View {
    let n = i == 0 ? needs : i == 1 ? open : 0
    if n > 0 {
      Text("\(n)").type(11, 750).monospacedDigit().contentTransition(.numericText())
        .foregroundStyle(i == 0 ? .white : Paint.pressInk)
        .fixedSize().padding(.horizontal, 5).frame(minWidth: 18, minHeight: 18)
        .background(i == 0 ? Paint.sure : Paint.press, in: .capsule)
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .accessibilityHidden(true)
    }
  }
}
