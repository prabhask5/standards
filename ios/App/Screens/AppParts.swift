import Core
import SwiftUI

/// An app's own picture, with a band on it where it is what a pull request makes of it.
struct AppIcon: View {
  let app: PhoneApp?
  let name: String
  var size = 44.0
  var pull = false
  init(app: PhoneApp?, name: String, size: Double = 44, pull: Bool = false) {
    (self.app, self.name, self.size, self.pull) = (app, name, size, pull)
  }
  var body: some View {
    ZStack {
      if let icon = app?.icon {
        Seen(icon, says: "", wide: 1, high: 1)
      } else {
        Paint.press
        Text(name.prefix(1).uppercased()).type(size * 0.5, 780).foregroundStyle(Paint.pressInk)
      }
    }
    .frame(width: size, height: size)
    .overlay(alignment: .bottom) {
      if pull { Paint.caution.frame(height: size * 0.16) }
    }
    .clipShape(.rect(cornerRadius: size * 0.235, style: .continuous))
    .dynamicTypeSize(.large)
    .accessibilityHidden(true)
  }
}

/// What is in the way, in the server's words, and where it is mended.
struct TroubleView: View {
  let trouble: AppTrouble
  @Environment(Desk.self) private var desk
  var body: some View {
    VStack(alignment: .leading, spacing: 8) {
      Text(trouble.title).type(16, 640).foregroundStyle(Paint.ink)
      Text(trouble.text).type(15, 400).foregroundStyle(Paint.soft).lineSpacing(3)
      if let link = trouble.link {
        Key(link.contains(".apple.com/") ? "Open Apple" : "Open it") { desk.safari(link) }
      } else {
        Status(
          trouble.again ? .standards : .failed,
          trouble.again ? "Tried again by itself" : "It cannot be signed")
      }
    }
    .fixedSize(horizontal: false, vertical: true)
  }
}

extension PhoneApp {
  /// How it stands on this iPhone, and the one press that is next.
  var stands: (lamp: Lamp, words: String, act: String?, isMain: Bool) {
    if let trouble, making == nil, !trouble.again {
      return (.failed, "It could not be signed", nil, false)
    }
    switch here?.state ?? "none" {
    case "asked": return (.running, "iOS is asked", nil, false)
    case "sending":
      let part = here?.share.map { " \(Int(($0 * 100).rounded()))%" } ?? ""
      return (.running, "On its way" + part, nil, false)
    case "finishing": return (.running, "iOS puts it in its place", nil, false)
    case "stuck": return (.standards, "iOS has not fetched it", "Again", false)
    case "has":
      let left = Words.days(until: here?.ends)
      if let left, left < 0 { return (.failed, "Does not open any more", "Renew", true) }
      if here?.newer == true { return (.queued, "New version", "Update", true) }
      if let left, left <= 30 {
        return (
          .queued, left == 0 ? "The last day" : "\(Words.count(left, "day")) left", "Renew", false
        )
      }
      return (.passed, "Newest", open == nil ? nil : "Open", false)
    default:
      if let making { return (.running, Words.step(making), nil, false) }
      return newest == nil
        ? (.none, "No version yet", nil, false) : (.none, "Not on this iPhone", "Install", false)
    }
  }
  var line: String {
    guard let version = newest?.version else {
      return "\(repo) · Its first version comes with the first merge that has an app in it"
    }
    switch here?.state {
    case "stuck": return "It stops without a word when storage is full, or in Low Data Mode"
    case "has" where here?.newer == true:
      return "\(repo) · \(version) is ready. This iPhone has \(here?.version ?? "an older one")"
    case "has": return "\(repo) · \(version), on this iPhone"
    default: return "\(repo) · \(version)"
    }
  }
}

/// *Install*, *Update*, *Renew*, *Open*: whatever is next for an app on this iPhone.
struct NextKey: View {
  let app: PhoneApp
  var small = true
  @Environment(Desk.self) private var desk
  var body: some View {
    let it = app.stands
    if let act = it.act {
      if act == "Open", let open = app.open {
        Key("Open", small: small) {
          if let url = URL(string: open) { UIApplication.shared.open(url) }
        }
      } else {
        InstallKey(act, it.isMain ? .main : .plain, app: app.id, small: small)
      }
    }
  }
}

/// What a pull request makes of an app, to have beside it.
struct PreviewRow: View {
  let app: PhoneApp
  let it: AppPreview
  var withName = true
  @Environment(Desk.self) private var desk
  var body: some View {
    let here = it.here?.state ?? "none"
    Row(
      withName ? "\(app.name) #\(it.pull)" : it.title,
      [
        withName ? "\(it.title) · goes beside \(app.name)" : "#\(it.pull) · goes beside \(app.name)"
      ],
      go: { desk.go(.pull(app.repo, it.pull)) },
      lead: {
        AppIcon(app: app, name: app.name, pull: true)
      },
      state: {
        if let trouble = it.trouble {
          Status(.failed, trouble.title)
        } else if let making = it.making {
          Status(.running, Words.step(making))
        } else if here == "has" {
          Status(.passed, "On this iPhone")
        } else {
          Status(it.ready ? .passed : .none, it.ready ? "Ready" : "Can be tried")
        }
      },
      end: {
        if here == "has", it.here?.newer != true, let open = it.open {
          Key("Open", small: true) {
            if let url = URL(string: open) { UIApplication.shared.open(url) }
          }
        } else if it.making == nil {
          if it.ready {
            InstallKey("Install", app: app.id, pull: it.pull, small: true)
          } else {
            Do("Try it", small: true, .tryIt(app: app.id, pull: it.pull))
          }
        }
      })
  }
}
