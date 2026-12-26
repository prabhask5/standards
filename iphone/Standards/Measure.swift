#if targetEnvironment(simulator)
  import UIKit

  /// For `iphone-budgets` alone: in a simulated iPhone, opened with `-measure`, the app writes down how long it took
  /// from its start to its first frame, and how much later than due its frames came while a finger scrolled. (Apple's
  /// own measures say nothing of an app that is not signed.) An iPhone's app has none of this.
  @MainActor final class Measure: NSObject {
    struct Said: Codable {
      /// Seconds, one for each time it was opened.
      var open: [Double] = []
      /// Seconds that something scrolled, and by how much its frames were late.
      var scrolled = 0.0
      var late = 0.0
    }

    nonisolated static let asked: Void = {
      guard ProcessInfo.processInfo.arguments.contains("-measure") else { return }
      Task { @MainActor in one = Measure() }
    }()

    private static var one: Measure?
    private static let file = URL.cachesDirectory.appending(path: "standards.measured.json")

    private var said: Said
    private var frames = 0
    private var last: CFTimeInterval?

    private override init() {
      let before = try? JSONDecoder().decode(Said.self, from: Data(contentsOf: Self.file))
      said = before ?? Said()
      super.init()
      CADisplayLink(target: self, selector: #selector(frame)).add(to: .main, forMode: .common)
    }

    @objc private func frame(_ link: CADisplayLink) {
      if frames < 2, Self.isShown {
        frames += 1
        if frames == 2 {  // the one before has been drawn
          said.open.append(Date().timeIntervalSince1970 - Self.began)
          keep()
        }
      }
      let scrolls = RunLoop.current.currentMode == .tracking
      if scrolls, let last {
        let passed = link.timestamp - last
        let due = link.targetTimestamp - link.timestamp
        said.scrolled += passed
        if passed > due * 1.5 { said.late += passed - due }
      } else if last != nil {
        keep()
      }
      last = scrolls ? link.timestamp : nil
    }

    private func keep() {
      try? JSONEncoder().encode(said).write(to: Self.file, options: .atomic)
    }

    private static var isShown: Bool {
      UIApplication.shared.connectedScenes.contains {
        $0.activationState == .foregroundActive
          && ($0 as? UIWindowScene)?.keyWindow?.rootViewController != nil
      }
    }

    /// When iOS started the process.
    private static let began: Double = {
      var process = kinfo_proc()
      var size = MemoryLayout<kinfo_proc>.stride
      var name = [CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()]
      sysctl(&name, UInt32(name.count), &process, &size, nil, 0)
      let at = process.kp_proc.p_un.__p_starttime
      return Double(at.tv_sec) + Double(at.tv_usec) / 1_000_000
    }()
  }
#endif
