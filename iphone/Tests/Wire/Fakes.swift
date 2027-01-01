import Foundation
import Synchronization

@testable import Wire

#if canImport(FoundationNetworking)
  import FoundationNetworking
#endif

/// A server in memory: says what each request gets, and keeps what was asked.
final class FakeServer: Transport {
  enum Does: Sendable {
    case says(Reply)
    case fails(URLError.Code)
    case never
    /// A stream: these pieces at once; then it ends, or stays open.
    case pours([String], stays: Bool)
  }
  private struct State {
    var asked: [URLRequest] = []
    var taps: [AsyncThrowingStream<Data, any Error>.Continuation] = []
  }
  private let state = Mutex(State())
  private let does: @Sendable (_ request: URLRequest, _ time: Int) -> Does

  init(_ does: @escaping @Sendable (_ request: URLRequest, _ time: Int) -> Does) {
    self.does = does
  }

  var asked: [URLRequest] { state.withLock { $0.asked } }
  func pour(more text: String) {
    for tap in state.withLock({ $0.taps }) { tap.yield(Data(text.utf8)) }
  }

  private func next(_ request: URLRequest) -> Does {
    let time = state.withLock {
      $0.asked.append(request)
      return $0.asked.count
    }
    return does(request, time)
  }

  func answer(_ request: URLRequest) async throws -> Reply {
    switch next(request) {
    case .says(let reply): return reply
    case .fails(let code): throw URLError(code)
    case .never:
      try await Task.sleep(for: .seconds(3600))
      throw CancellationError()
    case .pours: throw URLError(.badServerResponse)
    }
  }

  func pour(_ request: URLRequest) async throws -> Pouring {
    let (stream, tap) = AsyncThrowingStream<Data, any Error>.makeStream()
    switch next(request) {
    case .says(let reply):
      tap.yield(reply.body)
      tap.finish()
      return Pouring(head: Reply(status: reply.status, headers: reply.headers), pieces: stream)
    case .fails(let code): throw URLError(code)
    case .never:
      try await Task.sleep(for: .seconds(3600))
      throw CancellationError()
    case .pours(let pieces, let stays):
      for piece in pieces { tap.yield(Data(piece.utf8)) }
      if stays { state.withLock { $0.taps.append(tap) } } else { tap.finish() }
      return Pouring(
        head: Reply(status: 200, headers: ["Content-Type": "text/event-stream; charset=utf-8"]),
        pieces: stream)
    }
  }
}

func reply(_ status: Int, _ json: String = "", _ headers: [String: String] = [:]) -> Reply {
  Reply(
    status: status, headers: ["Content-Type": "application/json"].merging(headers) { $1 },
    body: Data(json.utf8))
}

func connection(_ server: FakeServer, read: Duration = .seconds(30), act: Duration = .seconds(90))
  throws -> Connection
{
  var limits = Connection.Limits()
  limits.read = read
  limits.act = act
  return Connection(
    address: try Address(typed: "app.example.com"), token: "fd_1", transport: server, limits: limits
  )
}

/// Waits for something another task does, and gives up after ten seconds.
func eventually(
  isolation: isolated (any Actor)? = #isolation, _ holds: () async -> Bool
) async -> Bool {
  for _ in 0..<1000 {
    if await holds() { return true }
    try? await Task.sleep(for: .milliseconds(10))
  }
  return false
}

/// Everything the tests write is in one folder, which goes with the program.
enum Scratch {
  private static let whole: URL = {
    let at = FileManager.default.temporaryDirectory.appendingPathComponent("wire-\(UUID())")
    atexit { try? FileManager.default.removeItem(at: Scratch.whole) }
    return at
  }()
  @TaskLocal static var at: URL?
  static var folder: URL { (at ?? whole).appendingPathComponent(UUID().uuidString) }
}
func folder() -> URL { Scratch.folder }

final class MemoryVault: Vault {
  private let all = Mutex<[String: Data]>([:])
  func data(for key: String) -> Data? { all.withLock { $0[key] } }
  func set(_ data: Data?, for key: String) -> Bool {
    all.withLock { $0[key] = data }
    return true
  }
}
