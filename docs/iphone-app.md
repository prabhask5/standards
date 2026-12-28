# An iPhone app on the dashboard

What an app does to show and do everything [the dashboard](dashboard.md) does, in order. It needs two things from its owner: the dashboard's address and a token. A script or a gateway does the same.

Every answer and every request is described in [`dashboard/openapi.json`](../dashboard/openapi.json) (OpenAPI 3.1), from which a client can be generated; a dashboard serves its own at `/api/v1/openapi.json`. What the names, notices and refusals mean is in [docs/dashboard.md § For other programs](dashboard.md#for-other-programs).

## 1. The address

Take what the owner typed, put `https://` before it if nothing is there, and ask, without a token:

```
GET /api/v1/instance
{"name": "standards", "version": "2027.01.02-1a2b3c4", "api_version": 1, "configured": true}
```

- Another `name`: this is something else's address.
- HTML, or a redirect: a sign-in stands in front of `/api`. Say that `/api` has to be open.
- `configured` false: nobody has set it up. Say that it is done in a browser.
- `api_version` above 1: the app is too old for it.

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

A refusal is `{"error": {"code": "…", "message": "…"}}`. Show the sentence, and act on the word: `moved_on` means that there is a newer commit (read the pull request again and show it), `signed_out` that the token was stopped, `browser_only` that only the dashboard's own page may do that. A 429 or 503 has `Retry-After`, in seconds.

## 6. No signal

Show what is on the device, in gray, with how old it is. Buttons that need the server are gray too. **Send nothing later**: a merge or a release an hour after the tap would be wrong.

## 7. Notifications

`GET /api/v1/notices?after=<last>` has everything worth telling the owner since `last`; the name `notice` says that there is another. The app draws them itself and has its own rules for which.

## 8. The end of a token

A 401 means that the owner stopped it. Delete the token and everything that was kept, and ask for another one. When the owner signs out in the app, do the same: the token itself is stopped on the dashboard.
