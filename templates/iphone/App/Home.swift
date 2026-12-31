import Core
import Standards
import SwiftUI

/// The first screen: a list to write in, that keeps what is written.
struct Home: View {
  @Bindable var notes: Notes
  @State private var draft = ""

  var body: some View {
    NavigationStack {
      List {
        UpdateNotice()
        ForEach(notes.all) { note in
          VStack(alignment: .leading, spacing: 4) {
            Text(note.text)
            Text(note.written, format: .dateTime.day().month().hour().minute())
              .font(.footnote)
              .foregroundStyle(.secondary)
          }
          .accessibilityElement(children: .combine)
        }
        .onDelete { notes.remove(at: $0) }
      }
      .overlay {
        if notes.all.isEmpty {
          ContentUnavailableView(
            "Nothing yet", systemImage: "text.bubble",
            description: Text("Write the first one below."))
        }
      }
      .navigationTitle("NAME")
      .safeAreaInset(edge: .bottom) { writing }
    }
  }

  private var writing: some View {
    HStack {
      TextField("Something to keep", text: $draft)
        .submitLabel(.done)
        .onSubmit(add)
        .accessibilityIdentifier("draft")
      Button("Add", action: add)
        .buttonStyle(.glassProminent)
        .disabled(Notes.clean(draft) == nil)
    }
    .padding()
    .glassEffect()
    .padding(.horizontal)
  }

  private func add() {
    if notes.add(draft) { draft = "" }
  }
}

/// All there is once the owner shares the app with somebody no longer. What was written stays in the app.
struct Closed: View {
  let by: String

  var body: some View {
    ContentUnavailableView(
      "This app is closed", systemImage: "lock",
      description: Text(
        by.isEmpty ? "It is not shared with you any more." : "\(by) does not share it any more.")
    )
    .accessibilityIdentifier("closed")
  }
}

/// Says that there is a newer version, and when this one stops opening.
struct UpdateNotice: View {
  private let updates = Updates.shared

  var body: some View {
    if let newer = updates.newer {
      Section {
        Text("Version \(newer.version) is ready").font(.headline)
        ForEach(newer.notes, id: \.self) { Text($0) }
        Button("Install") { updates.install() }.disabled(updates.installing)
        Button("Later") { updates.shown() }.foregroundStyle(.secondary)
      }
    } else if let end = updates.runsOut {
      Section {
        Text("Opens until \(end, format: .dateTime.day().month(.wide))").font(.headline)
        Button("Renew") { updates.install() }.disabled(updates.installing)
      }
    }
  }
}
