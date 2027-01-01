import CoreText
import SwiftUI
import UIKit

/// The colours of the web app, by night and by day.
nonisolated enum Paint {
  static let ground = two(0x0f1718, 0xe6ebe8)
  static let plate = two(0x182223, 0xfafcfa)
  static let sunk = two(0x121b1c, 0xeef2ef)
  static let ink = two(0xe4ebe8, 0x14211f)
  static let soft = two(0x9aaba5, 0x51615d)
  static let rule = two(0x2c393a, 0xcdd6d1)
  static let link = two(0x8bbcf0, 0x14508f)
  static let press = two(0xcfe3da, 0x143a34)
  static let pressInk = two(0x10201c, 0xf3f8f5)
  static let clear = two(0x4cc284, 0x1c7d4d)
  static let merged = two(0xa371f7, 0x8250df)
  static let caution = two(0xe8a63c, 0xa86400)
  static let danger = two(0xf2796f, 0xb3261e)
  static let moving = two(0x8bbcf0, 0x14508f)
  static let idle = two(0x70807b, 0x8a9893)
  static let off = two(0x3f4d4d, 0xb9c5bf)
  static let sure = two(0xc2463f, 0xb3322c)
  static let added = two(0x17362a, 0xdcefe3)
  static let removed = two(0x40211f, 0xf7dfdc)
  static let word = two(0xc9a6f5, 0x6f3fa3)
  static let text = two(0xecb871, 0x824600)
  static let value = two(0xf29ac4, 0xa02c6d)
  static let name = two(0x8bbcf0, 0x14508f)
  static let type = two(0x74d3c0, 0x0a5f57)
  static let card = two(0x1d2a2b, 0xfafcfa)

  static func two(_ night: UInt32, _ day: UInt32) -> Color {
    Color(
      uiColor: UIColor { @Sendable traits in
        plain(traits.userInterfaceStyle == .dark ? night : day)
      })
  }

  static func plain(_ hex: UInt32) -> UIColor {
    UIColor(
      red: CGFloat(hex >> 16 & 0xff) / 255, green: CGFloat(hex >> 8 & 0xff) / 255,
      blue: CGFloat(hex & 0xff) / 255, alpha: 1)
  }
}

/// What a lamp says. The words the server uses are the cases' raw values.
nonisolated enum Lamp: String, CaseIterable, Sendable {
  case passed, failed, running, queued, held, standards, cancelled, none, ready, conflicts, failing
  case behind, waiting, checking, stopping, draft, open, merged, closed, reviewed, due, review
  case finding, left, fixed, skipped, flaky, quarantined
  case timedOut = "timed-out"

  /// A word nobody knows yet is no reason to show nothing.
  init(_ word: String) { self = Lamp(rawValue: word) ?? .none }

  var colour: Color {
    switch self {
    case .passed, .open, .ready, .reviewed, .fixed: Paint.clear
    case .failed, .closed, .failing, .conflicts, .timedOut: Paint.danger
    case .standards, .review, .finding, .behind, .flaky, .due, .quarantined: Paint.caution
    case .running, .checking, .stopping: Paint.moving
    case .merged: Paint.merged
    default: Paint.idle
    }
  }
  var isHollow: Bool {
    switch self {
    case .left, .queued, .waiting, .draft, .none, .held: true
    default: false
    }
  }
  var isMoving: Bool { self == .running || self == .checking || self == .stopping }

  var word: String {
    switch self {
    case .passed: "Passed"
    case .failed: "Failed"
    case .running: "Running"
    case .queued: "Waiting for a runner"
    case .held: "Waiting for its turn"
    case .standards: "Held up by standards"
    case .cancelled: "Cancelled"
    case .none: "No CI yet"
    case .ready: "Ready to merge"
    case .conflicts: "Conflicts"
    case .failing: "CI failed"
    case .behind: "Behind its base"
    case .waiting: "CI is running"
    case .checking: "GitHub is checking"
    case .stopping: "Being cancelled"
    case .draft: "Draft"
    case .open: "Open"
    case .merged: "Merged"
    case .closed: "Closed"
    case .reviewed: "Reviewed by agents"
    case .due, .review: "Waiting for a review"
    case .finding: "1 finding is open"
    case .left: "Left as is"
    case .fixed: "Fixed"
    case .skipped: "Skipped"
    case .timedOut: "Ran out of time"
    case .flaky: "Flaky"
    case .quarantined: "Quarantined"
    }
  }

  /// Why what is in this state cannot be merged.
  var notYet: String? {
    switch self {
    case .conflicts: "It conflicts with its base"
    case .failing: "Its CI failed"
    case .behind: "It is behind its base"
    case .waiting: "Its CI is running"
    case .checking: "GitHub is working out whether it can"
    case .standards: "standards could not finish its CI"
    case .draft: "It is a draft"
    case .review: "No fresh agent has reviewed it"
    case .finding: "A finding of its review is open"
    default: nil
    }
  }
}

/// Overpass, the web app's letters, at any weight between 100 and 900.
@MainActor enum Letters {
  private static var made: [Int: UIFont] = [:]
  private static let base: UIFont? = {
    // (iOS draws widgets and the island in a program of its own, which has no letters that were read from a file)
    guard Bundle.main.bundleURL.pathExtension != "appex",
      let file = Bundle.main.url(forResource: "Overpass", withExtension: "ttf"),
      let data = try? Data(contentsOf: file) as CFData,
      let found = CTFontManagerCreateFontDescriptorFromData(data)
    else { return nil }
    return CTFontCreateWithFontDescriptor(found, 16, nil) as UIFont
  }()

  static func font(_ size: CGFloat, _ weight: Int) -> Font {
    let size = (size * 2).rounded() / 2
    let key = Int(size * 2) * 1000 + weight
    if let had = made[key] { return Font(had) }
    guard let base else { return .system(size: size, weight: weight > 660 ? .bold : .medium) }
    let axis = 0x7767_6874  // wght
    let look = base.fontDescriptor.addingAttributes([
      UIFontDescriptor.AttributeName(rawValue: kCTFontVariationAttribute as String): [axis: weight]
    ])
    let font = UIFont(descriptor: look, size: size)
    made[key] = font
    return Font(font)
  }
}

/// A size of the board at the size of text its owner has chosen.
struct Typed: ViewModifier {
  @ScaledMetric private var size: CGFloat
  private let weight: Int
  private let mono: Bool

  init(_ size: CGFloat, _ weight: Int, mono: Bool = false) {
    _size = ScaledMetric(wrappedValue: size, relativeTo: size > 24 ? .title : .body)
    self.weight = weight
    self.mono = mono
  }

  func body(content: Content) -> some View {
    content.font(
      mono
        ? .system(size: size, weight: weight > 550 ? .semibold : .regular, design: .monospaced)
        : Letters.font(size, weight))
  }
}

extension View {
  /// Letters of this size and weight, as on the board: `type(16, 640)`.
  func type(_ size: CGFloat, _ weight: Int = 450) -> some View { modifier(Typed(size, weight)) }
  func mono(_ size: CGFloat = 13, _ weight: Int = 450) -> some View {
    modifier(Typed(size, weight, mono: true))
  }
}

nonisolated extension Animation {
  /// The board's two movements: one that lands, and one that settles.
  static let lands = Animation.spring(response: 0.42, dampingFraction: 0.68)
  static let settles = Animation.spring(response: 0.46, dampingFraction: 0.86)
}

/// A lamp: full, hollow, or breathing while something goes on.
struct LampDot: View {
  let lamp: Lamp
  var size: CGFloat = 10
  @Environment(\.accessibilityReduceMotion) private var still
  @State private var breathes = false

  var body: some View {
    Circle()
      .fill(lamp.isHollow ? .clear : lamp.colour)
      .strokeBorder(lamp.isHollow ? Paint.idle : .clear, lineWidth: 2)
      .frame(width: size, height: size)
      .background {
        if lamp.isMoving, !still {
          Circle().fill(lamp.colour)
            .padding(-4)
            .scaleEffect(breathes ? 1.15 : 0.6)
            .opacity(breathes ? 0.38 : 0)
            .animation(.easeInOut(duration: 1.2).repeatForever(), value: breathes)
            .onAppear { breathes = true }
        }
      }
      .accessibilityHidden(true)
  }
}

/// A lamp and its word.
struct Status: View {
  let lamp: Lamp
  var text: String?

  init(_ lamp: Lamp, _ text: String? = nil) {
    self.lamp = lamp
    self.text = text
  }

  var body: some View {
    HStack(alignment: .firstTextBaseline, spacing: 8) {
      LampDot(lamp: lamp).alignmentGuide(.firstTextBaseline) { $0[.bottom] }
      Text(text ?? lamp.word).type(14, 620).foregroundStyle(Paint.ink)
        .fixedSize(horizontal: false, vertical: true)
        .contentTransition(.opacity)
    }
    .accessibilityElement(children: .combine)
  }
}
