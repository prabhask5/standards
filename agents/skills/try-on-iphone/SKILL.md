---
name: try-on-iphone
description: How to look at a web app on an iPhone, tap through it, and photograph and record it, on the Mac of the person you work for. Use when a page, a PWA or a Home Screen app has to feel right on a phone, for Safari's own behaviour (keyboard, safe areas, offline, gestures), and before you say that something works on an iPhone.
---

# A web app on an iPhone

Chromium at a phone's size is not an iPhone: the keyboard, the safe areas, scrolling, fonts and the Home Screen are Safari's. `mymac` is the Mac of the person you work for, with a simulated iPhone for each checkout ([all of it](../../../docs/mac.md)). `standards machine start mymac` says whether there is one. Without it, `standards machine run --mac -- …` has an iPhone on a Mac of GitHub's.

```
standards machine run mymac -- pnpm install
standards machine run mymac --serve 3000 -- pnpm dev                 # ends once it answers, and stays up there
standards machine run mymac -- iphone open http://localhost:3000
standards machine run mymac -- iphone open http://localhost:3000 --home-screen   # as an app from the Home Screen
standards machine run mymac -- iphone screen                         # what is on it, in words: labels to tap
standards machine run mymac -- iphone tap "Add"
standards machine run mymac -- iphone type "Water the fern"
standards machine run mymac -- iphone picture .qa/pictures/list/phone-day-iphone.png
```

- **A server that runs here** (a database beside it, a private package) is shown there instead: `standards machine show mymac 3000` in the background, then the same `iphone open`. What you save is on the iPhone at once.
- **Work there costs somebody's Mac.** Build once, not for each look. `standards machine stop mymac` when you are done.
- **If this session may not reach the dashboard**, the command says so, and what the person you work for allows and where. Tell them that sentence. Where they made the repository for it, GitHub carries it and everything takes some seconds longer.
- **If it waits**, it says for what and begins by itself. The same command again keeps its place.

## What fools you

- **Safari's own first tips take the first tap** on a new iPhone. After `open`, look at `iphone screen`, and tap again if nothing changed.
- **A page is longer than the screen.** `tap` by a label below the edge does nothing: `iphone swipe up` first. Coordinates are points of the screen, as `iphone screen` says them, not of the page.
- **The keyboard covers half of it** and moves what is fixed to the bottom. Photograph with it open. It can be up before your script has run, when a field has `autofocus`.
- **Open the picture** and look at it. That a command ended with 0 says that it was tapped, not what it did.

## What to go through

Day and night, `text accessibility-large`, `motion less`, a tap twice in a row, back by a swipe from the edge (`swipe 2 400 300 400`), a reload, and `signal off` in the middle of a write. To see a movement, start `iphone record .qa/tap.mp4 6` in the background and tap meanwhile.

An iPhone app of the repository is the [`iphone-app`](../iphone-app/SKILL.md) skill's.
