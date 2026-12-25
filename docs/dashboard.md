# The standards dashboard

One page for everything that happens after a push: what waits for you, every pull request with its conversation, changes and CI, every run live, flaky and quarantined tests, how fast CI answers, releases, and standards itself. It pushes to your phone through ntfy. It is one small container with one data directory, and it is optional: pull requests are checked the same without it, and agents never read it.

It is for one person. Whoever has the passcode can merge, release and close.

## Run it

You need a server that GitHub can reach over HTTPS, with a name for the dashboard (`ci.example.com` below).

### With Docker Compose

```bash
curl -fsSLO https://raw.githubusercontent.com/prabhask5/standards/main/dashboard/compose.yml
echo 'ADDRESS=https://ci.example.com' > .env
docker compose up -d
docker compose logs dashboard | grep 'no passcode'
```

It listens on `127.0.0.1:8080`. Point your reverse proxy at that and let it end the TLS. To listen elsewhere, add `LISTEN=0.0.0.0:8080` to `.env`.

### With Dokploy

Make it an **application**, not a compose service, so it gets Dokploy's health checks, rollbacks and domains:

1. New application, provider **Docker**, image `ghcr.io/prabhask5/standards-dashboard:latest`. (Or your copy of this repository with build type Dockerfile, build path `/dashboard`.)
2. Environment: `ADDRESS=https://ci.example.com`.
3. Volume: a named volume at `/data`.
4. Domain: `ci.example.com`, container port `8080`, HTTPS on.
5. Health check path: `/health/live`.

With [dokploy-bridge](https://github.com/prabhask5/dokploy-bridge), this description on the application puts Cloudflare Access in front of it and leaves open what GitHub, an uptime monitor and [apps](#for-other-programs) call (leave `/api/v1` out if you use none):

```
access: protected
exempt: /hooks, /api/v1
health: /health
```

### Without Docker

`npm ci && npm run build` in `dashboard/web`, then `go build` in `dashboard`, gives one program. It needs `DATA_DIR` to be a directory it can write.

## Set it up

1. **Passcode.** Open the page. It asks for the setup key, which is in the container's log, then for a passcode of your own, 6 to 12 digits, twice. The key proves that you run the server; it works once.
2. **GitHub.** Press **Connect GitHub**. GitHub shows a page that makes an App of your own with the permissions the dashboard uses; press Create, then choose the repositories it may see (all of them is the usual answer). GitHub hands the App's key back by itself. If you made one before, see [An App you have already](#an-app-you-have-already).
3. **Your phone** (optional). In Settings, enter an [ntfy](https://ntfy.sh) topic's address, subscribe to the same topic in the app, and press **Send a test push**.
4. **"Merge anyway"** (optional). When nothing of a change failed but standards or GitHub could not finish, the dashboard can still merge it, if the branch rule lets its App through. Copy the App's number from Settings into `standard.toml` of your standards repository, `[ruleset] bypass_apps = [123456]`; the reconciler does the rest. Without it GitHub refuses the merge and the dashboard says so.

5. **Tests as they end** (optional). Add a secret `STANDARDS_DASHBOARD` with the dashboard's address (`https://ci.example.com`) to your standards repository. The reconciler copies it to the others on its next run, and from then on a run's page shows every test the moment it ends, not when its suite does. `/hooks` has to be open for it, as for GitHub.

For trying it, or where no App can be made, `GITHUB_TOKEN` (a fine-grained token over your repositories) works instead of an App. There are no webhooks then: while a page is open GitHub is asked for changes every 7 seconds instead.

### An App you have already

The App's key is in `/data`. A dashboard whose data is gone (a volume with another name is a new, empty one: look for the old one with `docker volume ls` first) does not need another App. GitHub shows a key only when it is made, so give it a new one:

1. Open [your Apps](https://github.com/settings/apps), press **Edit** beside the dashboard's. Its **App ID** is at the top.
2. Under **Private keys**, press **Generate a private key**. Your browser downloads a file that ends in `.pem`.
3. In the dashboard: **Connect GitHub**, *I have an App for this dashboard already*, the App ID, the file.

The App keeps its number and its repositories, and the dashboard has GitHub send the webhooks to its address. Delete an App that was made by mistake on its own page, under **Advanced**.

**To never do this again**, set `GITHUB_APP_ID` and `GITHUB_APP_KEY` (the text of the `.pem` file; `\n` for a new line works too) on the server. A dashboard without an App then connects to that one by itself.

### Is it live?

Home says **Live** while what GitHub says and what you press reaches the page as it happens. Settings says whether GitHub's webhooks arrive, and if not, why. The usual reason is a sign-in in front of the dashboard (Cloudflare Access, for example) that also covers `/hooks`: let that path through, it checks GitHub's signature itself. Without webhooks the dashboard still works and is a few seconds behind.

## What it needs

| Setting | Default | What it is |
|---|---|---|
| `ADDRESS` | `http://localhost:8080` | Where browsers and GitHub reach it. Links in descriptions and comments to what the dashboard has lead there |
| `PORT` | `8080` | What it listens on |
| `DATA_DIR` | `/data` | Its settings, the App's key, the records of 90 days, the log |
| `GITHUB_TOKEN` | | A token to use instead of an App |
| `GITHUB_APP_ID`, `GITHUB_APP_KEY` | | The App to connect to when the data directory has none |
| `STANDARDS_REPOSITORY` | read from the repositories | The standards repository, `owner/name` |
| `GITHUB_API` | `https://api.github.com` | Another GitHub's API (GitHub Enterprise) |

Back up `/data`. Everything in it but `settings.json` can be read from GitHub again.

| Path | Answers |
|---|---|
| `/auth/…` | Signing in with the passcode, and letting apps in. Keep it behind whatever sign-in you have in front. |
| `/api/v1/…` | [The API](#for-other-programs). Nothing in it takes the passcode, so it may be open to the internet. |
| `/health` | `ok`, or 503 with one line: `the data directory cannot be written`, `the settings cannot be read`, `GitHub has not been read for 15 minutes`. For an uptime monitor. |
| `/health/live` | `ok` while the process runs. For the container's own health check. |
| `/hooks/github` | GitHub's webhooks. Each is checked against the App's secret, so it needs no sign-in in front of it. |
| `/hooks/run`, `/hooks/progress` | What the tests of a running CI run did so far. Each run shows a token GitHub signed for it. |

On a phone, add the page to the Home Screen: it opens like an app, and the bar at the bottom has everything.

**If you forgot the passcode**: stop the container, remove `passcode` from `settings.json` in the data directory, and start it. The log has a new setup key; the App and everything else stay.

## What each page is for

| Page | What it shows | What you can do there |
|---|---|---|
| Home | What waits for you: ready pull requests, a red main, a failed nightly or release, what standards held up | Merge |
| Pull requests | Every open one, in every repository. In a tab of their own the merged and closed ones, the one that ended last first, of all repositories or of one. One of them: its description as GitHub shows it (links to what the dashboard has a page for open that page, the others GitHub), its conversation with the agent's review among it, its CI, its changes with the code coloured | Merge, merge anyway, update the branch, run failed jobs again, close, reopen, revert, delete the branch |
| Runs | Every run, live. One of them: its jobs over time, each test as it ends, each failure with its place and the command that runs it alone, logs | Run again, cancel |
| Tests | Failing, flaky, quarantined and slow tests, each with its last runs | Quarantine, let one or all decide again |
| Metrics | The last 7 days, 30 days or 12 weeks, whichever suits the runs there are, or the one you choose: every run by day and by how long it took, how often main passed, time until the first failure and of a whole run against their targets, waiting for a machine, the cache, what was tried again, where the minutes go. As charts, or as numbers | |
| Repositories | Each repository: main, nightly, latest release, suites, and what the standard asks of it that is not so yet | Release (one at a time; it says which dependency updates wait and would not be in it), withdraw a release, run the nightly, run one suite on a branch, check its settings |
| Standards | The runs standards held up, and which commit every repository runs | Have every repository run another commit |
| Settings | GitHub, pushes, the apps you let in, whether patch updates merge by themselves, and the log of everything done here | |

## For other programs

The page is a client of its own API, and an app may be another: everything the page shows and does is there. An app needs only the dashboard's address, and `/api/v1` open to it. Nothing there takes the passcode, and without a token nothing is to be had but what this server is.

**[`dashboard/openapi.json`](../dashboard/openapi.json) describes all of it** (OpenAPI 3.1; a dashboard serves its own at `/api/v1/openapi.json`). It is made from the program's own types, and a client can be generated from it. It grows: fields, routes and words of a list are added, none is taken away or changes its meaning. So a client leaves out what it does not know.

**From an address to a token:**

1. `GET /api/v1/instance` answers `{"name": "standards-dashboard", "api": 1, …}`. Anything else, a page or a redirect say, means that a sign-in in front of the dashboard covers `/api/v1`.
2. The app makes a random secret (43 characters or more) and opens this in a browser of the system, on iOS an `ASWebAuthenticationSession`, so that the owner passes any sign-in in front and the passcode as always:

   ```
   https://ci.example.com/pair?name=My%20app&challenge=<base64url of the secret's SHA-256, without =>&back=myapp://paired&state=<anything>
   ```

   `back` has a scheme of the app's own; an address of the web is refused.
3. The owner is asked, and the browser goes to `myapp://paired?code=…&state=…`, or with `error=refused`.
4. `POST /api/v1/pair` with `{"code": "…", "verifier": "<the secret>"}` answers `{"token", "id", "name"}`. The code works once, for two minutes.
5. From then on `Authorization: Bearer <token>`. A token lasts for as long as it is used, ends after 90 days without, and can be removed in Settings. `DELETE /api/v1/device` is the app signing itself out.

A program no browser can come back to (a server, say) gets its code from Settings, *Make a code for an app*, and sends it without a `verifier`, with its `name`.

**Staying current.** `GET /api/v1/events` is a stream of names (`pull:owner/name#7`, `run:owner/name/123`, `repo:owner/name`, `notice`, `all`), each saying what to read again, and `here` every 15 seconds, which says only that the connection lives. After connecting again, read what is on the screen once more. Every `GET` answers with an `ETag`: send it back as `If-None-Match`, and what did not change is a `304` without a body.

**Pushes of its own.** `GET /api/v1/notices?after=<last>` is everything worth telling the owner, with its kind (`needs`, `ci`, `system`), what happened, and the repository, pull request or run it is about. The rules and quiet hours in Settings are for ntfy only: an app has its own. Leave the ntfy topic empty once an app pushes, or everything comes twice.

**Links.** In the HTML of descriptions and comments, a link to something the dashboard has a page for has the dashboard's address: `/pulls/{owner}/{name}/{number}`, `/runs/{owner}/{name}/{id}` or `/repos/{owner}/{name}`. An app that has a screen for it opens that. `pulls` beside a title or a text is the pull requests it names as `#7` that are here too.

**Doing something.** Send the `commit` that was shown with a merge: if there is a newer one by then, nothing is merged (`moved_on`). What an app does is in the log with its name.

**When something is refused**, the answer is `{"error": "<a sentence to show>", "code": "<a word to act on>"}`:

| `code` | What to do |
|---|---|
| `signed_out` | The token has ended: pair again |
| `moved_on` | Read the pull request again and show it |
| `old_code` | The code was used, or its time is over: ask for another |
| `not_so`, `bad_request` | Show the sentence |
| `not_there` | It is gone, or never was |
| `github_refused`, `github_down` | GitHub said no, or did not answer: show the sentence |
| `no_github` | The dashboard is not connected to GitHub yet |
| `wait` | Too many tries |

`GET /api/v1/words` is what the page calls each state, so that an app calls it the same.

## How it works

[ARCHITECTURE.md § The dashboard](../ARCHITECTURE.md#the-dashboard). To work on it, see [`docs/development.md`](development.md#the-dashboard).
