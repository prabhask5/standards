import AppIntents
import Core
import Standards

// What can be asked without opening the app. Nothing of it goes past the app's own lock.

struct WhatNeedsMe: AppIntent {
  static let title: LocalizedStringResource = "What needs me"
  static let description = IntentDescription("Says what waits for you in standards.")
  static let authenticationPolicy = IntentAuthenticationPolicy.requiresAuthentication
  func perform() async throws -> some IntentResult & ProvidesDialog {
    let it = try await Asked.now()
    guard it.needed > 0 else { return .result(dialog: "Nothing. The line is clear.") }
    let names = it.needs.prefix(3).map(\.title).joined(separator: "; ")
    return .result(
      dialog:
        "\(it.needed == 1 ? "One thing needs you" : "\(it.needed) things need you"): \(names).")
  }
}

struct IsMainGreen: AppIntent {
  static let title: LocalizedStringResource = "Is main green"
  static let description = IntentDescription("Says how main stands in your repositories.")
  static let authenticationPolicy = IntentAuthenticationPolicy.requiresAuthentication
  func perform() async throws -> some IntentResult & ProvidesDialog {
    let it = try await Asked.now()
    let red = it.mains.filter { $0.state == "failed" }.map { Say.short($0.repo) }
    return .result(
      dialog: red.isEmpty
        ? "Yes, everywhere." : "No. Main is red in \(red.joined(separator: ", ")).")
  }
}

nonisolated enum Asked {
  static func now() async throws -> Glance {
    guard !Ways.isLocked else { throw WontDo(words: "standards is locked. Open it first.") }
    guard let it = await Glance.read(in: Standards.shared) else {
      throw WontDo(words: "standards isn’t connected. Open it first.")
    }
    return it
  }
}

struct Sentences: AppShortcutsProvider {
  static var appShortcuts: [AppShortcut] {
    AppShortcut(
      intent: WhatNeedsMe(), phrases: ["What needs me in \(.applicationName)"],
      shortTitle: "What needs me", systemImageName: "bell")
    AppShortcut(
      intent: IsMainGreen(), phrases: ["Is main green in \(.applicationName)"],
      shortTitle: "Is main green", systemImageName: "signpost.right")
    AppShortcut(
      intent: OpenPage(), phrases: ["Open \(.applicationName)"], shortTitle: "Open standards",
      systemImageName: "tram.fill")
  }
}
