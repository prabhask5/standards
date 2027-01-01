---
name: iphone-app
description: How to build an iPhone app in a repository of the standard, from an empty folder to the app on the owner's iPhone. Use whenever you start an iPhone app, work on anything under ios/, want to see, tap or photograph the app without a Mac, or somebody asks how a version or a pull request of it gets onto the phone.
---

# An iPhone app

The repository holds `ios/` and `[iphone]` in `tests/ci.toml`. standards does the rest: the Xcode project, the builds and tests on GitHub's Macs, pictures of every screen, signing, versions, and the dashboard, from which it is installed. [The guide](../../../docs/iphone.md) is the reference for every key, folder and rule named here: **read it whole before the first line of Swift.**

## Start

```
standards iphone new --name Notes --id notes --colour "#2663eb" --with widgets,share,notifications
```

That is a small app that works. Open its pull request before you change much, so that the way to the phone is known to be good. `--id` can never change: ask the person you work for when it is not obvious.

**Never add**: an `.xcodeproj`, an Info.plist, entitlements, a signing setting, fastlane, a workflow, a script that builds. standards refuses the first ones and does the work of the others. What you would have written there is a key of `[iphone]` (`asks`, `background`, `rights`, `opens`, `passkeys`, `packages`, `launch`); a key that is missing is a gap of standards', to be said in your report.

## The loop

1. **What has no screen goes in `ios/Core`**: data, sync, rules. It is built and tested on Linux in seconds (`standards run iphone-core <test>`), and a Mac is slow to come by. Keep views thin.
2. **Each screen and state is a step** (`ios/App/Demo/steps.json`), in the same change, with its code in `#if STEPS`, so that nothing of it is in the app people install: empty, full, loading, offline, wrong, very long text. The steps are what is photographed, what a preview opens with, and how you get to a state. Put them in the order a user would meet them, so that going through them is a walk through the app.
3. **Open it and use it**:

   ```
   standards iphone open --picture .qa/pictures/first.png          # the app itself
   standards iphone open empty --picture .qa/pictures/empty.png    # at a step of its demo
   ```

   `--on mymac` opens it on the own Mac of the person you work for, where one is connected (`standards machine start mymac` says so): seconds, and no line of CI jobs before you. There the iPhone is used by words of its own: `standards machine run mymac -- iphone tap "Add"`, `type`, `picture FILE`, `night`, and `iphone app tests`, `log`, `crashes`, `notice` ([the list](../../../docs/mac.md#what-may-be-asked-for)). No other command runs there.

   On a Mac it is its own simulator. Anywhere else, without `--on`, a Mac of GitHub's is started for this checkout, and the picture comes back here. The first time takes some minutes and the next ones seconds, because the Mac stays; touch the app there:

   ```
   standards machine run --mac -- 'axe describe-ui --udid $SIMULATOR_UDID'                  # what is on the screen
   standards machine run --mac -- 'axe tap --id draft --udid $SIMULATOR_UDID'               # by accessibilityIdentifier, or --label Add
   standards machine run --mac -- 'axe type "Water the fern" --udid $SIMULATOR_UDID'
   standards machine run --mac -- 'mkdir -p .qa && xcrun simctl io $SIMULATOR_UDID screenshot .qa/after.png'
   standards machine get --mac .qa/after.png
   ```

   Open every picture and look at it. Try it in the dark, with the largest text (`xcrun simctl ui $SIMULATOR_UDID content_size accessibility-extra-extra-extra-large`), without the network, and with a finger that taps twice.
4. **What you tried by hand becomes a test**: `Tests/Core` for rules, `Tests/Screens` for a walk through the app. `Tests/App` is for what needs the app and no finger.
5. `standards check --cover`, a review, the push, `standards wait`, as for every change. The pull request then has a picture of each step, before and after, by day and by night.

**Which Mac.** First the own Mac of the person you work for (`--on mymac`). One of GitHub's only where that is not connected, asleep or paused, or never runs the command you need. The command waits 3 minutes for it and then ends with 3; it stays asked for, and the same command within half an hour goes on with it. Until then go on with `Core` and push: CI has a Mac for the pull request, and its pictures show the same. Ask for it early and in the background (`standards machine start --mac`). It has Xcode, an iPhone and AXe; packages it fetches only when your command does. End it with `standards machine stop`.

## How it gets onto the iPhone

You do nothing for this, and there is nothing to add for it.

- **Each push to a pull request** hands the app over by itself, and it stands on the page of apps and on the dashboard under its number. The owner presses *Try*, or you say `standards iphone try <number>`; it is signed, and they install it beside the real app. `standards iphone send <number>` rings their iPhone with it. It opens in its demo, with nothing of theirs in it.
- **A merge** that changes the app is its next version once `main` is green. It is signed by itself, and the owner hears that it is ready.
- **`standards iphone apps`** says how it stands: versions, what is being signed, what is in the way, which iPhones have it. `standards iphone back <version>` has an earlier version come out again. That needs an API token of the dashboard (`STANDARDS_TOKEN`), or they press it on the app's page.
- **Somebody else gets it** only by the owner's word: `standards iphone share NAME --apps a,b` with that token, or *Share your apps* on the dashboard. What such an app shows first is the app itself, or where it asks for a server of their own: its steps are not in it; it holds no address, key or data of the owner's, and it shows only that it is closed once `Updates.shared.closed` says so ([Sharing an app](../../../docs/iphone.md#sharing-an-app)).
- **Before the owner has Apple's membership** everything works but signing: the app is built, tested and photographed, and waits on the page. That is no failure and nothing to work around. Don't ask for keys, a team or a certificate, and don't sign it another way. Say in one line of your report what only a real iPhone can show: pushes, Live Activities, how a gesture or a haptic feels.

## What makes it a good app

- **What talks with its server is there already**: `import Wire` ([the module](../../../docs/iphone.md#the-module-wire)). Write no address check, stream, queue, press guard or line of messages of your own; what is missing there is a gap of standards'.
- **It is the app of its server, not a web page.** Native navigation, sheets and gestures; no web view.
- **The first screen shows at once**, from what is on the phone. The frame before it has the colour it begins on (`launch`), or the start flashes. Nothing the finger does waits for the network; a write is kept on the phone first and sent after. `iphone-budgets` measures the start and the scrolling.
- **Its server may be newer or older than it.** An answer it does not know is kept as it is, never written over ([what each side owes the other](../../../docs/iphone.md#what-its-server-has-to-do)).
- **It says itself when it is old** or its signature ends, in its own look (`Updates`), as the new app does already.
- Text as large as the user set it, VoiceOver names on what has only a symbol, less motion where that is asked for, safe areas, both appearances.
