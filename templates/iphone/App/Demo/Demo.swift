#if STEPS
  import Core
  import Standards
  import SwiftUI

  /// Every screen and state on invented data, without a server. Demo/steps.json is the list: the tests, the
  /// pictures and the previews go through it, so a new screen or state gets a line there and a case here.
  struct Demo: View {
    let step: String
    let show: (String?) -> Void

    var body: some View {
      screen
        .id(step)
        .overlay(alignment: .topTrailing) {
          if !Standards.still { menu.padding(.trailing) }
        }
        .transaction { if Standards.still { $0.animation = nil } }
    }

    @ViewBuilder private var screen: some View {
      switch step {
      case "empty": Home(notes: Notes())
      case "newer":
        Home(notes: Invented.notes)
          .onAppear {
            Updates.shared.pretend(newer: .init(version: "1.1.0", notes: ["Notes can be searched"]))
          }
      case "runs-out":
        Home(notes: Invented.notes).onAppear {
          Updates.shared.pretend(runsOut: Invented.day.addingTimeInterval(9 * 86400))
        }
      case "closed": Closed(by: "Alex")
      default: Home(notes: Invented.notes).onAppear { Updates.shared.pretend() }
      }
    }

    private var menu: some View {
      Menu("Show…") {
        ForEach(Standards.steps) { one in
          Button(one.name) { show(one.id) }
        }
        Divider()
        Button("Leave the demo") {
          Standards.leaveDemo()
          show(nil)
        }
      }
      .buttonStyle(.glass)
    }
  }

  /// Invented, and the same each time.
  enum Invented {
    static let day = Date(timeIntervalSince1970: 1_780_000_000)

    @MainActor static var notes: Notes {
      Notes([
        Note(text: "Ask at the library whether the map room is open again", written: day),
        Note(text: "Bread, lemons, the good tea", written: day.addingTimeInterval(-5400)),
        Note(
          text: "The ferry leaves from the other pier until spring",
          written: day.addingTimeInterval(-90000)),
      ])
    }
  }
#endif
