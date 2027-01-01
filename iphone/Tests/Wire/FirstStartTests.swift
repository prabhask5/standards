import Foundation
import Testing

@testable import Wire

@Suite struct FirstStartTests {
  private let folder = FileManager.default.temporaryDirectory.appending(path: "wire-\(UUID())")

  @Test func whatIsLeftOfADeletedAppGoesOnce() {
    defer { try? FileManager.default.removeItem(at: folder) }
    var gone = 0
    for _ in 1...3 { FirstStart.only(unless: folder.appending(path: "known")) { gone += 1 } }
    #expect(gone == 1)
  }

  /// A sign-in is never taken for one of a deleted app because something could not be read.
  @Test func whatCannotBeToldDeletesNothing() throws {
    defer { try? FileManager.default.removeItem(at: folder) }
    // (a file where the folder would be: nothing in it can be read or made)
    try Data().write(to: folder)
    var gone = 0
    FirstStart.only(unless: folder.appending(path: "known")) { gone += 1 }
    #expect(gone == 0)
  }
}
