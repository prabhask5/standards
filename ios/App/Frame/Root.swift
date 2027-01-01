import Core
import Standards
import SwiftUI

/// The whole window: the pages, and over them what floats, what is asked and what is said; over all of that the lock,
/// the first screen and the opening.
struct Root: View {
  let desk: Desk
  /// The film of a cold start, over the page that loads under it.
  @State private var films: Bool
  /// Home's parts may come in.
  @State private var hasLanded: Bool
  @State private var hasConnect = false
  @State private var keyboard = 0.0
  private let door: Door
  @Environment(\.scenePhase) private var phase
  @Environment(\.accessibilityReduceMotion) private var calm

  init(desk: Desk, opens: Bool = false, door: Door = Door()) {
    self.desk = desk
    self.door = door
    _films = State(initialValue: opens)
    _hasLanded = State(initialValue: !opens)
  }

  var body: some View {
    GeometryReader { room in
      let edges = room.safeAreaInsets
      let size = ScreenSize(
        width: room.size.width, height: room.size.height + edges.top + edges.bottom,
        top: edges.top, bottom: edges.bottom)
      ZStack {
        Color.black
        if let owner = Updates.shared.closed {
          Shut(by: owner)
        } else {
          inside(size)
        }
        if !desk.lock.isLocked, !isCovered { IsleView(isle: desk.isle) }
      }
      .frame(width: size.width, height: size.height)
      .offset(y: -edges.top)
      .environment(\.screen, size)
      .environment(\.keyboard, keyboard)
    }
    .ignoresSafeArea(.keyboard)
    .environment(desk)
    .environment(
      \.openURL,
      OpenURLAction { url in
        desk.follow(url)
        return .handled
      }
    )
    .statusBarHidden(desk.isle.shown != nil)
    .onReceive(
      NotificationCenter.default.publisher(for: UIResponder.keyboardWillChangeFrameNotification)
    ) { note in
      guard let frame = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect else {
        return
      }
      let low = (note.object as? UIScreen)?.bounds.maxY ?? 874
      withAnimation(.smooth(duration: 0.25)) { keyboard = max(0, low - frame.minY) }
    }
    .onChange(of: desk.dash.stage, initial: true) {
      if desk.dash.stage == .connect { hasConnect = true }
    }
    .onChange(of: desk.film) { films = true }
  }

  @ViewBuilder private func inside(_ size: ScreenSize) -> some View {
    let recedes = desk.over != nil
    let locked = desk.lock.isLocked
    let isOver = recedes || locked || hasConnect || desk.choosing != nil
    stage(size)
      .clipShape(.rect(cornerRadius: recedes ? 44 : 0, style: .continuous))
      .brightness(recedes ? -0.1 : 0)
      .scaleEffect(recedes && !calm ? 0.93 : 1)
      .offset(y: recedes && !calm ? 12 : 0)
      .animation(.timingCurve(0.32, 0.72, 0, 1, duration: 0.5), value: recedes)
      .accessibilityHidden(isOver)
      .environment(\.isHeard, !isOver)
      .disabled(locked)
      .railwayStands(recedes || locked || hasConnect)
      .onChange(of: locked) {
        // what has the keys would go on taking them under the lock
        if locked {
          UIApplication.shared.sendAction(
            #selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
        }
      }
    SaidView(said: desk.said, over: keyboard > 60 ? keyboard + 16 : desk.leaves.isEmpty ? 34 : 98)
    Sheets()
    if let what = desk.choosing {
      ChoosePage(what: what) { desk.choosing = nil }.id(what).transition(.opacity)
    }
    if hasConnect {
      ConnectPage(door: door) {
        desk.replaces(.home)
        desk.arrives()
        Task {
          try? await Task.sleep(for: .milliseconds(520))
          hasConnect = desk.dash.stage == .connect
        }
      }
    }
    if locked {
      LockPage(lock: desk.lock, waits: films) {
        desk.arrives()
      } disconnect: {
        desk.lock.switchOff()
        desk.dash.forget()
      }
    }
    if films {
      Opening(lines: HomePage.lines(desk.dash.page(.home).value), picture: 330) {
        hasLanded = true
        desk.arrives()
      } done: {
        films = false
      }
    }
    if isCovered { RailwayScreen(.door, approach: Approach()).ignoresSafeArea() }
  }

  /// The pages with what floats over them.
  private func stage(_ size: ScreenSize) -> some View {
    ZStack(alignment: .bottom) {
      Paint.ground
      if let first = desk.dash.page(.home).value?.first, desk.dash.stage == .open {
        FirstReading(first: first)
      } else if desk.dash.stage == .reading {
        Slow()
      } else {
        Pages()
          .saturation(desk.dash.isOld ? 0.12 : 1)
          .opacity(desk.dash.isOld ? 0.66 : 1)
          .animation(.easeInOut(duration: 0.5), value: desk.dash.isOld)
          .environment(\.hasLanded, hasLanded)
        // (what runs under the glass dissolves before it, so that nothing is half read through it)
        LinearGradient(
          stops: [
            .init(color: .clear, location: 0),
            .init(color: Paint.ground, location: desk.dash.isOld ? 0.3 : 0.5),
          ],
          startPoint: .top, endPoint: .bottom
        )
        .frame(height: desk.dash.isOld ? 196 : 124)
        .allowsHitTesting(false)
        if desk.dash.isOld { Age().padding(.bottom, 98) }
        Bar()
      }
    }
    .ignoresSafeArea()
  }

  /// With a lock nothing is seen in the switcher. While iOS asks for a face the lock's own page is there.
  private var isCovered: Bool {
    phase != .active && !desk.lock.isLocked && desk.lock.face == .no
      && (desk.lock.isOn || desk.hidesInSwitcher)
  }
}

extension EnvironmentValues {
  /// The film is over: the parts of the page come in.
  @Entry var hasLanded = true
}

/// The pages of the place one is at, one over the other.
private struct Pages: View {
  @Environment(Desk.self) private var desk
  @Environment(\.screen) private var screen
  @Environment(\.accessibilityReduceMotion) private var calm
  @Environment(\.isHeard) private var isHeard
  /// How far a finger has pulled the page from the left edge.
  @State private var pulled = 0.0

  var body: some View {
    let leaves = desk.leaves
    ZStack {
      ForEach(leaves) { leaf in
        let depth = leaves.count - 1 - (leaves.firstIndex(of: leaf) ?? 0)
        PageOf(place: leaf.place)
          .environment(\.leaf, leaf.id)
          .environment(\.seen, depth == 0)
          .frame(maxWidth: .infinity, maxHeight: .infinity)
          .offset(x: depth == 0 ? pulled : calm ? 0 : -113 * (1 - pulled / screen.width))
          .overlay {
            Color.black.opacity(depth == 0 ? 0 : 0.28 * (1 - pulled / screen.width))
              .allowsHitTesting(false)
          }
          .opacity(depth > 1 ? 0 : 1)
          .allowsHitTesting(depth == 0)
          .accessibilityHidden(depth > 0)
          .environment(\.isHeard, isHeard && depth == 0)
          .zIndex(Double(leaf.id))
          .transition(way)
      }
    }
    .overlay(alignment: .leading) {
      if leaves.count > 1 || !Place.roots.contains(desk.top.place) {
        Color.clear.frame(width: 24).contentShape(.rect).gesture(pull).accessibilityHidden(true)
      }
    }
  }

  private var way: AnyTransition {
    if calm { return .identity }
    if desk.isTurn {
      return .asymmetric(
        insertion: .opacity.combined(with: .scale(scale: 0.985)), removal: .identity)
    }
    return .move(edge: .trailing)
  }

  private var pull: some Gesture {
    DragGesture(minimumDistance: 4, coordinateSpace: .global)
      .onChanged { pulled = max(0, $0.translation.width) }
      .onEnded {
        if $0.translation.width > 150 || $0.velocity.width > 500 {
          desk.back()
          withAnimation(Move.out) { pulled = 0 }
        } else {
          withAnimation(.timingCurve(0.32, 0.72, 0, 1, duration: 0.3)) { pulled = 0 }
        }
      }
  }
}

private struct PageOf: View {
  let place: Place
  var body: some View {
    switch place {
    case .home: HomePage()
    case .pulls: PullsPage()
    case .runs: RunsPage()
    case .tests: TestsPage()
    case .metrics: MetricsPage()
    case .repos: ReposPage()
    case .apps: AppsPage()
    case .machines: MachinesPage()
    case .standards: StandardsPage()
    case .settings: SettingsPage()
    case .pull(let repo, let n): PullPageView(repo: repo, number: n)
    case .run(let repo, let n): RunPage(repo: repo, id: n)
    case .suite(let repo, let n, let job): SuitePage(repo: repo, id: n, job: job)
    case .log(let repo, let n, let job, let name): LogPage(repo: repo, id: n, job: job, name: name)
    case .test(let repo, let id): TestPageView(repo: repo, test: id)
    case .repo(let name): RepoPage(name: name)
    case .share: SharePage()
    case .addPhone: AddPhonePage()
    case .person(let id): PersonPage(id: id)
    case .newMachine: NewMachinePage()
    case .mac: YourMacPage()
    case .machine(let repo, let n, let command): MachineView(repo: repo, run: n, command: command)
    case .setting(let one): SettingPage(one: one)
    case .agent(let id): AgentPage(id: id)
    case .source(let name): SourcePage(name: name)
    case .missing: LostPage()
    }
  }
}

// MARK: When there is nothing to show

/// The first answer is on its way: nothing for 320 ms, then the train under way.
private struct Slow: View {
  @State private var seen = false
  var body: some View {
    ZStack { if seen { RailwayScreen(.ride).transition(.opacity) } }
      .frame(maxWidth: .infinity, maxHeight: .infinity)
      .task {
        try? await Task.sleep(for: .milliseconds(320))
        withAnimation(.easeOut(duration: 0.3)) { seen = true }
      }
      .accessibilityLabel("Reading your dashboard")
  }
}

/// The dashboard reads GitHub for the first time.
private struct FirstReading: View {
  let first: First
  var body: some View {
    let at = first.repos.count { $0.read }
    ZStack(alignment: .bottom) {
      RailwayScreen(.ride).ignoresSafeArea()
      VStack(alignment: .leading, spacing: 14) {
        Text("Reading GitHub").type(28, 780).accessibilityAddTraits(.isHeader)
        Text(
          (first.repos.first { !$0.read }.map { "\(short($0.name)), " } ?? "")
            + "\(min(at + 1, first.repos.count)) of \(first.repos.count). This is the first time, so it takes a minute or two."
        )
        .type(15, 400).foregroundStyle(Paint.soft)
        LineToGo(Double(at) / Double(max(first.repos.count, 1)))
        ScrollView(.horizontal) {
          HStack(spacing: 8) {
            ForEach(Array(first.repos.enumerated()), id: \.offset) { i, repo in
              Status(repo.read ? .passed : i == at ? .running : .queued, short(repo.name))
                .padding(.horizontal, 12).frame(minHeight: 34)
                .background(Paint.ink.opacity(0.08), in: .capsule)
            }
          }
        }
        .scrollIndicators(.hidden)
      }
      .foregroundStyle(Paint.ink)
      .padding(22)
      .glassEffect(.regular.tint(Glass.sheet), in: .rect(cornerRadius: 42, style: .continuous))
      .padding(10)
    }
  }
}

/// *No signal, as of 9:41 AM*, above the bar.
private struct Age: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let at = desk.dash.oldSince.map { "as of " + $0.formatted(date: .omitted, time: .shortened) }
    let words =
      desk.dash.reach == .noSignal
      ? "No signal" + (at.map { ", " + $0 } ?? "")
      : at.map { $0.prefix(1).uppercased() + $0.dropFirst() } ?? "Not answering"
    Status(.queued, words)
      .padding(.horizontal, 16).frame(minHeight: 38)
      .glassEffect(.regular.tint(Glass.sheet), in: .capsule)
      .opacity(desk.said.shown == nil ? 1 : 0)
      .allowsHitTesting(false)
  }
}

/// A link to an address the app does not know.
struct LostPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    Page("The line ends here", sub: Text("There is no such page."), high: 330) {
      RailwayPicture(.lost, height: 330)
    } content: {
      Key("Go to the start", .main) { desk.turn(to: .home) }.padding(.horizontal, 14)
    }
  }
}

/// What was looked at is not there any more.
struct Gone: View {
  let title: String
  let words: String
  @Environment(Desk.self) private var desk
  init(_ title: String, _ words: String) { (self.title, self.words) = (title, words) }
  var body: some View {
    Page(title, sub: Text(Linked.made(words)), high: 330) {
      RailwayPicture(.lost, height: 330)
    } content: {
      Key("Back") { desk.back() }.padding(.horizontal, 14)
    }
  }
}

/// Whoever shared the app does not any more.
private struct Shut: View {
  let by: String
  var body: some View {
    VStack(spacing: 10) {
      Text("\(by) no longer shares this app.").type(21, 760)
      Text("What was on it is still on your server.").type(15).foregroundStyle(Paint.soft)
    }
    .multilineTextAlignment(.center).foregroundStyle(Paint.ink)
    .padding(30).frame(maxWidth: .infinity, maxHeight: .infinity).background(Paint.ground)
  }
}
