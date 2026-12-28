# standards

**CI for all your repositories, without any CI in them.** A repository holds its code and its tests. standards finds the tests, sets up what they need, runs what a change can affect, and says what failed in words you or your coding agent can act on.

```yaml
# .github/workflows/ci.yml: all the CI a repository has
jobs:
  ci:
    uses: prabhask5/standards/.github/workflows/standards.yml@v2
    secrets: inherit
```

- **It finds your tests.** Rust, Go, TypeScript and JavaScript, Python, C and C++, Playwright, container images; formatters, linters, vulnerable dependencies, secrets, dead links. What it cannot see (a test needs a database, a release has a `.deb`) goes in one short file, [`tests/ci.toml`](docs/ci-toml.md).
- **Red means your code or your test.** A download that fails, a registry that is down, a runner that dies: standards tries again, on another machine if need be, and the check waits. It never turns red for something that is not in the repository.
- **One round, every failure.** One comment on the pull request lists each failed test with its file, line, message, output and the command that runs it alone. `standards wait` prints them in your terminal as they happen.
- **Fast by itself.** It learns how long each test takes, runs only what a change can affect, splits slow suites over several machines and puts quick ones together on one. Nobody tunes it.
- **Flaky tests are handled honestly.** A failed test runs once more, alone. If it passes, it is reported as flaky and doesn't block. What fails on `main` though it passed on the pull request with the same code, and a budget anywhere, gets one more try on a new machine; after two flakes in two weeks it is quarantined until it has been clean for twenty runs.
- **Releases with one button or one command**: binaries, `.deb` and `.rpm`, crates, checksums and attestations. The version is worked out, never typed.
- **iPhone apps without the App Store.** A folder `ios/` and three lines, and an app is built, tested, photographed, signed and on your iPhone, from your own page. [How](docs/iphone.md).
- **Made for coding agents.** The rules, skills and hooks that teach an agent the loop come [with it](#for-coding-agents).

There is also a **reconciler**, which keeps the settings of every repository you own the same (squash merges, a protected `main`, security features, these workflow files), and an optional **[dashboard](docs/dashboard.md)** for everything after a push.

These are the tools [prabhask5](https://github.com/prabhask5)'s repositories run on. Use them as they are, or [run your own copy](#run-your-own-copy).

## Contents

- [Start](#start)
- [On your computer](#on-your-computer)
- [What runs when](#what-runs-when)
- [When something fails](#when-something-fails)
- [Releases](#releases)
- [Notifications](#notifications)
- [For coding agents](#for-coding-agents)
- [The dashboard](#the-dashboard)
- [Run your own copy](#run-your-own-copy)
- [Limits](#limits)

## Start

1. **Copy [`templates/ci.yml`](templates/ci.yml)** to `.github/workflows/ci.yml` in your repository. It is the same file everywhere.
2. **See what standards finds**, with the command [below](#on-your-computer): `standards suites`.
3. **Say what it cannot see**, if anything, in [`tests/ci.toml`](docs/ci-toml.md).
4. **Open a pull request.** Then make the check `ci / required` required, in a ruleset for your default branch.
5. Optional: copy [`templates/pre-push`](templates/pre-push) to `.githooks/pre-push`, make it executable, and run `git config core.hooksPath .githooks`. It runs `standards check` before every push.

You don't need to delete anything first, but afterwards the repository's own CI scripts, setup steps and other test workflows have nothing left to do.

**Which version.** Repositories call the tag `v2`. It moves to a new commit only after standards' own CI passed on it and it turned nothing red in the repositories that call it. To stay on one commit, name it twice:

```yaml
    uses: prabhask5/standards/.github/workflows/standards.yml@<commit>
    with:
      standards-ref: <commit>
```

## On your computer

`standards` runs the tests of any repository, whatever its language, the way CI does. On macOS or Linux, with git and Python 3.11 or newer:

```bash
curl -fsSL https://get.prabhas.io/standards/install.sh | sh
```

The same line updates it. [The script](install.sh) needs no root: it keeps the version that repositories call in `~/.local/share/standards` and links the command into `~/.local/bin`; to uninstall, remove both. A [devbox](https://github.com/prabhask5/devbox) whose dotfiles name the agent kit has the command already.

| Command | What it does |
|---|---|
| `standards check` | Before a push: format, lint and the tests your change can affect. `--all` runs every quick suite, `--cover` lists the lines you added that no test runs |
| `standards wait` | After a push: every failure as soon as it is known. Ends with 0 green, 1 failures, 3 when standards or GitHub could not finish, 4 when only an agent's [review](#for-coding-agents) is missing |
| `standards why <run>` | The failures of any run, by its number or address |
| `standards run <suite> [<test>]` | One suite, or one test of it, with the services it needs |
| `standards run <suite> --on ci` | The same on GitHub's machines, from what is in your checkout now, committed or not: for what your computer cannot run |
| `standards machine run [--mac] -- <command>` | Any command on [a machine of GitHub's that stays](docs/machines.md), Linux or Mac, with your checkout: its output and exit code as if it ran here |
| `standards suites` | What was found to test here |
| `standards release <patch\|minor\|major\|pre>` | [Starts a release](#releases) |
| `standards tidy <folder>` | Removes build output nobody has used for two weeks, in every repository below a folder |

`wait`, `why` and `release` use the sign-in of [`gh`](https://cli.github.com).

## What runs when

| | Runs |
|---|---|
| A pull request | What the change can affect. A change of only documents runs the checks for documents |
| `main` | Every suite, and those kept off pull requests because they take long |
| Every night | Everything: every system, long fuzzing, the whole history's secrets, known vulnerabilities |
| A release | Everything, before anything is published |

A failure on `main`, at night or in a release opens one issue, updates it, and closes it when it passes again.

## When something fails

Each failure has the place, what it said and the command that runs it alone:

```
✗ 1. parser::numbers::negative_exponents (rust-unit)
  tests/suite/numbers.rs:41
  assertion `left == right` failed: 1e-3
  alone: cargo nextest run -E 'binary_id(parser::suite) & test(=numbers::negative_exponents)'
```

If `ci / required` stays yellow, nothing of yours failed: standards is waiting for something outside to come back and goes on by itself. With [the dashboard](docs/dashboard.md) a run that had to give up is started again too, for a day.

**A nightly run that failed** needs nothing of you but the fix. When it is merged, only the suites that failed run again, on the systems they failed on, in a run called "Nightly fix: …". When all of them have passed on newer code, in that run, on `main` or on a pull request, the nightly's issue closes with a link to the proof. If something still fails, the issue names only that, and the next fix checks only what is left. For a fix standards does not connect with the suite: *Check the fix* in [the dashboard](docs/dashboard.md), or *Actions → CI → Run workflow* with the suites and the nightly run's id.

**Quarantine by hand**: the repository variable `STANDARDS_QUARANTINE`, `{"add": ["suite::test"], "release": []}`, or the dashboard.

## Releases

```toml
# tests/ci.toml
[release]
when = "asked"              # or "merge": every merge that changes what ships is a release
binaries = ["mytool"]
packages = ["deb", "rpm"]
crates = ["mytool"]
```

`standards release minor` (or *Actions → CI → Run workflow → release*) then:

1. **Works out the version** from the tags: the next patch, minor or major. The version in `Cargo.toml` is the lowest it may be, so a major is started by raising it there. Nothing is committed: the version is stamped into the checkout that is built.
2. **Runs everything** that has not passed for this very commit already, on `main` or on its pull request. Usually that is all of it.
3. **Builds** the programs for amd64 and arm64, each on a machine of its own architecture, static, and packs them; and the container images, if it has any (`images = { "mytool" = "." }`).
4. **Publishes, what cannot be undone last**: a draft with every file, `SHA256SUMS` and build attestations; the images under their version; the crates that changed, in order; then the draft is made public and its files are downloaded and compared.

A release that lacks a file the last one had is refused, because installers look for files by name. One you took out of `[release]` in `tests/ci.toml` is gone on purpose: the release's notes name it. A tag `v1.2.3` you push yourself is released too. Every key: [`[release]`](docs/ci-toml.md#release).

Crates need the secret `CARGO_REGISTRY_TOKEN` (best in an environment named `crates-io`). A release that has a crate to publish and no secret stops before anything is out, and its issue says how to make one.

**Deployments** are your host's: most of them build from the repository on a push to `main`, which only a pull request that passed can reach.

## Notifications

The [dashboard](docs/dashboard.md) sends notifications to your phone and your computer: what needs you, a failed pull request, a red `main` or night, a reconciler that failed, each at once, collected or never. Without it, GitHub's own notifications work: a failure outside a pull request is an issue, and GitHub mails you about a run that failed, the reconciler's too.

## For coding agents

An agent reads the same comment and the same `standards wait` as you. What makes it use them well is the **agent kit** ([`agent-kit.toml`](agent-kit.toml), [`agents/`](agents/)):

- **The rules** ([`agents/RULES.md`](agents/RULES.md)): the loop from the first test to a green pull request, and what never to add to a repository.
- **Skills**: [`write-tests`](agents/skills/write-tests/SKILL.md) (which tests a change needs, how to prove that a test works, where it goes) and [`repo-standards`](agents/skills/repo-standards/SKILL.md) (bring a repository to the standard).
- **A hook** for Claude Code, Codex and OpenCode that refuses whole test suites on the agent's machine, since `standards check` runs what matters and CI runs the rest.
- **A review by a fresh agent.** `standards review` says what to give an agent that did not write the change; `standards wait` puts what it found on the pull request and says when it is missing.

```bash
standards agents setup      # adds the kit to Claude Code, Codex and opencode on this machine
standards agents check      # says whether it is there and current
```

With [devbox](https://github.com/prabhask5/devbox), it is one line of your dotfiles' `devbox.toml`: `[kits]`, `standards = "github:prabhask5/standards"`. Any other loader can follow [the kit's format](docs/agent-kit.md).

## The dashboard

An optional page of your own: what waits for you, every pull request with its conversation, changes and CI, live runs, flaky tests and quarantine, how fast CI answers, releases, and pushes to your phone. One small container, with Docker Compose or on a platform such as Dokploy: [docs/dashboard.md](docs/dashboard.md). CI never depends on it.

It is one of a kind: self-hosted, for one person, with a demo and an iPhone app. What apps of that kind have in common is written down in [docs/one-person-apps.md](docs/one-person-apps.md), and a repository follows it by saying so in its `CLAUDE.md`. It is no part of the standard.

## Run your own copy

To hold all *your* repositories to your own standard:

1. **Fork or copy** this repository into your account. Make it public, so that private repositories can call it too.
2. **Adopt it**: `scripts/adopt.sh <you>/<repository> "Your Name"` points everything at your copy. Review the diff and commit. The first run on `main` that passes makes the tag `v2`.
3. **Edit [`standard.toml`](standard.toml)**: the settings, the ruleset, the files every repository must have, and exceptions.
4. **Create a fine-grained personal access token** over *All repositories*, with read and write on Administration, Contents, Pull requests, Workflows, Secrets, Variables and Issues, and read on Actions. Store it as the secret `STANDARDS_TOKEN` of your copy.
5. **Look before it acts**: *Actions → Reconcile → Run workflow*, with *dry run*, prints every change it would make. Then let its schedule apply them.
6. Optional, for [iPhone apps](docs/iphone.md): `standards iphone setup`, and the page they are installed from ([get](https://github.com/prabhask5/get), `[iphone]` in `standard.toml`).
7. Optional: `node webhook/setup.mjs` ([below](#set-up-new-repositories-at-once)).

After the first night, make the package `standards-supply` public (your GitHub profile, Packages, the package, Package settings, Change visibility): it holds copies of the public images your tests use and prepared virtual machines, and every repository's runs may then start from them. Until you do, they fetch everything from where it comes from.

What the reconciler does to each repository you own (not forks, not archived), every six hours and whenever the standard changes:

| Step | Effect |
|---|---|
| settings | squash merges only, branches deleted after a merge, auto-merge allowed, pull requests only from collaborators |
| people | checks that nobody but you, and what acts for you, can write: open, close or merge a pull request. `[people]` names who else may |
| security | Dependabot alerts, secret scanning with push protection, private vulnerability reports (public repositories) |
| ruleset | the default branch takes only pull requests whose `ci / required` passed (or the dashboard's `standards / required`, which says the same sooner), squashed; no force pushes. Nobody bypasses it, but the dashboard where you turned ["Merge anyway"](docs/dashboard.md#set-it-up) on. Applied only once the repository calls standards, so nothing is locked out on the way |
| secrets | copies the secrets that `standard.toml` names |
| start | a repository without any workflow gets the workflow, the pre-push hook and a LICENSE on its default branch at once, an empty one too |
| files | a pull request when the workflow or the pre-push hook is out of date, which merges by itself once its checks passed |
| night | starts the nightly run of a repository that had none, where the webhook below is not set up or did not come through; has what is left of a failed one checked again when standards has a newer version |
| audit | one issue that lists what the repository lacks (a description, README, ARCHITECTURE.md, …), closed when it is complete |

It changes only what differs. GitHub's Free plan has no rulesets for private repositories; the reconciler says so and goes on. *Actions → New repository* tries all of it with two throwaway repositories, which it deletes again.

### Set up new repositories at once

GitHub starts scheduled workflows late or not at all, and tells only an *App* that a repository was created. [`webhook/`](webhook/) is a small Cloudflare Worker (free plan) for such an App: it starts the reconciler for a repository within seconds of its creation or a push to its default branch, and keeps the six-hourly and nightly schedules on time.

```bash
node webhook/setup.mjs
```

This deploys the Worker (`wrangler` asks you to log in), creates the GitHub App in your browser, has you install it on all repositories, and stores the token that lets your copy's CI deploy the Worker from then on. No key is printed or written to disk. Running it again updates what is there.

### Your own machines

Jobs run on GitHub's runners. `standard.toml` can send some or all of them to your own: [docs/self-hosting.md](docs/self-hosting.md). A pull request from a fork never leaves GitHub's.

## Limits

- GitHub Actions, on GitHub.com. Linux runners, and macOS for suites that need a Mac. Not Windows.
- One owner's repositories: an account or an organization.
- Static Linux programs in releases; other systems build theirs in a suite of their own.
- What a language has no adapter for runs as a command (`run`), which passes or fails as a whole.

## How it works

[ARCHITECTURE.md](ARCHITECTURE.md) explains every part and why it is as it is. To work on it: [docs/development.md](docs/development.md).

## License

[MIT](LICENSE)
