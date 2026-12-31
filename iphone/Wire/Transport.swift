import Foundation
import Synchronization

#if canImport(FoundationNetworking)
  import FoundationNetworking
#endif

/// What came back, with the names of its headers in small letters.
public struct Reply: Sendable {
  public let status: Int
  public let headers: [String: String]
  public let body: Data

  public init(status: Int, headers: [String: String] = [:], body: Data = Data()) {
    self.status = status
    self.headers = Dictionary(
      headers.map { ($0.key.lowercased(), $0.value) }, uniquingKeysWith: { $1 })
    self.body = body
  }
}

/// Pieces of an answer that goes on, after its head.
public struct Pouring: Sendable {
  public let head: Reply
  public let pieces: AsyncThrowingStream<Data, any Error>

  public init(head: Reply, pieces: AsyncThrowingStream<Data, any Error>) {
    self.head = head
    self.pieces = pieces
  }
}

/// The one way out of the app, so that a test can stand in for the network.
public protocol Transport: Sendable {
  func answer(_ request: URLRequest) async throws -> Reply
  /// Comes back with the head; the pieces come as the server sends them.
  func pour(_ request: URLRequest) async throws -> Pouring
}

/// URLSession, without a cache, cookies or a shared credential, and following no redirect: a token goes to the
/// address the owner gave and nowhere else.
public final class Network: NSObject, Transport, URLSessionDataDelegate {
  private struct Open {
    var head: CheckedContinuation<Pouring, any Error>?
    var pieces: AsyncThrowingStream<Data, any Error>.Continuation?
  }
  private let tasks = Mutex<[Int: Open]>([:])
  private let session = Mutex<URLSession?>(nil)

  private var one: URLSession {
    session.withLock { had in
      if let had { return had }
      let how = URLSessionConfiguration.ephemeral
      how.urlCache = nil
      how.httpCookieStorage = nil
      how.httpShouldSetCookies = false
      how.urlCredentialStorage = nil
      how.requestCachePolicy = .reloadIgnoringLocalCacheData
      how.timeoutIntervalForRequest = 120  // the shorter limits are Connection's and Live's
      how.httpMaximumConnectionsPerHost = 6
      let made = URLSession(configuration: how, delegate: self, delegateQueue: nil)
      had = made
      return made
    }
  }

  public func answer(_ request: URLRequest) async throws -> Reply {
    let pouring = try await pour(request)
    var body = Data()
    for try await piece in pouring.pieces { body.append(piece) }
    try Task.checkCancellation()  // (a stream that is called off ends as one that is complete does)
    return Reply(status: pouring.head.status, headers: pouring.head.headers, body: body)
  }

  public func pour(_ request: URLRequest) async throws -> Pouring {
    try Task.checkCancellation()
    let task = one.dataTask(with: request)
    return try await withTaskCancellationHandler {
      try await withCheckedThrowingContinuation { head in
        tasks.withLock { $0[task.taskIdentifier] = Open(head: head) }
        // Called off a moment ago, it may have ended before anybody was there to be told.
        if Task.isCancelled {
          tasks.withLock { $0.removeValue(forKey: task.taskIdentifier) }?.head?
            .resume(throwing: CancellationError())
        }
        task.resume()
      }
    } onCancel: {
      task.cancel()
    }
  }

  // MARK: URLSessionDataDelegate

  public func urlSession(
    _ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
    completionHandler: @escaping @Sendable (URLRequest?) -> Void
  ) { completionHandler(nil) }

  public func urlSession(
    _ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
    completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void
  ) {
    let (pieces, tap) = AsyncThrowingStream<Data, any Error>.makeStream()
    tap.onTermination = { [weak dataTask] why in
      if case .cancelled = why { dataTask?.cancel() }
    }
    let head = tasks.withLock { all -> CheckedContinuation<Pouring, any Error>? in
      let waits = all[dataTask.taskIdentifier]?.head
      all[dataTask.taskIdentifier] = Open(head: nil, pieces: tap)
      return waits
    }
    let http = response as? HTTPURLResponse
    var headers: [String: String] = [:]
    for (name, value) in http?.allHeaderFields ?? [:] { headers["\(name)"] = "\(value)" }
    head?.resume(
      returning: Pouring(
        head: Reply(status: http?.statusCode ?? 0, headers: headers), pieces: pieces))
    completionHandler(.allow)
  }

  public func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data)
  {
    let tap = tasks.withLock { $0[dataTask.taskIdentifier]?.pieces }
    tap?.yield(data)
  }

  public func urlSession(
    _ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?
  ) {
    let was = tasks.withLock { $0.removeValue(forKey: task.taskIdentifier) }
    was?.head?.resume(throwing: error ?? URLError(.badServerResponse))
    was?.pieces?.finish(throwing: error)
  }
}
