# What moves in standards

Every picture is drawn from a value and the time alone. Nothing is made while it runs. A picture stops by itself when it is not seen, under a page that scrolled past it, in the background, in Low Power Mode and with Reduce Motion (it then shows its state, standing). One clock for all of them: `Motion.now`, seconds. For a picture test set `Motion.frozen = 3.1`.

## The railway at the top of a page: `RailwayPicture`

```swift
RailwayPicture(.lines([.init(.running), .init(.failed), .init(.passed), .init(.none, train: false)]), height: 330) { i in
  NamePlate(repositories[i])          // glass; stands over its signal, never leaves the picture
}
RailwayPicture(.pull(.ready), height: 292, junction: junction)
RailwayPicture(.yard([.works, .idle, .free], waits: false), height: 270)
RailwayPicture(.lost, height: 330)    // .broke the same
```

It fades into the ground from 52 % to 97 % by itself: put it on the page's ground, and the title over its lower 40. A sheet over the page or another page in front: `.railwayStands(true)`. Slide it at 0.3 of the page's way with `.slides(by: scrolled)`. VoiceOver does not see the picture; it reads the plates.

| Page | Height | Picture |
|---|---|---|
| Home | 330 | `.lines`, one for each repository |
| A run | 290, over: 250 | `.lines`, one for each suite, with `began` and `whole` (or `progress`) |
| A pull request | 292 | `.pull` with a `Junction` |
| Machines | 270 | `.yard` |
| Not there, broke | 330 | `.lost`, `.broke` |
| Largest text | 230 | each |

`Railway.State(lamp)`, `Railway.Pull(lamp)` make one from a `Lamp`.

A line that changes its state moves there: the arm goes up or falls, and the train drives on.

`RailwayScreen(.door, approach: approach)` and `RailwayScreen(.ride)` fill the screen: lock, first screen, the first reading.

## Merge: `Lever` and `Junction`

```swift
@State private var junction = Junction()

Lever("Merge", .ready, junction: junction, why: nil) {        // .locked, .merged
  try await store.merge(…)                          // thrown: it falls back by itself
} landed: {                                          // 900 ms after the answer: now the page turns to Merged
  …
} refused: { error in … } locked: { refusals += 1 }     // .shakes(refusals, 5) on the reason below it
```

It does all of its own: heavy at first, a tick each ninth, it falls from 0.74, a tap throws it, the train in the slot until the answer, the points, the signal, the train onto main, every sound. VoiceOver has it as a button. A merge done elsewhere on the page (*Merge without a review*): `junction.throwIt()` after the answer, then wait 900 ms.

## The lock: `Approach`

`approach.near(typed, of: length)`, `approach.faceLooks()`, `await approach.isRight()` (1.35 s, then fade the lock in 500 ms), `approach.isWrong()`. First screen: `approach.near(1, of: 2)` for an address that answers, `near(2, of: 2)` for the token, then `isRight()`. They play their own sounds, the key of a digit too.

## The opening: `Opening`

```swift
Opening(lines: homeLines, picture: 330) { there = true } done: { opening = false }
```

Over Home, edge to edge, above the bar. 2.6 s; a tap ends it. `lines` are Home's own, at the moment it ends. At the first closure it begins to fade (380 ms) and Home's parts come in: `.comesIn(nth, there)` on each part. With Reduce Motion it is done at once.

## On the page

| | |
|---|---|
| `BigLamp(lamp)` | The ribbed lens, 46 |
| `TrainShape()` | The little train, 140 x 28; `.foregroundStyle` and a frame |
| `.worksAs("Merging…", works)` | On a button's label: after 120 ms the doing-word and a train under it |
| `.waitsBelow(works)` | The light under a switch or a field while it asks |
| `.readsOver(reading)` | On a page's shape: the train along the top and its light over it. It melts when `reading` ends |
| `RunWay(suites, whole:, began:)` | A run's lines: each suite as long as it took, and now. What runs grows by itself |
| `EndOfLine()` | The buffers, 148 x 44: where a list has nothing |
| `LineToGo(progress)` | The line of the first reading, with a train at its end |
| `.shakes(times)` | -3, 3, -1: cannot be pressed. `.shakes(times, 14)`: the dots of the passcode |
| `.transition(.shuntsOff)` | A row that is done with. Remove it `withAnimation(.timingCurve(0.5, 0, 0.8, 0.4, duration: 0.52))` |
| `Pressed()` | The button style's movement: 1.035, and round ones 1.12 |

## To hear and to feel

`Feel.play(.tap, .latch)`, `Feel.play(.bell)`. `Feel.ready()` once at the start. Switches: `Feel.sound`, `Feel.haptics`.

Haptics: `tick tap thud rise success warning error`. Sounds: `relay key latch lever bell bells stop joint by brake rise glass`.

## Looked at without a phone

`Solids.swift`, `Stage.swift` and `Scenes.swift` have no Metal in them and compile anywhere: a small program draws any picture at any time in software.

In test builds `await RailWorks.shared?.picture(.pull(.ready), moment)` gives any moment as a picture, without a screen.
