# Machines

A computer can be too small for a build, or no system for a test. GitHub's runners are large, and there are Macs among them; [other services](#other-services) have free machines that stay for days. With standards anybody who may push to a repository, an agent above all, has one that stays and does what it is told, as if it were here:

```bash
standards machine run -- cargo build --release      # Linux: Docker, KVM, Android's tools
standards machine run --mac -- xcodebuild …         # a Mac: Xcode, an iPhone that is on, AXe that taps it
```

The command is what you ask for; the machine comes with it. The first command of a checkout starts one and takes a minute or more; the next ones go to the same machine and begin at once, also beside each other. The machine has the repository's toolchains, packages and browsers, as its CI has them. It needs nothing but the sign-in of [`gh`](https://cli.github.com) and a repository of the standard: no agent, editor or server in particular.

**Your own Mac** can be used too, for what needs an iPhone and for nothing else: [docs/mac.md](mac.md), with the word `mymac`.

| Command | |
|---|---|
| `standards machine run [--mac] [--no-files] -- COMMAND` | Sends the checkout as it is, committed or not, and runs the command in the same folder there. Its output comes as it is printed, and its exit code is the command's. Several can run beside each other |
| `… run --serve PORT -- COMMAND` | It is a server: once it answers, its port is open here as with `open`, until this is stopped, and the server with it |
| `… run --detach -- COMMAND` | Does not wait for its end. `standards machine follow [NUMBER]` shows what it prints and gives back its exit code, also from another shell and hours later; once the machine has ended by itself, for another hour |
| `… run --keep PATH …` | The files, packed at most 90 MB, stay on the dashboard for a week once the command has ended, also when the machine is gone. The command ends here once they are there |
| `… run --long` | It may take longer than the 5 hours 50 a machine of GitHub's stays: it goes to one of [another service](#other-services), where the owner connected any |
| `… run --on SERVICE` | Where a new machine comes from: `github`, `freestyle` or `instabox`. Without it GitHub, and another where GitHub has no room |
| `… run --no-wait` | Where no machine is free it ends with 3 at once, and does not wait in line |
| `… run --wait TIME` | How long to wait for a machine, at most an hour (`10m`); `0m` for as long as it takes. A Mac is waited for 3 minutes unless you say, and the command then ends with 3 |
| `… run --hold TIME` | The machine stays this long after each command, at most an hour (`30m`), also when CI waits for a runner. `0m` lets it go |
| `standards machine start [--mac] [--long] [--on SERVICE] [--no-wait]` | Starts it and waits until it is ready, to have it later without a wait |
| `standards machine open [--mac] PORT` | A port of it at `http://127.0.0.1:PORT` here, until it is stopped: the page or the API of what runs there. `--at` takes another port here, and `--host NAME` asks by a name where a program answers to its own alone |
| `standards machine up SUITE [--system NAME]` | Makes the [virtual machines](ci-toml.md#scenarios) of a suite there, goes through its steps and leaves them up. A step that fails ends it, and they stand as they were then |
| `standards machine get [--mac] [--to DIR] PATH …` | Files and folders from there: pictures, a build |
| `standards machine list`, `standards machine stop` | This checkout's machines, one of each system; ends them |

`run` and `open` take `--in NAME`: the virtual machine `up` left under that name. A command runs in it as root.

- **What git ignores is not sent**, so no secret in an `.env` leaves this computer. Over there it stays between commands: the second build is quick. What a command changes in files of the repository is there until the next command brings the checkout again; `get` fetches it.
- **It ends** ten minutes after its last command (a Mac that has had none yet, after 25) (a server that runs is none, a request to it is), after 5 hours 50 at the latest, and at once with `stop`.
- **Where none is free, the command waits its turn** and starts by itself: it says which one it is in line, what it waits for and since when. An agent's time limit may cut it off meanwhile: the place is kept for ten minutes, a Mac's for 35, and the same command goes on with it, or finds the machine ready. With `--no-wait` it ends with 3 at once instead. **A Mac is waited for 3 minutes**, because GitHub can take much longer to give one and work goes on without it: ask again later, at most every 20 minutes. It has Xcode, an iPhone that is on and AXe, and nothing else of the repository's is got ready there first: what your command needs, it installs.
- **A pull request comes first.** While CI waits for a runner no machine is started, and one that has had no work for a minute goes; one that took longer to get ready is left for as long as that took, ten minutes at most. After CI, each repository has one turn after the other, so ten commands of one hold up nobody. What GitHub drops is asked for again and keeps its place. One that came and was turned away (`machine.yml` of another standards than the repositories watched call) ends as `refused`, with why, and none is asked for again.
- **What no waiting helps is said at once**, and the command ends with 3: this month's free minutes are used up, a service is not connected, the repository's workflow file is an older one.
- **A new version of the dashboard ends nothing.** What runs goes on, and what it prints meanwhile comes afterwards.
- **To try an app** on it, `--hold 30m` with the first command: you look at a picture or think, and the machine with everything that runs there is still yours. One machine can be held at a time, because it is a runner CI does not get.
- **Nothing costs money.** A public repository's machines are free. A private one's use the 2,000 free minutes a month, a Mac's ten times as fast; with none left, none is started.
- **It works for its own repository alone**, as GitHub's terms ask, and it has no secret of it.
- **Only the owner sees what runs there**, on the dashboard's page *Machines*: whose it is, by repository and branch, each command and what it printed, the pictures that were fetched from it, buttons that end a command or the machine, and who waits in line: there anybody can be moved to the front or taken out. The owner can run commands there too, or on a machine of their own ([docs/dashboard.md](dashboard.md)). The run's log, which anybody can read where the repository is public, says only that there was a machine. So a secret does not belong in a command.

## Other services

GitHub ends a job after six hours, has no machine to spare while CI waits, and counts a private repository's minutes. Two services have Linux machines for nothing too. The owner connects them on the dashboard, under **Settings → Free machines**: each has a page there that says what one gets, what to do for it step by step, and where to paste its key.

| | Machine | For nothing | Good to know |
|---|---|---|---|
| [Freestyle](https://www.freestyle.sh) | 4 cores, 8 GB, Ubuntu 24.04 | 50 hours a month | No card is needed. When the hours are used up it stops |
| [InstaBox](https://instabox.sh) | 4 cores, 8 GB, Debian 13 | No limit of hours | Wants a card, which it says it does not charge. Slower after about an hour at full load, and it rests for some minutes after 8 hours of work |

- **It is a machine like any other.** The same commands, the same page, the same files. `list` says of which service it is.
- **GitHub goes first**, then Freestyle, then InstaBox: the next one is used where the one before has no room, or with `--long` or `--on`. A Mac comes from GitHub alone.
- **It sleeps when it has nothing to do**, after two minutes, with everything that runs there, and the next command wakes it within seconds. Asleep it uses no hours. After three days without a command it ends, or sooner where another job needs its place.
- **Nothing costs money.** A month's hours are counted, and past 95 % of them no machine is started. Before each machine InstaBox is asked whether the account is still on the plan that is free, and on any other it is not used.
- **Private repositories stay out** until the owner lets them in, for each service by itself: their code would lie on somebody else's computer. A machine never has a token of GitHub's: a private repository's files are brought to it by the dashboard.
- **Everything is tried before one is used.** With a new key the dashboard starts a machine on the real service, sees whether it reaches the dashboard and has Git, Python, Docker and an administrator, puts it to sleep, wakes it and removes it, and shows how each went. **Check again** does it anew.
- **There may be no KVM**, so no Android emulator and no `up`; the check says so. A repository's Node, Go, Rust, packages and browsers are put on the machine when it starts, which takes some minutes the first time.

Whoever starts one from a checkout shows that they may write to the repository by pushing a name there, `refs/standards/machines/…`, with an empty commit; where a session may push branches alone, a branch `standards/run-machine-…`. The dashboard looks at it and takes it away; no workflow starts for it, and nobody sees it among the branches.

## When to use one

| You want | Use |
|---|---|
| To know whether a change is good | A push. CI does all of it, on more machines than one |
| One suite this computer cannot run | `standards run <suite> --on ci`: nothing to start or stop |
| A whole build, an app with its services, an emulator, a program that needs root or could break something | `standards machine run -- …` |
| A page or an app on an iPhone, tapped and photographed | `standards machine run mymac -- iphone …`, where the owner [connected a Mac](mac.md) |
| Xcode with commands of your own | `standards machine run --mac -- …`; for the repository's own app `standards iphone open` |
| To use what an end-to-end suite tests: a whole server, to break, reboot or cut off from the network | `standards machine up <suite>`, then `run --in` and `open --in`. The machine around it stays within reach |
| Work of many hours: a fuzzer, a benchmark, a large migration | `standards machine run --long --detach --keep <results> -- …`, then `follow` |
| Something small, or many short commands in a row | This computer. Each command on a machine sends the checkout first, and `--no-files` leaves that out |

- **Ask for it before you need it.** `standards machine start` in the background, and go on meanwhile: GitHub may take minutes, for a Mac above all. Whoever has a time limit for its commands may be cut off while it waits; the same command again goes on with the machine that was asked for.
- **Put what belongs together into one command**, in quotes: `standards machine run -- 'make && ./try.sh'`. Each command is a shell of its own; files, containers and what was started in the background stay.
- **On a Linux machine you are root** (`sudo` without a password), under systemd, and the machine is thrown away afterwards. So a program that changes the system it runs on can be tried there as on a server, as long as it is this repository's own. It cannot be restarted: for that, and for other distributions, a suite has virtual machines, which `up` leaves to you.
- **When it waits, let it wait**, or go on with something else and ask again: the place is kept. When it ends with 3 it says why: a Mac was not there in time (ask again later), no waiting helps, or the owner took it out of the line. Then do it here, or leave it to CI.
- **`stop` when you are done**, so that a pull request has the runner.

For one suite of `tests/ci.toml`, `standards run <suite> --on ci` is simpler: it needs no machine that stays.

## How the two meet

Neither can call the other: a runner has no address, and neither has a laptop or an agent's sandbox. So both call a **host**. `standards machine` uses the [dashboard](dashboard.md) as its host, at `[dashboard] address` in `standard.toml` (or `STANDARDS_DASHBOARD`). A program can also be a host of its own; that is the rest of this page.

```mermaid
sequenceDiagram
  participant A as an agent
  participant H as the host
  participant G as GitHub
  participant M as the machine
  A->>G: start ci.yml with system, address, session
  G->>M: a runner
  M->>H: POST /hello, with GitHub's word on the run
  H-->>M: a key
  M->>H: POST /state preparing … ready
  A->>H: a command
  M->>H: POST /next
  H-->>M: the command
  M->>H: POST /said, /came
  H-->>A: its output and exit code
  M->>H: POST /state ended
```

**Who may use a machine**: the agent makes a secret and starts the run with that secret's SHA-256 as `session`. GitHub lets only somebody start it who may write to the repository, and signs for the machine which run it is. The dashboard then lets in whoever shows the secret. Nobody signs in anywhere else, and nothing in the inputs is secret.

The dashboard keeps what passes in its data directory, and a file on its way until it is fetched, so a machine goes on when the dashboard is replaced. An hour after a machine has ended all of it is gone; a week after, where it left files or pictures or the owner started it.

## Where the dashboard cannot be reached

A command and a machine meet at the dashboard. A session that may go only to some addresses, as a chat on claude.ai, has to be let there: on claude.ai under *Settings → Capabilities → Allow network egress*, add the dashboard's host (`ci.example.com`) to the allowed domains, and begin a new chat. Nothing else is needed.

Until then GitHub can carry it. Make a **private** repository `standards-line` in your account, empty (the dashboard's *Settings → Free machines* has a button for it), and give the session access to it like to the one it works in. `standards machine` finds by itself that the dashboard cannot be reached, says so, and goes on over GitHub: a question is a commit on a branch there, and the dashboard answers with another. Each takes two or three seconds more, and at most 20 MB go at once; `show` needs the network. The branches go away two hours after the last word.

It gives nobody more than they had: a question over GitHub needs the same proof as one over the network, and whoever cannot push to that repository cannot ask.

# A host of your own

For a program that has a server and wants machines of its own kind: other files, a terminal, forwarded ports. This is the interface, version 1. Fields are added and never change their meaning; leave out what you do not know. [`tests/fakes/machine/host.py`](../tests/fakes/machine/host.py) is a whole one in two hundred lines.

## Starting one

First ask the dashboard whether there is room. `GET /api/v1/machines` says it to whoever has a token:

```json
{"minutes": {"used": 128, "included": 2000, "left": 1872, "again": "2027-01-01T00:00:00Z", "mac_is": 10, "counted": "2026-12-26T06:40:00Z"},
 "linux": {"going": [{"repo": "alex/atlas", "run": 123, "system": "linux", "created": "…", "state": "works", "branch": "faster-import", "what": "cargo build", "since": "…", "url": "…"}], "most": 10, "waits": 0, "room": true},
 "macos": {"going": [], "most": 3, "waits": 1, "room": false, "why": "CI waits for a runner"}}
```

- **`room`** false: do not start one now. The event `machines` of the dashboard's stream says when to look again.
- **`waits`** above 0 while a machine of yours has had no command for a minute: end it, because a pull request waits for its runner.
- **`minutes`** matter to a private repository only; a public one's machines cost nothing. A minute of Linux counts one, a Mac's `mac_is`. With none left, start none: GitHub would refuse it or, where the account allows spending, charge for it. `again` is when the count starts anew. They are counted from the jobs of the private repositories, at most five minutes old.

`GET /hooks/machines?system=linux&private=false` says only `{"room": true, "why": "", "on": "github", "never": false}`, to anybody. `never`: no waiting helps. (`standards machine` waits in the dashboard's line where there is none; a host of its own asks again.)

Then start it at GitHub:

```
POST /repos/{owner}/{repository}/actions/workflows/ci.yml/dispatches
{"ref": "<the default branch>", "return_run_details": true,
 "inputs": {"system": "linux", "address": "https://host.example.com/machines/<id>", "session": "<anything>"}}
```

| Input | |
|---|---|
| `system` | `linux` (Ubuntu 24.04, x86) or `macos` (macOS 27 on ARM, with Xcode 27) |
| `address` | Where this machine finds its host. `https`, no user, no `?`, no `#`. Below, `<address>` |
| `session` | Any word of the host's. It is given back in the hello and is used for nothing else |

The answer has `workflow_run_id`. Keep it with the machine: it is what the hello is held against, and what cancels it (`POST …/actions/runs/{id}/cancel`). **Anybody can read the inputs in a public repository**, so nothing in them may be secret, the machine's id included. It takes the App or token `actions: write`.

A repository needs the workflow file as [`templates/ci.yml`](../templates/ci.yml) has it now. One with an older file answers 422 (`Unexpected inputs`): the standard's pull request there has to be merged first.

## What the host answers

All are JSON unless it says otherwise. The machine follows no redirect, waits 15 seconds for an answer, and sends the hello, `ready` and `ended` again when there is none or it is a 5xx. **410 to anything ends the machine.** So does cancelling the run.

### `POST <address>/hello`

`Authorization: Bearer <a token GitHub signed>`

```json
{"version": 1, "session": "s1", "system": "linux", "arch": "amd64", "repository": "alex/atlas", "run": 123, "attempt": 1,
 "commit": "<40 characters>", "ends": 1798290000, "idle": 600}
```

`ends` is when the machine ends at the latest (seconds since 1970), and `idle` after how many seconds without work.

The host checks the token before it believes a word of the body, all of it:

1. It is signed (RS256) by a key of `https://token.actions.githubusercontent.com/.well-known/jwks`.
2. `iss` is `https://token.actions.githubusercontent.com`.
3. `aud` is the host's own origin, `https://host.example.com`: scheme and host of `<address>`, without a path.
4. `exp` is not over, and `nbf` has come (give it a minute).
5. `repository` is the one the machine was started in.
6. `event_name` is `workflow_dispatch`.
7. `job_workflow_ref` begins with `<owner>/standards/.github/workflows/machine.yml@refs/tags/`. No other workflow can have that, whatever a pull request writes into the repository. (In the standards repository itself it ends in `@refs/heads/<its default branch>`.)
8. `run_id` is the run that GitHub's answer named.
9. This machine has not said hello before (409 for the second), unless `attempt` is higher.

Then it answers `200 {"key": "…"}`: a long random word, for this machine alone, until it ends. Everything after comes with `Authorization: Bearer <key>`. Any other status and the machine is given up.

### `POST <address>/state`

How the machine stands. Any 2xx will do; a letter that is lost changes nothing.

| `state` | With | When |
|---|---|---|
| `preparing` | `doing`: "crates", "browsers (chromium)", "an iPhone" | Each step of getting ready, as it begins |
| `ready` | `folder` (the repository there), `tools` (`{"node": "24.1.0", …}`), `lacks` (a list of sentences: what could not be got ready), `has` (commits that are there, to send only what is new) | The worker starts now |
| `ended` | `why`, and `says`: the last lines the worker printed, or what went wrong | The last word |

`why` is `exit` (the worker ended with 0), `failed` (with another number, or the machine could not be made ready), `idle`, `limit`, or `cancelled`. A machine GitHub lost says nothing: when its run has ended at GitHub, it is gone.

## The worker

What does the work is a program on the machine. There are two kinds.

**standards' own**, unless the host says otherwise. It asks the host for work:

| It sends | The host answers |
|---|---|
| `POST <address>/next?wait=20` | `{"work": {…}}`, or `{}` when there was none for `wait` seconds. With `"stay": true` the machine does not count itself idle. `{"nap": true}` only comes to a machine of [another service](#other-services): it is put to sleep now, and asks again in two seconds. 410: no more, end |
| `POST <address>/said/<n>?at=<offset>`, with bytes that work `n` printed, from that offset on | Any 2xx. One that is sent again has the same offset |
| `POST <address>/came/<n>` `{"code": 0, "seconds": 1.2, "says": ""}` | Any 2xx. Work `n` has ended; `says` is why it could not be done |
| `GET <address>/files`, `PUT <address>/files?n=<n>` | The file that lies there for the machine; the one the machine brings, for work `n`. At most 90 MB |

It gives up when the host does not answer for five minutes, or for an hour while a command runs.

| `do` | With | |
|---|---|---|
| `run` | `n`, `run` (for `bash -c`), `folder` (below the repository), `input` (what it reads, base64), `serve` (it is a server at this port: it alone keeps no machine up) | Commands run beside each other |
| `take` | `n`, `commit` | The checkout becomes the one in `files`: a git bundle with a commit whose parent is the `HEAD` to have, and whose files are the checkout's. What git ignores stays |
| `give` | `n`, `paths`, `for` (they are what that command was to keep: those that are there) | Packs them (`.tar.gz`) and brings that to `files` |
| `stop` | `of` | Ends the command with that number, and all it started |

**A program of the host's**, when the answer to the hello names one:

```json
{"key": "…", "program": {"repository": "alex/atlas", "release": "v1.2.0", "file": "atlas-worker-linux-amd64", "args": ["…"]}}
```

It is a file of a release of the same owner (`release` may be left out: the latest), which standards built (`[release]` in that repository's `tests/ci.toml`; `mac = […]` for a Mac's), and it runs only once GitHub vouches for that. The hello says for which `system` and `arch`. It starts in the repository with:

| Variable | |
|---|---|
| `MACHINE_ADDRESS`, `MACHINE_KEY` | `<address>` and the key. Take the key out of the environment of what you start |
| `MACHINE_FOLDER` | The repository, at the default branch, with its whole history. Its remote has no credentials |
| `MACHINE_SYSTEM` | `linux` or `macos` |
| `MACHINE_ENDS` | When the machine ends at the latest, seconds since 1970 |
| `MACHINE_ALIVE` | A file. **Touch it when a command comes, at least once a minute while one runs, and when it ends.** Ten minutes without, and the machine ends |
| `PATH` and the rest | The repository's Node, Go, Rust, Python and browsers. On Linux Docker, `/dev/kvm` and `ANDROID_HOME`. On a Mac `DEVELOPER_DIR`, `SIMULATOR_UDID` (an iPhone that is on) and `axe`, which taps and types in it |

- **It prints nothing of what it does.** Its output is kept off the log, which is public in a public repository; only its last lines go to the host, when it ends.
- **It works on this repository alone.** GitHub's terms allow its runners for building and testing the repository they were started in, and nothing else.
- **It ends** when it is no longer needed, with 0. On `SIGTERM` it has 20 seconds; then everything it started is ended with it.

## Trying it

Start `ci.yml` of the standards repository with `system` alone: the machine is its own host then, runs a few commands and is red if anything was not as this page says. That host makes every check above on GitHub's real token.
