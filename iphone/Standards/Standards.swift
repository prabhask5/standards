import Foundation

/// What standards tells every app about itself (docs/iphone.md). What is said here is written into the app when it
/// is signed; before that, on a computer and in the tests, it is version 0.0.0 and knows of no update.
public enum Standards {
  /// The version of this app, as its page has it: "1.5.0".
  public static var version: String { said("StandardsVersion") ?? "0.0.0" }

  /// Higher each time the app is signed, also for the same version.
  public static var build: Int {
    Int(Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "") ?? 0
  }

  /// The pull request this app is a preview of, or nil in the app itself.
  public static var preview: Int? {
    let number = Bundle.main.object(forInfoDictionaryKey: "StandardsPreview") as? Int ?? 0
    return number > 0 ? number : nil
  }

  /// The step the app opens with, or nil when it opens as itself: the one it was told (`-demo <id>`), and in a
  /// preview the first, until `leaveDemo()`. Always nil in an app people install.
  public static var demo: String? {
    #if targetEnvironment(simulator)
      _ = Measure.asked
    #endif
    #if STEPS
      if let told = argument("-demo") { return told }
      return preview != nil && !UserDefaults.standard.bool(forKey: "standards.demo.left")
        ? steps.first?.id : nil
    #else
      return nil
    #endif
  }

  /// The owner of a preview went on to the app itself; it opens there from now on.
  public static func leaveDemo() { UserDefaults.standard.set(true, forKey: "standards.demo.left") }

  /// Nothing moves (`-still`): its picture is being taken.
  public static var still: Bool { ProcessInfo.processInfo.arguments.contains("-still") }

  /// Every screen and state of the demo, from Demo/steps.json, in its order.
  public static let steps: [Step] = {
    guard let file = Bundle.main.url(forResource: "steps", withExtension: "json"),
      let data = try? Data(contentsOf: file)
    else { return [] }
    return (try? JSONDecoder().decode([Step].self, from: data)) ?? []
  }()

  public struct Step: Codable, Identifiable, Hashable, Sendable {
    public let id: String
    public let name: String
  }

  /// What the app, its widgets, its share sheet and its notifications have in common.
  public static let shared = Shared()

  static func said(_ key: String) -> String? {
    guard let text = Bundle.main.object(forInfoDictionaryKey: key) as? String, !text.isEmpty else {
      return nil
    }
    return text
  }

  static func argument(_ name: String) -> String? {
    let all = ProcessInfo.processInfo.arguments
    guard let at = all.firstIndex(of: name), at + 1 < all.count else { return nil }
    return all[at + 1]
  }
}
