# Developing the standards

This page covers the commands. [`CLAUDE.md`](../CLAUDE.md) has the rules a change follows, for people and for coding agents, and [`ARCHITECTURE.md`](../ARCHITECTURE.md) says how every part works and why.

## Prerequisites

Python 3.11 or newer; the pipeline uses only its standard library. The tests of the adapters run the real tools and skip those that are not here: Rust with cargo-nextest, Go, Node, CMake with clang, Docker. For the dashboard Go, 1.21 or newer (it fetches the version that `dashboard/go.mod` names by itself), and Node 22.12 or newer.

## Setup

```bash
git clone https://github.com/prabhask5/standards && cd standards
git config core.hooksPath .githooks     # `standards check` before every push
ln -s "$PWD/agents/bin/standards" ~/.local/bin/standards
pip install actionlint-py               # checks workflows
```

## Tests

```bash
standards check                                              # what this change can affect
python3 -m unittest tests.test_runner.Bench                  # one class
echo '{"cwd": ".", "tool_input": {"command": "cargo test"}}' | agents/hooks/tests-stay-in-ci.py; echo $?   # the agents' hook: 2 refuses
```

What the tests cannot show is how a change meets real repositories. These only read:

```bash
cd ../some-repository
python3 ../standards/ci/standards.py suites                  # what is found there
python3 ../standards/ci/standards.py plan --mode pr --out /tmp/plan.json
```

## Trying a standard change

```bash
GITHUB_TOKEN=<a token over all repositories> python3 reconcile/reconcile.py               # what would change, everywhere
GITHUB_TOKEN=... python3 reconcile/reconcile.py --repo <name> --only ruleset            # one repository, one step
```

Without `--apply` nothing changes. Merged changes to `standard.toml` or `reconcile/` run the reconciler at once, and changes to `templates/` once the tag `v2` has moved to them (it brings the tag's files, never main's); it also runs every six hours (from the dashboard, with GitHub's cron as a fallback), and on demand from the Actions tab (one repository, or a dry run).

## The dashboard

`dashboard/` is one Go program (standard library only) with the interface in `dashboard/web` (Preact, Vite) built into it. Its tests run it against `dashboard/fakegithub`, an invented GitHub with twelve weeks of runs, which is also how to look at it:

```bash
cd dashboard
(cd web && npm ci && npm run build)
PORT=8081 go run ./fakegithub/serve &
DATA_DIR=/tmp/dashboard GITHUB_API=http://localhost:8081 GITHUB_TOKEN=FAKE go run .   # http://localhost:8080; the setup key is in its log
go test ./...                       # the server
UPDATE_GOLDEN=1 go test -run TheDescription .   # openapi.json, after a change to the API: look at what changes for apps
UPDATE_GOLDEN=1 go test -run TheDemo .          # what the demo shows (web/src/demo/story.json), when an answer has other fields
(cd web && npx playwright install chromium webkit)   # once: its browsers
(cd web && npx playwright test)     # the interface, on a desktop, a phone and in Safari's engine
```

While you work on the interface, `npm run dev` in `web` serves it with the running program behind it. With `SLOW=300ms`, the invented GitHub takes that long for every answer, to look at what is on the page meanwhile.

A state the interface did not have gets a step in one of the journeys of `web/src/demo/journeys.ts`, where it would come in that story: `/demo` is where the look is checked, and `npx playwright test journeys` names what no journey shows. `python3 dashboard/qa.py <address>` checks a dashboard that runs, through its API ([Is it right?](dashboard.md#is-it-right)).

## CI

This repository's CI is the pipeline from the commit under test (`.github/workflows/ci.yml`). When it has passed on `main`, and `neighbours` found nothing it would turn red in the repositories that call it, it starts the canary (`canary.yml`), which tries every merge since `v2` with those repositories' own tests and then moves the tag, which every repository and every copy of the framework follows ([how](../ARCHITECTURE.md#the-canary)). Its summary says what it ran, what it left out and why; what holds a version back is in an issue. The dashboard's image is a workflow of its own (`dashboard.yml`), which does not wait for the canary. To take a bad change back at once, move the tag: the dashboard's Standards page does it, or

```bash
gh api -X PATCH repos/<owner>/standards/git/refs/tags/v2 -f sha=<an earlier commit of main> -F force=true
```

## A release of the command

What `install.sh` and `standards update` bring to a computer has numbers of its own, and is released when somebody asks: *Release* on this repository's page in the dashboard, or

```bash
standards release minor        # or patch, major, pre
```

`patch` is a fix and nothing else, `minor` something new that breaks nothing, `major` a command, a flag or an exit code that is gone or means something else. Everything is tested first, as before every release ([README](../README.md#releases)). One that is bad is withdrawn there, and the one before it is the latest again.
