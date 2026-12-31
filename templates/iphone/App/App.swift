import Core
import Standards
import SwiftUI

@main
struct Main: App {
  var body: some Scene {
    WindowGroup { Start() }
  }
}

/// The app itself, or the demo when it was opened with one.
struct Start: View {
  @State private var step = Standards.demo
  @State private var notes = Notes(at: URL.documentsDirectory.appending(path: "notes.json"))
  @Environment(\.scenePhase) private var phase

  var body: some View {
    if let step {
      Demo(step: step) { self.step = $0 }
    } else {
      Group {
        if let owner = Updates.shared.closed { Closed(by: owner) } else { Home(notes: notes) }
      }
      .onChange(of: phase, initial: true) {
        if phase == .active { Task { await Updates.shared.check() } }
      }
    }
  }
}
