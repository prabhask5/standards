import Foundation
import Testing
import Wire

@testable import Core

@MainActor @Suite struct DashboardTests {
  // Every answer of the recording is understood whole: what is there and not understood would be a row that is missing.
  @Test func everyPageIsUnderstood() async throws {
    let hand = try await Hand.connected()
    let home = try await hand.read(.home)
    #expect(home.needs.map(\.kind) == ["person", "red", "merge", "standards"])
    #expect(home.repos.contains { $0.name == "alex/atlas" && $0.openPulls > 0 })
    for pull in try await hand.read(.pulls) {
      let page = try await hand.read(.pull(pull.repo, pull.number))
      #expect(page.pull?.title == pull.title)
      #expect(try await hand.read(.files(pull.repo, pull.number)).isEmpty == false)
    }
    #expect(try await hand.read(.pullPhone("alex/harbor", 41)).pictures?.steps.isEmpty == false)
    #expect(try await hand.read(.past()).pulls.allSatisfy { $0.state != "open" })
    for run in try await hand.read(.runs()).runs.prefix(5) {
      #expect(try await hand.read(.run(run.repo, run.id)).id == run.id)
    }
    #expect(try await hand.read(.live("alex/atlas", 7698)).isEmpty == false)
    #expect(try await hand.read(.log("alex/lantern", 7670, job: 90673)).text.isEmpty == false)
    let test = try #require(try await hand.read(.tests()).tests.first)
    #expect(
      try await hand.read(.test(test.repo, "\(test.suite)::\(test.id)")).trail?.isEmpty == false)
    #expect(try await hand.read(.metrics(days: 30)).weeks.isEmpty == false)
    #expect(try await hand.read(.repos).contains { !$0.suites.isEmpty })
    #expect(try await hand.read(.phones).people.count == 4)
    let room = try await hand.read(.machines)
    #expect(room.line.count >= 2)
    let machine = try await hand.read(.machine("alex/atlas", 8000))
    #expect(machine.all.count == 4 && machine.pictures.count == 2)
    #expect(try await hand.read(.output("alex/atlas", 8000, 2)).text.contains("FAILED"))
    let mac = try await hand.read(.mac)
    #expect(mac.phones.count == 2 && mac.set.disk == 20)
    #expect(try await hand.read(.macLog()).entries.count == 10)
    #expect(try await hand.read(.standards).channel?.past.isEmpty == false)
    #expect(try await hand.read(.settings).review == true)
    _ = try await hand.read(.hooks)
    #expect(try await hand.read(.sources).count == 2)
    _ = try await hand.read(.standard)
    #expect(try await hand.read(.audit).isEmpty == false)
    #expect(try await hand.read(.session).digits == 6)
  }
  @Test func oneOfEachKindIsUnderstood() async throws {
    let hand = try await Hand.connected(.each)
    let pulls = try await hand.read(.pulls)
    #expect(
      Set(pulls.map(\.merge)).isSuperset(of: ["ready", "review", "finding", "draft", "conflicts"]))
    for pull in pulls { _ = try await hand.read(.pull(pull.repo, pull.number)) }
    let runs = try await hand.read(.runs()).runs
    #expect(runs.count > 15)
    for run in runs { _ = try await hand.read(.run(run.repo, run.id)) }
  }

  // The line is clear only where no main is red.
  @Test func aCalmHomeHasNoRedMain() async throws {
    let home = try await Hand.connected(.calm).read(.home)
    #expect(home.needs.isEmpty && home.repos.contains { $0.main == "passed" })
    #expect(!home.repos.contains { $0.main == "failed" })
  }

  // MARK: Kept, and current

  @Test func whatWasReadIsThereWithoutASignal() async throws {
    let hand = try await Hand.connected()
    _ = try await hand.read(.repos)
    await hand.board.last.write()
    await hand.world.behave(.noSignal)
    let later = Hand(hand.world, vault: hand.vault, folder: hand.folder)
    later.board.signal(false)
    await later.board.start()
    #expect(later.board.stage == .open)
    let page = later.board.page(.repos)
    page.hold()
    #expect(await eventually { page.value != nil && page.wrong != nil })
    #expect(later.board.reach == .noSignal && later.board.isOld && !later.board.canAsk)
    #expect(later.board.oldSince != nil)
    #expect(later.news == [.noSignal])
  }
  @Test func nothingIsKeptAndNobodyAnswers() async throws {
    let hand = Hand()
    await hand.world.behave(.gone)
    try Hand.account().keep(in: hand.vault)
    await hand.board.start()
    #expect(await eventually { hand.board.stage == .nothing })
    await hand.world.behave(.well)
    hand.board.tryNow()
    #expect(await eventually { hand.board.stage == .open && hand.board.canAsk })
  }
  @Test func whatIsTheSameIsNotSentAgain() async throws {
    let hand = try await Hand.connected()
    _ = try await hand.read(.repos)
    let page = hand.board.page(.repos)
    let before = try #require(page.at)
    try await Task.sleep(for: .milliseconds(20))
    await page.read()
    #expect(try #require(page.at) > before)
    #expect(page.wrong == nil && page.value?.isEmpty == false)
  }
  @Test func aNameReadsWhatItStandsForAndNothingElse() async throws {
    let hand = try await Hand.connected()
    _ = try await hand.read(.pull("alex/harbor", 41))
    _ = try await hand.read(.settings)
    let settings = await hand.count("GET settings")
    await hand.world.change("pulls/alex/harbor/41", "pull:alex/harbor#41") { it in
      guard var all = it.object, var pull = all["pull"]?.object else { return }
      pull["title"] = "Another title"
      all["pull"] = .object(pull)
      it = .object(all)
    }
    let page = hand.board.page(.pull("alex/harbor", 41))
    #expect(await eventually { page.value?.pull?.title == "Another title" })
    #expect(await hand.count("GET settings") == settings)
  }
  @Test func whatNobodyLooksAtIsReadWhenSomebodyDoes() async throws {
    let hand = try await Hand.connected()
    let page = hand.board.page(.repos)
    page.hold()
    await page.read()
    page.letGo()
    let had = await hand.count("GET repos")
    await hand.world.tell("repo:alex/atlas")
    try await Task.sleep(for: .milliseconds(80))
    #expect(await hand.count("GET repos") == had)
    page.hold()
    #expect(await eventually { await hand.count("GET repos") == had + 1 })
    await page.settled()
    page.letGo()
    page.hold()
    try await Task.sleep(for: .milliseconds(50))
    #expect(await hand.count("GET repos") == had + 1)
  }
  @Test func aBrokenLineComesBackAndEverythingIsReadAgain() async throws {
    let hand = try await Hand.connected()
    _ = try await hand.read(.repos)
    await hand.world.behave(.gone)
    #expect(await eventually { hand.board.reach == .notAnswering })
    #expect(hand.board.page(.repos).value != nil)
    #expect(hand.board.whyNot == "Your server isn’t answering")
    let had = await hand.count("GET repos")
    await hand.world.behave(.well)
    #expect(await eventually { hand.board.isLive && hand.board.reach == .fine })
    #expect(await eventually { await hand.count("GET repos") > had })
    #expect(hand.news.contains(.back))
  }
  @Test func aStoppedTokenForgetsEverything() async throws {
    let hand = try await Hand.connected()
    await hand.board.last.write()
    await hand.world.stopToken()
    #expect(await eventually { hand.board.stage == .connect })
    #expect(hand.news.last == .closedTheDoor && hand.forgotten == 1)
    #expect(Account.kept(in: hand.vault) == nil && Glance.kept(in: hand.vault) == nil)
    #expect(await eventually { !FileManager.default.fileExists(atPath: hand.folder.path) })
  }
  @Test func whatIsGoneSaysSo() async throws {
    let hand = try await Hand.connected()
    let page = hand.board.page(.run("alex/atlas", 1))
    page.hold()
    await page.read()
    #expect(page.isGone && page.value == nil)
  }
  @Test func aServerWithoutGitHubIsOpenAndSaysWhy() async throws {
    let hand = Hand(World(.noGitHub))
    try Hand.account().keep(in: hand.vault)
    await hand.board.start()
    #expect(await eventually { hand.board.stage == .open })
    #expect(hand.board.page(.home).code == "no_github")
  }
  @Test func newNeedsAreTold() async throws {
    let hand = try await Hand.connected()
    await hand.world.change("home", "run:alex/atlas/1") { it in
      guard var all = it.object, var first = all["needs"]?.list?.first?.object else { return }
      first["title"] = "Something new"
      all["needs"] = .list((all["needs"]?.list ?? []) + [.object(first)])
      it = .object(all)
    }
    #expect(
      await eventually {
        hand.news.contains {
          if case .needs(let it) = $0 { it.title == "Something new" } else { false }
        }
      })
    #expect(Glance.kept(in: hand.vault)?.needed == 5)
  }

  // MARK: Presses

  @Test func aMergeIsOverWhenThePageHasIt() async throws {
    let hand = try await Hand.connected()
    let pull = try #require(try await hand.read(.pull("alex/harbor", 41)).pull)
    let what = await hand.board.press(.merge(pull))
    #expect(what.answer?.state == "merged")
    #expect(hand.board.page(.pull("alex/harbor", 41)).value?.pull?.state == "merged")
    #expect(hand.board.page(.pulls).value?.contains { $0.id == pull.id } == false)
    #expect(hand.board.page(.home).value?.needs.contains { $0.pull?.id == pull.id } == false)
    #expect(await hand.world.sent.last?.contains(pull.commit) == true)
  }
  @Test func itIsDoneOnce() async throws {
    let hand = try await Hand.connected()
    let pull = try #require(try await hand.read(.pulls).first { $0.isReady })
    await hand.world.behave(.slow(.milliseconds(200)))
    async let one = hand.board.press(.merge(pull))
    async let two = hand.board.press(.merge(pull))
    let both = await [one, two]
    #expect(both.count(where: \.isDone) == 1)
    #expect(await hand.world.sent.count == 1)
  }
  @Test func anotherCommitIsNotMerged() async throws {
    let hand = try await Hand.connected()
    var pull = try #require(try await hand.read(.pulls).first { $0.isReady })
    pull.commit = "FAKEold"
    guard case .moved(let why) = await hand.board.press(.merge(pull)) else {
      Issue.record("it went on")
      return
    }
    #expect(why.hasPrefix("It has a newer commit"))
  }
  @Test func noAnswerIsNotSentAgain() async throws {
    let hand = try await Hand.connected()
    let pull = try #require(try await hand.read(.pulls).first { $0.isReady })
    await hand.world.behave(.silent)
    // (the line is cut by that too; what is pressed before anybody knows still goes out)
    let pressed = await hand.board.press(.close(pull))
    guard case .late = pressed else {
      Issue.record("\(pressed)")
      return
    }
    #expect(await hand.world.sent.count == 1)
  }
  @Test func aRefusalIsTheServersSentence() async throws {
    let hand = try await Hand.connected()
    await hand.world.refuse(422, "github_refused", "the base branch was changed")
    let pull = try #require(try await hand.read(.pulls).first)
    let what = await hand.board.press(.close(pull))
    #expect(what.words == "The base branch was changed")
    await hand.world.accept()
  }
  @Test func thePasscodeGoesAlongAndIsSaidNowhere() async throws {
    let hand = try await Hand.connected(.each)
    let pull = try #require(try await hand.read(.pulls).first { $0.merge == "review" })
    let deed = Deed.mergeUnreviewed(pull)
    guard case .needsPasscode = await hand.board.press(deed) else { throw NotSo() }
    #expect(await hand.world.sent.isEmpty)
    guard case .wrongPasscode = await hand.board.press(deed.with(passcode: "000000")) else {
      throw NotSo()
    }
    #expect(!"\(deed.with(passcode: "654321"))".contains("654321"))
    var said = ""
    dump(deed.with(passcode: "654321"), to: &said)
    #expect(!said.contains("654321"))
    #expect(await hand.board.press(deed.with(passcode: World.passcode)).isDone)
    #expect(await hand.world.asked.allSatisfy { !$0.contains(World.passcode) })
  }
  @Test func fiveWrongOnesHaveToWait() async throws {
    let hand = try await Hand.connected()
    for n in 0..<5 {
      let what = await hand.board.press(Deed.readTokens.with(passcode: "00000\(n)"))
      if n == 4 {
        guard case .wait(30) = what else { throw NotSo() }
      }
    }
  }
  @Test func anOlderServerIsNotAskedForIt() async throws {
    let hand = Hand()
    await hand.world.older()
    try await hand.connect()
    guard case .older = await hand.board.press(.readDevices) else { throw NotSo() }
    #expect(await hand.world.sent.isEmpty)
  }
  @Test func whoMayComeIn() async throws {
    let hand = try await Hand.connected()
    func press<A>(_ deed: Deed<A>) async -> A? {
      await hand.board.press(deed.with(passcode: World.passcode)).answer
    }
    let tokens = try #require(await press(.readTokens))
    #expect(await press(.stop(tokens[1]))?.count == 2)
    #expect(await press(.makeToken("Watch"))?.token.hasPrefix("st_") == true)
    #expect(await press(.signOut(try #require(await press(.readDevices)?.first)))?.count == 2)
    #expect(await press(.remove(try #require(await press(.readPasskeys)?.first)))?.count == 1)
    let agent = try #require(await press(.readAgents)?.first)
    #expect(await press(.mayDo(agent, daily: false, lasting: false))?.first?.daily == false)
    #expect(
      await press(.quiet(try #require(await press(.readRinging)?.devices.first)))?.devices.count
        == 1)
    #expect(await press(.checkPasscode) != nil)
    #expect(await press(.changePasscode(to: "482615"))?.digits == 6)
    #expect(await press(.signOutEverywhere) != nil)
    #expect(hand.board.stage == .open)
    guard case .signedOut = await hand.board.press(Deed.signOut.with(passcode: World.passcode))
    else {
      throw NotSo()
    }
    #expect(hand.board.stage == .connect && hand.forgotten == 1)
  }
  @Test func everythingElseThatCanBePressed() async throws {
    let hand = try await Hand.connected()
    let board = hand.board
    let pulls = try await hand.read(.pulls)
    let pull = try #require(pulls.first { $0.isReady })
    #expect(await board.press(.close(pull)).answer?.state == "closed")
    #expect(await board.press(.reopen(pull)).answer?.state == "open")
    #expect(await board.press(.update(pull)).isDone)
    #expect(await board.press(.revert(pull)).isDone)
    if let held = pulls.first(where: { $0.merge == "standards" }) {
      #expect(await board.press(.mergeAnyway(held)).isDone)
    }
    #expect(await board.press(.cancel("alex/atlas", 7698)).isDone)
    #expect(await board.press(.rerunFailed("alex/lantern", 7670)).answer?.state == "queued")
    let test = try #require(try await hand.read(.tests()).tests.first)
    #expect(await board.press(.hold(true, test.repo, test: "\(test.suite)::\(test.id)")).isDone)
    #expect(board.page(.tests()).value?.tests.first?.held != nil)
    #expect(await board.press(.letAllDecide()).isDone)
    #expect(await board.press(.release("alex/atlas", kind: "minor")).isDone)
    _ = try await hand.read(.repos)
    #expect(board.page(.repos).value?.first { $0.name == "alex/atlas" }?.releasing == true)
    #expect(await board.press(.suite("alex/atlas", suite: "unit")).isDone)

    _ = try await hand.read(.phones)
    #expect(
      await board.press(.install(app: "harbor")).answer?.link.hasPrefix("itms-services:") == true)
    #expect(await board.press(.tryIt(app: "harbor", pull: 41)).isDone)
    #expect(await board.press(.pushes("harbor", false)).answer?.pushes == false)
    #expect(
      await board.press(.withdrawApp("harbor", version: "1.3.0")).answer?.newest?.version == "1.2.0"
    )
    let new = await board.press(.share(name: "Robin", note: "", apps: ["lantern"])).answer
    #expect(new?.state == "waiting" && board.page(.phones).value?.people.count == 5)
    let kim = try #require(board.page(.phones).value?.people.first { $0.state == "asks" })
    guard case .refused = await board.press(.allow(kim.id, phone: "another", true)) else {
      throw NotSo()
    }
    #expect(await board.press(.allow(kim.id, phone: kim.newId ?? "", true)).isDone)
    #expect(await board.press(.stopSharing(kim)).isDone)
    #expect(
      await board.press(Deed.addPhone.with(passcode: World.passcode)).answer?.profile.isEmpty
        == false)

    _ = try await hand.read(.machines)
    let errand = Errand(repo: "alex/atlas", command: "cargo test")
    #expect(Errand(repo: "alex/atlas").wrong == "Say what to run." && errand.wrong == nil)
    let at = try #require(await board.press(.run(errand)).answer)
    #expect(try await hand.read(.machine(at.repo, at.run)).all.first?.run == "cargo test")
    #expect(
      await board.press(.stopCommand("alex/atlas", 8000, 4)).answer?.all.first?.state == "stopped")
    #expect(await board.press(.stopMachine("alex/atlas", 8000)).isDone)
    let waits = try #require(board.page(.machines).value?.line.last)
    #expect(await board.press(.toTheFront(waits)).answer?.line.first?.id == waits.id)
    #expect(await board.press(.takeOut(waits)).isDone)
    guard case .refused(let why) = await board.press(.takeOut(waits)) else { throw NotSo() }
    #expect(why == "It does not wait any more.")

    let mac = try await hand.read(.mac)
    #expect(await board.press(.pause()).answer?.state == "paused")
    #expect(await board.press(.turnOff(mac.phones[0])).answer?.phones.count == 1)
    var set = mac.set
    set.disk = 25
    #expect(await board.press(Deed.keep(set).with(passcode: World.passcode)).answer?.set.disk == 25)
    set.disk = 2
    guard case .refused = await board.press(Deed.keep(set).with(passcode: World.passcode)) else {
      throw NotSo()
    }
    #expect(await board.press(Deed.connectMac.with(passcode: World.passcode)).answer != nil)

    _ = try await hand.read(.settings)
    #expect(await board.press(.review(true)).isDone)
    #expect(
      await board.press(Deed.review(false).with(passcode: World.passcode)).answer?.review == false)
    #expect(await board.press(.autoPatch(true)).answer?.autoPatch == true)
    let commit = try #require(try await hand.read(.standards).channel?.past.last)
    #expect(await board.press(.use(commit)).answer?.commit == commit.sha)
    #expect(await board.press(.privateOn("freestyle", false)).answer?.first?.private == false)
    #expect(await board.press(.testRinging).answer?.sent == 1)
  }

  // MARK: What happened on the Mac

  @Test func theLogGoesFromPageToPageByTheFirstOnesMoment() async throws {
    let hand = try await Hand.connected()
    let log = MacHistory(hand.board)
    log.hold()
    await log.page.read()
    let until = try #require(log.page.value?.until)
    #expect(log.isFirst && log.canGoOlder && !log.canGoNewer)
    await log.older()
    await log.older()
    #expect(!log.isFirst && log.page.value?.page == 3)
    let part = Address.part(until)
    let asked = await hand.world.asked.filter { $0.contains("mac/log") && $0.contains("from=") }
    #expect(asked.count == 2 && asked.allSatisfy { $0.contains("until=\(part)") })
    #expect(!log.page.ask.concerns(["mac"]) && hand.board.page(.macLog()).ask.concerns(["mac"]))
    await log.newer()
    #expect(log.page.value?.page == 2)
    await log.newest()
    #expect(log.isFirst && log.page.value?.page == 1)
    await log.only("alex/lantern")
    #expect(log.repo == "alex/lantern")
    #expect(
      log.page.value?.entries.allSatisfy {
        ($0.command?.repo ?? $0.event?.repo ?? $0.waits?.repo) == "alex/lantern"
      } == true)
  }
  @Test func aFilterKeepsTheListBefore() async throws {
    let hand = try await Hand.connected()
    let list = Filtered(hand.board, .runs())
    list.hold()
    await list.page.read()
    let all = try #require(list.value?.total)
    await hand.world.behave(.slow(.milliseconds(150)))
    list.turn(to: .runs(state: "failed"))
    #expect(list.isAsking && list.value?.total == all)
    await list.page.read()
    #expect(!list.isAsking && list.value?.runs.allSatisfy { $0.state == "failed" } == true)
  }

  // MARK: Files, widgets, the door

  @Test func aPictureGoesToThisServerAlone() async throws {
    let hand = try await Hand.connected()
    let png = try await hand.board.data(at: "/api/v1/mac/phones/alex/atlas/9100/picture")
    #expect(png.starts(with: [137, 80, 78, 71]))
    for bad in ["https://example.com/api/v1/x", "//example.com/api/v1/x", "/api/v1/../../x", "x"] {
      await #expect(throws: Trouble.self) { try await hand.board.data(at: bad) }
    }
  }
  @Test func aWidgetMergesWhatItShowed() async throws {
    let hand = try await Hand.connected()
    let line = try #require(Glance.kept(in: hand.vault)?.needs.first { $0.isReady })
    let why = await Glance.merge(
      repo: line.repo, number: try #require(line.pull), commit: try #require(line.commit),
      in: hand.vault, transport: hand.world)
    #expect(why == nil)
    #expect(Glance.kept(in: hand.vault)?.needs.contains { $0.isReady } == false)
    #expect(
      await Glance.merge(
        repo: line.repo, number: 41, commit: "FAKEold", in: hand.vault, transport: hand.world)
        != nil)
  }
  @Test func theDoor() async throws {
    let world = World()
    let door = Door(transport: world)
    let found = try await door.look(at: " https://CI.example.com/pulls ")
    #expect(found.address.name == "ci.example.com" && found.instance.version == "2026.12.31")
    let account = try await door.ask(found, token: "Bearer \(World.token)")
    #expect(account.token == World.token)
    await #expect(throws: Door.No(words: "That token opens nothing here.", isToken: true)) {
      try await door.ask(found, token: "st_FAKEwrong")
    }
    await #expect(throws: Door.No(words: "It has to begin with https.")) {
      try await door.look(at: "http://ci.example.com")
    }
    await world.behave(.gate)
    await #expect(throws: Door.No.self) { try await door.look(at: "ci.example.com") }
    await world.behave(.noSignal)
    await #expect(throws: Door.No(words: "There is no signal.")) {
      try await door.look(at: "ci.example.com")
    }
    #expect(Door.wrong(token: "st") == nil && Door.wrong(token: "moi_x") != nil)
    let first = Hand()
    #expect(await first.board.enter(account, found.instance))
    #expect(await eventually { first.board.stage == .open })
  }
}
