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
    var asked = 0
    var gone = 0
    let known = folder.appending(path: "known")
    FirstStart.only(
      unless: known,
      wasHere: {
        asked += 1
        return false
      }, { gone += 1 })
    #expect(asked == 0 && gone == 0)
  }

  /// An update of an app from before the file keeps its sign-in, at that start and at every later one.
  @Test func anAppThatWasHereBeforeTheFileKeepsWhatItHas() {
    defer { try? FileManager.default.removeItem(at: folder) }
    let known = folder.appending(path: "known")
    var gone = 0
    FirstStart.only(unless: known, wasHere: { true }, { gone += 1 })
    #expect(FileManager.default.fileExists(atPath: known.path))
    FirstStart.only(unless: known, wasHere: { false }, { gone += 1 })
    #expect(gone == 0)
  }

  /// Before the first unlock nothing is settled: the next start asks again.
  @Test func whatCannotBeToldYetIsAskedAgain() {
    defer { try? FileManager.default.removeItem(at: folder) }
    let known = folder.appending(path: "known")
    var gone = 0
    FirstStart.only(unless: known, wasHere: { nil }, { gone += 1 })
    #expect(gone == 0 && !FileManager.default.fileExists(atPath: known.path))
    FirstStart.only(unless: known, wasHere: { false }, { gone += 1 })
    #expect(gone == 1)
  }

  /// The file is missing and cannot be made: deleting would come again at every start.
  @Test func withoutItsFileNothingIsDeleted() {
    var gone = 0
    FirstStart.only(unless: URL(filePath: "/proc/none/known")) { gone += 1 }
    #expect(gone == 0)
  }
}
