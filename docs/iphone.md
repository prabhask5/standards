# An iPhone app in your repository

A folder `ios/` and one section in `tests/ci.toml` are all of it. standards makes the Xcode project, builds and tests on GitHub's Macs, photographs every screen for the pull request, signs, and puts the app on your iPhone from your dashboard, without the App Store, TestFlight or a Mac of yours. There is no list of apps anywhere: any repository can have one.

```
standards iphone new        # a small app that already works, in ios/, and its section in tests/ci.toml
standards suites            # what it is tested with
```

It asks for a name and a colour for the icon; `--name`, `--id`, `--colour` and `--with widgets,share,notifications` answer beforehand.

**Once, for all apps**, whoever owns standards runs `standards iphone setup`. It asks for Apple's key (a membership in the Apple Developer Program, 99 dollars a year) and the day that renews. Without it everything works but signing: apps are built, tested and photographed.

## From a merge to your iPhone

- **A merge that changes the app is its next version**, `1.N.0`, once `main` is green, and a push says that it is ready. You install it from *iPhone apps* on [your dashboard](dashboard.md), two presses after the push; what is in the app stays. On a computer, *Send to my iPhone* sends it there.
- **A pull request can be tried** from its page on the dashboard or from the app's: "Notes #41" goes beside Notes, with a band on its icon, at the first of its [steps](#the-steps), and with nothing of yours in it.
- **An earlier version comes out again** as the next `1.N.P`, from the list of its versions on the dashboard.
- **A signature lasts a year.** 45 days before its end the same version is signed again; from 30 days before, pushes say that it can be installed.

## Sharing an app

You choose who gets which of your apps, and nobody else can install them. On the dashboard: *iPhone apps → Share your apps*. On a computer, with an API token of the dashboard in `STANDARDS_TOKEN` ([where it goes](#the-app-from-a-checkout)):

```
standards iphone share Sam --apps notes,lamp    # prints the link to give to Sam; --note "…" stands on Sam's page
standards iphone share Sam --apps fern          # one more app; the link stays
standards iphone people                         # who has what, and how many iPhones of the year are used
standards iphone link Sam                       # the link again
standards iphone unshare Sam --apps lamp        # one app; without --apps all of it
```

- **One link for everything.** It adds their iPhone, installs, updates and renews, for each app by itself: they take the ones they want. It never changes. Lost? Copy it again from their page on the dashboard.
- **One iPhone.** The first that opens the link is theirs. On another one the link asks whether it is their new iPhone, and that waits until you allow it. A link that nobody opened ends after seven days.
- **Only what you share is signed for them**, and only your own iPhones get previews.
- **Stop sharing** and the app closes the next time they open it online, and its page opens nothing. What they have offline until then goes on; its signature ends within a year at the latest. Of two people with the same model of iPhone, standards may not know which one an app is on until they opened their page and the app in the same place, or pressed Install in it; until then theirs hears of nothing new, but does not close.
- **Apple takes 100 iPhones a year**, yours included. One that is gone counts until Apple's year is over, so the dashboard shows how many are used. A new one can take Apple up to a few days.
- **What you see of them**: the version they have and when they last opened it. Nothing of what is in it.
- **What they see**: your first name, each app's name and icon, its repository's description and what is new in it, which are the titles of its pull requests. Of a private repository too. Inside the app's file, whoever knows where to look finds the numbers Apple has for the iPhones that version was signed for: that is how Apple does it for every app outside the App Store. They open nothing.
- **What a shared app shows first is the app's own**: where it asks for a server of theirs, or, without one, the app itself. Its [steps](#the-steps) are not in it. It never holds an address, a key or data of yours: whoever has the app can read all that is in it.

The page they get can be tried in every state at `/get/demo` of your dashboard.

## The folder

```
ios/
  App/             the app: SwiftUI, screens, pictures
    Demo/          steps.json, every screen and state on invented data, and what shows them: never in what you install
    Icon.icon      its icon, as Icon Composer saves it
  Core/            what has no screen: data, sync, rules. Built on Linux too, in seconds
  Shared/          what the app and its widgets both show: colours, fonts, a Live Activity, an intent
  Widgets/         widgets, controls and Live Activities
  Share/           "Share to …"
  Notifications/   changes a push before it is shown
  Tests/
    Core/          Swift Testing, on Linux
    App/           in the simulator, with `@testable import App`
    Screens/       XCTest: a finger walks through the demo
```

Only `App/` has to be there. A part exists when its folder has a Swift file. No `.xcodeproj`, no Info.plist, no entitlements and no signing settings are committed; one that is there is refused.

- **Swift 6** with strict concurrency, warnings are errors. In `App`, `Widgets`, `Share` and `Notifications` everything is on the main actor unless it says otherwise; in `Core` and in the tests nothing is, so a test that touches the app says `@MainActor`. A class that iOS calls from elsewhere, as it does a notification service, begins with `nonisolated`.
- **iPhone only, iOS 27 or newer.**
- `Core` is a module: `import Core`, and what the app uses of it is `public`. It has no SwiftUI and no UIKit.
- `Shared` is no module: the app and each of its parts build it, so what is in it is written once and imported nowhere. Files other than Swift (a font) are in each of them too. What iOS reads from elsewhere, as it does the attributes of a Live Activity, begins with `nonisolated`.
- **Shaders** are `.metal` files in `App/`.
- `Share/` has a class `Share`, `Notifications/` a class `Notifications`: iOS starts them by that name.
- **The format** is `swift format`'s own, or your `ios/.swift-format`.

## Seeing it without a Mac

```
standards iphone open                                       # the app of this checkout, on a simulated iPhone
standards iphone open empty --picture .qa/pictures/empty.png   # at a step of its demo, and a picture of it
```

On a Mac with Xcode it opens there. Anywhere else a [machine](machines.md) of GitHub's is started, a Mac that stays while it is used, and `standards machine run --mac -- 'axe tap --label Add --udid $SIMULATOR_UDID'` taps in it.

## The app from a checkout

```
standards iphone apps          # its versions, what is being signed, which iPhones have it, what is in the way
standards iphone try 12        # sign what pull request 12 makes of it, to install beside the real app
standards iphone send          # ring your iPhones: a press there installs it. With 12: what that pull request makes
standards iphone back 1.4.0    # an earlier version comes out again, as the next one
```

The dashboard does what its buttons do. Nobody signs in for it: whoever may write to the repository shows that with a name pushed there, which the dashboard takes away again. A merge or a release cannot be asked for this way, and `back` needs an API token of the dashboard in `STANDARDS_TOKEN`: it lasts. The token goes to the dashboard `standards setup` wrote down on that computer, or to the one in `STANDARDS_DASHBOARD`, never to one that only a checkout names, and not over GitHub.

## `[iphone]` in `tests/ci.toml`

```toml
[iphone]
name = "Notes"
launch = { day = "#f4efe6", night = "#2b2516" }   # the first frame

[iphone.asks]                       # what iOS asks the owner, in the app's words
location = "Each note keeps the place you wrote it."

[iphone.packages]                   # Swift packages, each at one version
GRDB = "https://github.com/groue/GRDB.swift 7.8.0"
```

| Key | What | If it is not there |
|---|---|---|
| `name` | What stands under the icon, at most 30 characters | Refused |
| `id` | The end of its name at Apple and of its address on the dashboard, `/apps/notes`. **Can never change**: another one is another app, without the data | The repository's name |
| `icon` | The icon | `ios/App/Icon.icon` |
| `launch` | What iOS fills the screen with from the tap until the app draws: the colour its opening begins on, `day` and `night`, both as `"#rrggbb"`. An app that is always dark gives the same one twice. iOS chooses by the iPhone's own light or dark, not by a setting of the app's | White by day, black by night |
| `asks` | Why iOS should allow `location`, `microphone`, `camera`, `photos`, `face-id`, `speech`, `calendar`, `contacts`, `health`, `home`, `motion`, `bluetooth`, `local-network`, `siri`, `nfc` | Never asked. `iphone-lint` finds what uses one without a reason: iOS would end the app |
| `background` | What goes on with the screen locked: `audio`, `downloads`, `location` | Pushes alone |
| `passkeys` | The subdomain it signs in at (`"notes"`), or a whole domain | None |
| `rights` | What else Apple gives a right for: `health`, `home`, `nfc`, `siri`, `weather`, `urgent` (pushes that break through a Focus) | None |
| `opens` | Beginnings of links that open the app: `["notes"]` for `notes://` | None |
| `packages` | The product, its address and one exact version. `Core` and `App` can both import it | None |

Pushes, Live Activities and widgets are ready for every app without a word.

## What it is tested with

| Suite | On | What it shows |
|---|---|---|
| `iphone-lint` | Linux | The format; a reason for what iOS asks; no file that nothing builds; no step in what people install |
| `iphone-core` | Linux | `Core/` builds, and `Tests/Core` pass |
| `iphone-build` | Mac | It builds as it is released |
| `iphone-unit` | Mac | `Tests/App` |
| `iphone-ui` | Mac | `Tests/Screens` |
| `iphone-look` | Mac | A picture of every step of the demo, by day and by night. What differs from `main` is on the pull request, before and after |
| `iphone-budgets` | Mac | Its size, the time to its first screen, and what it holds up while it scrolls |

They run when `ios/` or `[iphone]` changed, all of them on one Mac. `standards run iphone-core` runs on Linux with Swift; `standards run iphone-look empty --on ci` sends your checkout to a Mac, here for one step. `standards check` runs the first two.

## The steps

Every app opens without a server, on invented data, for the tests, the pictures and the previews. **What you install has none of it**: not the code, not the files, and no way there.

- `ios/App/Demo/steps.json` lists every screen and state: `[{"id": "empty", "name": "Nothing yet"}]`. An `id` is small letters, digits and dashes. A new screen or state gets a line there in the same pull request.
- `-demo <id>` opens the app at that step, and `-still` lets nothing move: no animation, no clock that runs, no blinking. The data is the same each time, dates too.
- A menu *Show…* jumps to each step.
- **All of its code stands in `#if STEPS`**, in `App/Demo` and where the app asks for `Standards.demo`. `STEPS` is set in what is built for the simulator and in a pull request's preview. In the version that `main` makes, for you and for whoever you share it with, that code does not exist, `Standards.demo` is nil, and the other files of `App/Demo` are left out, those in its folders too. `iphone-lint` finds code of the steps outside `#if STEPS`, and `iphone-build` a file of theirs in the app. A picture there is a file of its own, in no asset catalog.

## The module `Standards`

`import Standards` in the app and its parts.

```swift
Standards.version          // "1.5.0"; "0.0.0" before it is signed
Standards.build            // higher at each signing
Standards.preview          // the pull request's number in a preview, or nil
Standards.demo             // the step to open with, or nil: only in `#if STEPS`. A preview opens at the first until leaveDemo()
Standards.steps            // Demo/steps.json; none in what you install
Standards.still            // nothing may move

Standards.shared.data(for: "session")          // Data?
Standards.shared.set(data, for: "session")     // nil removes it; false when it is refused
Standards.shared.value(Session.self, for: "session")
Standards.shared.set(session, for: "session")  // any Codable
```

`shared` is what the app, its widgets, its share sheet and its notifications have in common: small things in the shared keychain, at most 1 MB a key. It is no app group, because Apple lets nobody make one without a person on its site. The app's database stays in the app; after a change the app writes what its widgets show and reloads them.

**Updates.** The app says that it is old, or that its signature ends, in its own look:

```swift
.onChange(of: phase, initial: true) { if phase == .active { Task { await Updates.shared.check() } } }

if let newer = Updates.shared.newer {          // newer.version, newer.notes
  Button("Install") { Updates.shared.install() }
  Button("Later") { Updates.shared.shown() }   // this one is not said again
}
if let end = Updates.shared.runsOut {          // a Date, from 14 days before
  Button("Renew") { Updates.shared.install() }
}
if let owner = Updates.shared.closed {         // no longer shared with whoever has this iPhone: show this and nothing else
  Text("\(owner) no longer shares this app.")
}
Updates.shared.pretend(newer: …, runsOut: …, closed: …)   // for the demo: asks nobody
```

`check()` asks at most once an hour, and at each opening where the app is shared with somebody. It does nothing without a connection. An app that `standards iphone new` made before there was `closed` needs that one view added before you [share it](#sharing-an-app).

## The module `Wire`

`import Wire` in the app, its parts and `Core`, on Linux too. It is for an app with a server that keeps to [Apps for one person](one-person-apps.md#api-tokens); an app that does not import it has nothing of it.

```swift
let mine = Account(address: try Address(typed: "notes.example.com"), token: token)
mine.keep(in: Standards.shared)                       // the app, its widgets and its share sheet have it
let server = Connection(address: mine.address, token: mine.token, transport: Network())
try await server.instance(of: "Notes")                // it is that app's server, or why not
try await server.read("notes", as: [Note].self)       // 30 seconds at most; `act` has 90
```

| | |
|---|---|
| `Address`, `Account`, `Vault` | What was typed becomes one address: https, or http for this computer alone. Both together, in the shared keychain; the token is in no print and no crash report |
| `Connection`, `Trouble`, `Network` | Every request with the token, and what went wrong by what the app does about it: no signal, no answer, *it may be done all the same*, stopped token, wait so long, refused. No redirect is followed, and nothing is cached |
| `Live`, `Reach` | The one stream: back after 1 to 30 seconds, dead after 45 of silence, let go after 30 out of sight; and what to say of it, not at the first failure |
| `Shelf`, `Outbox` | For an app that keeps things: rows as the server has them, over them what was done here, field by field, in a file that loses nothing when the app ends; and what sends it in order |
| `LastState` | For an app that runs things: the last answers, in no backup, gone with the token |
| `Presses`, `JustCame`, `Messages` | Twice is once; a wait shows from 120 ms on; one message at a time, 4 seconds, 6 with *Undo* |
| `FirstStart` | What is done once, when the app was not on this iPhone before. `Standards.shared` uses it, so that a deleted app leaves no sign-in |

**The shelf's file has one shelf.** `Shelf.open(at:)` gives the one there is, wherever in the app it is asked for, and refuses a second process (`Wrong.inUse`). Widgets, share sheets and intents use `Standards.shared` or ask the server, never the shelf. What the app has to answer for:

| | |
|---|---|
| `Wrong.newer(waiting:refused:)` | A newer version of the app wrote the file, and this one was put back. The file is as it was, and every opening says so: tell the owner, with what waits in it and what was refused. `Shelf.putAside(at:)` goes on without it, and what waited comes back once the app can read it |
| `shelf.aside` | Files that lie beside it, at every opening: a `newer` one that was put aside, with what waits in it, or one that was `damaged`, of which everything that could be read is on the shelf. After damage there are no marks: pull anew |
| `Wrong.sameID` | Another change has that id. Each change gets its own, for ever |
| `outbox.state`, `states()` | `held` has each change the server cannot take now, though it answers: since when, how often, its last answer, and what waits behind it. It is kept and tried again for ever: show it as *kept, not taken yet* |
| `shelf.outbox(most:send:drained:)` | What sends, for who is signed in now. There is one: asked again, it is the same, with the `send` it was made with, which reads the token each time. `drained` is given what its pull hands to each `Arrival`. After a stopped token it waits until `signedIn()` says that there is a new one. It ends with `clear()`, and never sees a change of whoever comes after |
| `shelf.clear()` | Signed out: nothing stays, also not what lies aside. `stop()` the outbox before it, and ask for a new one after |

Changes to one row go in their order. A change that needs a row it does not change (the place of a thought) names it in its touches, with no fields.

A server on this computer (`http://localhost:3000`) can be asked by what is built for the simulator, and not by what you install.

## What its server has to do

An app without a server works the same way. One with a server:

- **Answers the version before too.** An iPhone may be weeks behind: no answer changes its meaning, and what the server cannot serve any more it says, so that the app can show its update.
- **Rings the app through the dashboard**, with Web Push and no key of Apple's ([below](#notifications-while-an-app-is-closed)).
- **Lets passkeys in**, with `passkeys` declared: `/.well-known/apple-app-site-association` names the app and its preview, with your team at Apple (`webcredentials.apps`).
- **Knows nothing of installing.** Versions, links and iPhones are the dashboard's.

### Notifications while an app is closed

Apple takes a notification only from whoever has the key of the app's maker. That key is yours, and your dashboard alone has it: `standards setup iphone` asks for it, and Enter goes on without. The servers of your apps, also those of people you share one with, need none. For them an app is one more Web Push subscription.

1. **The app asks the dashboard for an address**, with what is signed into it (`StandardsUpdates`, `StandardsKey`), at each launch and whenever iOS gives another token:

   ```
   POST <StandardsUpdates>/push        Authorization: Bearer <StandardsKey>
   {"phone": "<identifierForVendor>", "model": "iPhone18,1", "build": 41, "version": "1.6.0", "kind": "device", "token": "<hexadecimal>",
    "topic": "<Bundle.main.bundleIdentifier>", "sender": "<the server's public key for Web Push>", "endpoint": "<the address it has already, or null>"}
   {"endpoint": "https://ci.example.com/hooks/apps/push/…"}
   ```

   `kind` is `device`, or for Live Activities `activity_start` (the push-to-start token) and `activity` (one that is shown). A `409` says `why`: `off`, there is no key from Apple; `unknown`, standards does not know this iPhone yet, as with updates. Ask again at the next launch. A `403`, `closed`: the app is not shared with it any more. `DELETE` with the `endpoint` gives it back.

2. **It gives that to its server** as a browser gives its subscription, with a P-256 key and 16 random bytes that it made (`p256dh`, `auth`) and keeps where its notification service finds them (`shared`).

3. **The server sends Web Push** to it: sealed (`aes128gcm`, at most 2,800 bytes), signed with its own key (VAPID), with `TTL`, `Urgency` and `Topic`. `Urgency: high` breaks through a Focus where the app has `rights = ["urgent"]`. `410` means that the address is no more. To an activity it sends Apple's `{"aps": {"event": …}}` as JSON, with the same signature.

4. **`Notifications/` opens it**: `sealed` beside `aps` is what the server sealed, as base64url. Until then, and where it cannot, "Something new. Open the app to see it." stands under the app's name.

And the app: data of a newer version that it does not know is kept as it is and never written over, so that going back is safe.
