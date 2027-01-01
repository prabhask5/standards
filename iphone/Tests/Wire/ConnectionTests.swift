import Foundation
import Testing

@testable import Wire

#if canImport(FoundationNetworking)
  import FoundationNetworking
#endif

@Suite struct AddressTests {
  @Test(arguments: [
    "notes.example.com", " https://notes.example.com/ ", "HTTPS://Notes.Example.com/settings?x=1#y",
    "https://notes.example.com:443",
  ]) func whateverIsPastedIsOneAddress(typed: String) throws {
    #expect(try Address(typed: typed).origin.absoluteString == "https://notes.example.com")
  }

  @Test func aPortOfItsOwnStaysAndPlainHttpIsForThisComputerAlone() throws {
    #expect(try Address(typed: "ci.example.com:8443").name == "ci.example.com:8443")
    #expect(
      try Address(typed: "http://localhost:5703").origin.absoluteString == "http://localhost:5703")
    #expect(throws: Address.Wrong.notSafe) { try Address(typed: "http://notes.example.com") }
  }

  @Test(arguments: [
    "notes", "https://", "ftp://a.example.com", "https://me:pw@a.example.com", "a b.example.com",
  ]) func whatIsNoneIsSaid(typed: String) {
    #expect(throws: Address.Wrong.notAnAddress) { try Address(typed: typed) }
  }
  @Test func nothingIsNotAMistake() {
    #expect(throws: Address.Wrong.empty) { try Address(typed: " \n") }
  }

  @Test func aTimeInAQueryArrivesAsItWas() throws {
    let url = try Address(typed: "a.example.com").url(
      "sync", ["updated_since": "2026-12-25T10:00:00.12+00:00"])
    #expect(
      url.absoluteString
        == "https://a.example.com/api/v1/sync?updated_since=2026-12-25T10%3A00%3A00.12%2B00%3A00")
    #expect(Address.part("a/b c?") == "a%2Fb%20c%3F")
  }
}

@Suite struct ConnectionTests {
  static let notes = #"{"name":"Notes","version":"2.1.0","api_version":1,"configured":true}"#

  @Test func theAddressIsTriedWithoutTheToken() async throws {
    let server = FakeServer { _, _ in .says(reply(200, Self.notes)) }
    let found = try await connection(server).instance(of: "Notes")
    #expect(found.version == "2.1.0")
    #expect(server.asked[0].value(forHTTPHeaderField: "Authorization") == nil)
    #expect(server.asked[0].url?.path == "/api/v1/instance")
  }

  @Test(arguments: [
    (
      reply(200, notes.replacingOccurrences(of: "Notes", with: "other")),
      NotThisOne.another(name: "other")
    ),
    (reply(200, notes.replacingOccurrences(of: ":1,", with: ":2,")), .tooNew),
    (reply(200, notes.replacingOccurrences(of: "true", with: "false")), .notSetUp),
    (reply(302, "", ["Location": "https://login.example.com"]), .gate),
    (reply(200, "<html>", ["Content-Type": "text/html"]), .gate),
    (reply(403, "<html>", ["Content-Type": "text/html"]), .gate),
    (reply(404, "{}"), .nothing),
    (reply(401, "Unauthorized", ["Content-Type": "text/plain"]), .gate),
    (reply(403, "no"), .gate),
    (reply(200, #"{"hello":1}"#), .nothing),
  ]) func aWrongAddressSaysWhatIsWrong(gets: Reply, expected: NotThisOne) async throws {
    let one = try connection(FakeServer { _, _ in .says(gets) })
    await #expect(throws: expected) { try await one.instance(of: "Notes") }
  }

  @Test func aRefusalKeepsItsWordAndItsSentence() async throws {
    let no = reply(409, #"{"error":{"code":"moved_on","message":"It has a newer commit by now."}}"#)
    let one = try connection(FakeServer { _, _ in .says(no) })
    await #expect(
      throws: Trouble.refused(
        .init(status: 409, code: "moved_on", message: "It has a newer commit by now."))
    ) { try await one.act("POST", "pulls/a/b/7/merge") }
  }

  @Test func howLongToWaitIsReadBothWays() {
    let now = Date(timeIntervalSince1970: 1_798_704_000)  // Thu, 31 Dec 2026 08:00:00 GMT
    #expect(Trouble.seconds("30", now: now) == 30)
    #expect(Trouble.seconds("Thu, 31 Dec 2026 08:01:00 GMT", now: now) == 60)
    #expect(Trouble.seconds("999999", now: now) == 3600)
    #expect(Trouble.seconds("-3", now: now) == 0)
    #expect(Trouble.seconds("soon", now: now) == nil)
    let busy = Trouble.of(status: 503, headers: ["retry-after": "7"], body: Data(), now: now)
    #expect(busy == .wait(seconds: 7, .init(status: 503, code: "", message: "")))
    #expect(busy.isPassing)
  }

  /// What a proxy says while the server behind it is replaced ends nothing: no token, and nothing that waits.
  @Test(arguments: [
    reply(404, "404 page not found", ["Content-Type": "text/plain"]), reply(502, "Bad Gateway"),
    reply(401, "Unauthorized"), reply(400, "{}"),
    reply(403, "<html>", ["Content-Type": "text/html"]),
    reply(400, #"{"error":"bad"}"#), reply(429, "slow down"), reply(503), reply(405),
    reply(409, #"{"error":{"message":"no word"}}"#),
  ]) func onlyTheServersOwnWordIsFinal(gets: Reply) async throws {
    let one = try connection(FakeServer { _, _ in .says(gets) })
    let why = await #expect(throws: Trouble.self) { try await one.act("POST", "notes") }
    #expect(why?.isPassing == true, "\(String(describing: why))")
  }

  @Test func theServersOwnWordIsFinal() async throws {
    let word = Data(#"{"error":{"code":"signed_out","message":"Sign in first."}}"#.utf8)
    let now = Date()
    #expect(Trouble.of(status: 401, headers: [:], body: word, now: now) == .signedOut)
    #expect(!Trouble.of(status: 400, headers: [:], body: word, now: now).isPassing)
    #expect(
      Trouble.of(status: 429, headers: [:], body: word, now: now)
        == .wait(seconds: 5, .init(status: 429, code: "signed_out", message: "Sign in first.")))
  }

  @Test func whatWasToBeDoneAndHadNoAnswerMayBeDone() async throws {
    let one = try connection(
      FakeServer { _, _ in .never }, read: .milliseconds(50), act: .milliseconds(50))
    await #expect(throws: Trouble.unanswered) { try await one.act("POST", "act") }
    await #expect(throws: Trouble.notAnswering) { try await one.read("state", etag: nil) }
  }

  @Test(arguments: [
    (URLError.Code.notConnectedToInternet, Trouble.noSignal), (.cannotConnectToHost, .notAnswering),
    (.networkConnectionLost, .unanswered), (.timedOut, .unanswered),
  ]) func whatNeverLeftIsNotDone(code: URLError.Code, expected: Trouble) async throws {
    let one = try connection(FakeServer { _, _ in .fails(code) })
    await #expect(throws: expected) { try await one.act("POST", "act") }
  }

  @Test func whatDidNotChangeHasNoBody() async throws {
    let server = FakeServer { request, _ in
      request.value(forHTTPHeaderField: "If-None-Match") == "\"7\""
        ? .says(reply(304)) : .says(reply(200, "{}", ["ETag": "\"7\""]))
    }
    let one = try connection(server)
    let first = try await one.read("home", etag: nil)
    #expect(first?.etag == "\"7\"")
    #expect(try await one.read("home", etag: first?.etag) == nil)
    #expect(server.asked[0].value(forHTTPHeaderField: "Authorization") == "Bearer fd_1")
  }

  @Test func aTokenIsTakenOutOfWhatWasPastedAndNeverPrinted() throws {
    #expect(Account.token(typed: " Bearer fd_abc\n", begins: "fd_") == "fd_abc")
    #expect(Account.token(typed: "st_abc", begins: "fd_") == nil)
    #expect(Account.token(typed: "fd_", begins: "fd_") == nil)
    #expect(Account.token(typed: "fd_a b", begins: "fd_") == nil)
    let vault = MemoryVault()
    let mine = Account(address: try Address(typed: "a.example.com"), token: "fd_secret")
    mine.keep(in: vault)
    #expect(Account.kept(in: vault) == mine)
    let one = Connection(address: mine.address, token: mine.token, transport: Network())
    var printed = "\(mine) \(String(reflecting: mine)) \(one) \(String(reflecting: one)) \([one])"
    dump(mine, to: &printed)
    dump(one, to: &printed)
    #expect(!printed.contains("secret"))
    Account.forget(in: vault)
    #expect(Account.kept(in: vault) == nil)
  }
}

@Suite struct JSONTests {
  @Test func whatIsReadIsWhatFoundationReads() throws {
    let text = #"""
      {"a": [1, -0, 2.5e3, 9007199254740993, 1E-2, 12345678901234567890], "ä\u00e4\ud83d\ude00\n\/": "\\\"\t",
       "": {}, "e": [], "n": null, "t": true, "f": false, "deep": [[[{"x": "😀"}]]]}
      """#
    let mine = try #require(JSON(parsing: Data(text.utf8)))
    #expect(try JSONDecoder().decode(JSON.self, from: Data(text.utf8)) == mine)
    #expect(JSON(parsing: mine.data) == mine)
    #expect(try JSONDecoder().decode(JSON.self, from: mine.data) == mine)
    #expect(mine["a"]?.list?[3] == 9_007_199_254_740_993)
    #expect(mine["ää😀\n/"] == "\\\"\t")
  }

  @Test(arguments: [
    "", "{", "[1,]", "{\"a\":1,}", "01", "1.", "-", "nul", "\"a", "\"\u{1}\"", "\"\\x\"", "[1] 2",
    "{a:1}",
    "\"\\u12\"", "1e999", String(repeating: "[", count: 100_000),
  ]) func whatIsNoneIsNone(text: String) { #expect(JSON(parsing: Data(text.utf8)) == nil) }

  @Test func halfALetterIsOneThatIsNotKnown() {
    #expect(JSON(parsing: Data(#""\ud83dx""#.utf8)) == "\u{FFFD}x")
    #expect(JSON(parsing: Data([0x22, 0xC3, 0x22])) == nil)
  }
}
