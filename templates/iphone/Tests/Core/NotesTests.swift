import Foundation
import Testing

@testable import Core

@Suite struct NotesTests {
  @Test func theNewestIsFirstAndEmptyOnesAreNotKept() {
    let notes = Notes()
    #expect(notes.add("one"))
    #expect(notes.add("  two\n"))
    #expect(!notes.add(" \n "))
    #expect(notes.all.map(\.text) == ["two", "one"])
  }

  @Test func whatIsWrittenIsThereTheNextTime() {
    let file = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID()).json")
    defer { try? FileManager.default.removeItem(at: file) }
    let notes = Notes(at: file)
    #expect(notes.all.isEmpty)
    #expect(notes.add("kept"))
    #expect(notes.add("removed"))
    notes.remove(at: [0])
    #expect(Notes(at: file).all.map(\.text) == ["kept"])
  }
}
