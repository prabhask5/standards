#if STEPS
  import Core
  import Standards
  import SwiftUI
  import Wire

  /// Every screen and state on an invented dashboard. Demo/steps.json is the list: the tests, the pictures and the
  /// previews go through it, so a new screen or state gets a line there and a case here.
  struct Demo: View {
    let step: String
    let show: (String?) -> Void

    var body: some View {
      Staged(step: step)
        .id(step)
        .overlay(alignment: .topTrailing) { if !Standards.still { menu } }
        .transaction { if Standards.still { $0.animation = nil } }
    }

    /// Those of the list that lead nowhere.
    static func missing(_ ids: [String]) -> [String] { ids.filter { Steps.all[$0] == nil } }

    private var menu: some View {
      Menu {
        ForEach(Standards.steps) { one in Button(one.name) { show(one.id) } }
        Divider()
        Button("Leave the demo") {
          Standards.leaveDemo()
          show(nil)
        }
      } label: {
        Color.clear.frame(width: 34, height: 44).contentShape(.rect)
      }
      .accessibilityLabel("Show…")
      .ignoresSafeArea()
    }
  }

  /// What is kept of a step: nothing, once it is left.
  nonisolated private final class Pocket: Vault, @unchecked Sendable {
    private let lock = NSLock()
    private var all: [String: Data] = [:]
    func data(for key: String) -> Data? { lock.withLock { all[key] } }
    func set(_ data: Data?, for key: String) -> Bool {
      lock.withLock { all[key] = data }
      return true
    }
  }

  private struct Faces: Biometry {
    let knows: Bool?
    var isThere: Bool { knows != nil }
    func knows(_ why: String) async -> Bool {
      if why.isEmpty { return true }
      // (still: it looks for as long as the picture takes)
      try? await Task.sleep(
        for: Standards.still && knows == true ? .seconds(60) : .milliseconds(1100))
      return knows ?? false
    }
  }

  private struct Staged: View {
    let step: String
    @State private var desk: Desk?
    @State private var world: World?
    @State private var outside: Outside?

    var body: some View {
      ZStack {
        Paint.ground.ignoresSafeArea()
        if let desk, let world {
          Root(desk: desk, opens: step == "opening", door: Door(transport: world))
        }
      }
      .task { await begins() }
    }

    private func begins() async {
      let how = Steps.all[step] ?? Steps.Step()
      if Standards.still { Motion.frozen = 3.1 }
      let world = World(how.scene)
      let pocket = Pocket()
      let dash = Dashboard(
        transport: world, vault: pocket,
        folder: URL.temporaryDirectory.appending(path: "step-\(UUID().uuidString)"))
      let choices = Choices(in: nil)
      let ringer = Ringer(choices)
      let lock = Lock(
        in: pocket, key: "lock of a step", rounds: 1000, biometry: Faces(knows: how.face))
      let desk = Desk(dash, lock: lock, choices: choices, ringer: ringer)
      ringer.begins(with: dash)
      if let locks = how.lock {
        _ = await lock.choose("123456")
        if locks { _ = await lock.useFace(true, why: "") }
      }
      if how.connected, let address = try? Address(typed: World.address) {
        Account(address: address, token: World.token).keep(in: pocket)
        if how.manner != .well { await world.behave(how.manner) }
        await dash.start()
        if how.waits {
          for _ in 0..<300 where dash.stage != .open || dash.page(.home).value == nil {
            try? await Task.sleep(for: .milliseconds(10))
          }
        }
      }
      if how.lock != nil { lock.close() }
      if let path = how.path { desk.replaces(Place(path: path)) }
      dash.onForget = { [weak desk] in desk?.forgets() }
      dash.onNews = { [weak desk] in
        // (only where it is what the step shows)
        if how.news { desk?.tells($0) }
      }
      let outside = Outside(desk)
      desk.outside = outside
      self.outside = outside
      self.world = world
      self.desk = desk
      if let then = how.then {
        try? await Task.sleep(for: .milliseconds(500))
        await then(desk, world)
      }
    }
  }

  @MainActor private enum Steps {
    struct Step {
      var scene = World.Scene.usual
      var path: String?
      var connected = true
      var waits = true
      var manner = World.Manner.well
      var news = false
      /// Locked: with Face ID, or without.
      var lock: Bool?
      var face: Bool?
      var then: (@MainActor (Desk, World) async -> Void)?
    }
    private static func at(
      _ path: String, _ scene: World.Scene = .usual,
      then: (@MainActor (Desk, World) async -> Void)? = nil
    ) -> Step { Step(scene: scene, path: path, then: then) }

    static let all: [String: Step] = made()
    private static func made() -> [String: Step] {
      var all: [String: Step] = [
        "home": at("/"), "opening": at("/"), "home-calm": at("/", .calm),
        "home-each": at("/", .each), "home-empty": at("/", .empty),
        "first-reading": at("/", .first), "no-github": at("/settings/github", .noGitHub),
        "connect": Step(connected: false),
        "lock-face": Step(path: "/", lock: true, face: true),
        "lock-not-recognised": Step(path: "/", lock: true, face: false),
        "lock-keys": Step(path: "/", lock: false),
        "choose-passcode": at("/settings/lock") { desk, _ in desk.choosing = .lock },
        "slow": Step(waits: false, manner: .silent),
        "nothing-answers": Step(waits: false, manner: .gone),
        "no-signal": Step(path: "/", news: true) { desk, _ in desk.dash.signal(false) },
        "not-answering": Step(path: "/", news: true) { desk, world in
          await world.behave(.gone)
          desk.dash.tryNow()
        },
        "lost": at("/nowhere/at/all"), "pulls": at("/pulls"), "pulls-each": at("/pulls", .each),
        "pulls-none": at("/pulls", .empty), "runs": at("/runs"), "runs-each": at("/runs", .each),
        "runs-none": at("/runs", .empty), "tests": at("/tests"), "tests-none": at("/tests", .empty),
        "metrics": at("/metrics"), "repos": at("/repos"), "repo": at("/repos/alex/atlas"),
        "repo-with-app": at("/repos/alex/harbor"), "apps": at("/apps"), "share": at("/apps/share"),
        "add-iphone": at("/apps/add"), "machines": at("/machines"),
        "machine": at("/machines/alex/atlas/8000"), "new-machine": at("/machines/new"),
        "mac": at("/mac"), "standards": at("/standards"), "settings": at("/settings"),
        "pull-closed-sheet": at("/pulls/alex/atlas/317", .each) { desk, _ in
          desk.asks(
            "Revert?",
            "This opens a pull request that undoes the change. Nothing changes until that one is merged.",
            "Revert"
          ) {}
        },
        "passcode-sheet": at("/settings/devices") { desk, _ in
          desk.prove { passcode, ends in
            if passcode == World.passcode {
              ends()
              return nil
            }
            return .wrong
          }
        },
        "done": at("/pulls") { desk, _ in
          desk.said.say(.undo("harbor #41 closed.", run: {}))
        },
        "not-done": at("/pulls") { desk, _ in
          desk.refused(
            "It has a newer commit than the one you were shown. Look at it again.", again: {})
        },
        "island": at("/runs") { desk, _ in
          desk.isle.say(
            .init(
              key: "need", lamp: .failed, title: "Main is red", words: "lantern · 2 tests failed",
              button: "See it", stays: nil
            ) {})
        },
        "suite": at("/runs/alex/atlas/7698/unit"),
        "run-followed": at("/runs/alex/atlas/7698") { desk, _ in
          let page = desk.dash.page(.run("alex/atlas", 7698))
          await page.read()
          if let run = page.value { desk.outside?.follow(run, true) }
        },
        "log": at("/runs/alex/atlas/7682") { desk, _ in
          let page = desk.dash.page(.run("alex/atlas", 7682))
          await page.read()
          if let job = page.value?.jobs.first(where: { $0.id == 90684 }) {
            desk.go(.log("alex/atlas", 7682, job: job.id, name: RunJob.name(job.name)))
          }
        },
        "test": at("/tests/alex/harbor?test=unit%3A%3ATestQueueKeepsOrder"),
        "person": at("/apps") { desk, _ in
          let page = desk.dash.page(.phones)
          await page.read()
          if let one = page.value?.people.first { desk.go(.person(one.id)) }
        },
      ]
      for (id, repo, n) in pulls { all[id] = at("/pulls/\(repo)/\(n)", .each) }
      for (id, repo, n) in runs { all[id] = at("/runs/\(repo)/\(n)", .each) }
      for one in Place.Setting.allCases where one != .github {
        all["settings-\(one.rawValue)"] = at("/settings/\(one.rawValue)")
      }
      all["settings-github"] = at("/settings/github")
      all["settings-source"] = at("/settings/machines/freestyle")
      return all
    }
    private static let pulls = [
      ("pull", "alex/harbor", 41), ("pull-running", "alex/atlas", 213),
      ("pull-failed", "alex/atlas", 212), ("pull-held-up", "alex/atlas", 211),
      ("pull-review-due", "alex/atlas", 302), ("pull-finding", "alex/atlas", 304),
      ("pull-behind", "alex/atlas", 309), ("pull-conflicts", "alex/atlas", 310),
      ("pull-draft", "alex/atlas", 312), ("pull-long", "alex/atlas", 315),
    ]
    private static let runs = [
      ("run", "alex/atlas", 7698), ("run-failed", "alex/atlas", 7682),
      ("run-passed", "alex/harbor", 7688), ("run-queued", "alex/atlas", 9001),
      ("run-many-failures", "alex/atlas", 9013), ("run-nightly", "alex/atlas", 9018),
    ]
  }
#endif
