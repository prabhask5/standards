import Foundation
import Testing
import Wire

@testable import Core

/// Against the dashboard's own program over its invented GitHub (`dashboard/fakegithub/serve`) on this computer, never
/// a live one. Where it is stands in `STANDARDS_AT`, `STANDARDS_TOKEN` and `STANDARDS_PASSCODE`; without them only
/// the invented dashboard is tried.
private let asked = ProcessInfo.processInfo.environment
@MainActor
@Suite(
  .enabled(if: asked["STANDARDS_AT"]?.hasPrefix("http://localhost:") == true, "needs a local one"),
  .serialized)
struct RealTests {
  private var passcode: String { asked["STANDARDS_PASSCODE"] ?? "" }
  private func connected() async throws -> Dashboard {
    let door = Door()
    let found = try await door.look(at: asked["STANDARDS_AT"] ?? "")
    let account = try await door.ask(found, token: asked["STANDARDS_TOKEN"] ?? "")
    let board = Dashboard(vault: Pocket(), folder: Scratch.folder())
    #expect(await board.enter(account, found.instance))
    try #require(await eventually { board.stage == .open && board.isLive })
    return board
  }
  private func read<Answer>(_ board: Dashboard, _ ask: Ask<Answer>) async throws -> Answer {
    let page = board.page(ask)
    page.hold()
    await page.read()
    guard let it = page.value else { throw NotSo(what: "\(ask.key): \(page.wrong ?? "no word")") }
    // The second time it is the same, and only said to be.
    let before = page.at
    await page.read()
    #expect(page.wrong == nil && page.at != before)
    return it
  }

  @Test func everyPageIsUnderstood() async throws {
    let board = try await connected()
    var wrong: [String] = []
    func tries<Answer>(_ ask: Ask<Answer>) async -> Answer? {
      do { return try await read(board, ask) } catch {
        wrong.append("\(error)")
        return nil
      }
    }
    _ = await tries(.home)
    for pull in (await tries(.pulls) ?? []).prefix(4) {
      let page = await tries(.pull(pull.repo, pull.number))
      #expect(page?.pull != nil)
      #expect(page?.run != nil || pull.ci == "none")
      _ = await tries(.files(pull.repo, pull.number))
      _ = await tries(.pullPhone(pull.repo, pull.number))
    }
    _ = await tries(.past())
    for run in (await tries(.runs())?.runs ?? []).prefix(5) {
      let all = await tries(.run(run.repo, run.id))
      _ = await tries(.live(run.repo, run.id))
      if let job = all?.jobs.first(where: { $0.ended != nil }) {
        _ = await tries(.log(run.repo, run.id, job: job.id))
      }
    }
    if let test = await tries(.tests())?.tests.first {
      _ = await tries(.test(test.repo, "\(test.suite)::\(test.id)"))
    }
    _ = await tries(.metrics())
    _ = await tries(.repos)
    _ = await tries(.phones)
    _ = await tries(.machines)
    _ = await tries(.mac)
    _ = await tries(.macLog())
    _ = await tries(.standards)
    _ = await tries(.settings)
    _ = await tries(.hooks)
    _ = await tries(.sources)
    // (the invented owner has no standard.toml, and the server says so)
    await board.page(.standard).read()
    #expect(board.page(.standard).value != nil || board.page(.standard).code?.isEmpty == false)
    _ = await tries(.audit)
    _ = await tries(.session)
    _ = await tries(.notices())
    #expect(wrong == [])
  }

  @Test func whatIsPressedIsDone() async throws {
    let board = try await connected()
    let pull = try #require(try await read(board, .pulls).first { $0.isReady })
    _ = try await read(board, .pull(pull.repo, pull.number))
    var old = pull
    old.commit = "0000000000000000000000000000000000000000"
    guard case .moved = await board.press(.merge(old)) else { throw NotSo(what: "another commit") }
    let what = await board.press(.merge(pull))
    #expect(what.answer?.state == "merged", "\(what)")
    #expect(board.page(.pull(pull.repo, pull.number)).value?.pull?.state == "merged")
    let notify = try await read(board, .settings).notify
    var other = notify
    other.minutes = notify.minutes == 15 ? 30 : 15
    #expect(await board.press(.notify(other)).answer?.notify.minutes == other.minutes)
    guard case .refused(let why) = await board.press(.run(Errand(repo: "alex/atlas"))) else {
      throw NotSo(what: "an empty command")
    }
    #expect(why == "Say what to run.")
  }

  @Test func thePasscodeOpensWhatATokenMayNot() async throws {
    let board = try await connected()
    guard case .wrongPasscode = await board.press(.readTokens.with(passcode: "000000")) else {
      throw NotSo(what: "a wrong passcode")
    }
    let tokens = try #require(await board.press(.readTokens.with(passcode: passcode)).answer)
    #expect(tokens.contains { $0.this == true })
    #expect(await board.press(.readDevices.with(passcode: passcode)).isDone)
    #expect(await board.press(.readPasskeys.with(passcode: passcode)).isDone)
    #expect(await board.press(.readAgents.with(passcode: passcode)).isDone)
    #expect(await board.press(.readRinging.with(passcode: passcode)).isDone)
    #expect(await board.press(Deed<Done>.checkPasscode.with(passcode: passcode)).isDone)
    let new = try #require(await board.press(.makeToken("Watch").with(passcode: passcode)).answer)
    #expect(new.token.hasPrefix("st_"))

    // The new one signs itself out, and is no good from then on.
    let one = Dashboard(vault: Pocket(), folder: Scratch.folder())
    let account = Account(address: try #require(board.address), token: new.token)
    #expect(await one.enter(account, try #require(board.instance)))
    #expect(await eventually { one.stage == .open })
    guard case .signedOut = await one.press(.signOut.with(passcode: passcode)) else {
      throw NotSo(what: "signing out")
    }
    await #expect(throws: Door.No.self) {
      let found = try await Door().look(at: asked["STANDARDS_AT"] ?? "")
      _ = try await Door().ask(found, token: new.token)
    }
    let left = try #require(await board.press(.readTokens.with(passcode: passcode)).answer)
    #expect(!left.contains { $0.id == new.id })
  }
}
