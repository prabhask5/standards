import Core
import SwiftUI

/// Every app, the iPhones, and whom they are shared with.
struct AppsPage: View {
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.phones)
    Page("iPhone apps", reads: page.value == nil && page.wrong == nil, again: { await page.read() })
    {
      if let it = page.value { content(it) } else { NotRead(page: page) }
    }
    .holds(page)
  }

  @ViewBuilder private func content(_ it: Phones) -> some View {
    if let trouble = it.trouble {
      Box { TroubleView(trouble: trouble).padding(16) }.padding(.bottom, 12)
    }
    if it.this == nil, !it.phones.isEmpty { Which(phones: it.phones) }
    if it.apps.isEmpty {
      Nothing(
        "No repository has an app yet",
        "An agent makes one in any repository: `standards iphone new` writes a small app that is built, tested and signed from its first merge on."
      )
    } else {
      Box {
        ForEach(it.apps) { app in
          Row(app.name, [app.line], go: { desk.go(.repo(app.repo)) }) {
            AppIcon(app: app, name: app.name)
          } state: {
            Status(app.stands.lamp, app.stands.words)
          } end: {
            NextKey(app: app)
          }
          ForEach(app.previews) { PreviewRow(app: app, it: $0) }
        }
      }
      .animation(Move.gap, value: it)
    }
    Part("Your iPhones", membership(it)) {
      Box {
        ForEach(it.phones) { phone in
          Row(phone.name, [line(phone, it)], go: { opens(phone, it) })
        }
        Row("Add an iPhone", ["Three steps, here on it"], go: { desk.go(.addPhone) })
      }
      if let days = Words.days(until: it.membership), days < 45 {
        Key("Open Apple") { desk.safari("https://developer.apple.com/account") }
          .padding(.horizontal, 14)
      }
    }
    Part("People", "\(it.used) of the \(it.most) iPhones Apple allows you this year.") {
      if !it.people.isEmpty {
        Box {
          ForEach(it.people) { person in
            Row(person.name, [Self.line(person)], go: { desk.go(.person(person.id)) }) {
              Status(person.stands.0, person.stands.1)
            }
          }
        }
      }
      Key("Share with someone", sign: "person.badge.plus") { desk.go(.share) }
        .padding(.horizontal, 14)
    }
  }

  private func membership(_ it: Phones) -> String? {
    Words.date(it.membership).map {
      "Apple’s membership ends on \($0). Without it nothing new can be signed."
    }
  }
  private func line(_ phone: Phone, _ it: Phones) -> String {
    let ios = phone.ios.map { ", iOS \($0)" } ?? ""
    switch phone.state {
    case "checking": return "Apple is checking it" + ios
    case "signing": return "Your apps are signed for it"
    case "new": return it.trouble == nil ? "Just added" + ios : "Waits for what is said above"
    default:
      return phone.id == it.this
        ? "This one" + ios
        : "Added \(Words.date(phone.added))" + ios
          + (phone.seen.map { ", last here \(Say.ago($0))" } ?? "")
    }
  }
  private static func line(_ it: Person) -> String {
    (it.state == "left" ? "" : it.apps.map(\.name).formatted(.list(type: .and)))
      + (it.phone.map { ", on \($0)" } ?? "")
  }

  private func opens(_ phone: Phone, _ it: Phones) {
    desk.asks(.sheet(.init(phone.name) { PhoneSheet(phone: phone, isThis: phone.id == it.this) }))
  }

  private struct Which: View {
    let phones: [Phone]
    @Environment(Desk.self) private var desk
    var body: some View {
      Box {
        Inset(spacing: 10) {
          Text("Which iPhone is this?").type(16, 640)
          Text("Then this page can say what is on it, and install the rest.").type(15, 400)
            .foregroundStyle(Paint.soft)
          ForEach(phones) { Do($0.name, .thisIsIt($0.id)) }
          Key("Another one") { desk.go(.addPhone) }
        }
      }
      .padding(.bottom, 12)
    }
  }
}

private struct PhoneSheet: View {
  let phone: Phone
  let isThis: Bool
  @Environment(Desk.self) private var desk
  @State private var name = ""
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      Entry(name: "Its name", hint: phone.name, text: $name).padding(.horizontal, -20)
      Text(
        "Added \(Words.date(phone.added))\(phone.ios.map { ", with iOS \($0)" } ?? ""). Taken off the list, what is on it opens until its signature ends."
      )
      .type(15, 400).foregroundStyle(Paint.soft)
      Do(
        "Save", .main, .name(phone.id, name.trimmingCharacters(in: .whitespaces)),
        off: name.trimmingCharacters(in: .whitespaces).isEmpty ? "It needs a name" : nil)
      if !isThis { Do("This is it", .thisIsIt(phone.id)) }
      Do("Remove", .danger, .takeOff(phone.id))
    }
    .onAppear { name = phone.name }
  }
}

extension Person {
  var stands: (Lamp, String) {
    switch state {
    case "waiting": return (.none, "Has not opened the link")
    case "ended": return (.none, "The link has ended")
    case "left": return (.none, "Took the iPhone off")
    case "checking": return (.running, "Apple is checking the iPhone")
    case "asks": return (.due, "Has a new iPhone")
    default: break
    }
    if apps.contains(where: { $0.state == "over" }) {
      return (.failed, "An app has stopped opening")
    }
    if apps.contains(where: { $0.state == "old" }) { return (.due, "An update is waiting") }
    if apps.contains(where: { $0.state == "signing" }) { return (.running, "Is being signed") }
    if apps.allSatisfy({ $0.state == "none" }) { return (.none, "Nothing installed yet") }
    return (.passed, "Has the newest")
  }
}

/// Somebody else gets an app.
struct SharePage: View {
  @Environment(Desk.self) private var desk
  @State private var name = ""
  @State private var note = ""
  @State private var chosen: Set<String> = []
  var body: some View {
    let page = desk.dash.page(.phones)
    let who = name.trimmingCharacters(in: .whitespaces)
    Page("Share with someone") {
      Entry(name: "Name", hint: "Sam", text: $name)
      Text("Apps").type(14, 620).foregroundStyle(Paint.soft).padding(.horizontal, 20)
        .padding(.bottom, 7)
      if let it = page.value {
        Box {
          ForEach(it.apps.filter { $0.newest != nil }) { app in
            Row(app.name, [app.newest?.version ?? ""]) {
              AppIcon(app: app, name: app.name)
            } state: {
            } end: {
              Turn(app.name, chosen.contains(app.id)) { on in
                if on { chosen.insert(app.id) } else { chosen.remove(app.id) }
              }
            }
          }
        }
      } else {
        NotRead(page: page, rows: 2)
      }
      Entry(name: "A note, if you like", hint: "It stands on their page", text: $note, lines: 3)
        .padding(.top, 16)
      Do(
        "Make the link", .main, .share(name: who, note: note, apps: chosen.sorted()),
        off: who.isEmpty ? "Say who it is for" : chosen.isEmpty ? "Choose an app" : nil, quiet: true
      ) { person in
        Feel.play(.success, .bell)
        desk.back()
        desk.go(.person(person.id))
      }
      .padding(.horizontal, 14)
      Foot(
        "\(who.isEmpty ? "They get" : "\(who) gets") the app without any of your data. What GitHub says of its repository and what is new in it are on their page."
      )
      .padding(.top, 12)
    }
    .holds(page)
  }
}

/// One of the people: the link, the apps, and whether a new iPhone is theirs.
struct PersonPage: View {
  let id: String
  @Environment(Desk.self) private var desk
  var body: some View {
    let page = desk.dash.page(.phones)
    let person = page.value?.people.first { $0.id == id }
    if page.value != nil, person == nil {
      Gone("Nobody is here any more", "Whoever it was is off the list.")
    } else {
      Page(
        person?.name ?? "", sub: person.map { Text(sub($0)) },
        reads: person == nil && page.wrong == nil, more: person.map(more) ?? [],
        again: { await page.read() }
      ) {
        if let person, let all = page.value { content(person, all) } else { NotRead(page: page) }
      }
      .holds(page)
    }
  }

  private func more(_ it: Person) -> [PageChoice] {
    guard it.state != "left" else { return [] }
    return [
      PageChoice("Change name and note", "pencil") {
        desk.asks(.sheet(.init(it.name) { PersonSheet(person: it) }))
      }
    ]
  }
  private func sub(_ it: Person) -> String {
    switch it.state {
    case "waiting": "Has not opened the link yet"
    case "ended": "Did not open the link within a week"
    case "left": "Took the iPhone off"
    case "checking": "\(it.phone ?? "The iPhone"), Apple is checking it"
    default: "\(it.phone ?? "An iPhone")\(it.since.map { ", added \(Words.date($0))" } ?? "")"
    }
  }

  @ViewBuilder private func content(_ it: Person, _ all: Phones) -> some View {
    if it.state == "asks", let new = it.newId {
      Deck {
        Stand(
          .due, "\(it.name) has a new iPhone",
          "\(it.new ?? "Another iPhone") opened the link. Allowed, the apps move there, and \(it.phone.map { "the \($0)" } ?? "the one before") opens them no longer."
        )
        Keys {
          Do("Allow", .main, .allow(it.id, phone: new, true))
          Do("Refuse", .allow(it.id, phone: new, false))
        }
      }
      .padding(.bottom, 6)
    }
    switch it.state {
    case "ended": Do("Make a new link", .main, .newLink(it.id)).padding(.horizontal, 14)
    case "left": EmptyView()
    default: link(it)
    }
    if it.state != "left" {
      Part("Apps") {
        Box {
          ForEach(all.apps.filter { $0.newest != nil }) { app in
            let theirs = it.apps.first { $0.id == app.id }
            Row(app.name, [theirs.map { line($0, it) } ?? "Not shared"]) {
              AppIcon(app: app, name: app.name)
            } state: {
            } end: {
              let isLast = theirs != nil && it.apps.count == 1
              let deed = Deed.person(
                it.id,
                apps: theirs == nil
                  ? it.apps.map(\.id) + [app.id] : it.apps.map(\.id).filter { $0 != app.id })
              Turn(
                app.name, theirs != nil, works: desk.dash.shows(deed.key),
                off: isLast ? "The last one: stop sharing instead" : desk.far
              ) { _ in desk.press(deed) }
            }
          }
        }
      }
    }
    Group {
      if it.state == "left" || it.state == "ended" {
        Do("Remove from the list", .danger, .stopSharing(it)) { _ in desk.back() }
      } else {
        Do(
          "Stop sharing", .danger, .stopSharing(it),
          sure: Sure(
            "Stop sharing with \(it.name)?",
            "\(it.apps.count == 1 ? "\(it.apps[0].name) closes" : "The apps close") the next time \(it.name) opens \(it.apps.count == 1 ? "it" : "them") online. There are no more updates.",
            "Stop sharing")
        ) { _ in desk.back() }
      }
    }
    .padding(.horizontal, 14).padding(.top, 20)
  }

  private func link(_ it: Person) -> some View {
    Part(
      "\(it.name)’s link",
      it.state == "waiting"
        ? "It works on one iPhone, the first to open it\(it.until.map { ", until \(Words.date($0))" } ?? "")."
        : "Always the same one. It opens \(it.name)’s apps on the iPhone only."
    ) {
      Copied(it.link, "Copy the link").padding(.horizontal, 14)
      if let url = URL(string: it.link) {
        ShareLink(item: url) {
          Label("Send the link", systemImage: "square.and.arrow.up").type(16, 680)
            .foregroundStyle(Paint.pressInk).frame(maxWidth: .infinity, minHeight: 48)
        }
        .glassEffect(.regular.tint(Paint.press.opacity(0.93)).interactive(), in: .capsule)
        .padding(.horizontal, 14)
      }
    }
  }
  private func line(_ app: PersonApp, _ it: Person) -> String {
    let has = app.version ?? ""
    switch app.state {
    case "signing": return "Is being signed for this iPhone"
    case "taken": return "\(has), on its way"
    case "has": return has + (app.seen.map { ", opened \(Say.ago($0))" } ?? "")
    case "old": return "\(has), has not updated to \(app.newest ?? "the newest")"
    case "over": return "\(has), stopped opening" + (Words.date(app.ends).map { " on \($0)" } ?? "")
    default: return it.state == "waiting" ? app.newest ?? "" : "Not installed"
    }
  }
}

private struct PersonSheet: View {
  let person: Person
  @Environment(Desk.self) private var desk
  @State private var name = ""
  @State private var note = ""
  var body: some View {
    VStack(spacing: 0) {
      Group {
        Entry(name: "Name", hint: person.name, text: $name)
        Entry(name: "A note on their page", hint: "", text: $note, lines: 3)
      }
      .padding(.horizontal, -20)
      VStack(spacing: 10) {
        Do(
          "Save", .main, .person(person.id, name: name, note: note),
          off: name.trimmingCharacters(in: .whitespaces).isEmpty ? "Say who it is for" : nil
        ) { _ in desk.closes() }
        Key("Stay") { desk.closes() }
      }
    }
    .onAppear { (name, note) = (person.name, person.note ?? "") }
  }
}

/// This iPhone, or another, in three steps.
struct AddPhonePage: View {
  @Environment(Desk.self) private var desk
  @State private var began: Date?
  @State private var until: Date?
  var body: some View {
    let page = desk.dash.page(.phones)
    let new = began.flatMap { began in
      page.value?.phones.first { $0.added > began.addingTimeInterval(-5) }
    }
    let step = began == nil ? 0 : new == nil ? 1 : new?.state == "ready" ? 3 : 2
    Page("Add an iPhone") {
      if step == 3, let new {
        Box {
          Inset(spacing: 12) {
            Text("\(new.name) is ready").type(16, 640)
            Text("What it can have is one press away.").type(15, 400).foregroundStyle(Paint.soft)
            Key("Show them", .main) { desk.turn(to: .apps) }
          }
        }
      } else {
        Do(step == 0 ? "Begin" : "Once more", .main, .addPhone, quiet: true) { it in
          began = .now
          until = it.until
          desk.safari(it.profile)
        }
        .padding(.horizontal, 14)
      }
      Box {
        row(
          0, step, "Allow the profile", "iOS asks whether to download it. Press Allow, then Close.")
        row(
          1, step, "Install it",
          "In Settings, at the top: Profile Downloaded. Press Install. It tells the iPhone’s number, and takes itself away again."
        )
        row(
          2, step, "The apps are signed for it",
          new?.state == "checking"
            ? "Apple looks at a new iPhone first. That can take a day, and nothing is to do meanwhile."
            : "Apple is told, and each app is signed again. Nothing is to do.")
      }
      .padding(.top, 14)
      if step < 3 {
        Foot("Cut off in the middle? Open this page again: it goes on by itself.").padding(.top, 10)
      }
    }
    .holds(page)
  }
  private func row(_ i: Int, _ step: Int, _ title: String, _ line: String) -> some View {
    // (the first two are one wait: iOS says nothing of either)
    Row("\(i + 1). \(title)", [line]) {
      if i < step, step != 1 {
        Status(.passed, "Done")
      } else if step == 1, i < 2 {
        Status(.running, "Waiting")
      } else if i == step {
        Status(.running, "Goes on by itself")
      }
    }
  }
}
