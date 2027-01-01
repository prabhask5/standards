import Foundation
import Wire

// What the dashboard answers, as its own description says it (GET /api/v1/openapi.json). A word of a list stays the word
// that came: servers add some. What is not there in an older server is optional. A list that is missing is empty; any
// other thing that has to be there and is not makes the answer one that is not understood, rather than one that looks
// as if there was nothing.

/// What became of a night that failed.
public struct After: Codable, Hashable, Sendable {
  public var fixed: [Proof]
  public var gone: [String]
  public var held: Bool?
  public var left: [String]
  public var off: String?
  public var ours: [String]?
  public var run: Int?
  /// failed, checking, fixed, standards.
  public var state: String

  enum CodingKeys: String, CodingKey {
    case fixed
    case gone
    case held
    case left
    case off
    case ours
    case run
    case state
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    fixed = it.some(.fixed)
    gone = it.some(.gone)
    held = it.maybe(.held)
    left = it.some(.left)
    off = it.maybe(.off)
    ours = it.maybe(.ours)
    run = it.maybe(.run)
    state = try it.sure(.state)
  }
}
public struct AgentLine: Codable, Hashable, Sendable, Identifiable {
  public var daily: Bool
  public var host: String
  public var id: String
  public var lasting: Bool
  public var made: Date
  public var name: String
  public var seen: Date

  enum CodingKeys: String, CodingKey {
    case daily
    case host
    case id
    case lasting
    case made
    case name
    case seen
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    daily = try it.sure(.daily)
    host = try it.sure(.host)
    id = try it.sure(.id)
    lasting = try it.sure(.lasting)
    made = try it.sure(.made)
    name = try it.sure(.name)
    seen = try it.sure(.seen)
  }
}
public struct AppLink: Codable, Hashable, Sendable {
  public var link: String

  enum CodingKeys: String, CodingKey {
    case link
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    link = try it.sure(.link)
  }
}
public struct AppPreview: Codable, Hashable, Sendable {
  public var at: Date
  public var here: OnThis?
  public var making: Making?
  public var open: String?
  public var pull: Int
  public var ready: Bool
  public var size: Int?
  public var title: String
  public var trouble: AppTrouble?

  enum CodingKeys: String, CodingKey {
    case at
    case here
    case making
    case open
    case pull
    case ready
    case size
    case title
    case trouble
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    here = it.maybe(.here)
    making = it.maybe(.making)
    open = it.maybe(.open)
    pull = try it.sure(.pull)
    ready = try it.sure(.ready)
    size = it.maybe(.size)
    title = try it.sure(.title)
    trouble = it.maybe(.trouble)
  }
}
public struct AppTested: Codable, Hashable, Sendable {
  public var error: String?
  public var failed: Int
  public var removed: Int
  public var sent: Int

  enum CodingKeys: String, CodingKey {
    case error
    case failed
    case removed
    case sent
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    error = it.maybe(.error)
    failed = try it.sure(.failed)
    removed = try it.sure(.removed)
    sent = try it.sure(.sent)
  }
}
public struct AppVersion: Codable, Hashable, Sendable {
  public var ends: String?
  public var notes: [String]?
  public var released: Date
  public var size: Int?
  public var version: String

  enum CodingKeys: String, CodingKey {
    case ends
    case notes
    case released
    case size
    case version
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ends = it.maybe(.ends)
    notes = it.maybe(.notes)
    released = try it.sure(.released)
    size = it.maybe(.size)
    version = try it.sure(.version)
  }
}
public struct Asked: Codable, Hashable, Sendable {
  public var apps: [Int]?
  public var name: String
  public var ok: Bool
  public var pulls: [Int]?
  public var says: String?

  enum CodingKeys: String, CodingKey {
    case apps
    case name
    case ok
    case pulls
    case says
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    apps = it.maybe(.apps)
    name = try it.sure(.name)
    ok = try it.sure(.ok)
    pulls = it.maybe(.pulls)
    says = it.maybe(.says)
  }
}
public struct Channel: Codable, Hashable, Sendable {
  public var behind: Int
  public var commit: String
  public var past: [Commit]
  public var tag: String

  enum CodingKeys: String, CodingKey {
    case behind
    case commit
    case past
    case tag
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    behind = try it.sure(.behind)
    commit = try it.sure(.commit)
    past = it.some(.past)
    tag = try it.sure(.tag)
  }
}
public struct Check: Codable, Hashable, Sendable, Identifiable {
  public var ended: Date?
  public var id: Int
  public var name: String
  public var state: String
  public var url: String?

  enum CodingKeys: String, CodingKey {
    case ended
    case id
    case name
    case state
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ended = it.maybe(.ended)
    id = try it.sure(.id)
    name = try it.sure(.name)
    state = try it.sure(.state)
    url = it.maybe(.url)
  }
}
public struct Command: Codable, Hashable, Sendable {
  public var again: Bool
  public var began: Date
  public var code: Int
  public var number: Int
  public var port: Int?
  public var run: String
  public var says: String?
  public var seconds: Double
  /// waits, runs, passed, failed, stopped.
  public var state: String

  enum CodingKeys: String, CodingKey {
    case again
    case began
    case code
    case number
    case port
    case run
    case says
    case seconds
    case state
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = try it.sure(.again)
    began = try it.sure(.began)
    code = try it.sure(.code)
    number = try it.sure(.number)
    port = it.maybe(.port)
    run = try it.sure(.run)
    says = it.maybe(.says)
    seconds = try it.sure(.seconds)
    state = try it.sure(.state)
  }
}
public struct CommandAt: Codable, Hashable, Sendable {
  public var new: Bool
  public var number: Int
  public var repo: String
  public var run: Int

  enum CodingKeys: String, CodingKey {
    case new
    case number
    case repo
    case run
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    new = try it.sure(.new)
    number = try it.sure(.number)
    repo = try it.sure(.repo)
    run = try it.sure(.run)
  }
}
public struct Commit: Codable, Hashable, Sendable {
  public var at: String
  public var current: Bool
  public var newer: Bool
  public var pull: Int?
  public var sha: String
  public var title: String

  enum CodingKeys: String, CodingKey {
    case at
    case current
    case newer
    case pull
    case sha
    case title
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    current = try it.sure(.current)
    newer = try it.sure(.newer)
    pull = it.maybe(.pull)
    sha = try it.sure(.sha)
    title = try it.sure(.title)
  }
}
/// A run, and everything that is in it.
public struct Detail: Codable, Hashable, Sendable, Identifiable {
  public var adding: Bool?
  public var after: After?
  public var again: Bool?
  public var attempt: Int
  public var branch: String
  public var broken: [Step]
  public var checks: Int?
  public var commit: String
  public var created: Date
  public var ended: Date?
  public var event: String
  public var failed: Int?
  public var failures: [Failure]
  public var firstFail: Double?
  public var flakes: [Failure]
  public var flaky: Int?
  public var held: Bool?
  public var id: Int
  public var incidents: [String]?
  public var jobs: [Job]
  public var minutes: Double?
  /// pr, main, nightly, release, one.
  public var mode: String
  public var ours: Bool?
  public var pull: Int?
  /// closed, merged.
  public var pullIs: String?
  public var pulls: [Int]?
  public var recorded: Bool
  public var repo: String
  public var settled: Settled?
  public var started: Date
  /// queued, running, passed, failed, standards, cancelled.
  public var state: String
  public var stopping: Bool?
  public var sums: Sums?
  public var tests: Int?
  public var title: String
  public var unplanned: [String]?
  public var url: String

  enum CodingKeys: String, CodingKey {
    case adding
    case after
    case again
    case attempt
    case branch
    case broken
    case checks
    case commit
    case created
    case ended
    case event
    case failed
    case failures
    case firstFail = "first_fail"
    case flakes
    case flaky
    case held
    case id
    case incidents
    case jobs
    case minutes
    case mode
    case ours
    case pull
    case pullIs = "pull_is"
    case pulls
    case recorded
    case repo
    case settled
    case started
    case state
    case stopping
    case sums
    case tests
    case title
    case unplanned
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    adding = it.maybe(.adding)
    after = it.maybe(.after)
    again = it.maybe(.again)
    attempt = try it.sure(.attempt)
    branch = try it.sure(.branch)
    broken = it.some(.broken)
    checks = it.maybe(.checks)
    commit = try it.sure(.commit)
    created = try it.sure(.created)
    ended = it.maybe(.ended)
    event = try it.sure(.event)
    failed = it.maybe(.failed)
    failures = it.some(.failures)
    firstFail = it.maybe(.firstFail)
    flakes = it.some(.flakes)
    flaky = it.maybe(.flaky)
    held = it.maybe(.held)
    id = try it.sure(.id)
    incidents = it.maybe(.incidents)
    jobs = it.some(.jobs)
    minutes = it.maybe(.minutes)
    mode = try it.sure(.mode)
    ours = it.maybe(.ours)
    pull = it.maybe(.pull)
    pullIs = it.maybe(.pullIs)
    pulls = it.maybe(.pulls)
    recorded = try it.sure(.recorded)
    repo = try it.sure(.repo)
    settled = it.maybe(.settled)
    started = try it.sure(.started)
    state = try it.sure(.state)
    stopping = it.maybe(.stopping)
    sums = it.maybe(.sums)
    tests = it.maybe(.tests)
    title = try it.sure(.title)
    unplanned = it.maybe(.unplanned)
    url = try it.sure(.url)
  }
}
public struct DeviceLine: Codable, Hashable, Sendable, Identifiable {
  public var id: String
  public var name: String
  public var seen: Date
  public var this: Bool

  enum CodingKeys: String, CodingKey {
    case id
    case name
    case seen
    case this
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    id = try it.sure(.id)
    name = try it.sure(.name)
    seen = try it.sure(.seen)
    this = try it.sure(.this)
  }
}
public struct Entry: Codable, Hashable, Sendable {
  public var action: String
  public var at: Date
  public var by: String?
  public var error: String?
  public var from: String?
  public var target: String

  enum CodingKeys: String, CodingKey {
    case action
    case at
    case by
    case error
    case from
    case target
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    action = try it.sure(.action)
    at = try it.sure(.at)
    by = it.maybe(.by)
    error = it.maybe(.error)
    from = it.maybe(.from)
    target = try it.sure(.target)
  }
}
public struct Failure: Codable, Hashable, Sendable {
  public var attempts: Int
  public var command: String?
  public var file: String?
  public var id: String?
  public var line: Int?
  public var message: String?
  public var name: String
  public var output: String?
  public var seconds: Double
  public var suite: String
  /// passed, failed, flaky, quarantined, skipped, timed-out.
  public var verdict: String

  enum CodingKeys: String, CodingKey {
    case attempts
    case command
    case file
    case id
    case line
    case message
    case name
    case output
    case seconds
    case suite
    case verdict
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    attempts = try it.sure(.attempts)
    command = it.maybe(.command)
    file = it.maybe(.file)
    id = it.maybe(.id)
    line = it.maybe(.line)
    message = it.maybe(.message)
    name = try it.sure(.name)
    output = it.maybe(.output)
    seconds = try it.sure(.seconds)
    suite = try it.sure(.suite)
    verdict = try it.sure(.verdict)
  }
}
public struct File: Codable, Hashable, Sendable {
  public var additions: Int
  public var deletions: Int
  public var filename: String
  public var patch: String
  public var previousFilename: String?
  /// added, removed, modified, renamed, copied, changed, unchanged.
  public var status: String

  enum CodingKeys: String, CodingKey {
    case additions
    case deletions
    case filename
    case patch
    case previousFilename = "previous_filename"
    case status
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    additions = try it.sure(.additions)
    deletions = try it.sure(.deletions)
    filename = try it.sure(.filename)
    patch = try it.sure(.patch)
    previousFilename = it.maybe(.previousFilename)
    status = try it.sure(.status)
  }
}
public struct Finding: Codable, Hashable, Sendable {
  public var file: String?
  public var how: String?
  public var kind: String?
  public var line: Int?
  public var picture: String?
  public var severity: String?
  /// open, left, fixed.
  public var state: String
  public var text: String
  public var why: String?

  enum CodingKeys: String, CodingKey {
    case file
    case how
    case kind
    case line
    case picture
    case severity
    case state
    case text
    case why
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    file = it.maybe(.file)
    how = it.maybe(.how)
    kind = it.maybe(.kind)
    line = it.maybe(.line)
    picture = it.maybe(.picture)
    severity = it.maybe(.severity)
    state = try it.sure(.state)
    text = try it.sure(.text)
    why = it.maybe(.why)
  }
}
public struct First: Codable, Hashable, Sendable {
  public var repos: [ReadRepo]

  enum CodingKeys: String, CodingKey {
    case repos
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    repos = it.some(.repos)
  }
}
public struct Go: Codable, Hashable, Sendable {
  public var name: String
  public var url: String

  enum CodingKeys: String, CodingKey {
    case name
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    url = try it.sure(.url)
  }
}
public struct Hand: Codable, Hashable, Sendable {
  public var at: Date
  public var `in`: Bool

  enum CodingKeys: String, CodingKey {
    case at
    case `in`
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    `in` = try it.sure(.in)
  }
}
public struct Held: Codable, Hashable, Sendable {
  public var clean: Int
  public var needs: Int
  public var since: String
  public var test: String

  enum CodingKeys: String, CodingKey {
    case clean
    case needs
    case since
    case test
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    clean = try it.sure(.clean)
    needs = try it.sure(.needs)
    since = try it.sure(.since)
    test = try it.sure(.test)
  }
}
public struct HeldTo: Codable, Hashable, Sendable {
  public var held: Bool
  public var name: String
  public var nightly: Bool
  public var `private`: Bool
  public var skips: [String]

  enum CodingKeys: String, CodingKey {
    case held
    case name
    case nightly
    case `private`
    case skips
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    held = try it.sure(.held)
    name = try it.sure(.name)
    nightly = try it.sure(.nightly)
    `private` = try it.sure(.private)
    skips = it.some(.skips)
  }
}
/// Everything Home shows.
public struct Home: Codable, Hashable, Sendable {
  public var deaf: String
  public var first: First?
  public var going: [Run]
  public var needs: [Need]
  public var repos: [Repo]
  public var signing: [Signing]
  public var synced: Date
  public var week: [Week]

  enum CodingKeys: String, CodingKey {
    case deaf
    case first
    case going
    case needs
    case repos
    case signing
    case synced
    case week
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    deaf = try it.sure(.deaf)
    first = it.maybe(.first)
    going = it.some(.going)
    needs = it.some(.needs)
    repos = it.some(.repos)
    signing = it.some(.signing)
    synced = try it.sure(.synced)
    week = it.some(.week)
  }
}
public struct Hooks: Codable, Hashable, Sendable {
  public var app: Bool
  public var checks: Bool
  public var every: Int
  public var heard: Date?
  public var trouble: String?

  enum CodingKeys: String, CodingKey {
    case app
    case checks
    case every
    case heard
    case trouble
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    app = try it.sure(.app)
    checks = try it.sure(.checks)
    every = try it.sure(.every)
    heard = it.maybe(.heard)
    trouble = it.maybe(.trouble)
  }
}
public struct Installed: Codable, Hashable, Sendable {
  public var ends: String?
  public var name: String
  public var newer: Bool
  public var phone: String
  public var since: Date
  public var version: String

  enum CodingKeys: String, CodingKey {
    case ends
    case name
    case newer
    case phone
    case since
    case version
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ends = it.maybe(.ends)
    name = try it.sure(.name)
    newer = try it.sure(.newer)
    phone = try it.sure(.phone)
    since = try it.sure(.since)
    version = try it.sure(.version)
  }
}
public struct ServerInstance: Codable, Hashable, Sendable {
  public var apiVersion: Int
  public var configured: Bool
  public var name: String
  public var version: String
  public var proof: [String]?
  public var pushKey: String?

  enum CodingKeys: String, CodingKey {
    case apiVersion = "api_version"
    case configured
    case name
    case version
    case proof
    case pushKey = "push_key"
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    apiVersion = try it.sure(.apiVersion)
    configured = try it.sure(.configured)
    name = try it.sure(.name)
    version = try it.sure(.version)
    proof = it.maybe(.proof)
    pushKey = it.maybe(.pushKey)
  }
}
public struct Issue: Codable, Hashable, Sendable {
  public var created: Date
  public var number: Int
  public var repo: String
  public var title: String
  public var url: String

  enum CodingKeys: String, CodingKey {
    case created
    case number
    case repo
    case title
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    created = try it.sure(.created)
    number = try it.sure(.number)
    repo = try it.sure(.repo)
    title = try it.sure(.title)
    url = try it.sure(.url)
  }
}
public struct Job: Codable, Hashable, Sendable, Identifiable {
  public var ended: Date?
  public var id: Int
  public var name: String
  public var queued: Date
  public var runner: String?
  public var started: Date?
  public var state: String
  public var suites: [JobRec]?
  public var url: String

  enum CodingKeys: String, CodingKey {
    case ended
    case id
    case name
    case queued
    case runner
    case started
    case state
    case suites
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ended = it.maybe(.ended)
    id = try it.sure(.id)
    name = try it.sure(.name)
    queued = try it.sure(.queued)
    runner = it.maybe(.runner)
    started = it.maybe(.started)
    state = try it.sure(.state)
    suites = it.maybe(.suites)
    url = try it.sure(.url)
  }
}
public struct JobRec: Codable, Hashable, Sendable, Identifiable {
  public var cacheHits: Int?
  public var cacheMisses: Int?
  public var endedSeconds: Double?
  public var id: String
  public var queueSeconds: Double
  public var runnerSeconds: Double
  public var steps: [Step]
  public var suite: String
  public var tests: [OneTest]
  public var tier: Int

  enum CodingKeys: String, CodingKey {
    case cacheHits = "cache_hits"
    case cacheMisses = "cache_misses"
    case endedSeconds = "ended_seconds"
    case id
    case queueSeconds = "queue_seconds"
    case runnerSeconds = "runner_seconds"
    case steps
    case suite
    case tests
    case tier
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    cacheHits = it.maybe(.cacheHits)
    cacheMisses = it.maybe(.cacheMisses)
    endedSeconds = it.maybe(.endedSeconds)
    id = try it.sure(.id)
    queueSeconds = try it.sure(.queueSeconds)
    runnerSeconds = try it.sure(.runnerSeconds)
    steps = it.some(.steps)
    suite = try it.sure(.suite)
    tests = it.some(.tests)
    tier = try it.sure(.tier)
  }
}
/// Files of a machine that were kept.
public struct Kept: Codable, Hashable, Sendable {
  public var at: Date
  public var files: Int
  public var of: Int
  public var paths: [String]
  public var says: String?
  public var size: Int

  enum CodingKeys: String, CodingKey {
    case at
    case files
    case of
    case paths
    case says
    case size
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    files = try it.sure(.files)
    of = try it.sure(.of)
    paths = it.some(.paths)
    says = it.maybe(.says)
    size = try it.sure(.size)
  }
}
public struct Log: Codable, Hashable, Sendable {
  public var cut: Bool
  public var text: String

  enum CodingKeys: String, CodingKey {
    case cut
    case text
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    cut = try it.sure(.cut)
    text = try it.sure(.text)
  }
}
public struct MacCheck: Codable, Hashable, Sendable {
  public var name: String
  public var ok: Bool
  public var says: String?

  enum CodingKeys: String, CodingKey {
    case name
    case ok
    case says
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    ok = try it.sure(.ok)
    says = it.maybe(.says)
  }
}
public struct MacCommand: Codable, Hashable, Sendable {
  public var again: Bool
  public var began: Date
  public var branch: String?
  public var code: Int
  public var number: Int
  public var port: Int?
  public var repo: String
  public var run: String
  public var says: String?
  public var seconds: Double
  public var session: Int
  /// waits, runs, passed, failed, stopped.
  public var state: String

  enum CodingKeys: String, CodingKey {
    case again
    case began
    case branch
    case code
    case number
    case port
    case repo
    case run
    case says
    case seconds
    case session
    case state
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = try it.sure(.again)
    began = try it.sure(.began)
    branch = it.maybe(.branch)
    code = try it.sure(.code)
    number = try it.sure(.number)
    port = it.maybe(.port)
    repo = try it.sure(.repo)
    run = try it.sure(.run)
    says = it.maybe(.says)
    seconds = try it.sure(.seconds)
    session = try it.sure(.session)
    state = try it.sure(.state)
  }
}
public struct MacEvent: Codable, Hashable, Sendable {
  public var at: Date
  public var repo: String?
  public var text: String

  enum CodingKeys: String, CodingKey {
    case at
    case repo
    case text
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    repo = it.maybe(.repo)
    text = try it.sure(.text)
  }
}
public struct MacLine: Codable, Hashable, Sendable {
  public var line: String
  public var until: Date

  enum CodingKeys: String, CodingKey {
    case line
    case until
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    line = try it.sure(.line)
    until = try it.sure(.until)
  }
}
public struct MacLog: Codable, Hashable, Sendable {
  public var entries: [MacLogged]
  public var next: Int?
  public var page: Int
  public var pages: Int
  public var repos: [String]
  public var until: String

  enum CodingKeys: String, CodingKey {
    case entries
    case next
    case page
    case pages
    case repos
    case until
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    entries = it.some(.entries)
    next = it.maybe(.next)
    page = try it.sure(.page)
    pages = try it.sure(.pages)
    repos = it.some(.repos)
    until = try it.sure(.until)
  }
}
public struct MacLogged: Codable, Hashable, Sendable {
  public var at: Date
  public var command: MacCommand?
  public var event: MacEvent?
  public var waits: Place?

  enum CodingKeys: String, CodingKey {
    case at
    case command
    case event
    case waits
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    command = it.maybe(.command)
    event = it.maybe(.event)
    waits = it.maybe(.waits)
  }
}
public struct MacPage: Codable, Hashable, Sendable {
  public var asked: Date?
  public var connected: Bool
  public var line: [Place]
  public var name: String?
  public var past: [MacCommand]
  public var phones: [MacPhoneShown]
  public var repos: [String]
  public var says: MacSays
  public var set: MacSettings
  public var since: Date?
  /// none, idle, works, paused, asleep, off, broken.
  public var state: String
  public var suggested: Int
  public var week: [MacWeek]
  public var when: Date?
  public var works: [MacCommand]

  enum CodingKeys: String, CodingKey {
    case asked
    case connected
    case line
    case name
    case past
    case phones
    case repos
    case says
    case set
    case since
    case state
    case suggested
    case week
    case when
    case works
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    asked = it.maybe(.asked)
    connected = try it.sure(.connected)
    line = it.some(.line)
    name = it.maybe(.name)
    past = it.some(.past)
    phones = it.some(.phones)
    repos = it.some(.repos)
    says = try it.sure(.says)
    set = try it.sure(.set)
    since = it.maybe(.since)
    state = try it.sure(.state)
    suggested = try it.sure(.suggested)
    week = it.some(.week)
    when = it.maybe(.when)
    works = it.some(.works)
  }
}
public struct MacPhone: Codable, Hashable, Sendable {
  public var line: String
  public var name: String
  public var shows: String
  public var since: Date

  enum CodingKeys: String, CodingKey {
    case line
    case name
    case shows
    case since
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    line = try it.sure(.line)
    name = try it.sure(.name)
    shows = try it.sure(.shows)
    since = try it.sure(.since)
  }
}
public struct MacPhoneShown: Codable, Hashable, Sendable {
  public var name: String
  public var repo: String
  public var run: Int
  public var shows: String
  public var since: Date

  enum CodingKeys: String, CodingKey {
    case name
    case repo
    case run
    case shows
    case since
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    repo = try it.sure(.repo)
    run = try it.sure(.run)
    shows = try it.sure(.shows)
    since = try it.sure(.since)
  }
}
public struct MacSays: Codable, Hashable, Sendable {
  public var apps: Bool
  public var battery: Int
  public var checking: Bool?
  public var checks: [MacCheck]
  public var chip: String
  public var `do`: String?
  public var free: Double
  public var full: Bool?
  public var goes: [String]?
  public var ios: String
  public var list: [String]
  public var load: Double
  public var macos: String
  public var memory: Double
  public var ours: Double
  public var phones: [MacPhone]
  public var plugged: Bool
  public var tried: MacTried
  public var trouble: String?
  public var used: Double
  public var version: String
  public var wants: [String]?
  public var xcode: String

  enum CodingKeys: String, CodingKey {
    case apps
    case battery
    case checking
    case checks
    case chip
    case `do`
    case free
    case full
    case goes
    case ios
    case list
    case load
    case macos
    case memory
    case ours
    case phones
    case plugged
    case tried
    case trouble
    case used
    case version
    case wants
    case xcode
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    apps = try it.sure(.apps)
    battery = try it.sure(.battery)
    checking = it.maybe(.checking)
    checks = it.some(.checks)
    chip = try it.sure(.chip)
    `do` = it.maybe(.do)
    free = try it.sure(.free)
    full = it.maybe(.full)
    goes = it.maybe(.goes)
    ios = try it.sure(.ios)
    list = it.some(.list)
    load = try it.sure(.load)
    macos = try it.sure(.macos)
    memory = try it.sure(.memory)
    ours = try it.sure(.ours)
    phones = it.some(.phones)
    plugged = try it.sure(.plugged)
    tried = try it.sure(.tried)
    trouble = it.maybe(.trouble)
    used = try it.sure(.used)
    version = try it.sure(.version)
    wants = it.maybe(.wants)
    xcode = try it.sure(.xcode)
  }
}
public struct MacSettings: Codable, Hashable, Sendable {
  public var battery: Bool
  public var disk: Int?
  public var off: [String]
  public var phones: Int

  enum CodingKeys: String, CodingKey {
    case battery
    case disk
    case off
    case phones
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    battery = try it.sure(.battery)
    disk = it.maybe(.disk)
    off = it.some(.off)
    phones = try it.sure(.phones)
  }
}
public struct MacTried: Codable, Hashable, Sendable {
  public var at: Date
  public var ways: Int
  public var worked: [String]

  enum CodingKeys: String, CodingKey {
    case at
    case ways
    case worked
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    ways = try it.sure(.ways)
    worked = it.some(.worked)
  }
}
public struct MacWeek: Codable, Hashable, Sendable {
  public var commands: Int
  public var part: Double
  public var repo: String
  public var seconds: Double

  enum CodingKeys: String, CodingKey {
    case commands
    case part
    case repo
    case seconds
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    commands = try it.sure(.commands)
    part = try it.sure(.part)
    repo = try it.sure(.repo)
    seconds = try it.sure(.seconds)
  }
}
public struct Machine: Codable, Hashable, Sendable {
  public var began: Bool?
  public var branch: String?
  public var commands: Int?
  public var created: Date
  public var held: Date?
  public var mac: Bool?
  public var on: String?
  public var page: Bool?
  public var ports: [Int]?
  public var repo: String
  public var rests: Date?
  public var run: Int
  public var since: Date
  /// queued, waits, preparing, works, idle, elsewhere, asleep, waking, stopping, ended.
  public var state: String
  public var stopping: Bool?
  public var system: String
  public var until: Date?
  public var url: String
  public var what: String?

  enum CodingKeys: String, CodingKey {
    case began
    case branch
    case commands
    case created
    case held
    case mac
    case on
    case page
    case ports
    case repo
    case rests
    case run
    case since
    case state
    case stopping
    case system
    case until
    case url
    case what
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    began = it.maybe(.began)
    branch = it.maybe(.branch)
    commands = it.maybe(.commands)
    created = try it.sure(.created)
    held = it.maybe(.held)
    mac = it.maybe(.mac)
    on = it.maybe(.on)
    page = it.maybe(.page)
    ports = it.maybe(.ports)
    repo = try it.sure(.repo)
    rests = it.maybe(.rests)
    run = try it.sure(.run)
    since = try it.sure(.since)
    state = try it.sure(.state)
    stopping = it.maybe(.stopping)
    system = try it.sure(.system)
    until = it.maybe(.until)
    url = try it.sure(.url)
    what = it.maybe(.what)
  }
}
public struct MachinePage: Codable, Hashable, Sendable {
  public var all: [Command]
  public var began: Date
  public var branch: String?
  public var commands: Int?
  public var created: Date
  public var ends: Date
  public var held: Date?
  public var holdFor: Int?
  public var kept: [Kept]
  public var mac: Bool?
  public var on: String?
  public var page: Bool?
  public var pictures: [MachineShot]
  public var place: Place?
  public var ports: [Int]?
  public var repo: String
  public var rests: Date?
  public var run: Int
  public var since: Date
  /// queued, waits, preparing, works, idle, elsewhere, asleep, waking, stopping, ended.
  public var state: String
  public var stopping: Bool?
  public var system: String
  public var until: Date?
  public var url: String
  public var what: String?
  public var why: String?

  enum CodingKeys: String, CodingKey {
    case all
    case began
    case branch
    case commands
    case created
    case ends
    case held
    case holdFor = "hold_for"
    case kept
    case mac
    case on
    case page
    case pictures
    case place
    case ports
    case repo
    case rests
    case run
    case since
    case state
    case stopping
    case system
    case until
    case url
    case what
    case why
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    all = it.some(.all)
    began = try it.sure(.began)
    branch = it.maybe(.branch)
    commands = it.maybe(.commands)
    created = try it.sure(.created)
    ends = try it.sure(.ends)
    held = it.maybe(.held)
    holdFor = it.maybe(.holdFor)
    kept = it.some(.kept)
    mac = it.maybe(.mac)
    on = it.maybe(.on)
    page = it.maybe(.page)
    pictures = it.some(.pictures)
    place = it.maybe(.place)
    ports = it.maybe(.ports)
    repo = try it.sure(.repo)
    rests = it.maybe(.rests)
    run = try it.sure(.run)
    since = try it.sure(.since)
    state = try it.sure(.state)
    stopping = it.maybe(.stopping)
    system = try it.sure(.system)
    until = it.maybe(.until)
    url = try it.sure(.url)
    what = it.maybe(.what)
    why = it.maybe(.why)
  }
}
public struct MachineShot: Codable, Hashable, Sendable {
  public var at: Date
  public var path: String
  public var src: String

  enum CodingKeys: String, CodingKey {
    case at
    case path
    case src
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    path = try it.sure(.path)
    src = try it.sure(.src)
  }
}
public struct Making: Codable, Hashable, Sendable {
  public var at: Date
  public var of: Int
  /// waiting, signing.
  public var state: String
  public var step: Int
  public var version: String?

  enum CodingKeys: String, CodingKey {
    case at
    case of
    case state
    case step
    case version
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    of = try it.sure(.of)
    state = try it.sure(.state)
    step = try it.sure(.step)
    version = it.maybe(.version)
  }
}
public struct Mark: Codable, Hashable, Sendable {
  public var at: Date
  public var message: String?
  public var mode: String
  public var run: Int
  public var seconds: Double
  public var verdict: String

  enum CodingKeys: String, CodingKey {
    case at
    case message
    case mode
    case run
    case seconds
    case verdict
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    message = it.maybe(.message)
    mode = try it.sure(.mode)
    run = try it.sure(.run)
    seconds = try it.sure(.seconds)
    verdict = try it.sure(.verdict)
  }
}
public struct Minutes: Codable, Hashable, Sendable {
  public var again: Date
  public var counted: Date
  public var included: Int
  public var left: Int
  public var macIs: Int
  public var used: Int

  enum CodingKeys: String, CodingKey {
    case again
    case counted
    case included
    case left
    case macIs = "mac_is"
    case used
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = try it.sure(.again)
    counted = try it.sure(.counted)
    included = try it.sure(.included)
    left = try it.sure(.left)
    macIs = try it.sure(.macIs)
    used = try it.sure(.used)
  }
}
public struct Named: Codable, Hashable, Sendable {
  public var name: String
  public var repo: String?
  public var value: Double

  enum CodingKeys: String, CodingKey {
    case name
    case repo
    case value
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    repo = it.maybe(.repo)
    value = try it.sure(.value)
  }
}
public struct Need: Codable, Hashable, Sendable {
  public var at: Date
  public var days: Int?
  /// merge, red, release, nightly, standards, apple, app, renew, person, review.
  public var kind: String
  public var link: String
  public var pull: Pull?
  public var repo: String
  public var text: String
  public var title: String
  public var url: String?

  enum CodingKeys: String, CodingKey {
    case at
    case days
    case kind
    case link
    case pull
    case repo
    case text
    case title
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    days = it.maybe(.days)
    kind = try it.sure(.kind)
    link = try it.sure(.link)
    pull = it.maybe(.pull)
    repo = try it.sure(.repo)
    text = try it.sure(.text)
    title = try it.sure(.title)
    url = it.maybe(.url)
  }
}
public struct Notice: Codable, Hashable, Sendable, Identifiable {
  public var at: Date
  public var commit: String?
  public var go: Go?
  public var id: Int
  /// needs, ci, system, iphone, merged.
  public var kind: String
  public var link: String
  /// good, caution, bad.
  public var mood: String
  public var pull: Int?
  public var repo: String
  public var run: Int?
  public var text: String
  public var thing: String?
  public var title: String
  public var url: String?
  /// ready, merged, main, green, release, released, nightly, failed, held, app, phone, person, review, ends, trouble, membership, reconciler, github, command, mac, signin.
  public var what: String

  enum CodingKeys: String, CodingKey {
    case at
    case commit
    case go
    case id
    case kind
    case link
    case mood
    case pull
    case repo
    case run
    case text
    case thing
    case title
    case url
    case what
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    commit = it.maybe(.commit)
    go = it.maybe(.go)
    id = try it.sure(.id)
    kind = try it.sure(.kind)
    link = try it.sure(.link)
    mood = try it.sure(.mood)
    pull = it.maybe(.pull)
    repo = try it.sure(.repo)
    run = it.maybe(.run)
    text = try it.sure(.text)
    thing = it.maybe(.thing)
    title = try it.sure(.title)
    url = it.maybe(.url)
    what = try it.sure(.what)
  }
}
public struct Notices: Codable, Hashable, Sendable {
  public var last: Int
  public var notices: [Notice]

  enum CodingKeys: String, CodingKey {
    case last
    case notices
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    last = try it.sure(.last)
    notices = it.some(.notices)
  }
}
public struct Notify: Codable, Hashable, Sendable {
  public var from: String
  public var minutes: Int
  public var quiet: Bool
  public var rules: [String: String]
  public var to: String
  public var zone: String

  enum CodingKeys: String, CodingKey {
    case from
    case minutes
    case quiet
    case rules
    case to
    case zone
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    from = try it.sure(.from)
    minutes = try it.sure(.minutes)
    quiet = try it.sure(.quiet)
    rules = it.some(.rules)
    to = try it.sure(.to)
    zone = try it.sure(.zone)
  }
}
public struct Numbers: Codable, Hashable, Sendable {
  public var again: [Named]
  public var before: Week
  public var days: Int
  public var now: Week
  public var repos: [String]
  public var runs: [RunPoint]
  public var step: Int
  public var suites: [Named]
  public var tiers: [Tier]
  public var until: Date
  public var weeks: [Week]

  enum CodingKeys: String, CodingKey {
    case again
    case before
    case days
    case now
    case repos
    case runs
    case step
    case suites
    case tiers
    case until
    case weeks
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = it.some(.again)
    before = try it.sure(.before)
    days = try it.sure(.days)
    now = try it.sure(.now)
    repos = it.some(.repos)
    runs = it.some(.runs)
    step = try it.sure(.step)
    suites = it.some(.suites)
    tiers = it.some(.tiers)
    until = try it.sure(.until)
    weeks = it.some(.weeks)
  }
}
/// How an app is on this very iPhone.
public struct OnThis: Codable, Hashable, Sendable {
  public var ends: String?
  public var newer: Bool
  public var share: Double?
  public var since: Date?
  /// none, asked, stuck, sending, finishing, has.
  public var state: String
  public var version: String?

  enum CodingKeys: String, CodingKey {
    case ends
    case newer
    case share
    case since
    case state
    case version
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ends = it.maybe(.ends)
    newer = try it.sure(.newer)
    share = it.maybe(.share)
    since = it.maybe(.since)
    state = try it.sure(.state)
    version = it.maybe(.version)
  }
}
public struct PasskeyLine: Codable, Hashable, Sendable, Identifiable {
  public var id: String
  public var made: Date
  public var name: String
  public var seen: Date?

  enum CodingKeys: String, CodingKey {
    case id
    case made
    case name
    case seen
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    id = try it.sure(.id)
    made = try it.sure(.made)
    name = try it.sure(.name)
    seen = it.maybe(.seen)
  }
}
public struct PastPulls: Codable, Hashable, Sendable {
  public var pulls: [Pull]
  public var repos: [String]
  public var total: Int

  enum CodingKeys: String, CodingKey {
    case pulls
    case repos
    case total
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    pulls = it.some(.pulls)
    repos = it.some(.repos)
    total = try it.sure(.total)
  }
}
public struct Person: Codable, Hashable, Sendable, Identifiable {
  public var apps: [PersonApp]
  public var id: String
  public var ios: String?
  public var link: String
  public var name: String
  public var new: String?
  public var newId: String?
  public var note: String?
  public var phone: String?
  public var since: Date?
  /// waiting, ended, checking, ready, asks, left.
  public var state: String
  public var until: Date?

  enum CodingKeys: String, CodingKey {
    case apps
    case id
    case ios
    case link
    case name
    case new
    case newId = "new_id"
    case note
    case phone
    case since
    case state
    case until
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    apps = it.some(.apps)
    id = try it.sure(.id)
    ios = it.maybe(.ios)
    link = try it.sure(.link)
    name = try it.sure(.name)
    new = it.maybe(.new)
    newId = it.maybe(.newId)
    note = it.maybe(.note)
    phone = it.maybe(.phone)
    since = it.maybe(.since)
    state = try it.sure(.state)
    until = it.maybe(.until)
  }
}
public struct PersonApp: Codable, Hashable, Sendable, Identifiable {
  public var ends: String?
  public var id: String
  public var name: String
  public var newest: String?
  public var seen: Date?
  /// none, signing, taken, has, old, over.
  public var state: String
  public var version: String?

  enum CodingKeys: String, CodingKey {
    case ends
    case id
    case name
    case newest
    case seen
    case state
    case version
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ends = it.maybe(.ends)
    id = try it.sure(.id)
    name = try it.sure(.name)
    newest = it.maybe(.newest)
    seen = it.maybe(.seen)
    state = try it.sure(.state)
    version = it.maybe(.version)
  }
}
public struct Phone: Codable, Hashable, Sendable, Identifiable {
  public var added: Date
  public var id: String
  public var ios: String?
  public var name: String
  public var seen: Date?
  /// new, checking, signing, ready.
  public var state: String

  enum CodingKeys: String, CodingKey {
    case added
    case id
    case ios
    case name
    case seen
    case state
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    added = try it.sure(.added)
    id = try it.sure(.id)
    ios = it.maybe(.ios)
    name = try it.sure(.name)
    seen = it.maybe(.seen)
    state = try it.sure(.state)
  }
}
public struct PhoneApp: Codable, Hashable, Sendable, Identifiable {
  public var changes: Int
  public var earlier: [AppVersion]
  public var here: OnThis?
  public var icon: String?
  public var id: String
  public var installed: [Installed]
  public var making: Making?
  public var name: String
  public var newest: AppVersion?
  public var open: String?
  public var page: String
  public var previews: [AppPreview]
  public var pushes: Bool
  public var repo: String
  public var trouble: AppTrouble?

  enum CodingKeys: String, CodingKey {
    case changes
    case earlier
    case here
    case icon
    case id
    case installed
    case making
    case name
    case newest
    case open
    case page
    case previews
    case pushes
    case repo
    case trouble
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    changes = try it.sure(.changes)
    earlier = it.some(.earlier)
    here = it.maybe(.here)
    icon = it.maybe(.icon)
    id = try it.sure(.id)
    installed = it.some(.installed)
    making = it.maybe(.making)
    name = try it.sure(.name)
    newest = it.maybe(.newest)
    open = it.maybe(.open)
    page = try it.sure(.page)
    previews = it.some(.previews)
    pushes = try it.sure(.pushes)
    repo = try it.sure(.repo)
    trouble = it.maybe(.trouble)
  }
}
public struct PhoneInvite: Codable, Hashable, Sendable {
  public var profile: String
  public var until: Date

  enum CodingKeys: String, CodingKey {
    case profile
    case until
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    profile = try it.sure(.profile)
    until = try it.sure(.until)
  }
}
public struct Phones: Codable, Hashable, Sendable {
  public var apps: [PhoneApp]
  public var membership: String?
  public var most: Int
  public var page: String
  public var people: [Person]
  public var phones: [Phone]
  public var this: String?
  public var trouble: AppTrouble?
  public var used: Int

  enum CodingKeys: String, CodingKey {
    case apps
    case membership
    case most
    case page
    case people
    case phones
    case this
    case trouble
    case used
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    apps = it.some(.apps)
    membership = it.maybe(.membership)
    most = try it.sure(.most)
    page = try it.sure(.page)
    people = it.some(.people)
    phones = it.some(.phones)
    this = it.maybe(.this)
    trouble = it.maybe(.trouble)
    used = try it.sure(.used)
  }
}
public struct Picture: Codable, Hashable, Sendable {
  public var day: Shot?
  public var name: String
  public var night: Shot?

  enum CodingKeys: String, CodingKey {
    case day
    case name
    case night
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    day = it.maybe(.day)
    name = try it.sure(.name)
    night = it.maybe(.night)
  }
}
public struct Pictures: Codable, Hashable, Sendable {
  public var changed: Int
  public var commit: String
  public var gone: [String]
  public var steps: [Picture]
  public var taken: Int

  enum CodingKeys: String, CodingKey {
    case changed
    case commit
    case gone
    case steps
    case taken
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    changed = try it.sure(.changed)
    commit = try it.sure(.commit)
    gone = it.some(.gone)
    steps = it.some(.steps)
    taken = try it.sure(.taken)
  }
}
/// Somebody who waits for a machine.
public struct Place: Codable, Hashable, Sendable, Identifiable {
  public var branch: String?
  public var `for`: [String]
  public var id: String
  public var moved: Bool
  public var number: Int
  public var repo: String
  public var run: Int?
  public var since: Date
  /// linux, macos.
  public var system: String
  public var what: String?

  enum CodingKeys: String, CodingKey {
    case branch
    case `for`
    case id
    case moved
    case number
    case repo
    case run
    case since
    case system
    case what
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    branch = it.maybe(.branch)
    `for` = it.some(.for)
    id = try it.sure(.id)
    moved = try it.sure(.moved)
    number = try it.sure(.number)
    repo = try it.sure(.repo)
    run = it.maybe(.run)
    since = try it.sure(.since)
    system = try it.sure(.system)
    what = it.maybe(.what)
  }
}
public struct Places: Codable, Hashable, Sendable {
  public var going: [Machine]
  public var most: Int
  public var room: Bool
  public var waits: Int
  public var why: String?

  enum CodingKeys: String, CodingKey {
    case going
    case most
    case room
    case waits
    case why
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    going = it.some(.going)
    most = try it.sure(.most)
    room = try it.sure(.room)
    waits = try it.sure(.waits)
    why = it.maybe(.why)
  }
}
public struct RunPoint: Codable, Hashable, Sendable {
  public var d: Double
  public var i: Int
  public var m: String
  public var r: Int
  public var s: String
  public var t: Int

  enum CodingKeys: String, CodingKey {
    case d
    case i
    case m
    case r
    case s
    case t
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    d = try it.sure(.d)
    i = try it.sure(.i)
    m = try it.sure(.m)
    r = try it.sure(.r)
    s = try it.sure(.s)
    t = try it.sure(.t)
  }
}
public struct Prefs: Codable, Hashable, Sendable {
  public var address: String
  public var app: String
  public var appId: Int
  public var autoMinor: Bool
  public var autoPatch: Bool
  public var mergeAnyway: Bool
  public var notify: Notify
  public var review: Bool

  enum CodingKeys: String, CodingKey {
    case address
    case app
    case appId = "app_id"
    case autoMinor = "auto_minor"
    case autoPatch = "auto_patch"
    case mergeAnyway = "merge_anyway"
    case notify
    case review
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    address = try it.sure(.address)
    app = try it.sure(.app)
    appId = try it.sure(.appId)
    autoMinor = try it.sure(.autoMinor)
    autoPatch = try it.sure(.autoPatch)
    mergeAnyway = try it.sure(.mergeAnyway)
    notify = try it.sure(.notify)
    review = try it.sure(.review)
  }
}
public struct Printed: Codable, Hashable, Sendable {
  public var lost: Bool
  public var text: String

  enum CodingKeys: String, CodingKey {
    case lost
    case text
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    lost = try it.sure(.lost)
    text = try it.sure(.text)
  }
}
public struct Proof: Codable, Hashable, Sendable {
  public var run: Int
  public var suite: String

  enum CodingKeys: String, CodingKey {
    case run
    case suite
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    run = try it.sure(.run)
    suite = try it.sure(.suite)
  }
}
public struct Pull: Codable, Hashable, Sendable {
  public var added: Int
  public var author: String
  public var base: String
  public var bot: Bool
  public var branch: String
  public var checks: [Check]?
  /// none, running, passed, failed, standards.
  public var ci: String
  public var commit: String
  public var created: Date
  public var draft: Bool
  public var ended: Date?
  public var files: Int
  public var findings: Int?
  public var how: String?
  /// ready, checking, conflicts, behind, waiting, failing, standards, draft, review, finding.
  public var merge: String
  public var number: Int
  public var removed: Int
  public var repo: String
  /// reviewed, due, open, none.
  public var review: String
  /// open, closed, merged.
  public var state: String
  public var title: String
  public var updated: Date
  public var url: String

  enum CodingKeys: String, CodingKey {
    case added
    case author
    case base
    case bot
    case branch
    case checks
    case ci
    case commit
    case created
    case draft
    case ended
    case files
    case findings
    case how
    case merge
    case number
    case removed
    case repo
    case review
    case state
    case title
    case updated
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    added = try it.sure(.added)
    author = try it.sure(.author)
    base = try it.sure(.base)
    bot = try it.sure(.bot)
    branch = try it.sure(.branch)
    checks = it.maybe(.checks)
    ci = try it.sure(.ci)
    commit = try it.sure(.commit)
    created = try it.sure(.created)
    draft = try it.sure(.draft)
    ended = it.maybe(.ended)
    files = try it.sure(.files)
    findings = it.maybe(.findings)
    how = it.maybe(.how)
    merge = try it.sure(.merge)
    number = try it.sure(.number)
    removed = try it.sure(.removed)
    repo = try it.sure(.repo)
    review = try it.sure(.review)
    state = try it.sure(.state)
    title = try it.sure(.title)
    updated = try it.sure(.updated)
    url = try it.sure(.url)
  }
}
public struct PullPage: Codable, Hashable, Sendable {
  public var body: String
  public var pull: Pull?
  public var pulls: [Int]?
  public var review: Review?
  public var run: Detail?
  public var talk: [Said]

  enum CodingKeys: String, CodingKey {
    case body
    case pull
    case pulls
    case review
    case run
    case talk
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    body = try it.sure(.body)
    pull = it.maybe(.pull)
    pulls = it.maybe(.pulls)
    review = it.maybe(.review)
    run = it.maybe(.run)
    talk = it.some(.talk)
  }
}
public struct PullPhone: Codable, Hashable, Sendable {
  public var app: PhoneApp?
  public var making: Making?
  public var page: String?
  public var pictures: Pictures?
  public var size: Int?
  /// none, try, waiting, signing, ready, installed.
  public var state: String
  public var trouble: AppTrouble?

  enum CodingKeys: String, CodingKey {
    case app
    case making
    case page
    case pictures
    case size
    case state
    case trouble
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    app = it.maybe(.app)
    making = it.maybe(.making)
    page = it.maybe(.page)
    pictures = it.maybe(.pictures)
    size = it.maybe(.size)
    state = try it.sure(.state)
    trouble = it.maybe(.trouble)
  }
}
public struct ReadRepo: Codable, Hashable, Sendable {
  public var name: String
  public var read: Bool

  enum CodingKeys: String, CodingKey {
    case name
    case read
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    read = try it.sure(.read)
  }
}
public struct Release: Codable, Hashable, Sendable, Identifiable {
  public var draft: Bool
  public var id: Int
  public var pre: Bool
  public var published: Date
  public var tag: String
  public var url: String

  enum CodingKeys: String, CodingKey {
    case draft
    case id
    case pre
    case published
    case tag
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    draft = try it.sure(.draft)
    id = try it.sure(.id)
    pre = try it.sure(.pre)
    published = try it.sure(.published)
    tag = try it.sure(.tag)
    url = try it.sure(.url)
  }
}
public struct Repo: Codable, Hashable, Sendable {
  public var about: String?
  public var after: After?
  public var `default`: String
  public var framework: Bool?
  public var hands: [String: Hand]?
  public var issues: [Issue]
  public var main: String
  public var mainRun: Int?
  public var makingRun: Int?
  public var name: String
  public var nightRun: Int?
  public var nightly: String?
  public var onMerge: Bool?
  public var openPulls: Int
  /// standards, none.
  public var pipeline: String
  public var `private`: Bool
  public var pushed: Date
  public var release: Release?
  public var releaseAsked: Date?
  public var releases: Bool
  public var releasing: Bool?
  public var since: Int
  public var standard: [Asked]
  public var suites: [Suite]

  enum CodingKeys: String, CodingKey {
    case about
    case after
    case `default`
    case framework
    case hands
    case issues
    case main
    case mainRun = "main_run"
    case makingRun = "making_run"
    case name
    case nightRun = "night_run"
    case nightly
    case onMerge = "on_merge"
    case openPulls = "open_pulls"
    case pipeline
    case `private`
    case pushed
    case release
    case releaseAsked = "release_asked"
    case releases
    case releasing
    case since
    case standard
    case suites
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    about = it.maybe(.about)
    after = it.maybe(.after)
    `default` = try it.sure(.default)
    framework = it.maybe(.framework)
    hands = it.maybe(.hands)
    issues = it.some(.issues)
    main = try it.sure(.main)
    mainRun = it.maybe(.mainRun)
    makingRun = it.maybe(.makingRun)
    name = try it.sure(.name)
    nightRun = it.maybe(.nightRun)
    nightly = it.maybe(.nightly)
    onMerge = it.maybe(.onMerge)
    openPulls = try it.sure(.openPulls)
    pipeline = try it.sure(.pipeline)
    `private` = try it.sure(.private)
    pushed = try it.sure(.pushed)
    release = it.maybe(.release)
    releaseAsked = it.maybe(.releaseAsked)
    releases = try it.sure(.releases)
    releasing = it.maybe(.releasing)
    since = try it.sure(.since)
    standard = it.some(.standard)
    suites = it.some(.suites)
  }
}
/// What fresh agents wrote who looked at it.
public struct Review: Codable, Hashable, Sendable {
  public var agent: String
  public var agents: Int
  public var at: Date
  public var commit: String
  public var current: Bool
  public var did: String
  public var findings: [Finding]
  /// done, open, due.
  public var `is`: String
  public var more: Int?
  public var summary: String
  public var url: String
  public var why: String?

  enum CodingKeys: String, CodingKey {
    case agent
    case agents
    case at
    case commit
    case current
    case did
    case findings
    case `is`
    case more
    case summary
    case url
    case why
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    agent = try it.sure(.agent)
    agents = try it.sure(.agents)
    at = try it.sure(.at)
    commit = try it.sure(.commit)
    current = try it.sure(.current)
    did = try it.sure(.did)
    findings = it.some(.findings)
    `is` = try it.sure(.is)
    more = it.maybe(.more)
    summary = try it.sure(.summary)
    url = try it.sure(.url)
    why = it.maybe(.why)
  }
}
public struct RingDevice: Codable, Hashable, Sendable, Identifiable {
  public var id: String
  public var name: String

  enum CodingKeys: String, CodingKey {
    case id
    case name
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    id = try it.sure(.id)
    name = try it.sure(.name)
  }
}
public struct Ringing: Codable, Hashable, Sendable {
  public var devices: [RingDevice]
  public var gone: Bool
  public var key: String
  public var on: Bool

  enum CodingKeys: String, CodingKey {
    case devices
    case gone
    case key
    case on
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    devices = it.some(.devices)
    gone = try it.sure(.gone)
    key = try it.sure(.key)
    on = try it.sure(.on)
  }
}
public struct Room: Codable, Hashable, Sendable {
  public var ended: [Machine]
  public var line: [Place]
  public var linux: Places
  public var macos: Places
  public var minutes: Minutes
  /// private, public.
  public var post: String?
  public var sources: [Source]

  enum CodingKeys: String, CodingKey {
    case ended
    case line
    case linux
    case macos
    case minutes
    case post
    case sources
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    ended = it.some(.ended)
    line = it.some(.line)
    linux = try it.sure(.linux)
    macos = try it.sure(.macos)
    minutes = try it.sure(.minutes)
    post = it.maybe(.post)
    sources = it.some(.sources)
  }
}
public struct Run: Codable, Hashable, Sendable, Identifiable {
  public var adding: Bool?
  public var again: Bool?
  public var attempt: Int
  public var branch: String
  public var checks: Int?
  public var commit: String
  public var created: Date
  public var ended: Date?
  public var event: String
  public var failed: Int?
  public var firstFail: Double?
  public var flaky: Int?
  public var held: Bool?
  public var id: Int
  public var incidents: [String]?
  public var minutes: Double?
  /// pr, main, nightly, release, one.
  public var mode: String
  public var ours: Bool?
  public var pull: Int?
  /// closed, merged.
  public var pullIs: String?
  public var recorded: Bool
  public var repo: String
  public var settled: Settled?
  public var started: Date
  /// queued, running, passed, failed, standards, cancelled.
  public var state: String
  public var stopping: Bool?
  public var sums: Sums?
  public var tests: Int?
  public var title: String
  public var url: String

  enum CodingKeys: String, CodingKey {
    case adding
    case again
    case attempt
    case branch
    case checks
    case commit
    case created
    case ended
    case event
    case failed
    case firstFail = "first_fail"
    case flaky
    case held
    case id
    case incidents
    case minutes
    case mode
    case ours
    case pull
    case pullIs = "pull_is"
    case recorded
    case repo
    case settled
    case started
    case state
    case stopping
    case sums
    case tests
    case title
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    adding = it.maybe(.adding)
    again = it.maybe(.again)
    attempt = try it.sure(.attempt)
    branch = try it.sure(.branch)
    checks = it.maybe(.checks)
    commit = try it.sure(.commit)
    created = try it.sure(.created)
    ended = it.maybe(.ended)
    event = try it.sure(.event)
    failed = it.maybe(.failed)
    firstFail = it.maybe(.firstFail)
    flaky = it.maybe(.flaky)
    held = it.maybe(.held)
    id = try it.sure(.id)
    incidents = it.maybe(.incidents)
    minutes = it.maybe(.minutes)
    mode = try it.sure(.mode)
    ours = it.maybe(.ours)
    pull = it.maybe(.pull)
    pullIs = it.maybe(.pullIs)
    recorded = try it.sure(.recorded)
    repo = try it.sure(.repo)
    settled = it.maybe(.settled)
    started = try it.sure(.started)
    state = try it.sure(.state)
    stopping = it.maybe(.stopping)
    sums = it.maybe(.sums)
    tests = it.maybe(.tests)
    title = try it.sure(.title)
    url = try it.sure(.url)
  }
}
public struct Runs: Codable, Hashable, Sendable {
  public var runs: [Run]
  public var total: Int

  enum CodingKeys: String, CodingKey {
    case runs
    case total
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    runs = it.some(.runs)
    total = try it.sure(.total)
  }
}
public struct Said: Codable, Hashable, Sendable {
  public var at: Date
  public var author: String
  public var avatar: String
  public var body: String
  public var file: String?
  /// comment, review, line, standards.
  public var kind: String
  public var line: Int?
  public var state: String?
  public var url: String

  enum CodingKeys: String, CodingKey {
    case at
    case author
    case avatar
    case body
    case file
    case kind
    case line
    case state
    case url
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = try it.sure(.at)
    author = try it.sure(.author)
    avatar = try it.sure(.avatar)
    body = try it.sure(.body)
    file = it.maybe(.file)
    kind = try it.sure(.kind)
    line = it.maybe(.line)
    state = it.maybe(.state)
    url = try it.sure(.url)
  }
}
public struct Seen: Codable, Hashable, Sendable {
  public var name: String
  public var seconds: Double
  public var verdict: String

  enum CodingKeys: String, CodingKey {
    case name
    case seconds
    case verdict
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    seconds = try it.sure(.seconds)
    verdict = try it.sure(.verdict)
  }
}
public struct Session: Codable, Hashable, Sendable {
  public var choose: Bool
  public var digits: Int
  public var github: Bool
  public var passcode: Bool
  public var passkey: Bool
  public var signedIn: Bool
  public var wait: Int

  enum CodingKeys: String, CodingKey {
    case choose
    case digits
    case github
    case passcode
    case passkey
    case signedIn = "signed_in"
    case wait
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    choose = try it.sure(.choose)
    digits = try it.sure(.digits)
    github = try it.sure(.github)
    passcode = try it.sure(.passcode)
    passkey = try it.sure(.passkey)
    signedIn = try it.sure(.signedIn)
    wait = try it.sure(.wait)
  }
}
/// What a night that was settled had.
public struct Settled: Codable, Hashable, Sendable {
  public var fixed: [Proof]
  public var gone: [String]
  public var left: [String]
  public var next: [String]?
  public var of: Int

  enum CodingKeys: String, CodingKey {
    case fixed
    case gone
    case left
    case next
    case of
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    fixed = it.some(.fixed)
    gone = it.some(.gone)
    left = it.some(.left)
    next = it.maybe(.next)
    of = try it.sure(.of)
  }
}
public struct Shot: Codable, Hashable, Sendable {
  public var before: String?
  public var now: String

  enum CodingKeys: String, CodingKey {
    case before
    case now
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    before = it.maybe(.before)
    now = try it.sure(.now)
  }
}
public struct Signing: Codable, Hashable, Sendable {
  public var app: String
  public var link: String
  public var making: Making?
  public var name: String
  public var repo: String

  enum CodingKeys: String, CodingKey {
    case app
    case link
    case making
    case name
    case repo
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    app = try it.sure(.app)
    link = try it.sure(.link)
    making = it.maybe(.making)
    name = try it.sure(.name)
    repo = try it.sure(.repo)
  }
}
public struct Source: Codable, Hashable, Sendable {
  public var checks: [SourceCheck]
  public var connected: Bool
  public var going: [Machine]
  public var hours: SourceHours?
  public var kvm: Bool
  public var most: Int
  public var name: String
  public var `private`: Bool
  public var ready: Bool
  public var room: Bool
  public var size: String
  public var title: String
  public var trying: Bool
  public var why: String?

  enum CodingKeys: String, CodingKey {
    case checks
    case connected
    case going
    case hours
    case kvm
    case most
    case name
    case `private`
    case ready
    case room
    case size
    case title
    case trying
    case why
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    checks = it.some(.checks)
    connected = try it.sure(.connected)
    going = it.some(.going)
    hours = it.maybe(.hours)
    kvm = try it.sure(.kvm)
    most = try it.sure(.most)
    name = try it.sure(.name)
    `private` = try it.sure(.private)
    ready = try it.sure(.ready)
    room = try it.sure(.room)
    size = try it.sure(.size)
    title = try it.sure(.title)
    trying = try it.sure(.trying)
    why = it.maybe(.why)
  }
}
public struct SourceCheck: Codable, Hashable, Sendable {
  /// key, start, reach, tools, kvm, sleep, remove.
  public var name: String
  public var says: String?
  /// waits, running, passed, failed, without, skipped.
  public var state: String

  enum CodingKeys: String, CodingKey {
    case name
    case says
    case state
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    says = it.maybe(.says)
    state = try it.sure(.state)
  }
}
public struct SourceHours: Codable, Hashable, Sendable {
  public var again: Date
  public var left: Double
  public var of: Double
  public var used: Double

  enum CodingKeys: String, CodingKey {
    case again
    case left
    case of
    case used
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = try it.sure(.again)
    left = try it.sure(.left)
    of = try it.sure(.of)
    used = try it.sure(.used)
  }
}
public struct Standard: Codable, Hashable, Sendable {
  public var at: Date?
  public var mayWrite: [String]
  public var newer: String?
  public var readOnly: String?
  public var repo: String
  public var repos: [HeldTo]
  /// by itself, when I say so.
  public var updates: String
  public var version: String?

  enum CodingKeys: String, CodingKey {
    case at
    case mayWrite = "may_write"
    case newer
    case readOnly = "read_only"
    case repo
    case repos
    case updates
    case version
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    at = it.maybe(.at)
    mayWrite = it.some(.mayWrite)
    newer = it.maybe(.newer)
    readOnly = it.maybe(.readOnly)
    repo = try it.sure(.repo)
    repos = it.some(.repos)
    updates = try it.sure(.updates)
    version = it.maybe(.version)
  }
}
public struct Standing: Codable, Hashable, Sendable {
  public var channel: Channel?
  public var incidents: [Run]
  public var repos: [String: Int]
  public var repository: String

  enum CodingKeys: String, CodingKey {
    case channel
    case incidents
    case repos
    case repository
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    channel = it.maybe(.channel)
    incidents = it.some(.incidents)
    repos = it.some(.repos)
    repository = try it.sure(.repository)
  }
}
public struct Step: Codable, Hashable, Sendable {
  public var attempts: Int?
  public var error: String?
  public var name: String
  public var ok: Bool
  public var seconds: Double

  enum CodingKeys: String, CodingKey {
    case attempts
    case error
    case name
    case ok
    case seconds
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    attempts = it.maybe(.attempts)
    error = it.maybe(.error)
    name = try it.sure(.name)
    ok = try it.sure(.ok)
    seconds = try it.sure(.seconds)
  }
}
public struct Suite: Codable, Hashable, Sendable {
  public var name: String
  public var seconds: Double
  public var systems: [String]?
  public var tests: Int
  public var tier: Int

  enum CodingKeys: String, CodingKey {
    case name
    case seconds
    case systems
    case tests
    case tier
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    name = try it.sure(.name)
    seconds = try it.sure(.seconds)
    systems = it.maybe(.systems)
    tests = try it.sure(.tests)
    tier = try it.sure(.tier)
  }
}
public struct Sums: Codable, Hashable, Sendable {
  public var again: [String: Int]?
  public var hits: Int?
  public var misses: Int?
  public var queue: Double
  public var suites: [String: Double]?
  public var tiers: [String: Double]?

  enum CodingKeys: String, CodingKey {
    case again
    case hits
    case misses
    case queue
    case suites
    case tiers
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = it.maybe(.again)
    hits = it.maybe(.hits)
    misses = it.maybe(.misses)
    queue = try it.sure(.queue)
    suites = it.maybe(.suites)
    tiers = it.maybe(.tiers)
  }
}
public struct OneTest: Codable, Hashable, Sendable {
  public var attempts: Int
  public var command: String?
  public var file: String?
  public var id: String?
  public var line: Int?
  public var message: String?
  public var name: String
  public var output: String?
  public var seconds: Double
  /// passed, failed, flaky, quarantined, skipped, timed-out.
  public var verdict: String

  enum CodingKeys: String, CodingKey {
    case attempts
    case command
    case file
    case id
    case line
    case message
    case name
    case output
    case seconds
    case verdict
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    attempts = try it.sure(.attempts)
    command = it.maybe(.command)
    file = it.maybe(.file)
    id = it.maybe(.id)
    line = it.maybe(.line)
    message = it.maybe(.message)
    name = try it.sure(.name)
    output = it.maybe(.output)
    seconds = try it.sure(.seconds)
    verdict = try it.sure(.verdict)
  }
}
public struct TestLine: Codable, Hashable, Sendable, Identifiable {
  public var clean: Int
  public var failures: Int
  public var flakes: Int
  public var held: Held?
  public var id: String
  public var last: Date
  public var name: String
  public var repo: String
  public var runs: Int
  public var seconds: Double
  public var suite: String
  public var trail: [Mark]?

  enum CodingKeys: String, CodingKey {
    case clean
    case failures
    case flakes
    case held
    case id
    case last
    case name
    case repo
    case runs
    case seconds
    case suite
    case trail
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    clean = try it.sure(.clean)
    failures = try it.sure(.failures)
    flakes = try it.sure(.flakes)
    held = it.maybe(.held)
    id = try it.sure(.id)
    last = try it.sure(.last)
    name = try it.sure(.name)
    repo = try it.sure(.repo)
    runs = try it.sure(.runs)
    seconds = try it.sure(.seconds)
    suite = try it.sure(.suite)
    trail = it.maybe(.trail)
  }
}
public struct TestPage: Codable, Hashable, Sendable {
  public var held: Int
  public var tests: [TestLine]
  public var total: Int

  enum CodingKeys: String, CodingKey {
    case held
    case tests
    case total
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    held = try it.sure(.held)
    tests = it.some(.tests)
    total = try it.sure(.total)
  }
}
/// What a job that runs has done so far.
public struct Tests: Codable, Hashable, Sendable {
  public var began: Date
  public var broken: [Seen]
  public var doing: String
  public var ended: Bool
  public var failed: Int
  public var job: String
  public var last: [Seen]
  public var passed: Int
  public var skipped: Int
  public var steps: [Step]
  public var suite: String

  enum CodingKeys: String, CodingKey {
    case began
    case broken
    case doing
    case ended
    case failed
    case job
    case last
    case passed
    case skipped
    case steps
    case suite
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    began = try it.sure(.began)
    broken = it.some(.broken)
    doing = try it.sure(.doing)
    ended = try it.sure(.ended)
    failed = try it.sure(.failed)
    job = try it.sure(.job)
    last = it.some(.last)
    passed = try it.sure(.passed)
    skipped = try it.sure(.skipped)
    steps = it.some(.steps)
    suite = try it.sure(.suite)
  }
}
public struct Tier: Codable, Hashable, Sendable {
  public var middle: Double
  public var runs: Int
  public var slow: Double
  public var target: Double
  public var tier: Int

  enum CodingKeys: String, CodingKey {
    case middle
    case runs
    case slow
    case target
    case tier
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    middle = try it.sure(.middle)
    runs = try it.sure(.runs)
    slow = try it.sure(.slow)
    target = try it.sure(.target)
    tier = try it.sure(.tier)
  }
}
public struct TokenLine: Codable, Hashable, Sendable, Identifiable {
  public var begin: String
  public var id: String
  public var made: Date
  public var name: String
  public var seen: Date?
  public var this: Bool?

  enum CodingKeys: String, CodingKey {
    case begin
    case id
    case made
    case name
    case seen
    case this
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    begin = try it.sure(.begin)
    id = try it.sure(.id)
    made = try it.sure(.made)
    name = try it.sure(.name)
    seen = it.maybe(.seen)
    this = it.maybe(.this)
  }
}
public struct TokenMade: Codable, Hashable, Sendable, Identifiable {
  public var address: String
  public var begin: String
  public var id: String
  public var made: Date
  public var name: String
  public var seen: Date?
  public var token: String
  public var this: Bool?

  enum CodingKeys: String, CodingKey {
    case address
    case begin
    case id
    case made
    case name
    case seen
    case token
    case this
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    address = try it.sure(.address)
    begin = try it.sure(.begin)
    id = try it.sure(.id)
    made = try it.sure(.made)
    name = try it.sure(.name)
    seen = it.maybe(.seen)
    token = try it.sure(.token)
    this = it.maybe(.this)
  }
}
public struct AppTrouble: Codable, Hashable, Sendable {
  public var again: Bool
  public var link: String?
  public var since: Date?
  public var text: String
  public var title: String

  enum CodingKeys: String, CodingKey {
    case again
    case link
    case since
    case text
    case title
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    again = try it.sure(.again)
    link = it.maybe(.link)
    since = it.maybe(.since)
    text = try it.sure(.text)
    title = try it.sure(.title)
  }
}
public struct Week: Codable, Hashable, Sendable {
  public var answer: Double?
  public var cached: Double?
  public var checks: Double?
  public var failed: Int
  public var flaky: Double
  public var main: Double?
  public var minutes: Double
  public var passed: Int
  public var pulls: Int
  public var queue: Double?
  public var rounds: Double?
  public var runs: Int
  public var slow: Double?
  public var standards: Double
  public var start: Date
  public var whole: Double?

  enum CodingKeys: String, CodingKey {
    case answer
    case cached
    case checks
    case failed
    case flaky
    case main
    case minutes
    case passed
    case pulls
    case queue
    case rounds
    case runs
    case slow
    case standards
    case start
    case whole
  }
  public init(from decoder: any Decoder) throws {
    let it = try decoder.container(keyedBy: CodingKeys.self)
    answer = it.maybe(.answer)
    cached = it.maybe(.cached)
    checks = it.maybe(.checks)
    failed = try it.sure(.failed)
    flaky = try it.sure(.flaky)
    main = it.maybe(.main)
    minutes = try it.sure(.minutes)
    passed = try it.sure(.passed)
    pulls = try it.sure(.pulls)
    queue = it.maybe(.queue)
    rounds = it.maybe(.rounds)
    runs = try it.sure(.runs)
    slow = it.maybe(.slow)
    standards = try it.sure(.standards)
    start = try it.sure(.start)
    whole = it.maybe(.whole)
  }
}

extension KeyedDecodingContainer {
  /// It has to be there.
  @_disfavoredOverload
  func sure<Value: Decodable>(_ key: Key) throws -> Value { try decode(Value.self, forKey: key) }
  func sure(_ key: Key) throws -> Date {
    if let kept = try? decode(Double.self, forKey: key) {
      return Date(timeIntervalSinceReferenceDate: kept)  // (as this app writes one)
    }
    let text = try decode(String.self, forKey: key)
    if text.hasPrefix("0001-") { return .distantPast }  // never
    guard let it = Moment.read(text) else {
      throw DecodingError.dataCorruptedError(forKey: key, in: self, debugDescription: "no time")
    }
    return it
  }
  /// It may be there.
  @_disfavoredOverload
  func maybe<Value: Decodable>(_ key: Key) -> Value? {
    (try? decodeIfPresent(Value.self, forKey: key)) ?? nil
  }
  /// (asked for by its own reader: the one above would take a date for a number, and find none)
  func maybe(_ key: Key) -> Date? {
    guard contains(key) else { return nil }
    let read: (Key) throws -> Date = self.sure
    guard let it = try? read(key), it != .distantPast else { return nil }
    return it
  }
  /// As many as there are.
  func some<Value: Decodable>(_ key: Key) -> [Value] { maybe(key) ?? [] }
  func some<Value: Decodable>(_ key: Key) -> [String: Value] { maybe(key) ?? [:] }
}
