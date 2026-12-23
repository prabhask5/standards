# standards

**One GitHub Actions pipeline for all your repositories, configured by a single file in each, plus the tooling that keeps every repository's settings the same.**

You describe a repository's CI in `tests/ci.toml` (what to run, on which toolchains, in what order) and call the shared pipeline from a 40-line stub. Each repository then gets:

- **Every stage as its own pull request check**, run in parallel where possible, behind one gate (`ci / required`) that a branch ruleset can require.
- **Flaky tests handled honestly.** A failed stage is retried once, from a clean slate: the runner is put back to how it was before the stage began (the containers, networks and volumes, files and background processes the first attempt left are gone, with a new temporary directory), then `before` and `run` run again, so a test never has to know it is being retried. If it passes on the retry it doesn't block the merge, but it's reported as ⚠️ flaky (annotation, job summary, notification) together with the first attempt's errors. A test runner's own retries (Playwright's `N flaky`, nextest's `FLAKY`) are reported the same way.
- **Every failure of a run at once, without opening a log.** Each failed test by name, with the command that runs it alone and its own error lines, read from the test runner's report (cargo test, nextest, go test, Playwright, Vitest, Jest, pytest, unittest, node:test, GoogleTest/CTest), so a fix for all of them can go in one push. `cargo test` goes on past the first binary that fails. One annotation on `ci / required` lists them all (`gh run view` shows it first), each stage annotates its own, and the summary and notification name them. A stage whose output names no test shows its command and first error lines.
- **Tests that can't go missing.** A sync check fails the build when a test file isn't run by any stage, when a test sits outside `tests/`, or when a stage's `covers` glob matches nothing.
- **Releases, packages and deployments.** A tag builds, attests and publishes a GitHub release, pushes container images to GHCR (linked to the repository, so they show under Packages), then runs post-release stages such as `cargo publish`. Deploy stages run after CI passes on `main` and appear in GitHub's Deployments.
- **Push notifications** for every run through [ntfy](https://ntfy.sh): ✅ passed, ⚠️ passed with flaky tests, ❌ failed, with what failed. Tapping opens the run. A run that was cancelled, because a newer push to the pull request replaced it or by hand, sends nothing: the newer run reports.
- **A pre-push hook** that runs the fast checks (format, lint, typecheck) from the same file, so you find out in seconds rather than after CI.

There's also a **reconciler**: a scheduled workflow that holds *every* repository of an account to [`standard.toml`](standard.toml), including repositories created later. It sets squash-only merges, pull-request-only `main` with `ci / required` passing, collaborators-only pull requests, security features and notification secrets, opens a pull request with the stub where it's missing, and keeps one checklist issue listing what a repository still lacks.

This is the setup [prabhask5](https://github.com/prabhask5)'s repositories run on. It's written so that you can use it too: call the pipeline from your repositories as it is, or fork it to run your own standard.

## Contents

- [Quick start: use the pipeline](#quick-start-use-the-pipeline)
- [`tests/ci.toml`](#testscitoml)
- [Releases, deployments, nightly runs](#releases-deployments-nightly-runs)
- [The pre-push hook](#the-pre-push-hook)
- [Run your own: fork and the reconciler](#run-your-own-fork-and-the-reconciler)
- [Set up new repositories at once (optional)](#set-up-new-repositories-at-once-optional)
- [On your computer](#on-your-computer)
- [The dashboard](#the-dashboard)
- [For coding agents](#for-coding-agents)
- [How it works](#how-it-works)
- [Limits](#limits)

## Quick start: use the pipeline

1. **Add the stub.** Copy [`templates/ci.yml`](templates/ci.yml) to `.github/workflows/ci.yml` in your repository. It runs on pull requests, pushes to `main`, tags, a nightly schedule and on demand, and calls `prabhask5/standards/.github/workflows/pipeline.yml`.
2. **Describe your stages** in `tests/ci.toml`. Start from an example: [Rust CLI](examples/rust-cli.toml), [Node web app with Playwright](examples/node-web-app.toml), [Go service with deploys](examples/go-service.toml), [Python library](examples/python-library.toml). Without the file, the pipeline works stages out from your manifests (`Cargo.toml`, `go.mod`, `package.json`, `pyproject.toml`, `Dockerfile`).
3. **Optional: notifications.** Add the repository secret `NTFY_URL` (a topic URL such as `https://ntfy.sh/<a long random name>`), plus `NTFY_TOKEN` if the topic is protected, and subscribe to the topic in the ntfy app. A cancelled run (a newer push replaced it, or it was cancelled by hand) sends no notification; its summary says it was cancelled, and `ci / required` doesn't pass on it.
4. **Optional: require it.** Add a branch ruleset on your default branch requiring the status check **`ci / required`** (source: GitHub Actions).

Check a configuration locally before pushing:

```bash
curl -fsSL https://raw.githubusercontent.com/prabhask5/standards/main/ci/plan.py | python3 - --check
```

**Pinning.** The stub follows `main`, which only changes through reviewed, CI-gated pull requests and only in backward-compatible ways. To freeze a version instead, replace `@main` in the stub with a commit SHA and pass the same SHA as `standards-ref`:

```yaml
    uses: prabhask5/standards/.github/workflows/pipeline.yml@<sha>
    with:
      standards-ref: <sha>
```

(One composite action inside the pipeline is always taken from `main`; that is a GitHub limitation, see [ARCHITECTURE.md](ARCHITECTURE.md#the-stage-action).)

## `tests/ci.toml`

```toml
version = 1

[defaults]                 # merged into every stage
setup = ["node", "pnpm"]
before = ["pnpm install --frozen-lockfile"]

[quick]                    # the pre-push hook: seconds, not minutes
run = ["pnpm format:check", "pnpm lint", "pnpm typecheck"]

[[stage]]
name = "static"
retry = 0                  # a lint failure is not flaky
run = ["pnpm format:check", "pnpm lint", "pnpm typecheck"]

[[stage]]
name = "unit"
run = "pnpm test"
covers = ["tests/unit/**"] # the tests this stage runs; the sync check holds the two together

[[stage]]
name = "build"
run = ["pnpm build", "tar -czf build.tgz dist"]
upload = { name = "build", path = "build.tgz" }

[[stage]]
name = "e2e"
needs = ["build"]
download = ["build"]
matrix-from = { file = "tests/playwright.config.ts", after = "projects:", key = "project" }
run = "pnpm test:e2e --project={matrix.project}"
upload = { name = "e2e-{matrix.project}", path = "tests/test-results", when = "always" }
covers = ["tests/e2e/**/*.spec.ts"]
```

**Stage keys** (all optional except `name` and `run`):

| Key | Meaning |
|---|---|
| `run` | a command or a list, run in order with `bash -eo pipefail`; the first failure fails the attempt. `cargo test` and `cargo nextest run` get `--no-fail-fast` |
| `keep-going` | `true`: every command of `run` runs even after one fails, and each that failed is named (a lint stage reports fmt, clippy and deny together). For commands that don't depend on each other; installs belong in `before` |
| `cache` | paths in the checkout kept from one run to the next (a compiler cache such as `build/.ccache`, a downloaded browser): restored before the stage from the newest of its branch or the default branch, saved after it from the default branch only, one cache a job; the reset before a retry leaves them alone. Also in `[defaults]` |
| `before` | commands run before `run` (installs, starting services), again before each retry; a failure here is a setup failure and is not retried, unless an outside service caused it (see `retry`) |
| `services` | compose files (a path or a list) whose services run beside the stage: after `before`, their published ports in Linux's range for outgoing connections are reserved and waited for, then `docker compose up -d --wait`; services that do not start are setup (and a registry outage is tried again); their logs are said when the stage fails or a test was retried by its runner. The clean-slate reset removes them |
| `on-failure` | diagnostics run after a failed attempt (logs of a stack, …), and after a passing one in which the test runner retried a test itself (Playwright's `1 flaky`), so a flaky test leaves what the services said |
| `retry` | `1` (default), `0` or `2` extra attempts. A retry starts from a clean slate: before it, the runner is put back to how it was before `before` ran. Docker containers, networks and volumes made since are removed (images stay), and so are Incus instances (VMs and system containers) and custom volumes, also when the stage installed Incus itself (its default network, pool and profile stay); in the checkout, tracked files are restored, files that were there are put back, everything added is removed except the caches of the stage's `setup` (`target/` for `rust`, `node_modules/` and `.pnpm-store/` for `node` and `pnpm`, `.venv/` and `__pycache__/` for `python`, `.zig-cache/` for `zig`, when git ignores them); processes the attempt left running are stopped; and each attempt gets its own `TMPDIR` and `RUNNER_TEMP`. Then `before` and `run` run again. `on-failure` runs before the reset, so it sees the failure. **Outages are separate:** a failure whose output ends with an image registry refusing a pull (Docker Hub's `unauthorized`, `toomanyrequests`) or a Linux package mirror failing (apt, pacman, dnf, zypper, apk) is tried again after 30 s, then after 90 s more, from the same clean slate, in `before` too and even with `retry = 0`, without using up `retry`. It doesn't count as flaky; a stage that still fails is reported under its cause ("Docker Hub refused the image download (8 jobs)") instead of as a test failure |
| `reset` | commands run first in that reset, for state the pipeline cannot see: a fixed directory outside the checkout, a service on the host. Most stages need none |
| `covers` | globs of the test files this stage runs (`**` crosses directories, `{a,b}` alternates). A test binary of several files (`tests/suite/main.rs` and its modules) counts as one test file, `main.rs` |
| `needs` | stages that must pass first; a stage whose need failed is reported as not run, naming the cause |
| `on` | when it runs: `pr`, `main` (default both), `nightly`, `release`, `deploy` |
| `paths` | for a stage not on `pr`: also run it on a pull request that changes these paths |
| `setup` | toolchains: `go` (`go.mod`), `rust` (`rust-toolchain.toml` or stable), `node` (`.node-version`, `.nvmrc`, or `package.json`), `pnpm` (`packageManager`), `python`, `zig`, `qemu` (emulation, for images of other architectures), `buildx`, `docker` (pulls Docker Hub's images through `mirror.gcr.io` first, falling back to Docker Hub), `ghcr` (logs in to the GitHub Container Registry with the job's token, to pull a private image). With `rust`, test builds have no debug info and no incremental build (`CARGO_PROFILE_DEV_DEBUG=0`, `CARGO_PROFILE_TEST_DEBUG=0`, `CARGO_INCREMENTAL=0`; a stage's `env` wins): a panic still names its file and line, and moi's test binaries went from 11.6 GB to 3.3 GB. The build cache (rust-cache) covers every Cargo workspace in the repository, one cache per job, saved from the default branch only |
| `tools` | binaries through [`taiki-e/install-action`](https://github.com/taiki-e/install-action), e.g. `["cargo-deny@0.18.3"]` |
| `apt` | Ubuntu packages |
| `env` | environment variables |
| `secrets` | names of repository secrets the commands may see; no others reach them |
| `runs-on`, `timeout` | runner label (default `ubuntu-24.04`) and minutes (default 20) |
| `matrix` | `{ key = [values] }` or `{ include = [{…}, …] }`; one job per entry, `{matrix.key}` is replaced in every string and `MATRIX_KEY` is set |
| `matrix-from` | `{ file, regex, after, key }`: matrix values read from a file (default regex: `name: "…"`) |
| `upload` | up to 3 `{ name, path, when = "success" \| "failure" \| "always", retention = 7 }` |
| `download` | up to 3 artifact names made by earlier stages |
| `environment`, `url` | for `deploy` stages and release `after` stages: the GitHub environment (and its URL) |
| `working-directory` | where commands run |
| `fetch-depth` | commits to check out: `1` (default), or `0` for the whole history (for a stage that compares with `origin/main`) |

Stages are grouped into levels by `needs` (at most 5 deep). Stages in a level run in parallel. Keep each stage's commands runnable locally (many repositories put them in `scripts/ci.sh <stage>`), so CI and your machine agree.

**`[sync]`**: `test-files` (globs of what counts as a test; default `*.test.*`, `*.spec.*`, `*_test.go`, `test_*.py`, `*.bats`, `tests/*.rs`), `ignore`, and `allow-outside` (tests allowed outside `tests/`, such as Go tests next to their package).

## Releases, deployments, nightly runs

**`[[release]]`**: one per kind of tag. A pushed tag matching `tag` runs `stages`, then publishes.

```toml
[[release]]
tag = "v*"                      # fnmatch on the tag name
version-from = "Cargo.toml"     # the tag must equal this version (Cargo.toml, package.json, or a command)
stages = ["static", "build"]    # stages to run first (they need no `on = ["release"]`)
artifacts = ["dist-amd64", "dist-arm64"]   # their uploads that hold the release files
assets = ["*.tar.gz", "*.deb"]  # files attached to the release (SHA256SUMS is added)
images = [{ name = "my-app", dockerfile = "Dockerfile", context = ".", platforms = "linux/amd64,linux/arm64" }]
after = ["crates-io"]           # stages after the release is published
latest = true                   # a tag with a suffix (v1.0.0-rc.1) is always a pre-release, never latest
attest = true                   # build provenance attestations for the files
notes = "generate"              # or the text of the notes
title = "{repo} {tag}"          # {repo}, {tag} and {version} (the tag without its prefix) are replaced
github-release = true           # false: run the stages and `after`, publish no GitHub release (a crates-only tag)
```

An image can take `build-args = { VERSION = "{version}" }`; `{tag}` and `{version}` are replaced there too.

**Deployments:** a stage with `on = ["deploy"]` and an `environment` runs after CI passes on a push to `main`. It's a GitHub environment, so it shows in Deployments, and environment protection rules (required reviewers, wait timers) apply.

**Nightly:** stages with `on = ["nightly"]` run on the stub's schedule (07:23 UTC), and by hand with *Run workflow → nightly*. `paths` also runs them on pull requests that touch what they test.

## The pre-push hook

The reconciler keeps [`templates/pre-push`](templates/pre-push) at `.githooks/pre-push` in every repository, executable, the same way it keeps the stub (or copy it there yourself). The file is the same everywhere: what it checks comes from each repository's `[quick]` list. Enable it once per clone with `git config core.hooksPath .githooks`, or for every repository on your machine with `git config --global core.hooksPath .githooks` (repositories without the folder then simply have no hooks). It runs the `[quick]` commands of `tests/ci.toml` and stops the push at the first failure. `git push --no-verify` skips it.

## Run your own: fork and the reconciler

To hold all *your* repositories to your own standard:

1. **Fork or copy** this repository into your account (public, so your private repositories can call it too).
2. **Adopt it:** `scripts/adopt.sh <you>/<repository> "Your Name"` points the pipeline, the stub, the hook and `standard.toml` at your copy, and empties the per-repository entries (they name the original owner's repositories). Review the diff, then commit.
3. **Edit [`standard.toml`](standard.toml):** the settings, ruleset, required files and per-repository exceptions you want.
4. **Create a fine-grained personal access token** with *Resource owner*: you and *Repository access*: **All repositories** (so new repositories are covered). It needs read and write on Administration, Contents, Pull requests, Workflows, Secrets, Variables and Issues. Store it as the secret **`STANDARDS_TOKEN`** in your copy, with `NTFY_URL` (and `NTFY_TOKEN`) if you want notifications.
5. **Dry run first:** *Actions → Reconcile → Run workflow* with *dry run* ticked prints every change it would make. Then let the schedule (every six hours) apply it.
6. **Optional, new repositories at once:** `node webhook/setup.mjs` in your clone ([below](#set-up-new-repositories-at-once-optional)).

What the reconciler does to each repository you own (not forks, not archived), every six hours and whenever the standard changes:

| Step | Effect |
|---|---|
| settings | squash merges only (title and body of the pull request), branches deleted after merge, auto-merge and update-branch allowed, **pull requests only from collaborators** |
| security | Dependabot alerts, secret scanning with push protection, private vulnerability reporting (public repositories) |
| ruleset | on the default branch: no direct pushes, no force pushes or deletion, linear history, a pull request whose `ci / required` passed, squash only, **no bypass**. Applied only once the repository runs the pipeline (or has no CI at all), so a repository with older CI is never locked out mid-migration; it replaces rulesets and classic branch protection that `standard.toml` names as superseded |
| secrets | copies `NTFY_URL`/`NTFY_TOKEN` into each repository, re-sealed only when the values change |
| files | opens a pull request when the stub or the pre-push hook is missing or out of date (it never pushes to a default branch), and closes it once the default branch is up to date |
| audit | one "Repository standards" issue listing missing files (README, LICENSE with the right holder, CLAUDE.md, ARCHITECTURE.md, `tests/ci.toml`, development docs, the hook, a Dockerfile or installer), closed automatically once complete |

Every step compares first and changes only what differs, so a run over compliant repositories changes nothing. GitHub's Free plan allows no rulesets on private repositories; the reconciler reports those and goes on.

## Set up new repositories at once (optional)

On its own the reconciler runs on GitHub's cron every six hours, and the nightly stages on its daily one, but GitHub starts scheduled workflows late or not at all ([GitHub's docs](https://docs.github.com/en/actions/using-workflows/events-that-trigger-workflows#schedule) warn that queued runs may be dropped under load). GitHub also only tells an *App* when a repository is created. So [`webhook/`](webhook/) is a small Cloudflare Worker for a GitHub App: it starts *Reconcile* for a repository within seconds of its creation or of a push to its default branch, and on Cloudflare's cron it runs *Reconcile* hourly and each repository's nightly stages. It runs on Cloudflare's free plan and has no dependencies.

From a clone of your standards repository:

```bash
node webhook/setup.mjs
```

That one command:

1. **Deploys the Worker** with `wrangler`, logging you in to Cloudflare first if you aren't. Your account and repository come from the clone's `origin`.
2. **Creates the GitHub App.** Your browser opens on GitHub with the App filled in: private, the *Repository* and *Push* events, permission to run workflows, and read access to files (push events require it, and the nightly schedule reads each `tests/ci.toml` with it). You confirm, and GitHub sends the browser back to the script, which stores the App's id, key and webhook secret as the Worker's secrets. They are never printed or written to disk, and nothing is copied by hand.
3. **Installs it.** The browser moves on to the App's install page. Choose **All repositories**, so it hears about repositories you create later. The script waits until the App is installed and warns you if it sees only some repositories. Installing it reconciles every repository once.
4. **Keeps the Worker deployed.** Cloudflare's token page opens with the permission to deploy Workers filled in. You create the token and paste it into the script, which checks it with Cloudflare and stores it, with your account id, as the `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` secrets of your standards repository, through `gh`. Without `gh`, it tells you what to add by hand.

From then on:
- **A merge to `main`** of your standards repository deploys the Worker (the `webhook-deploy` stage, under *Deployments → webhook*).
- **A new repository** starts *Reconcile* for it within seconds.
- **A push to a repository's default branch** starts it too, so the repository's standards issue and the reconciler's pull request close as soon as the files land.
- **Every six hours** (minute 17) the Worker runs *Reconcile* for every repository. Each run makes about 40 API calls per repository on your token, which your own `gh` and agents share (5,000 an hour); the events above reach a repository at once, so the sweep only catches settings changed by hand.
- **Every night** (07:23 UTC) it starts CI in nightly mode in every repository whose `tests/ci.toml` has nightly stages.

GitHub's own cron lines stay as a fallback. A failed run that nobody started by hand sends an ntfy notification.

Running the script again redeploys the Worker. It keeps the Worker's App when the App has every event and permission above. An App that lacks some (made by an older version of the script) is replaced: GitHub lets no script add permissions to an existing App. The script makes a new App with everything and links you to the old one's page to delete it. `--new-app` always registers a new one, and `--no-auto-deploy` skips step 4.

## On your computer

`standards` is one command for the tests of every repository that uses version 2 of the pipeline, whatever its language. It needs Python 3.11 or newer and nothing else:

```bash
git clone --branch v2 https://github.com/prabhask5/standards ~/.local/share/standards
ln -s ~/.local/share/standards/agents/bin/standards ~/.local/bin/standards
```

| Command | What it does |
|---|---|
| `standards check` | Before a push: format, lint and the tests your change can affect, in seconds. `--all` runs every quick suite, `--cover` lists the lines you added that no test runs |
| `standards wait` | After a push: each failure of the CI run as soon as it is known, with the command that runs it alone. It ends when the run does |
| `standards why <run>` | The failures of any run, by its number or address |
| `standards run <suite> [<test>]` | One suite, or one test of it, as CI runs it, with the services it needs |
| `standards suites` | What standards found to test in this repository |
| `standards tidy <folder>` | Removes build output nobody has used for two weeks, in every repository below a folder |

`wait` and `why` ask GitHub as the [`gh`](https://cli.github.com) command is signed in. The pre-push hook calls `standards check` by itself, and fetches the command when it is not installed.

## The dashboard

An optional page of your own for everything after a push: what waits for you, pull requests with their conversation and changes, live runs, flaky tests and quarantine, metrics, releases, and pushes to your phone. One small container, with Docker Compose or on Dokploy: [docs/dashboard.md](docs/dashboard.md).

## For coding agents

The standard comes with an **agent kit** for coding agents that work in its repositories: [`agent-kit.toml`](agent-kit.toml) and [`agents/`](agents/).

- **The rules** ([`agents/RULES.md`](agents/RULES.md)): a repository's `CLAUDE.md` holds only what is particular to it; work ends in a pull request whose checks pass; tests run in CI, not on the agent's machine, except one test by its name.
- **The `repo-standards` skill** ([`agents/skills/repo-standards/`](agents/skills/repo-standards/SKILL.md)): audits a repository against the standard and brings it up to it in one pull request, with templates for `ARCHITECTURE.md`, `docs/development.md` and `install.sh`.
- **A Claude Code hook** ([`agents/hooks/tests-stay-in-ci.py`](agents/hooks/tests-stay-in-ci.py)): refuses a command that runs a whole test suite or a CI stage, including the scripts the repository's own `tests/ci.toml` stages run. `OWNER_ASKED=1` in front lets through a run the person asked for.

With [devbox](https://github.com/prabhask5/devbox), add the kit in its configuration:

```toml
[kits]
standards = "github:prabhask5/standards"
```

Any other loader can follow [the kit format](docs/agent-kit.md). The kit changes with the standard, in the same pull request, and a test holds every file and key it mentions to this repository.

## How it works

[ARCHITECTURE.md](ARCHITECTURE.md) explains every part in depth: the planner, the five-level job layout, how results travel between jobs, flaky detection, the gate, release publishing, the reconciler's convergence logic and the GitHub limits the design works around. Developing this repository is covered in [docs/development.md](docs/development.md).

## Limits

- At most 5 levels of `needs`, and 3 uploads and 3 downloads per stage (a reusable workflow can't loop over steps).
- Linux and macOS runners (any `runs-on` label works; the setup steps assume a Unix shell).
- `paths`-triggered stages need the pull request's file list, read through the API (up to 3,000 files).
- Container images go to GHCR only.
- Without the webhook, everything scheduled waits on GitHub's cron, which runs late or not at all, and a new repository gets its settings only when *Reconcile* next runs.

## License

[MIT](LICENSE)
