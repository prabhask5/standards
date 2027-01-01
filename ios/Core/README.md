# Core: what the screens have

Plain Swift, tested on Linux. Every word of the board's *Answers* is a struct of that name in `Model.swift`, fields in camelCase, times as `Date`, words of a list as the `String` that came. Four have another name, because Swift or `Wire` has that one: `AppTrouble` (Trouble), `ServerInstance` (Instance), `OneTest` (Test), `RunPoint` (Point). `MacLog.until` is the text that came, because it is sent back to the digit.

```swift
let board = Dashboard(vault: …, folder: …)            // start(), enter(_:_:), forget(), sight(_:), signal(_:), tryNow()
let page = board.page(.pull("alex/harbor", 41))       // the same object for the same ask; hold() while it is shown, letGo() after
page.value; page.at; page.isReading; page.isGone; page.wrong; page.code
let what = await board.press(.merge(pull))            // Outcome: .done(Pull), .refused(words) …; `what.words` for above the bar
board.shows(Deed.merge(pull).key); board.canAsk; board.whyNot
await board.press(.mergeUnreviewed(pull).with(passcode: "…"))
```

| File | Has |
|---|---|
| `Ask.swift` | Everything that can be read |
| `Deed.swift` | Everything that can be pressed, with its doing-word (`doing`) and done-word (`done`), `needsPasscode`, and `Outcome` |
| `Page.swift` | `Page`; `Filtered` for a list whose filters change (the old one stays); `MacHistory` for *What happened* |
| `Dashboard.swift` | `stage`, `reach`, `isOld`, `oldSince`, `isLive`, `onNews`, `onChange`, `onGlance`, `onForget`; `data(at:)` for pictures, icons and files with the token; `ask(…)` for the address of notifications |
| `Door.swift` | `look(at:)` as the address is left, `ask(_:token:)` with *Connect* |
| `Way.swift` | Where an address leads: the app's own paths, `standards://`, GitHub's pages that the app has too, `#41` in a text |
| `LogText.swift`, `Diff.swift` | A log as lines with colours, and where its error is; a file's changes as lines with numbers |
| `Written/` | `Written(html:)`: a description or a comment as blocks. A run of letters is `Letters` there |
| `Glance.swift` | What widgets show, and *Merge* from one |
| `Say.swift` | Times, lengths, sizes and states in words |

`hold()` again and again is cheap: a page that is current is not asked for again while the line is open.
