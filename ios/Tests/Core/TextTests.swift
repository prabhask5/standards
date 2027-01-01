import Foundation
import Testing

@testable import Core

@Suite struct TextTests {
  @Test func moments() {
    #expect(Moment.read("1970-01-01T00:00:00Z")?.timeIntervalSince1970 == 0)
    #expect(Moment.read("2026-12-31T19:16:05Z")?.timeIntervalSince1970 == 1_798_744_565)
    #expect(Moment.read("2024-02-29T23:59:59+02:00")?.timeIntervalSince1970 == 1_709_243_999)
    let fine = Moment.read("2026-12-31T19:16:05.123456789Z")?.timeIntervalSince1970 ?? 0
    #expect(abs(fine - 1_798_744_565.1234567) < 0.0001)
    #expect(Moment.read("0001-01-01T00:00:00Z") == nil)
    for bad in [
      "", "2026-12-31", "2026-13-31T19:16:05Z", "2026-12-31T19:16:05", "2026-12-31T19:16:05+2",
    ] {
      #expect(Moment.read(bad) == nil)
    }
    let now = Date(timeIntervalSince1970: 1_798_744_565.25)
    #expect(Moment.read(Moment.write(now)) == now)
  }
  @Test func timesInWords() {
    let now = Date(timeIntervalSince1970: 1_798_744_565)
    let said: [(Double, String)] = [
      (-20, "just now"), (-60, "1 minute ago"), (-3580, "1 hour ago"),
      (-86_400, "yesterday"), (-259_200, "3 days ago"), (-3_456_000, "last month"),
      (-34_560_000, "last year"), (7200, "in 2 hours"), (86_400, "tomorrow"),
    ]
    for (seconds, words) in said { #expect(Say.ago(now + seconds, now: now) == words) }
    #expect(Say.ago(nil) == "never")
    #expect(
      [0.34, 8.24, 42, 840, 5760].map(Say.lasted) == ["340 ms", "8.2 s", "42 s", "14 min", "1.6 h"])
    #expect(Say.clock(30) == "0:30" && Say.clock(3720) == "1:02:00")
    #expect(
      Say.count(1204) == "1,204" && Say.count(999) == "999" && Say.count(1_204_000) == "1,204,000")
    #expect(
      Say.size(640) == "640 bytes" && Say.size(48_000) == "48 KB"
        && Say.size(9_400_000_000) == "9.4 GB")
  }
  @Test func aLogHasItsColoursAndItsError() {
    let log = LogText(
      """
      2026-12-31T19:16:05.1234567Z ##[group]Run make test
      2026-12-31T19:16:06.1234567Z \u{1b}[32mok\u{1b}[0m    it opens
      2026-12-31T19:16:07.1234567Z \u{1b}[1;31mFAIL\u{1b}[0m  it closes
      2026-12-31T19:16:07.2234567Z ##[endgroup]
      2026-12-31T19:16:08.1234567Z  10%\r 50%\r100%
      2026-12-31T19:16:09.1234567Z ##[error]Process completed with exit code 2.
      """)
    #expect(
      log.lines.map(\.text) == [
        "Run make test", "ok    it opens", "FAIL  it closes", "100%",
        "Process completed with exit code 2.",
      ])
    #expect(log.lines.map(\.kind) == [.heading, .plain, .plain, .plain, .error])
    #expect(log.lines[1].pieces.first?.colour == .green && log.lines[1].pieces.last?.colour == nil)
    #expect(log.lines[2].pieces.first?.isBold == true)
    #expect(log.error == 4 && log.find("IT ") == [1, 2, 4])
    #expect(log.lines[0].at != nil)
    #expect(
      LogText("a\n\u{1b}[38;5;203mno\u{1b}[39m\n\u{1b}]8;;https://example.com\u{7}x\u{1b}]8;;\u{7}")
        .error == 1)
    #expect(
      LogText("\u{1b}[2K\u{1b}[1Gb\n\u{1b}[38;2;10;200;30mc").lines.map(\.text) == ["b", "c"])
    #expect(LogText("").lines.isEmpty && LogText("\u{1b}[").lines.map(\.text) == [""])
    // A colour that is not ended goes on in the next line.
    #expect(LogText("\u{1b}[31ma\nb").lines[1].pieces[0].colour == .red)
  }
  @Test func changesHaveTheirNumbers() {
    let diff = Diff(
      "@@ -12,3 +14,4 @@ impl\n same\n-old\n+new\n+\tmore\n same\n\\ No newline at end of file")
    #expect(diff.lines.map(\.kind) == [.head, .same, .removed, .added, .added, .same, .note])
    #expect(diff.lines.map(\.old) == [nil, 12, 13, nil, nil, 14, nil])
    #expect(diff.lines.map(\.new) == [nil, 14, nil, 15, 16, 17, nil])
    #expect(diff.lines[4].text == "    more" && diff.row(ofLine: 15) == 3 && !diff.isLong)
    #expect(Diff("").lines.isEmpty)
  }
  @Test func addresses() {
    let ways: [Way] = [
      .home, .pulls, .runs, .tests, .metrics, .repos, .apps, .machines, .standards, .settings(nil),
      .settings("devices"), .pull(repo: "alex/harbor", number: 41),
      .run(repo: "alex/atlas", id: 7698),
      .test(repo: "alex/atlas", test: "unit::route::finds the way?"), .repo("alex/atlas"),
      .person("person-2"),
      .machine(repo: "alex/harbor", run: 88, command: 3),
      .machine(repo: "alex/harbor", run: 88, command: nil),
    ]
    for way in ways {
      #expect(Way(way.path) == way)
      #expect(Way("https://ci.example.com" + way.path) == way)
      #expect(Way("standards:/" + way.path) == way)
    }
    #expect(
      Way("/nothing/here") == nil && Way("/pulls/alex/harbor/x") == nil
        && Way("javascript:x") == nil)
    let repos: Set = ["alex/harbor"]
    #expect(
      Way(github: URL(string: "https://github.com/alex/harbor/pull/41")!, of: repos)
        == .pull(repo: "alex/harbor", number: 41))
    #expect(
      Way(github: URL(string: "https://github.com/alex/harbor/actions/runs/5/job/6")!, of: repos)
        == .run(repo: "alex/harbor", id: 5))
    #expect(
      Way(github: URL(string: "https://github.com/alex/harbor/pull/41/files")!, of: repos) == nil)
    #expect(Way(github: URL(string: "https://github.com/else/where/pull/41")!, of: repos) == nil)
  }
  @Test func numbersInATextLead() {
    let all = Way.pieces(
      of: "Mends #41, as alex/atlas#7 did; not a#9 or else/where#3", in: "alex/harbor",
      repos: ["alex/atlas"])
    #expect(
      all.compactMap(\.way) == [
        .pull(repo: "alex/harbor", number: 41), .pull(repo: "alex/atlas", number: 7),
      ])
    #expect(all.map(\.text).joined() == "Mends #41, as alex/atlas#7 did; not a#9 or else/where#3")
    #expect(Way.pieces(of: "Mends #41", in: "a/b", known: [7]).compactMap(\.way).isEmpty)
  }
  @Test func aDescriptionIsBlocks() {
    let text = Written(
      html:
        "<h2>Why</h2><p>It <b>waits</b> <a href=\"https://github.com/alex/harbor/pull/41\">#41</a></p><ul><li><input type=checkbox checked> done</li></ul><script>no()</script><pre><code>a\nb</code></pre>"
    )
    #expect(text.blocks.count == 4)
    guard case .heading(2, let head) = text.blocks[0].what,
      case .code(let code) = text.blocks[3].what,
      case .list(let list) = text.blocks[2].what
    else {
      Issue.record("other blocks")
      return
    }
    #expect(head.text == "Why" && code == "a\nb" && list.items.first?.isDone == true)
  }
}

/// A run that is over says since when: without it every run would be as long as it is old.
@Suite struct EndedTests {
  @Test func aRunKnowsItsEnd() throws {
    let text = """
      {"id":1,"repo":"alex/atlas","attempt":1,"title":"t","branch":"b","commit":"c","event":"push",
      "mode":"main","state":"passed","recorded":true,"created":"2027-01-01T02:53:29.617Z",
      "started":"2027-01-01T02:53:29.617Z","ended":"2027-01-01T02:59:06.121Z","url":""}
      """
    let run = try JSONDecoder().decode(Run.self, from: Data(text.utf8))
    #expect(run.ended.map { Int($0.timeIntervalSince(run.started)) } == 336)
  }
  @Test func theNumbersHaveTheirRuns() async throws {
    let numbers = try #require(
      Contents.all.split(separator: "\n").first { $0.hasPrefix("metrics?days=30\t") })
    let text = numbers.split(separator: "\t", maxSplits: 1)[1]
    let it = try JSONDecoder().decode(Numbers.self, from: Data(text.utf8))
    #expect(it.runs.count > 50)
  }
}
