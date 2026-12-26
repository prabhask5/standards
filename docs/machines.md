# Machines for sessions

A session of devbox can have a machine of GitHub's: it stays for hours and does what it is told, for what devbox is too small for. Two sides make it, and this page is what each may count on: **standards** starts the machine, gets it ready and ends it; **devbox** has the gateway it calls and the program `qa` that runs on it. Version 1. Fields are added and never change their meaning; leave out what you do not know.

```mermaid
sequenceDiagram
  participant G as devbox's gateway
  participant H as GitHub
  participant M as the machine (standards)
  participant Q as qa (devbox)
  G->>H: start ci.yml with system, address, session
  H->>M: a runner
  M->>G: POST /hello, with GitHub's word on the run
  G-->>M: a key
  M->>G: POST /state preparing … ready
  M->>Q: starts it
  Q->>G: whatever the two agree on, with the key
  Q-->>M: ends, or is ended
  M->>G: POST /state ended
```

## Starting one

First ask the dashboard whether there is room: `GET /api/v1/machines`.

```json
{"minutes": {"used": 128, "included": 2000, "left": 1872, "again": "2027-01-01T00:00:00Z", "mac_is": 10, "counted": "2026-12-26T06:40:00Z"},
 "linux": {"going": [{"repo": "alex/atlas", "run": 123, "system": "linux", "created": "…"}], "most": 5, "waits": 0, "room": true},
 "macos": {"going": [], "most": 2, "waits": 1, "room": false, "why": "CI waits for a runner"}}
```

- **`room`** false: do not start one now. The event `machines` of the dashboard's stream says when to look again.
- **`waits`** above 0 while a machine of yours has had no command for a minute: end it, because a pull request waits for its runner.
- **`minutes`** matter to a private repository only; a public one's machines cost nothing. A minute of Linux counts one, a Mac's `mac_is`. With none left, start none: GitHub would refuse it or, where the account allows spending, charge for it. `again` is when the count starts anew. They are counted from the jobs of the private repositories, at most five minutes old.

Then start it at GitHub:

```
POST /repos/{owner}/{repository}/actions/workflows/ci.yml/dispatches
{"ref": "<the default branch>", "return_run_details": true,
 "inputs": {"system": "linux", "address": "https://dev.example.com/api/v1/machines/<id>", "session": "<id>"}}
```

| Input | |
|---|---|
| `system` | `linux` (Ubuntu 24.04, x86) or `macos` (macOS 27 on ARM, with Xcode 27) |
| `address` | Where this machine finds the gateway. `https`, no user, no `?`, no `#`. Below, `<address>` |
| `session` | Any word of the gateway's. It is given back in the hello and is used for nothing else |

The answer has `workflow_run_id`. Keep it with the machine: it is what the hello is held against, and what cancels it (`POST …/actions/runs/{id}/cancel`). **Anybody can read the inputs in a public repository**, so nothing in them may be secret, the machine's id included. It takes the App or token `actions: write`.

A repository needs the workflow file as [`templates/ci.yml`](../templates/ci.yml) has it now. One with an older file answers 422 (`Unexpected inputs`): say that the standard's pull request there has to be merged first.

## What the gateway answers

All are `POST`, with JSON. The machine follows no redirect, waits 15 seconds for an answer, and sends the hello, `ready` and `ended` again when there is none or it is a 5xx. **410 to anything ends the machine.** So does cancelling the run.

### `POST <address>/hello`

`Authorization: Bearer <a token GitHub signed>`

```json
{"version": 1, "session": "s1", "system": "linux", "arch": "amd64", "repository": "alex/atlas", "run": 123, "attempt": 1,
 "commit": "<40 characters>", "ends": 1798290000, "idle": 600}
```

`ends` is when the machine ends at the latest (seconds since 1970), and `idle` after how many seconds without work.

The gateway checks the token before it believes a word of the body, all of it:

1. It is signed (RS256) by a key of `https://token.actions.githubusercontent.com/.well-known/jwks`.
2. `iss` is `https://token.actions.githubusercontent.com`.
3. `aud` is the gateway's own origin, `https://dev.example.com`: scheme and host of `<address>`, without a path.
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
| `ready` | `folder` (the repository there), `tools` (`{"node": "24.1.0", …}`), `lacks` (a list of sentences: what could not be got ready) | `qa` starts now |
| `ended` | `why`, and `says`: the last lines `qa` printed, or what went wrong | The last word |

`why` is `exit` (`qa` ended with 0), `failed` (with another number, or the machine could not be made ready), `idle`, `limit`, or `cancelled`. A machine GitHub lost says nothing: when its run has ended at GitHub, it is gone.

## What `qa` is given

**A file of devbox's latest release** for each system: `qa-linux-amd64` and `qa-darwin-arm64`, a program that needs nothing beside it. standards builds both from a Go program in `cmd/qa` with this in devbox's `tests/ci.toml`, and attests them; a file without an attestation is not run:

```toml
[release]
binaries = ["…", "qa"]
mac = ["qa"]                               # qa-darwin-arm64
files = { "qa-linux-{arch}" = "qa" }       # beside the names that are there
```


It is started as `qa machine`, in the repository, with:

| Variable | |
|---|---|
| `QA_ADDRESS`, `QA_KEY` | `<address>` and the key. Take the key out of the environment of what you start |
| `QA_FOLDER` | The repository, at the default branch, with its whole history. Its remote has no credentials |
| `QA_SYSTEM` | `linux` or `macos` |
| `QA_ENDS` | When the machine ends at the latest, seconds since 1970 |
| `QA_ALIVE` | A file. **Touch it when a command comes, at least once a minute while one runs, and when it ends.** Ten minutes without, and the machine ends |
| `PATH` and the rest | The repository's Node, Go, Rust, Python and browsers. On Linux Docker, `/dev/kvm` and `ANDROID_HOME`. On a Mac `DEVELOPER_DIR`, `SIMULATOR_UDID` (an iPhone that is on) and `axe`, which taps and types in it |

**What it does** is devbox's: it calls out to the gateway and gets its work there (the session's files, commands, output, ports). Nothing can call in.

**What it must keep**
- **Print nothing of the session.** Its output is kept off the log, which is public in a public repository; only its last lines go to the gateway, when it ends.
- **Work on this repository alone.** GitHub's terms allow its runners for building and testing the repository they were started in, and nothing else. The machine has no right to any other.
- **End** when the session does, with 0. On `SIGTERM` it has 20 seconds; then everything it started is ended with it. It may start processes that outlive a command, but none in a process group it leaves without ending it.

## Trying it

Start `ci.yml` with `address` `http://127.0.0.1:8099/api/v1/machines/try`: standards then puts a stand-in for the gateway and one for `qa` on the machine itself, runs a few commands and is red if anything was not as this page says. The stand-in for the gateway ([`tests/fakes/machine/devbox_gateway.py`](../tests/fakes/machine/devbox_gateway.py)) makes every check above on GitHub's real token, and can be read as an example.
