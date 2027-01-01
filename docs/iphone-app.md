# An iPhone app on the dashboard

What an app does to show and do everything [the dashboard](dashboard.md) does, in order. It needs two things from its owner: the dashboard's address and a token. A script or a gateway does the same.

Every answer and every request is described in [`dashboard/openapi.json`](../dashboard/openapi.json) (OpenAPI 3.1), from which a client can be generated; a dashboard serves its own at `/api/v1/openapi.json`. What the names, notices and refusals mean is in [docs/dashboard.md § For other programs](dashboard.md#for-other-programs).

## 1. The address

Take what the owner typed, put `https://` before it if nothing is there, and ask, without a token:

```
GET /api/v1/instance
{"name": "standards", "version": "2027.01.02-1a2b3c4", "api_version": 1, "configured": true, "push_key": "BPsJ…", "proof": ["passcode"]}
```

- Another `name`: this is something else's address.
- HTML, or a redirect: a sign-in stands in front of `/api`. Say that `/api` has to be open.
- `configured` false: nobody has set it up. Say that it is done in a browser.
- `api_version` above 1: the app is too old for it.
- `push_key`: what the app names when it asks for the address it is reached at while it is closed ([7](#7-notifications)).

## 2. The token

The owner makes it on the dashboard under **Settings, API tokens**, where it is shown once beside the address. Keep it in the Keychain (`kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`), nowhere else, and never in a log. Try it with `GET /api/v1/home`: 200, or 401 with `signed_out`.

Every request from now on has `Authorization: Bearer st_…`. The token does not run out.

## 3. The first screens

Read what the screen shows, and keep each answer on the device with its `ETag`:

| Screen | Read |
|---|---|
| Home | `home` |
| Pull requests | `pulls`, `pulls/past?most=100`; one: `pulls/{owner}/{name}/{number}`, its `/files` and `/iphone` |
| Runs | `runs`; one: `runs/{owner}/{name}/{id}`, while it goes on `/live`, a job's `/jobs/{job}/log` |
| Tests | `tests`; one: `tests/{owner}/{name}?test=suite::id` |
| Metrics | `metrics?repo=&days=&zone=` |
| Repositories | `repos` |
| iPhone apps | `iphone`, `iphone/{id}/icon` |
| Machines | `machines`; one: `machines/{owner}/{name}/{run}`, what a command printed: its `/commands/{number}` |
| Standards | `standards` |
| Settings | `settings`, `settings/hooks`, `audit` |
| What each state is called | `words` |

Ask again with `If-None-Match`: a 304 has no body and means that what you have is right. Pictures in a description that begin with `/api/v1/pictures/` take the same token.

## 4. Staying current

Hold one stream while the app is in front:

```
GET /api/v1/live
event: ready
data: {"version": "2027.01.02-1a2b3c4"}

event: change
data: {"names": ["pull:alex/atlas#7"]}

: beat
```

1. At `ready`, read once more what is on the screen: what was told while nobody listened is not told again.
2. At `change`, read again what the names stand for ([the list](dashboard.md#for-other-programs)), if it is on the screen, and mark the rest as old. Leave out a name you do not know; `all` means everything.
3. No byte for 45 seconds: the connection is dead. Close it and connect again.
4. It ended or did not come: again after 1 second, then after twice as long, up to 30; at once when the network is back or the app comes to the front.
5. In the background, let it go. iOS would end it anyway. In front again, begin at 1.

With `URLSession`, read the lines of `bytes(for:)`, and set `timeoutIntervalForRequest` to 60: a beat comes every 20 seconds.

A change made anywhere, in the browser or on GitHub, arrives within a quarter of a second of GitHub's webhook.

## 5. Doing something

| What | Request |
|---|---|
| Merge, close, reopen, update, revert, run again, delete the branch | `POST pulls/{owner}/{name}/{number}/{action}`, a merge with the `commit` that was shown |
| Run again or stop a run | `POST runs/{owner}/{name}/{id}/{action}` |
| Release, withdraw, nightly, one suite, check the settings | `POST repos/{owner}/{name}/{action}` |
| Quarantine a test, or let it decide again | `POST tests/{owner}/{name}`, `POST tests` |
| An iPhone app: try, go back, withdraw, release, quiet | `POST iphone/{id}/{action}` |
| Run a command on a machine | `POST machines` |
| Stop or repeat a command, stop a machine | `POST machines/{owner}/{name}/{run}/commands/{number}/{action}`, `POST machines/{owner}/{name}/{run}/stop` |
| Have every repository run another commit of standards | `POST standards/channel` |
| Settings | `PUT settings`, `PUT settings/merge-anyway` |

The answer is the thing as it is from then on: show it, without waiting for the stream. Ask before what cannot be undone, as the page does.

A refusal is `{"error": {"code": "…", "message": "…"}}`. Show the sentence, and act on the word: `moved_on` means that there is a newer commit (read the pull request again and show it), `signed_out` that the token was stopped, `needs_proof` that it takes the passcode ([below](#what-asks-for-the-passcode)), `browser_only` that only the dashboard's own page may do that. A 429 or 503 has `Retry-After`, in seconds.

### What asks for the passcode

Who may come in, your iPhones, what your Mac may be used for and what gets past a review take the dashboard's passcode, typed each time. Send it in the body of that very request, beside what the route takes, and forget it at once: never in the Keychain, in a log or in the queue of [what waits for a signal](#6-no-signal).

```json
{"name": "Watch", "proof": {"passcode": "482615"}}
```

| | |
|---|---|
| Tokens | `POST tokens/read`, `POST tokens`, `DELETE tokens/{id}`. `this` is your own |
| Devices | `POST devices/read`, `DELETE devices/{id}`, `DELETE devices` (every browser; tokens go on) |
| Sign out here | `DELETE session`: it stops your token |
| The passcode | `PUT passcode` with the new one as `passcode`; `POST passcode/check` with the proof alone |
| Passkeys | `POST passkeys/read`, `DELETE passkeys/{id}`. A new one is made in a browser |
| Which browsers ring | `POST push/read`, `DELETE push/{id}` |
| Connected programs | `POST agents/read`, `PUT agents/{id}`, `DELETE agents/{id}` |
| iPhones | `POST iphones`, `PUT iphones/{id}`, `DELETE iphones/{id}`. The iPhone that opens the profile is taken to be your token's |
| Your Mac | `POST mac/connect`, `PUT mac/settings`, `POST mac/allow` |
| The review | `POST pulls/{owner}/{name}/{number}/merge-unreviewed`, with the `commit` that was shown; `PUT settings/review` with `"on": false`. Turning it on takes none |

They are marked `x-proof` in the [description](../dashboard/openapi.json), and `proof` in `GET instance` says that this dashboard knows them. `digits` of `GET session` is how many digits to draw. `wrong_passcode` means *Not that one.*, and is not the end of your token. `wait` means that nothing is looked at for `Retry-After` seconds: count them down. With `"wrong": true` this one was looked at and was wrong; with `false` it was not looked at, so say nothing about it.

## 6. No signal

Show what is on the device, in gray, with how old it is. Buttons that need the server are gray too. **Send nothing later**: a merge or a release an hour after the tap would be wrong.

## 7. Notifications

`GET /api/v1/notices?after=<last>` has everything worth telling the owner since `last`; the name `notice` says that there is another. The app draws them itself and has its own rules for which.

**While it is closed** it is reached at an address that the dashboard it was installed from gives it, with `push_key` as `sender` ([docs/iphone.md](iphone.md#notifications-while-an-app-is-closed)). It registers that here:

```
POST /api/v1/push/app
{"endpoint": "https://…/hooks/apps/push/…", "keys": {"p256dh": "…", "auth": "…"}, "wants": ["needs", "ci", "system", "iphone", "merged"]}
```

- Send it at each launch. The last one counts, whole. `wants` are the kinds of a notice; left out, all. It belongs to the API token it came with, and goes with it. A token keeps the last 4 iPhones and 16 activities.
- `DELETE push/app` with `{"endpoint": "…"}` forgets it. `POST push/app/test` sends the web's own test and says what became of it, once in five seconds: `removed` means that the address is no more, so ask for another.
- What comes, and when, follows *Settings, Notifications*, as for a browser: at once, collected or never, and quiet hours.

What the notification service opens has the words a browser gets (`title`, `body`), and what a tap needs: `url`, a page of the dashboard; `kind`, `what`, `mood`, `repo`, `pull`, `commit`, `run` and `go`, as the notice has them, each only where there is one; and `about`: a later one about the same takes its place. `category` is `what`, or `collected`; `thread` is the repository. `badge` is how many things need the owner. `level` is `time-sensitive` for a red `main`, a failed release and a new sign-in; good news is `silent`.

**A run on the lock screen.** The type is `StandardsActivityAttributes`, with `{"what": "run", "about": "run:alex/atlas/123", "url": "/runs/alex/atlas/123"}`. The content state, whole each time:

```json
{"state": "running", "title": "atlas #41", "text": "Retries wait longer\n212 passed", "done": null, "started_at": 1798700400, "ends_at": null, "version": 1798700460000}
```

`state` is the run's own, or `ended` for one that nobody knows any more. Read the times as `Int`, not as `Date`, and leave out what has no higher `version` than what is shown. The app starts one for a run its owner watches, and registers its address with `"kind": "activity"` and its `about`: from then on the dashboard sends what changes, and the end. With `"kind": "activity_start"`, the address of its push-to-start token, the dashboard starts one by itself for each release.

## 8. The end of a token

A 401 means that the owner stopped it. Delete the token and everything that was kept, and ask for another one. When the owner signs out in the app, stop the token with `DELETE session` and the passcode, and then do the same.
