import SwiftUI

/// The mark of standards: a signal. Its arm is up where the line is clear, level where it is not, half way for amber.
struct SignalSign: View {
  let lamp: Lamp
  /// In one colour, for the Lock Screen and for a tinted Home Screen.
  var plain = false
  var body: some View {
    Canvas { context, size in
      let one = min(size.width / 20, size.height / 24)
      context.translateBy(x: (size.width - 20 * one) / 2, y: (size.height - 24 * one) / 2)
      context.scaleBy(x: one, y: one)
      let post = plain ? Color.primary : Paint.press
      context.fill(Path(CGRect(x: 3.6, y: 4, width: 2, height: 18)), with: .color(post))
      context.fill(
        Path(roundedRect: CGRect(x: 1, y: 21, width: 8, height: 2), cornerRadius: 1),
        with: .color(post))
      let up =
        switch lamp {
        case .passed, .ready, .fixed: 30.0
        case .standards, .due, .queued, .running: 15.0
        default: 0.0
        }
      var arm = context
      arm.translateBy(x: 4.6, y: 6)
      arm.rotate(by: .degrees(-up))
      let colour = plain ? Color.primary : lamp.isHollow ? Paint.idle : lamp.colour
      arm.fill(
        Path(roundedRect: CGRect(x: -1, y: -2, width: 15, height: 4), cornerRadius: 1.2),
        with: .color(colour))
      context.fill(
        Path(ellipseIn: CGRect(x: 2, y: 3.4, width: 5.2, height: 5.2)), with: .color(post))
      if !plain {
        context.fill(
          Path(ellipseIn: CGRect(x: 3.2, y: 4.6, width: 2.8, height: 2.8)),
          with: .color(Paint.two(0xffd96a, 0xffd96a)))
      }
    }
    .accessibilityHidden(true)
  }
}
