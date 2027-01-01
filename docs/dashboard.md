# The standards dashboard

One page for everything that happens after a push: what waits for you, every pull request with its conversation, changes and CI, every run live, flaky and quarantined tests, how fast CI answers, releases, and standards itself. It sends notifications to your phone and your computer, and opens with no signal. It is one small container with one data directory, and it is optional: pull requests are checked the same without it.

It is for one person. Whoever has the passcode can merge, release and close. Claude and other chat apps can be [connected to it](connector.md), as far as you let each.

## Run it

You need a server that GitHub can reach over HTTPS, with a name for the dashboard (`ci.example.com` below).

### With one command

```bash
standards setup dashboard
```

It asks for the address and writes two files, `compose.yml` and `.env`. Take them to your server, by any way you like, and run `docker compose up -d` there. The command sees by itself when the dashboard answers and says what is wrong until then: no DNS, no certificate, nothing behind it. It has your GitHub App from the start, and the command ends with a link to choose your passcode with.

It listens on `127.0.0.1:8080`. Point your reverse proxy at that and let it end the TLS. To listen elsewhere, add `LISTEN=0.0.0.0:8080` to `.env`.

A dashboard that is there already gets the App the same way: the command says a link, and you press *Let it* there.

### With Docker Compose alone

```bash
curl -fsSLO https://raw.githubusercontent.com/prabhask5/standards/main/dashboard/compose.yml
echo 'ADDRESS=https://ci.example.com' > .env
docker compose up -d
docker compose logs dashboard | grep 'no passcode'
```

### With Dokploy

Make it an **application**, not a compose service, so it gets Dokploy's health checks, rollbacks and domains:

1. New application, provider **Docker**, image `ghcr.io/prabhask5/standards-dashboard:latest`. (Or your copy of this repository with build type Dockerfile, build path `/dashboard`.)
2. Environment: what is in the `.env` that `standards setup dashboard` wrote, or `ADDRESS=https://ci.example.com` alone.
3. Volume: a named volume at `/data`.
4. Domain: `ci.example.com`, container port `8080`, HTTPS on.
5. Health check path: `/health/live`.

With [dokploy-bridge](https://github.com/prabhask5/dokploy-bridge), this description on the application puts Cloudflare Access in front of it and leaves open what GitHub, an uptime monitor, [apps](#for-other-programs) and [connected agents](connector.md) call, and [the demo](#the-demo), and lets people you [share an app](iphone.md#sharing-an-app) with open their page (leave out `/api/v1` if you use no app, `/demo` if nobody but you is to see one, `/get` if you share no app, and the last four if you connect no agent). Each of these checks for itself who asks:

```
access: protected
exempt: /hooks, /api/v1, /demo, /get, /mcp, /oauth/token, /oauth/register, /.well-known
health: /health
```

### Without Docker

`npm ci && npm run build` in `dashboard/web`, then `go build` in `dashboard`, gives one program. It needs `DATA_DIR` to be a directory it can write.

## Set it up

1. **Passcode.** Open the link the command gave you. (Without the command the page asks for the setup key, which is in the container's log.) Then for a passcode of your own, 6 to 12 digits, twice. The key proves that you run the server; it works once. Then it offers a passkey (Face ID, Touch ID or a security key), which you can also add later or never.
2. **GitHub.** With the command it is connected already. Else press **Connect GitHub**. GitHub shows a page that makes an App of your own with the permissions the dashboard uses; press Create, then choose the repositories it may see (all of them is the usual answer). GitHub hands the App's key back by itself. If you made one before, see [An App you have already](#an-app-you-have-already).
3. **Your phone** (optional). On an iPhone, open the dashboard in Safari, press **Share**, then **Add to Home Screen**, and open it from there: only then may it ring. In **Settings, Notifications** switch on **On this device** and allow what the system asks, then press **Send a test**. A computer's browser works the same without the Home Screen. Below it you choose what is told at once, collected or never, and when not. The sign before each says what kind of news it is: ✅ a pull request is ready, main is green again, a release is out, an update merged by itself; ⚠️ standards or GitHub could not finish something; ❌ something failed, with the tests that did. A tap opens the page it is about. With [iPhone apps](iphone.md) it says that a version can be installed, that one opens for 30 days or less, and what Apple wants, and a tap leads there; each app can be made quiet on its repository's page.
4. **"Merge anyway"** (optional). When nothing of a change failed but standards or GitHub could not finish, the dashboard can still merge it. Turn it on in Settings, under **Merging by itself**. The reconciler then has every repository's branch rule let the dashboard's App through, on pull requests only, and Settings shows how far it is. Turn it off the same way. Another App needs nothing of you.
5. **Review before merging** (optional). Turn it on in Settings, under **Merging by itself**, and no pull request with more than ten changed lines of code is merged before [fresh agents](../ARCHITECTURE.md#the-review) have read it, used it and looked at its screens. Your agents start them by themselves; what they found is on top of the pull request's page. The reconciler has every branch rule ask for the check `standards / review`, for which the App needs the right that *Green without another machine* below is about. You are asked only where a finding is open or nobody came: **Merge without a review** and **Merge with 1 finding open** are yours alone, and no agent can turn the switch off.
6. **Tests as they end** (optional; the command did it). Add a secret `STANDARDS_DASHBOARD` with the dashboard's address (`https://ci.example.com`) to your standards repository. The reconciler copies it to the others on its next run, and from then on a run's page shows every test the moment it ends, not when its suite does. `/hooks` has to be open for it, as for GitHub.

7. **Green without another machine** (an App from before). The last job of a run only adds up what the others did, and still waits for a machine. The dashboard says it at once where its App may write checks. A new App may; for an older one Settings says so, with a button to GitHub's page: under **Repository permissions** set **Checks** to **Read and write** and press **Save changes**. GitHub then asks you to accept it: [your installed Apps](https://github.com/settings/installations), **Review request**. The reconciler has the branch rules ask for the dashboard's check, `standards / required`, and for the job's again whenever the dashboard does not answer.
8. **More free machines** (optional). For jobs that are too long for GitHub: **Settings → Free machines** says what [other services](machines.md#other-services) give for nothing and how to come to a key, tries everything there once, and uses them from then on.

**Agents link to it.** With its address in `standard.toml`, `[dashboard] address`, an agent that has the [agent kit](agent-kit.md) gives you the dashboard's links instead of GitHub's for pull requests, runs and repositories, from its next session on and as long as the dashboard answers. `/api/v1/instance` tells it so: where that path is open, it says that the dashboard is there and nothing else.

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
| `APPLE_PUSH_KEY`, `APPLE_PUSH_KEY_ID`, `APPLE_TEAM_ID` | | Your key for notifications from Apple, in place of the one that `standards setup iphone` brings: the text of the `.p8` file (`\n` for a new line works too), its Key ID and your Team ID |
| `SETUP_KEY` | made at the first start, and in the log | The key the first passcode is chosen with; `standards setup dashboard` writes one, and gives you a link with it |
| `STANDARDS_REPOSITORY` | read from the repositories | The standards repository, `owner/name` |
| `GITHUB_API` | `https://api.github.com` | Another GitHub's API (GitHub Enterprise) |
| `RESET_PASSCODE` | | `1` takes the passcode away at the next start, once ([below](#passcode-passkeys-and-devices)) |

Back up `/data`. Everything in it but `settings.json`, `access.json`, `services.json`, `push.json` (the key notifications are signed with), `apple-key.json` (yours from Apple), `relay.json` and `app-phones.json` (which iPhone apps ring) can be read from GitHub again.

| Path | Answers |
|---|---|
| `/api/v1/…` | [The API](#for-other-programs), for the page and for your apps; signing in is in it too. Every route looks for itself who asks, and wrong passcodes are slowed down, so it may be open to the internet. |
| `/health` | `ok`, or 503 with one line: `the data directory cannot be written`, `the settings cannot be read`, `GitHub has not been read for 15 minutes`. For an uptime monitor. |
| `/health/live` | `ok` while the process runs. For the container's own health check. |
| `/hooks/github` | GitHub's webhooks. Each is checked against the App's secret, so it needs no sign-in in front of it. |
| `/hooks/gate` | `ok`. The reconciler asks here whether the dashboard is there to say the gate, so a sign-in must not be in front of it. |
| `/demo` | [The demo](#the-demo). It has nothing of yours, so it may be open to the internet. |
| `/hooks/apps` | Your [iPhone apps](iphone.md), for whoever cannot sign in: runs of standards, by GitHub's word; iOS, by a link that is good for ten minutes; an app that asks for a newer version, by the key signed into it; an iPhone that is being added, by an address that is good once. |
| `/hooks/run`, `/hooks/progress` | What the tests of a running CI run did so far. Each run shows a token GitHub signed for it. |
| `/hooks/machines` | The [machines](machines.md) that `standards machine` hires. A machine shows a token GitHub signed for its run, and who hired it the secret it was started with. |

On a phone, add the page to the Home Screen: it opens like an app, and the bar at the bottom has everything.

### Passcode, passkeys and devices

- **The passcode** has 6 to 12 digits, and its last digit sends it. After five wrong ones it is not looked at for 30 seconds, then for twice as long each time, up to an hour. Everybody's wrong ones count together, a restart does not forget them, and a passkey or a device that is signed in goes on working meanwhile. **Settings, Passcode** changes it.
- **A code from before** goes on working if it has 6 to 12 digits. Another one lets you in once more, and then you choose a passcode.
- **If you forgot it**, start the container once with `RESET_PASSCODE=1`. It takes the passcode away and nothing else: devices, passkeys and tokens stay. A device that is signed in is asked for a new one; otherwise the log has a new setup key. It is obeyed once, so nothing happens if you leave it set.
- **A passkey** is optional, belongs to this address, and needs HTTPS. The passcode always works too.
- **The lock** is each device's own and off until you want it: after 0, 1, 5 or 60 minutes out of sight it asks for the passcode or the passkey. It opens with no signal, because the device keeps what 600,000 rounds of PBKDF2 make of the passcode.
- **Settings, Devices** has every browser that is signed in. One that is signed out is at the door at once.

### With no signal

The dashboard opens with what it showed last, in gray, and says how old that is. Nothing can be pressed then, and nothing is sent later: a merge an hour late would be wrong. When the signal is back, everything is read again by itself. If you sign out meanwhile, this device forgets everything at once and your server is told later. A new version of the dashboard says so, and is loaded when you press **Reload**.

## The demo

`/demo` is the whole dashboard over a few invented repositories, to show it to somebody or to look at it yourself. It runs in the browser alone: nothing in it reaches your server's data or GitHub, and it works with no signal once it was open. A new version of it is loaded by itself as you open it.

**Settings, Demo mode, Open** leads there, or the address itself, for somebody who is not signed in. It lasts in that tab until you close it or press **Exit**.

Every page of it is the dashboard as it is, in the light your device has. A small sign says *Demo · Journeys · Exit*; it folds into a dot at the right edge as soon as you touch the page, and a tap on the dot opens it again.

**Journeys** has the list of them. Each is one story from its beginning to its end, and plays by itself like a video: the first evening, a red morning, a pull request from red to main, what can stand in its way, however a run can go, a release, tests and numbers, an app on your iPhone, a tunnel, machines for agents, a job of your own, more free machines, looking after it all, what follows a failed night, and a busy day in both lights. Together they show everything the dashboard can look like and every way it moves.

- The bar at the top says what is happening. Its keys are a music player's: the journey and the part before, pause, the next part and the next journey. Within three seconds of a beginning, back goes to the one before; later it begins this one again.
- The line below them is the whole journey, cut into its parts. Tap a part to go there, or draw along the line to see their names.
- The two arrows fold the bar into the same dot, with the line as a ring in it. A tap opens it again.
- Touch the page, and everything stands still; touch it again, and it goes on.
- The door ends the journey and leaves you where it was: press what you like. **Journeys** has the list again, and goes on where you stopped.

On a phone, add `/demo` to the Home Screen to see it as an app.

## Is it right?

The look is checked in the demo. Everything else a program can check, against the dashboard that runs:

```bash
export STANDARDS_TOKEN=st_…                                           # Settings, API tokens
python3 dashboard/qa.py https://ci.example.com                       # reads only
python3 dashboard/qa.py https://ci.example.com --minutes 10          # and listens to the stream for ten minutes
python3 dashboard/qa.py https://ci.example.com --press owner/name    # and tries the buttons
```

How the pages look over real data, which is longer and odder than the demo's, is seen with `python3 dashboard/look.py https://ci.example.com`: this checkout's interface on your computer, reading from there and changing nothing. With `--walk DIR` it goes through every page as an iPhone and as a computer, leaves pictures, and says what is cut off, broken or slow.

It compares every answer with [the description](../dashboard/openapi.json) and, with a `GITHUB_TOKEN`, with GitHub. Stop the token afterwards. With `--press` it makes a branch and a pull request of its own in that repository, uses the buttons on them, and takes them away. It never merges, releases, or touches anything that was there.

## What each page is for

| Page | What it shows | What you can do there |
|---|---|---|
| Home | What waits for you: ready pull requests, a red main, a failed nightly (until its fix is being checked) or release, what standards held up, an iPhone app that can be installed or runs out, what Apple wants | Merge |
| Pull requests | Every open one, in every repository. In a tab of their own the merged and closed ones, the one that ended last first, of all repositories or of one. One of them: its description as GitHub shows it (links to what the dashboard has a page for open that page, the others GitHub; pictures show in a private repository too), what fresh agents found in it, its conversation, its CI, its changes with the code coloured, and where it changes an [iPhone app](iphone.md) the app: what looks different, before and now | Merge, merge anyway, merge without a review, update the branch, run failed jobs again, close, reopen, revert, delete the branch, try the app on your iPhone |
| Runs | Every run, live. One of them: its jobs over time, each test as it ends, each failure with its place and the command that runs it alone, logs. Of a nightly that failed also [what is left of it](#a-nightly-that-failed) | Run again, cancel, check the fix of a nightly |
| Tests | Failing, flaky, quarantined and slow tests, each with its last runs | Quarantine, let one or all decide again |
| Metrics | The last 7 days, 30 days or 12 weeks, whichever suits the runs there are, or the one you choose: every run by day and by how long it took, how often main passed, time until the first failure and of a whole run against their targets, waiting for a machine, the cache, what was tried again, where the minutes go. As charts, or as numbers | |
| Repositories | Each repository: main, nightly, latest release, suites, what the standard asks of it that is not so yet, and its iPhone app: the version, what each iPhone has, until when it opens | Release (one at a time; it says which dependency updates wait and would not be in it), withdraw a release, run the nightly, run one suite on a branch, check its settings; of an iPhone app go back to an earlier version, withdraw the newest, release what is in none, turn its pushes off |
| iPhone apps | Your [iPhone apps](iphone.md), your iPhones, and whom you [share apps](iphone.md#sharing-an-app) with: what they have, and until when it opens | Install, update and renew; share apps with somebody, copy their link, allow their new iPhone, stop sharing |
| Your Mac | [Your own Mac](mac.md), under Machines: how it stands, its iPhones live, every command and what it prints, who waits, the past week | Stop one or all, turn an iPhone off, pause it, move who waits, connect it and say what it may be used for (Settings → Your Mac) |
| Machines | The [machines that stay](machines.md): yours and your agents'. One of them: each command and what it prints, the ports of its servers, the pictures an agent fetched, and the files a command was to keep, for a week also after the machine has ended. Who waits for one, and what for | Move somebody to the front of the line or take them out; run a command, on the machine that is there for the branch or a new one, and be told when it ends; run it again, stop it, download what it left, end a machine |
| Standards | The runs standards held up (those in which nothing of the repository failed; the metrics count the same), and which commit every repository runs | Have every repository run another commit |
| Settings | A list, with a page behind each row: notifications, the lock of this device, the passcode and passkeys, devices, API tokens, GitHub, [the other services with free machines](machines.md#other-services), whether Dependabot's patch updates merge by themselves once everything passed, and whether its minor ones do (in private repositories too; both are off until you switch them on, and a minor one below 1.0 or a major one always waits for you), whether "Merge anyway" is on, whether fresh agents review a change before it is merged, and the log of everything done here | |

A **release that failed** is under Needs you until a newer one runs or is out, and for a week at most. Of several that failed only the newest is there.

### A nightly that failed

It is under **Needs you** until you merge a fix. From then on it goes by itself, with or without the dashboard ([how](../ARCHITECTURE.md#after-a-failed-night)); here you can watch it:

1. Main's own run ends. What passed there, or on the pull request, is proved already.
2. **Checking the fix**: only what is left runs again, in a run named after it ("Nightly fix: browser, restore@fedora"). The nightly is no longer under Needs you. The repository's Nightly row leads to that run, and the two runs to each other.
3. **Nightly fixed**, with a link to the run that proved each suite. A notification says so, and the issue on GitHub closes. Or something still fails: then the nightly is back under Needs you with only what is left, and a notification names the first tests.

**A night can fail because of standards itself**: its newest version passed here with some suites left out, and one of those is red now. A few hours after the night it is known, since what failed was run once more with the version of the last green night. Then it is not under Needs you, the Nightly row says *standards has to mend it*, and it counts as held up by standards. It is checked again by itself when that is done.

The nightly run itself stays failed among the runs and in the numbers. The next night's result takes the place of all this.

On the failed nightly's page, **Check the fix** starts the same check now: for a merge standards does not connect with the suite, or after you cancelled one. It is greyed while nothing was merged since.

## Connected agents

Claude and other chat apps can read the dashboard's links and act on them. **[docs/connector.md](connector.md)** says how to connect one, what it can do and what it never can.

## For other programs

The page is a client of its own API, and an app may be another: everything the page shows and does is there. An app needs only the dashboard's address and a token, and `/api/v1` open to it. **[How an iPhone app uses it](iphone-app.md)**, step by step.

**[`dashboard/openapi.json`](../dashboard/openapi.json) describes all of it** (OpenAPI 3.1; a dashboard serves its own at `/api/v1/openapi.json`). It is made from the program's own types, and a client can be generated from it. It grows: fields, routes and words of a list are added, none is taken away or changes its meaning. So a client leaves out what it does not know.

**A token** is made in **Settings, API tokens**, which shows it once, beside the address. It begins with `st_`, goes with every request as `Authorization: Bearer st_…`, does not run out, and is stopped in the same place. By itself it can do whatever the page can but decide who comes in: devices, tokens, passkeys, the passcode, connected programs, your iPhones, your Mac's settings, and what is merged without [its review](../ARCHITECTURE.md#the-review). That it can do **with your passcode**, sent with each such request as `"proof": {"passcode": "…"}` in its body ([how](iphone-app.md#what-asks-for-the-passcode)). Wrong ones count with everybody's.

`GET /api/v1/instance` needs none and answers `{"name": "standards", "version": "…", "api_version": 1, "configured": true, "push_key": "BPsJ…", "proof": ["passcode"]}`. Anything else, a page or a redirect say, means that a sign-in in front of the dashboard covers `/api/v1`.

**Staying current.** `GET /api/v1/live` is one stream of server-sent events that goes on for as long as you hold it:

```
event: ready
data: {"version": "2027.01.02-1a2b3c4"}

event: change
data: {"names": ["pull:alex/atlas#7", "notice"]}

: beat
```

`ready` comes first and names the program: another version after a deployment. `: beat` comes every 20 seconds; without a word for 45, connect again. Each name says what to read again:

| Name | What to read again |
|---|---|
| `pull:owner/name#7` | That pull request, its conversation, changes and run; the lists of open and of past ones; home |
| `run:owner/name/123` | That run, its jobs, their steps and tests, and logs; the runs; home, tests, metrics and standards |
| `live:owner/name/123` | What the jobs of that running run have done so far: the step each is at, the steps that have ended, and its tests as they end (`runs/owner/name/123/live`) |
| `repo:owner/name` | That repository in the list and at home; its runs and tests; standards |
| `iphone` | The iPhone apps, their versions, icons and signatures, and what a pull request makes of one (`pulls/owner/name/7/iphone`); home |
| `notice` | The notices |
| `settings`, `log`, `standards` | The settings; `audit`; which commit of standards is in use |
| `agents`, `devices`, `tokens`, `passkeys` | Who may come in and which devices ring, for the page |
| `machines` | GitHub's machines that stay: whose each is and what it does, whether there is room for one more, and what is left of the free minutes ([docs/machines.md](machines.md)) |
| `github` | How GitHub is read: home's `synced` and `deaf`, and `settings/hooks`. At most once a minute |
| `first` | How far the first reading of GitHub is (home) |
| `all` | Everything: too much changed at once, or you did not keep up |

What it promises:

- **Nothing the API answers changes without a name**, so a client that reads again only what is named misses nothing. The exception is what only the clock changes: the days and weeks of metrics, and what is over after days (a quarantine by hand).
- **A name comes within 200 ms** of GitHub's webhook or of a job's report. What happened without a webhook is found within a minute or so; a run that goes on is looked at for that as a whole, its jobs and what they wrote down, for as long as somebody listens. A job is answered as far as its webhook had it, even while GitHub's own answers are behind; for the rest of what is read from GitHub, the name comes once more two seconds later. A run that failed is named at once and stays `running` until its record says whose failure it was, a second or two later; then it is named again.
- **A job tells its steps and tests itself**, every two seconds while there is something new. GitHub has no webhook for a step.
- **Names that come within 50 ms are sent together**, each once, in one event.
- **It is one connection for hours.** A stream ends at once when its token is stopped. A deployment ends it too: connect again.
- **Nothing on the way may hold it back**: it says `Cache-Control: no-cache, no-transform`, which keeps Cloudflare from compressing it, and it is never silent for long enough to be cut off (Cloudflare's limit is 100 seconds).

After connecting, read once more what you show: what was told while nobody listened is not told again. Leave out names you do not know. Every `GET` answers with an `ETag`: send it back as `If-None-Match`, and what did not change is a `304` without a body.

A **gateway** between the dashboard and several phones needs one token and one stream: it reads again what is named and hands on what changed.

**Notifications of its own.** `GET /api/v1/notices?after=<last>` is everything worth telling the owner, with its kind (`needs`, `ci`, `system`, `iphone`, `merged`), its mood (`good`, `caution`, `bad`: how to look), what happened, and the repository, pull request or run it is about. `go` is a button that leads somewhere else, to where an app is installed for example. The rules and quiet hours in Settings are for what is sent to a phone, to the web app and to a closed iPhone app; what an app shows by itself from the notices goes by rules of its own. Turn the web app's off on a phone that has such an app, or everything comes twice.

**An iPhone app that is closed** is reached through the dashboard it was installed from, which has a key of yours from Apple ([docs/iphone.md](iphone.md#notifications-while-an-app-is-closed)). An app of this dashboard registers the address it got there (`POST /api/v1/push/app`) and hears from then on what a browser hears, by the same rules, of the kinds it wants. It is sealed for the iPhone as for a browser. [docs/iphone-app.md](iphone-app.md#7-notifications) has the rest.

**Links.** In the HTML of descriptions and comments, a link to something the dashboard has a page for has the dashboard's address: `/pulls/{owner}/{name}/{number}`, `/runs/{owner}/{name}/{id}` or `/repos/{owner}/{name}`. An app that has a screen for it opens that. `pulls` beside a title or a text is the pull requests it names as `#7` that are here too.

**Doing something.** Send the `commit` that was shown with a merge: if there is a newer one by then, nothing is merged (`moved_on`). What an app does is in the log with its name.

**When something is refused**, the answer is `{"error": {"code": "<a word to act on>", "message": "<a sentence to show>"}}`, with `Retry-After` where it helps to wait:

| `code` | What to do |
|---|---|
| `signed_out` | The token was stopped: ask for another |
| `moved_on` | Read the pull request again and show it |
| `not_so`, `bad_request` | Show the sentence |
| `not_there` | It is gone, or never was |
| `github_refused`, `github_down` | GitHub said no, or did not answer: show the sentence |
| `no_github` | The dashboard is not connected to GitHub yet |
| `needs_proof` | A token may do that only with the passcode: ask for it and send the request again |
| `wrong_passcode` | Not that one. The token is still good |
| `no_passcode` | None was chosen yet, so there is none to send |
| `browser_only` | A browser's own: no token may, with the passcode either |
| `app_only` | Only an app with a token may: it says where its iPhone is reached |
| `wait` | Too many tries: `Retry-After` says for how many seconds. For a passcode sent with a token, `wrong` says whether this one was looked at |

`GET /api/v1/words` is what the page calls each state, so that an app calls it the same.

## How it works

[ARCHITECTURE.md § The dashboard](../ARCHITECTURE.md#the-dashboard). To work on it, see [`docs/development.md`](development.md#the-dashboard).
