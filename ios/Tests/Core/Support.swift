import Foundation
import Synchronization
import Wire

@testable import Core

final class Pocket: Vault {
  private let all = Mutex<[String: Data]>([:])
  func data(for key: String) -> Data? { all.withLock { $0[key] } }
  func set(_ data: Data?, for key: String) -> Bool {
    all.withLock { $0[key] = data }
    return true
  }
}

enum Scratch {
  static func folder() -> URL {
    FileManager.default.temporaryDirectory.appendingPathComponent("standards-\(UUID())")
  }
}

/// Waits for what another task does, and gives up after ten seconds.
@MainActor func eventually(_ holds: @MainActor () async -> Bool) async -> Bool {
  for _ in 0..<1000 {
    if await holds() { return true }
    try? await Task.sleep(for: .milliseconds(10))
  }
  return false
}

struct NotSo: Error { var what = "" }

/// The app's side of an invented dashboard, with everything quicker.
@MainActor final class Hand {
  let world: World
  let board: Dashboard
  let vault: Pocket
  let folder: URL
  var news: [Dashboard.News] = []
  var forgotten = 0

  static func pace() -> Dashboard.Pace {
    var it = Dashboard.Pace()
    it.gather = .milliseconds(10)
    it.write = .milliseconds(20)
    it.settle = .seconds(2)
    it.limits.read = .seconds(3)
    it.limits.act = .milliseconds(700)
    it.live.first = .milliseconds(20)
    it.live.longest = .milliseconds(100)
    it.live.lookWithout = .milliseconds(100)
    return it
  }
  init(_ world: World = World(), vault: Pocket = Pocket(), folder: URL = Scratch.folder()) {
    self.world = world
    self.vault = vault
    self.folder = folder
    board = Dashboard(transport: world, vault: vault, folder: folder, pace: Hand.pace())
    board.onNews = { [weak self] in self?.news.append($0) }
    board.onForget = { [weak self] in self?.forgotten += 1 }
  }
  static func account() throws -> Account {
    Account(address: try Address(typed: World.address), token: World.token)
  }
  static func connected(_ scene: World.Scene = .usual) async throws -> Hand {
    let it = Hand(World(scene))
    try await it.connect()
    return it
  }
  func connect() async throws {
    try Self.account().keep(in: vault)
    await board.start()
    guard
      await eventually({
        self.board.stage == .open && self.board.isLive && self.board.instance != nil
      })
    else { throw NotSo() }
  }
  /// What is there, read and shown.
  func read<Answer>(_ ask: Ask<Answer>) async throws -> Answer {
    let page = board.page(ask)
    page.hold()
    await page.read()
    guard let it = page.value else { throw NotSo(what: "\(ask.key): \(page.wrong ?? "")") }
    return it
  }
  func count(_ asked: String) async -> Int { await world.asked.count { $0 == asked } }
}
