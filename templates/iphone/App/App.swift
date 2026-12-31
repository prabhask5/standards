import Core
import Standards
import SwiftUI

@main
struct Main: App {
  var body: some Scene {
    WindowGroup { Start() }
  }
}

/// The app itself, or in a test and a preview the step it was opened with.
struct Start: View {
  #if STEPS
    @State private var step = Standards.demo
  #endif
  @State private var notes = Notes(at: URL.documentsDirectory.appending(path: "notes.json"))
  @Environment(\.scenePhase) private var phase

  var body: some View {
    #if STEPS
      if let step { Demo(step: step) { self.step = $0 } } else { app }
    #else
      app
    #endif
  }

  private var app: some View {
    Group {
      if let owner = Updates.shared.closed { Closed(by: owner) } else { Home(notes: notes) }
    }
    .onChange(of: phase, initial: true) {
      if phase == .active { Task { await Updates.shared.check() } }
    }
  }
}
