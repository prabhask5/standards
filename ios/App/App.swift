import Core
import Standards
import SwiftUI
import UserNotifications

@main
struct Main: App {
  @UIApplicationDelegateAdaptor(Delegate.self) private var delegate
  var body: some Scene { WindowGroup { Start() } }
}

/// What the app is made of, once.
@MainActor
enum Made {
  static let desk: Desk = {
    let choices = Choices()
    let ringer = Ringer(choices)
    let folder = URL.applicationSupportDirectory.appending(path: "answers")
    let dash = Dashboard(vault: Standards.shared, folder: folder)
    let desk = Desk(dash, lock: Lock(in: Standards.shared), choices: choices, ringer: ringer)
    ringer.begins(with: dash)
    dash.onNews = { [weak desk] in desk?.tells($0) }
    dash.onForget = { [weak desk] in desk?.forgets() }
    return desk
  }()
  static let signal = Signal { desk.dash.signal($0) }
  static let outside: Outside = {
    let it = Outside(desk)
    desk.outside = it
    return it
  }()
}

/// The app itself, or in a test and a preview the step it was opened with.
struct Start: View {
  #if STEPS
    @State private var step = Standards.demo
  #endif
  @Environment(\.scenePhase) private var phase

  var body: some View {
    #if STEPS
      if let step { Demo(step: step) { self.step = $0 } } else { app }
    #else
      app
    #endif
  }

  private var app: some View {
    Root(desk: Made.desk, opens: true)
      .task {
        _ = (Made.signal, Made.outside)
        await Made.desk.dash.start()
        await Made.desk.ringer.renews()
      }
      .onChange(of: phase, initial: true) { _, now in
        let desk = Made.desk
        desk.dash.sight(now == .active)
        switch now {
        case .active:
          desk.lock.comesBack()
          Task {
            await Updates.shared.check()
            desk.offersUpdate()
          }
        case .background: desk.lock.goesAway()
        default: break
        }
      }
      .onChange(of: Made.desk.dash.page(.home).value) { Made.outside.counts() }
      .onOpenURL { url in
        // standards://open/runs/…, and standards://runs/… as it is written elsewhere
        let way = url.host() == "open" ? "" : "/" + (url.host() ?? "")
        Made.desk.open(path: way + url.path() + (url.query().map { "?" + $0 } ?? ""))
      }
  }
}

extension Desk {
  /// What the dashboard says by itself comes out of the Dynamic Island.
  func tells(_ news: Dashboard.News) {
    switch news {
    case .noSignal:
      Feel.play(.warning, .stop)
      isle.say(
        .init(
          key: "signal", lamp: .standards, title: "No signal",
          words: "You see it as it was a moment ago."))
    case .notAnswering:
      Feel.play(.warning, .stop)
      isle.say(
        .init(
          key: "signal", lamp: .standards, title: "Your server isn’t answering",
          words: "Nothing is lost. It keeps trying.", button: "Try now", stays: nil
        ) { [weak self] in
          self?.isle.say(
            .init(
              key: "signal", lamp: .running, title: "Trying…",
              words: "It is asked once more.", stays: 6))
          self?.dash.tryNow()
        })
    case .back:
      Feel.play(.success, .bell)
      isle.say(
        .init(key: "signal", lamp: .passed, title: "Back online", words: "Everything is new again.")
      )
    case .closedTheDoor:
      Feel.play(.error, .stop)
      isle.say(
        .init(
          key: "signal", lamp: .failed, title: "The token was stopped.", words: "Make another.",
          stays: 8))
    case .needs(let need):
      let isGood = need.kind == "merge" || need.kind == "app"
      Feel.play(isGood ? .success : .warning, isGood ? .glass : .stop)
      isle.say(
        .init(
          key: "need " + need.id, lamp: isGood ? .ready : .failed, title: need.title,
          words: need.repo.isEmpty ? need.text : "\(short(need.repo)) · \(need.text)",
          button: "See it"
        ) { [weak self] in self?.open(path: need.link) })
    }
  }
  /// The token is gone: nothing of the server stays.
  func forgets() {
    outside?.forgets()
    ringer.forgets()
    choices.forgets()
    agents = nil
    hidesInSwitcher = false
    begins()
  }
  /// *standards 1.1.0 is ready*.
  func offersUpdate() {
    guard let new = Updates.shared.newer else { return }
    isle.say(
      .init(
        key: "version", lamp: .ready, title: "standards \(new.version) is ready",
        words: "It goes on where it was.", button: "Install", stays: 12
      ) { Updates.shared.install() })
    Updates.shared.shown()
  }
}

/// What iOS tells an app and not a view.
final class Delegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
  func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]? = nil
  ) -> Bool {
    let center = UNUserNotificationCenter.current()
    center.delegate = self
    application.shortcutItems = [
      Self.item("/", "What needs you", "bell.fill"),
      Self.item("/pulls", "Pull requests", "arrow.triangle.pull"),
      Self.item("/runs", "Runs", "tram.fill"), Self.item("/mac", "Your Mac", "laptopcomputer"),
    ]
    let merge = UNNotificationAction(
      identifier: "merge", title: "Merge", options: .authenticationRequired)
    func opens(_ title: String) -> [UNNotificationAction] {
      [UNNotificationAction(identifier: "open", title: title, options: .foreground)]
    }
    let kinds: [(String, [UNNotificationAction])] =
      [("ready", [merge] + opens("Open")), ("review", opens("Decide"))]
      + ["main", "release", "failed", "nightly"].map { ($0, opens("See what failed")) }
      + [
        "command", "mac", "held", "reconciler", "github", "phone", "membership", "trouble",
        "collected",
      ].map { ($0, opens("Open")) }
      + [
        ("signin", opens("See the devices")), ("app", opens("Install")), ("ends", opens("Renew")),
        ("person", opens("See it")),
      ]
    center.setNotificationCategories(
      Set(
        kinds.map {
          UNNotificationCategory(identifier: $0.0, actions: $0.1, intentIdentifiers: [])
        }))
    return true
  }

  func application(
    _ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken token: Data
  ) { Made.desk.ringer.gets(token) }
  func application(
    _ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: any Error
  ) { Made.desk.ringer.gets(nil) }

  /// Held on the icon.
  private static func item(_ type: String, _ title: String, _ image: String)
    -> UIApplicationShortcutItem
  {
    UIApplicationShortcutItem(
      type: type, localizedTitle: title, localizedSubtitle: nil,
      icon: UIApplicationShortcutIcon(systemImageName: image))
  }
  func application(
    _ application: UIApplication, configurationForConnecting session: UISceneSession,
    options: UIScene.ConnectionOptions
  ) -> UISceneConfiguration {
    let how = UISceneConfiguration(name: nil, sessionRole: session.role)
    how.delegateClass = Window.self
    if let item = options.shortcutItem { Made.desk.open(path: item.type) }
    return how
  }

  /// Upright, and nothing else.
  func application(
    _ application: UIApplication, supportedInterfaceOrientationsFor window: UIWindow?
  ) -> UIInterfaceOrientationMask { .portrait }

  /// While the app is open the island tells what needs one. What it does not know is shown as it came.
  nonisolated func userNotificationCenter(
    _ center: UNUserNotificationCenter, willPresent notification: UNNotification
  ) async -> UNNotificationPresentationOptions {
    let kind = notification.request.content.categoryIdentifier
    return ["ready", "main", "release", "nightly", "app", "ends", "person"].contains(kind)
      ? .badge : [.banner, .badge, .list]
  }

  nonisolated func userNotificationCenter(
    _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse
  ) async {
    let said = response.notification.request.content.userInfo
    let path = said["url"] as? String ?? "/"
    if response.actionIdentifier == "merge" {
      await Self.merges(path, commit: said["commit"] as? String)
    } else if response.actionIdentifier != UNNotificationDismissActionIdentifier {
      await MainActor.run { Made.desk.open(path: path) }
    }
  }

  /// That commit and no newer one. What came of it is a second notification.
  nonisolated private static func merges(_ path: String, commit: String?) async {
    var why: String? = "Open it to merge."
    if Ways.isLocked {
      why = "standards is locked. Open it to merge."
    } else if let commit, case .pull(let repo, let number)? = Way(path) {
      why = await Glance.merge(repo: repo, number: number, commit: commit, in: Standards.shared)
    }
    let said = UNMutableNotificationContent()
    said.title = why == nil ? "Merged." : "That was not done."
    if let why { said.body = why }
    said.userInfo = ["url": path]
    try? await UNUserNotificationCenter.current().add(
      UNNotificationRequest(identifier: "merge \(path)", content: said, trigger: nil))
  }
}

/// Something of the icon's menu was chosen.
final class Window: NSObject, UIWindowSceneDelegate {
  func windowScene(
    _ scene: UIWindowScene, performActionFor item: UIApplicationShortcutItem
  ) async -> Bool {
    Made.desk.open(path: item.type)
    return true
  }
}
