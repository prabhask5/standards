import Core
import Foundation
import Standards
import SwiftUI
import Testing
import Wire

@testable import App

@MainActor @Suite struct FrameTests {
  @Test(arguments: [
    ("/", Where.home), ("/pulls/alex/harbor/41", .pull("alex/harbor", 41)),
    ("/runs/alex/atlas/7698", .run("alex/atlas", 7698)), ("/repos/alex/atlas", .repo("alex/atlas")),
    ("/machines/alex/atlas/88?command=3", .machine("alex/atlas", 88, command: 3)),
    ("/tests/alex/atlas?test=e2e%3A%3Amap%20%3E%20zooms", .test("alex/atlas", "e2e::map > zooms")),
    ("/settings/devices", .setting(.devices)), ("/machines/mac", .mac), ("/apps/add", .addPhone),
    ("/apps/people/FAKE1", .person("FAKE1")), ("/nowhere/at/all", .missing("/nowhere/at/all")),
  ])
  func aPathOpensItsPage(path: String, place: Where) {
    #expect(Where(path: path) == place)
    if case .missing = place {} else { #expect(Where(path: place.path) == place) }
  }

  @Test func aPageGoesOverTheOneBeforeAndEachPlaceHasItsOwnWayBack() {
    let desk = Stand2.desk()
    desk.go(.pull("alex/harbor", 41))
    #expect(desk.leaves.map(\.place) == [.home, .pull("alex/harbor", 41)])
    desk.turn(to: .runs)
    #expect(desk.leaves.map(\.place) == [.runs])
    desk.turn(to: .home)
    #expect(desk.leaves.count == 2)
    desk.back()
    #expect(desk.top.place == .home)
  }

  @Test func whatIsOpenedFromOutsideLeadsBackToWhereItBelongs() {
    let desk = Stand2.desk()
    desk.open(path: "/runs/alex/atlas/7698")
    desk.back()
    #expect(desk.top.place == .runs)
  }

  @Test func aSheetWhosePasscodeIsOnItsWayIsNotCalledOff() async {
    let desk = Stand2.desk()
    var asked = 0
    var goesOn: CheckedContinuation<Void, Never>?
    desk.prove { _, ends in
      asked += 1
      await withCheckedContinuation { goesOn = $0 }
      ends()
      return nil
    }
    guard case .keypad(let ask) = desk.over else { return #expect(Bool(false)) }
    let looking = Task { await ask.look("123456") }
    while goesOn == nil { await Task.yield() }
    desk.closes()
    #expect(desk.over != nil)
    // a second one is not sent beside it
    await ask.look("123456")
    #expect(asked == 1)
    goesOn?.resume()
    await looking.value
    #expect(desk.over == nil)
  }

  @Test func aSheetThatWasCalledOffSendsNothing() async {
    let desk = Stand2.desk()
    var asked = 0
    desk.prove { _, _ in
      asked += 1
      return nil
    }
    guard case .keypad(let ask) = desk.over else { return #expect(Bool(false)) }
    desk.closes()
    await ask.look("123456")
    #expect(asked == 0)
  }

  @Test func everyStepIsThere() {
    let ids = Standards.steps.map(\.id)
    #expect(Set(ids).count == ids.count)
    #expect(Demo.missing(ids).isEmpty)
  }

  @Test func codeIsColoured() {
    let words = Patch.coloured("let n = \"a\" // b", hash: false)
    #expect(String(words.characters) == "let n = \"a\" // b")
    #expect(words.runs.count > 3)
  }
}

@MainActor enum Stand2 {
  static func desk() -> Desk {
    let choices = Choices(in: nil)
    let dash = Dashboard(
      transport: World(), vault: Nowhere(),
      folder: URL.temporaryDirectory.appending(path: UUID().uuidString))
    return Desk(
      dash, lock: Lock(in: Nowhere(), key: "test", rounds: 10), choices: choices,
      ringer: Ringer(choices))
  }
}
nonisolated struct Nowhere: Vault {
  func data(for key: String) -> Data? { nil }
  func set(_ data: Data?, for key: String) -> Bool { true }
}

/// The example of RFC 8291, section 5.
@Suite struct SealedTests {
  private let key = Data(url64: "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94")!
  private let auth = Data(url64: "BTBZMqHH6r4Tts7J_aSIgg")!
  private let sealed = Data(
    url64:
      "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
  )!

  @Test func whatIsSealedForThisPhoneOpens() throws {
    let text = try Sealed.open(sealed, key: key, auth: auth)
    #expect(String(decoding: text, as: UTF8.self) == "When I grow up, I want to be a watermelon")
  }
  @Test func whatIsNotOpensNothing() {
    var other = sealed
    other[other.count - 1] ^= 1
    #expect(throws: (any Error).self) { try Sealed.open(other, key: key, auth: auth) }
    #expect(throws: (any Error).self) { try Sealed.open(Data(), key: key, auth: auth) }
  }
}

/// iOS asks for a colour on whatever thread it draws on. One that only the main thread may answer ends the app.
@Suite struct InkTests {
  @Test func anInkIsReadOnAnyThread() async {
    let seen = await Task.detached {
      [UIUserInterfaceStyle.light, .dark].map { style in
        [Paint.ground, Paint.ink, Paint.link].map { ink in
          UIColor(ink).resolvedColor(with: UITraitCollection(userInterfaceStyle: style)).cgColor
        }
      }
    }.value
    #expect(seen[0] != seen[1])
  }
}

@MainActor @Suite struct LockTests {
  private final class Pocket: Vault, @unchecked Sendable {
    var all: [String: Data] = [:]
    func data(for key: String) -> Data? { all[key] }
    func set(_ data: Data?, for key: String) -> Bool {
      all[key] = data
      return true
    }
  }

  @Test func theRightOneOpensAndTheFifthWrongOneRests() async {
    let pocket = Pocket()
    let lock = Lock(in: pocket, key: "test", rounds: 10)
    #expect(!lock.isOn)
    #expect(await lock.choose("123456"))
    lock.close()
    #expect(lock.isLocked)
    for _ in 0..<4 { #expect(await lock.enter("000000") == .wrong) }
    #expect(await lock.enter("000000") == .rests)
    #expect(await lock.enter("123456") == .rests)
    // it is kept through another start of the app
    #expect(Lock(in: pocket, key: "test", rounds: 10).rests != nil)
  }
  @Test func thePasscodeItselfIsNowhere() async {
    let pocket = Pocket()
    _ = await Lock(in: pocket, key: "test", rounds: 10).choose("824651")
    #expect(!pocket.all.values.contains { String(decoding: $0, as: UTF8.self).contains("824651") })
  }
}
