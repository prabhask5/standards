# Apps for one person

What apps of one kind have in common, so that whoever uses several of them learns each thing once. The kind: **self-hosted, for one person, with a demo and an iPhone app**. It is no rule for every repository, and the pipeline does not know of it. A repository follows it by saying so in its own `CLAUDE.md`:

> This app follows [Apps for one person](https://github.com/prabhask5/standards/blob/main/docs/one-person-apps.md).

What an app does otherwise it says there too, with the reason. A rule here is checked by a test of the app, or by somebody who looks; each is short enough for that. Words in *italics* are the words on the screen.

There are two kinds of such apps, and a few rules differ:

- **It keeps things**: what the owner writes, in a database of the owner's.
- **It runs things**: servers, agents, repositories. What it shows is theirs, and a button acts on them now.

**What an app does not have today it does not get from here.** No menu, no list of shortcuts, no kind of notification is added for the sake of being the same.

## Names

- The app has one name, written the same everywhere, also at the start of a sentence.
- The browser's tab says the app's name and nothing else: never the page, never a second title. An app that counts what waits for its owner may put the number in front, `(3) name`.
- The demo's tab and its name on a Home Screen are `<name> demo`.

## The demo

`/demo` is the real app on invented data. It shows the whole design to somebody who only watches.

**What it is**

- Only **journeys**: somebody uses the app, from a beginning to an end, and it plays by itself like a video. No page of examples, no list of states.
- Together the journeys show **every** screen, state, message, error, animation and transition, on a phone and on a computer. A test fails when the app can show something that no journey shows.
- A journey has 4 to 8 **parts**, each with a name. A new screen is reached by pressing what is on the page, never by a jump.
- **Every page is the page of the live app, to the pixel**: layout, spacing, sizes, words, settings, tips, messages, animations. Nothing moves, shrinks, makes room, is worded otherwise, left out or added because it is the demo, and no style or component of the app asks whether it is. What may differ is where the data comes from, where it is kept, and that nothing reaches the real server or anything of the owner's.
- **Light and dark stay as the viewer has them**, on every frame: the tap, the card, the load, the first paint. Only a journey or a step that is about light and dark goes to the other one, and back.
- `/demo` needs nothing outside `/demo`, reaches nothing of the owner's, and works with no signal and from the Home Screen.
- It lasts until the tab closes or *Exit*. One gets in by *Demo mode* in Settings, or by the address, which is open to anybody. In the demo that row is the same, and opens the sign.

**One dot**

All the demo has of its own (the sign, the list, the bar) lies over the page and folds into the same dot, so that what is left is the page alone.

- **The dot** is 20 px, 2 px from the right edge, its middle 42 % down the screen: in the page's own margin, with nothing under it. What takes a finger is 24 px wide, which is the margin, and 72 px high. Where the app's margin is narrower than 24 px both are as wide as that allows; the page is not moved for it.
- **The sign**, 44 px high and 8 px from the right edge at the dot's height, says *Demo · Journeys · Exit* and has a key that folds it. It grows out of the dot in 260 ms as the demo opens, and goes back into it at the first tap or letter on the page, which does what it was meant to do, or with Escape. From then on it is a dot on every page of that tab, until the dot is tapped.
- Where the demo asks for a passcode, the sign says it, at the top of the screen on the right, until it was entered: beside the way back, and over nothing. A server that has only the demo has no *Exit*.
- **The list** covers the page like a page of the app's own, has its own *Close*, and closes to the dot.
- Nothing of it is behind the clock, or in the first 34 px below that in an app from the Home Screen (iOS 27 blurs them). With Reduce Motion it changes at once.

**The bar**

| | |
|---|---|
| Open | 386 px wide on a phone, 420 px in the middle of the top on a computer, 108 px high. First row: what is happening, in one short sentence, then collapse (two arrows that point in) and stop (a door). Second row: journey before, part before, pause or go on, next part, next journey. Below them the line |
| Folded | The dot, with the line as a thin ring in it. A tap opens it. Paused, it has a small play sign inside. It stays folded or open from page to page |
| Between them | One smooth movement of about half a second: the box shrinks while the line curls up into the ring |

- **The line** is cut into the journey's parts, each as long as the part really takes. It fills smoothly with the time, never in steps. A tap on a part goes there; dragging shows the name of the part under the finger, and letting go goes there.
- **Back is a music player's**, for parts and for journeys: in the first 3 seconds it goes to the one before, later it starts this one again. *Part before* is gray in the first part, *next part* in the last. *Journey before* is gray in the first 3 seconds of the first journey, *next journey* in the last.
- **A jump really brings the app there**: the steps before it are played at once, unseen, under a card with the part's name. At a journey's start the card has the journey's name, which one of how many, and one line about it. Under a second is the aim, and it is measured.
- **A touch on the page holds everything that moves**, and *Touch to go on* shows at the bottom. A second touch goes on. At the end of a journey the next one begins.
- **Stop** ends the journey and stays in the demo, on the page where it was, which can then be used. *Journeys* on the sign opens the list: *Play all*, *Go on with* the last one, and every journey with its number, name and one line. *Exit* leaves the demo.
- With Reduce Motion the bar changes its form at once, and the journeys still play.

## The passcode

- The word is **passcode**, on every screen, in the API and in the documents.
- 6 to 12 digits, on the app's own keypad or a keyboard. The last digit sends it: there is no button for that anywhere.
- Choosing one: six digits, *Longer* adds one, up to twelve; then once more to be sure.
- Wrong: the dots shake, and *Not that one.* stands under them, with clear space before the keys. After five wrong tries it waits 30 seconds, then doubles, up to an hour. It says how long and counts down. A restart does not forget it. Everybody's wrong tries count together; a passkey and a device that is signed in go on working meanwhile.
- Changing it asks for the one there is.
- Forgotten: start the container once with `RESET_PASSCODE=1`; an app that is no container has a command for it on its server. Nothing else is lost.
- **The page has no words**: no name, no welcome, no "your passcode". A moving picture of the app's own, which takes a step with each digit and has an ending when it opens; the dots; the keys; *Use a passkey* under them if there is one for this address. On a computer the picture is on the left and the keys on the right.
- **The lock** is off until the owner switches it on. It asks at once, or after 1 minute, 5 minutes or 1 hour out of sight, and it opens with no signal.
- An update never locks the owner out: the code or passkey of the version before lets them in, and only then is a passcode asked for where there is none.

## Passkeys

- Optional, and never the only way in: the passcode always works too. The keypad is what shows first.
- After choosing a passcode, one page offers to add one, with *Not now*.
- Settings, Passcode lists them, adds and removes them.

## Settings

- On a phone a list of pages. On a computer the same, in a column of 640 px beside the app's own sidebar. The computer's layout begins at 900 px. A row that is a switch has it in the list.
- Every such app has these, with these words:

| | |
|---|---|
| *Passcode* | Change it, how soon it asks, passkeys |
| *Devices* | Each with when it was last seen; *Sign out* on each, *Sign out here*, *Sign out everywhere* |
| *API tokens* | [Below](#api-tokens) |
| *Notifications* | Only in an app that sends some: [below](#what-rings) |
| *Connection* | Only with a database of the owner's: where it is, and what goes there |
| *Demo mode* | With *Open* |
| *About* | The version, with links to the API's description and the source |

- What an app has of its own keeps its place among them.
- The `/` key goes to the page's search field, where there is one.

<a id="what-rings"></a>
**Notifications.** The first row is *On this device*, a switch that turns all of them on or off here, whatever is chosen below it. While it is on, *Send a test* sends one to this device alone, at once, and says when the push service refuses it. The kinds, if there are several, come after that and count for every device.

**Asking first.** What cannot be undone asks in a window, from the bottom of a phone and in the middle of a computer: the question, one line about what happens, a red button with the action's own verb, and *Stay*. Signing out another device, signing out everywhere and stopping a token are among it. What can be undone does not ask: it is done, and *Undo* shows.

## Setting it up

For an app with a database of the owner's:

- Three pages: the database; the passcode, with the offer of a passkey; what the app wants to know, all of it optional. Each says which of three it is.
- A field is checked when one leaves it, and says what is wrong with it in its place. There is a way back on every page after the first.
- A new device says what it brings in and how far it is, and can be used before that is done where the app allows it.

An app without one asks for the setup key from its log, or opens a link its server printed, then for a passcode.

## API tokens

An iPhone app asks for two things: the public address and a token. From there everything works that the web app shows and does, live and with no signal.

- Settings, API tokens: *What is the new one for?*, *Make a token*. It is shown once, beside the address, both with a copy button. The list has each token's beginning, its name, when it was last used, and *Stop it*.
- A token begins with letters of the app's own and `_`, does not run out, and is kept as a hash only. A stopped one ends its open streams at once.
- It goes with every request as `Authorization: Bearer <token>`. It can do what the app does. What decides who comes in, it does only together with the passcode ([below](#a-token-with-the-passcode)).
- `/api` and `/demo` work with nothing else open: the owner may have a sign-in in front of the rest. Nothing that `/api` needs is anywhere else, and every route in it checks for itself who asks.
- A document of the app says, in order, how an iPhone app uses it.

### A token with the passcode

An iPhone app shows and does everything the web app does, the tokens, devices, passkeys and the passcode included. A token alone may lie in a script, or be found by a program, so it is refused there. An app asks for the web app's passcode on its keypad, **each time**, and sends it with that very request:

```json
{"name": "Pocket on iPhone", "proof": {"passcode": "482615"}}
```

- It is in the body and nowhere else: not in the address, not in a header. It is taken out before anything else reads the body, and is in no log, answer or file. The app never keeps it.
- It is good for that request. Nothing is opened for the next one.
- The token is looked at first, again once the whole request is there and its turn has come, and once more after the passcode was looked at. One that was stopped gets its 401: nothing is done and nothing is counted. A body has a limited time to arrive.
- Without it: 403, `needs_proof`, and nothing is counted. A wrong one: 403, `wrong_passcode`, never a 401, which is a token's end. It counts with everybody's, and they are looked at one after another, so many at once are no more than five. Then 429, `wait`, whose `wrong` says whether this one had been looked at. A right one begins the count again.
- What a `GET` keeps from a token is asked for with `POST <address>/read`, because a `GET` has no body.
- Signing out *here* stops the token that asks, and *everywhere* signs out every browser; tokens go on. The list of tokens marks the one that asks (`this`). Changing the passcode signs nobody out.
- What makes sense in a browser only stays a browser's (its cookie, its notifications, a new passkey, letting a program in), with the passcode too. A connected program never gets further than it was let, whatever it sends.
- A test asks every route that a token alone may not use, without a passcode, with a wrong one and with a stopped token. A new route has to be put into one of the two lists.

**`GET /api/v1/instance`** needs no token:

```json
{"name": "example", "version": "2.1.0", "api_version": 1, "configured": true, "proof": ["passcode"]}
```

`configured` is whether it was set up, and `proof` what a token may send with a request for what it may not do alone. An app adds what a client has to know before it has a token, and nothing of the owner's.

**Errors** have one shape. `code` is a word to act on, `message` a sentence to show. A 401 means that the token is no good any more. 429 and 503 have `Retry-After`.

```json
{"error": {"code": "moved_on", "message": "It has a newer commit by now."}}
```

**`GET /api/v1/live`** is one stream of server-sent events, for the page and the iPhone app alike:

```
event: ready
data: {}

event: change
data: {"names": ["run:alex/atlas/123"]}

: beat
```

- `ready` comes at once. `change` comes for whatever changed, and says what in the app's own words. `: beat` comes every 20 seconds; whoever hears nothing for 45 connects again.
- What was told while nobody listened is not told again: after `ready` a client reads once what it shows, or asks for what is newer than it has.

**`GET /api/v1/openapi.json`** describes all of it. A test fails for a route that is not in it. It only grows.

## Messages

- One build: a solid box above the bar at the bottom, as wide as the page less its margins, 420 px on a computer; a button at the right if there is something to do.
- 4 seconds; 6 with *Undo*, and a thin line that runs out. It never lies over a sheet or the box that is written in: it stands above them. One that has something to do stays until it is done or put away. One at a time: the next waits.

| When | What it says | Button |
|---|---|---|
| Something was done that can be undone | What, in a few words | *Undo* |
| Something was done | What, in a few words | |
| A new version | *A new version is ready.* | *Reload* |
| The signal goes | *No signal.* It keeps things: that they are here and sent later. It runs things: *You see it as it was a minute ago.* | |
| The signal is back | *Back online.* How many were sent, or *Everything is new again.* | |
| There is signal, and the server does not answer | *Your server isn’t answering.* *Nothing is lost. It keeps trying.* | *Try now* |
| The server refuses something | It keeps things: what was not taken, *It is kept here.* It runs things: *That was not done.* *Nothing was changed.* | *Look*, or *Try again* |
| It has not answered whether something was done | *No answer yet.* *It may be done all the same. Look before you try again.* | *Try again* |
| The session ended | *You are signed out.* | *Sign in* |
| More from another device, while one reads or writes | What, and how much | *Show* |
| The same words changed on two devices | *Changed on two devices.* *Both are kept.* | *Look* |
| Once, in Safari on an iPhone | *Keep `<name>` as an app.* *Share, then Add to Home Screen.* | |

## No signal, and other devices

| | It keeps things | It runs things |
|---|---|---|
| With no signal it opens | With all it has, to read and to write | With the last state it had, in gray, and how old that is |
| What one does then | Is kept, counted, and sent later | Cannot be done: the buttons are gray. **Nothing is ever sent later**: a restart or a merge an hour late would be wrong |
| Something the server refuses | Is kept, and it says so | Is put back, and it says so |
| The same thing changed on two devices | Words: both are kept, and it says so. Ticks and switches: the later one. A place in a text or a recording: the furthest | The server's word |
| When the session ends | The device stays readable, and signing in sends the rest | What is on the device is deleted: it is about the owner's servers |

For both:

- **Trying again**: at once when the signal is back or the app is opened; else after 1 second, doubling up to 30. As a safety net the open app also asks every 30 seconds.
- **Out of sight** the stream is let go after 30 seconds. Back, the app catches up.
- **A change from another device** happens in its place, and fades in once. What one reads or writes never moves: then a message says that there is more.
- **Signing out with no signal** clears the device at once, and the server is told when there is signal.
- **A new version** says so and never loads by itself while the app is open.

## Whatever is pressed

- **Nothing waits in silence.** What takes a moment says so where it was pressed, from the press on: a button changes its word (*Stopping…*) and something moves in it; so does the button of a message (*Undoing…*, *Loading it…*). A switch turns at the press, moves until the server has it, and turns back where the server says no. A part of a page that is read by itself shows its shape. What refreshes something that is there already says nothing.
- **What leaves a list** fades while it is being taken away, and then the others close the gap. The last one, too.
- **Twice is once.** A thumb that presses twice does a thing once. For 350 ms a second press at the same place does nothing where another element has come under it: a question that has just opened, the row that took the place of the one that went. A label and the field it presses are one thing: the browser presses the field in the same moment, and a guard that takes that for a second press leaves the choice as it was. Keys of a passcode are as fast as somebody likes.
- **An answer has a limit**: 30 seconds to read something, 90 to do something. After that the server isn't answering, and of something that was to be done it says *No answer yet.* *It may be done all the same. Look before you try again.*
- **What is sent is what was changed**, not everything the page has: another device may have changed the rest since.
- **Nothing lies over what can be pressed.** A message waits behind a menu that is open. Whatever one types in has letters of 16 px or more, or Safari on an iPhone zooms the page to it.
- **One size, and upright.** No finger zooms an app, neither with two taps nor with two fingers, in a browser or from the Home Screen: the page says so (`maximum-scale=1, user-scalable=no`), and because Safari does not listen to that, `touch-action: pan-x pan-y` stands on every element (what scrolls does not take it from what is around it). What is dragged says `none` or `pan-y` itself; `auto` and `manipulation` stand nowhere. A computer's own zoom goes on working. A phone shows an app upright only: the manifest says `portrait`, and because an iPhone does not listen to that, a phone on its side shows *Turn your phone upright* and nothing else, on the app's own ground, and finds the app as it was. A test looks at every element, and turns the phone. Nothing reaches what lies under that, no key and no tap, and no field there has the cursor, or a passcode, a shortcut or an undo would be typed unseen. The keyboard on the screen would lie over the words, so the cursor is taken out and given back, and the page does not hear of it: an editor that closes when it is left would be gone. No script takes a phone on its side for a computer and makes the page anew, however wide it is: what was half written would be lost. (Where the style sheet does, unseen, a script that goes by it has to agree with it.) A journey of the demo waits until the phone is upright again.
- **Tests use the app like that**, and in Safari's own engine: twice, too early, on two devices, with a server that is slow, refuses, or never answers.

## Opening, loading, and when a page isn't there

- **Opening**: a film of the app's own, about 2.6 seconds, drawn from the time alone. Only when the app is started, not when a tab or a link comes back to it. A tap or a key skips it; with Reduce Motion there is none. The page behind it is ready as early as without it, and never waits for it.
- **From the tap to the film there is no other colour.** The page's first frame has the ground the film begins on, before any file of the app is there. A film drawn by a worker keeps that ground under it for its first moments: what a worker has drawn is not shown yet. An app that has launch pictures paints their ground for some frames before anything else is in the page, because iOS takes the picture away as soon as there is something and shows black until that is painted.
- **Loading has two steps.** While the whole app is not ready, after the opening: a wide animation in the middle. Then the shape of the page that comes, with no spinner.
- **No moment is empty.** The shape is there in the same frame as the page, and melts into what comes: the one goes while the other is drawn under it. Nothing else on the page moves, dims or comes again for that, at that moment or a second later. A shorter tab doesn't move the page. A test looks at every frame, with slow answers and in Safari's engine.
- **Another choice changes what it is about and nothing else.** A time, a filter, a tab: what is there stays until the answer is, then only that part changes, in one movement. Nothing around it moves, and where the choices stand is the screen's width to say, never which one is chosen.
- **What dims the page** behind a menu or a question is as long as the page, not fixed to the screen, and the body's own ground is dimmed as much with it. From the Home Screen iOS 27 gives the clock's ground the colour of whatever is fixed at the top, and leaves it there when that has gone: a gray bar over a light page, a light one over a dark page.
- **A wrong address** and **a page that breaks** each have a picture of the app's own, one line about it, and a way out: to the first page; *Try again* and *Reload*. What breaks takes only its own page with it: the rest of the app goes on.
- These pictures are fetched when they are needed. The first page is no heavier for them.

## The icon

An app's icon is its mark, with nothing behind it. There are two drawings of it, by day and by night, each a square of 512 with room around the mark, and every file is made from them by a script of the repository's own. An iPhone app takes its light and its dark icon from the same two.

| Where | What it is |
|---|---|
| On an iPhone's Home Screen (`apple-touch-icon`, 180 × 180) | The night drawing on plain black, `#000000`, with no transparency and no round corners. The drawing's square is 84% of the width, in the middle |
| The manifest's icons for `any` (192 and 512), and the picture of a notification | The same |
| The manifest's `maskable` icon | The same, but 66%, so that a launcher that cuts a circle cuts nothing of it |
| The browser's tab | Transparent, in two files, chosen by `media="(prefers-color-scheme: light)"` and `(prefers-color-scheme: dark)` on two `<link rel="icon">`. Cut to the mark and made square again, with about 4% of room |
| Where a page of the app shows it | The transparent drawing that fits the page behind it, never the black square |
| At the beginning of the opening | The night drawing, or the day drawing on a light ground. Its parts move as the film has them |

*iOS fills what is transparent in a web app's icon with black. The black is in the picture so that nothing depends on that, and it stays black in light mode too.* A file whose name says nothing of its content (`home-180.png`) is served with `private, no-cache` (with `no-cache` alone Cloudflare tells browsers to keep it for four hours), and a new drawing gets a new address, or a browser and whatever stands in front of the app go on showing the old one. An app that is on a Home Screen already keeps the icon it was added with: it is removed and added again.

## What stays each app's own

Its look: colours, type, the icon's drawing, the pictures and the films above. Its pages, and the words on them. How a page looks while it loads and when it is empty. Its menus, its shortcuts and its notifications, or that it has none. Its journeys and their stories. What its live stream names, and the words of its errors.
