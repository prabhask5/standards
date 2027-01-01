# standards

**Everything between a push and a release, for all your repositories, without any of it in them.** A repository holds its code and its tests. standards finds the tests, runs what a change can affect, says what failed in words you or your coding agent can act on, has fresh agents review it, releases it, and puts your iPhone apps on your iPhone. You press, or an agent does, or a chat with Claude.

```bash
curl -fsSL https://get.prabhas.io/standards/install.sh | sh
standards setup
```

Three questions, about five minutes, and every repository of yours has one small file that calls your own copy of standards. Everything it can do starts from there. [What it does, step by step](docs/setup.md).

<a href="https://ci.prabhas.io/demo">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/pictures/dashboard-night.png">
    <img src=".github/pictures/dashboard-day.png" alt="The dashboard: a pull request whose test failed, with the place, what it said and the command that runs it alone; beside it, on a phone, the three things that need you">
  </picture>
</a>

**[Try the dashboard](https://ci.prabhas.io/demo)**: everything in the demo is invented, and nothing has to be installed. The dashboard is optional, and the one part that you host.

**Testing**

- **It finds your tests.** Rust, Go, TypeScript and JavaScript, Python, C and C++, Playwright, container images; formatters, linters, vulnerable dependencies, secrets, dead links. What it cannot see (a test needs a database, a release has a `.deb`) goes in one short file, [`tests/ci.toml`](docs/ci-toml.md).
- **Red means your code or your test.** A download that fails, a registry that is down, a runner that dies: standards tries again, on another machine if need be, and the check waits. It never turns red for something that is not in the repository.
- **One round, every failure.** One comment on the pull request lists each failed test with its file, line, message, output and the command that runs it alone. `standards wait` prints them in your terminal as they happen.
- **Fast by itself.** It learns how long each test takes, runs only what a change can affect, splits slow suites over several machines and puts quick ones together on one. Nobody tunes it.
- **Flaky tests are handled honestly.** A failed test runs once more, alone. If it passes, it is reported as flaky and doesn't block. What fails on `main` though it passed on the pull request with the same code, and a budget anywhere, gets one more try on a new machine; after two flakes in two weeks it is quarantined until it has been clean for twenty runs.

**Merging and releasing**

- **[Fresh agents review every change](#for-coding-agents)**, if you switch it on: they read the code, use what was built and look at its screens, and GitHub holds the merge until what they found is dealt with.
- **Releases with one button or one command**: binaries, `.deb` and `.rpm`, crates, container images, checksums and attestations. The version is worked out, never typed.
- **[iPhone apps without the App Store](docs/iphone.md).** A folder `ios/` and three lines, and an app is built, tested, photographed, signed and on your iPhone, from your own page. Try what a pull request makes of it beside the real one, go back to an earlier version, or [share it](docs/iphone.md#sharing-an-app) with somebody through one link.

**For agents, and for you from anywhere**

- **[Claude and other chat apps](docs/connector.md) connect to it** over MCP: "this failed, fix it", "merge it once it is green", "send the app to my iPhone". They read every page of the dashboard, and do what you let them.
- **[Machines](docs/machines.md) that stay**: any command on a large Linux machine or a Mac of GitHub's, with your checkout as it is, and [your own Mac](docs/mac.md) for whatever needs an iPhone, locked down to a short list. For nothing.
- **Made for coding agents.** The rules, skills and hooks that teach Claude Code, Codex and OpenCode the loop come [with it](#for-coding-agents).
- **One [dashboard](docs/dashboard.md) for all of it**, on your phone too, with notifications and [an API](docs/iphone-app.md).

**What you need**: a GitHub account, and a Mac or Linux computer with Python 3.11 or newer. No server: jobs run on GitHub's machines, or [on yours](docs/self-hosting.md) if you like. Only the dashboard wants one: a single small container, for amd64 and arm64.

**What it costs**: nothing. Public repositories have GitHub's machines for free, and private ones 2,000 minutes a month; when those are used up GitHub stops, unless you gave it a budget.

**Whose it is**: yours. The GitHub App, its key, the settings and the copy of the framework that your repositories call are in your own account. There is no service behind it and nothing is reported to anybody. Your copy reads new versions from this repository, tries them on your repositories first, and takes them by itself or [when you say so](docs/setup.md#the-settings). `standards remove` takes all of it away again.

There is also a **reconciler**, which keeps the settings of every repository you own the same (squash merges, a protected `main`, security features, these workflow files) and deletes branches nobody needs. `standards join` takes a new repository in.

These are the tools [prabhask5](https://github.com/prabhask5)'s repositories run on. You can see it at work here: [this repository's CI](https://github.com/prabhask5/standards/actions) is standards too.

## Contents

- [Start](#start)
- [On your computer](#on-your-computer)
- [What runs when](#what-runs-when)
- [When something fails](#when-something-fails)
- [Releases](#releases)
- [Notifications](#notifications)
- [For coding agents](#for-coding-agents)
- [The dashboard](#the-dashboard)
- [Holding your repositories to it](#holding-your-repositories-to-it)
- [Limits](#limits)

## Start

1. **Install the command**, on macOS or Linux. Python 3.11 or newer is all it needs; where that is missing it says what to press.
2. **`standards setup`** asks three things: may it make a GitHub App for you, what your standards repository is to be called, and which of your repositories it is for. Nothing changes before a yes, it goes on where it was cut off, and `standards remove` takes all of it away again.
3. **Look at a pull request.** Its check `ci / required` says whether everything passed, and a merge waits for it.

There is more, a command each: [the dashboard](docs/dashboard.md) (`standards setup dashboard`), [what your coding agents are told](#for-coding-agents) (`standards setup agents`), [iPhone apps](docs/iphone.md) (`standards setup iphone`). `standards` alone says how everything stands.

You don't need to delete anything first, but afterwards a repository's own CI scripts, setup steps and other test workflows have nothing left to do. What standards cannot see by itself goes into [`tests/ci.toml`](docs/ci-toml.md).

**One repository, without setting anything up**: copy [`templates/ci.yml`](templates/ci.yml) to `.github/workflows/ci.yml`. It then calls this repository's pipeline, at the tag `v2`. The tag moves only after standards' own CI passed and nothing turned red in the repositories that call it. To stay on one commit, name it twice:

```yaml
    uses: prabhask5/standards/.github/workflows/standards.yml@<commit>
    with:
      standards-ref: <commit>
```

## On your computer

`standards` runs the tests of any repository, whatever its language, the way CI does. On macOS or Linux, with Python 3.11 or newer:

```bash
curl -fsSL https://get.prabhas.io/standards/install.sh | sh
```

`standards update` brings the newest release, and `standards update 2.1.0` that one, back to it as well; `standards --version` says which you have. Once a day, at a terminal, the command says when a newer one is out. [The script](install.sh) needs no root and no Git: it checks that it got what standards' own CI built, keeps it in `~/.local/share/standards` and links the command into `~/.local/bin`; to uninstall, remove both. A [devbox](https://github.com/prabhask5/devbox) whose dotfiles name the agent kit has the command already.

| Command | What it does |
|---|---|
| `standards check` | Before a push: format, lint and the tests your change can affect. `--all` runs every quick suite, `--cover` lists the lines you added that no test runs |
| `standards review` | How many [fresh agents](#for-coding-agents) review the change, and what to give each |
| `standards wait` | After a push: every failure as soon as it is known. It posts the review and the pictures of the screens. Ends with 0 green, 1 failures, 3 when standards or GitHub could not finish, 4 when only the review or the pictures are missing |
| `standards join` | Hold a new repository to the standard, from a checkout of it: its CI, its settings, its LICENSE |
| `standards why <run>` | The failures of any run, by its number or address |
| `standards run <suite> [<test>]` | One suite, or one test of it, with the services it needs |
| `standards run <suite> --on ci` | The same on GitHub's machines, from what is in your checkout now, committed or not: for what your computer cannot run |
| `standards machine run [--mac] -- <command>` | Any command on [a machine of GitHub's that stays](docs/machines.md), Linux or Mac, with your checkout: its output and exit code as if it ran here |
| `standards machine run mymac -- iphone …` | An iPhone on [your own Mac](docs/mac.md): open a page or an app there, tap, type, photograph |
| `standards iphone apps`, `try`, `send`, `back`, `share` | [Your iPhone apps](docs/iphone.md): how far each is, a pull request's to try, your iPhone rung, an earlier version again, somebody you share with |
| `standards suites` | What was found to test here |
| `standards release <patch\|minor\|major\|pre>` | [Starts a release](#releases) |
| `standards setup`, `settings`, `undo`, `update`, `remove` | [Your own standards](docs/setup.md): made, changed with questions, taken back |
| `standards tidy <folder>` | Removes build output nobody has used for two weeks, in every repository below a folder |

`wait`, `why` and `release` use the sign-in of [`gh`](https://cli.github.com), or your App's where `standards setup` was run.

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
- **Skills**: [`write-tests`](agents/skills/write-tests/SKILL.md) (which tests a change needs, how to prove that a test works, where it goes) [`repo-standards`](agents/skills/repo-standards/SKILL.md) (bring a repository to the standard) and [`standards-repository`](agents/skills/standards-repository/SKILL.md) (make a new one, or have any ship an iPhone app or a package).
- **A hook** for Claude Code, Codex and OpenCode that refuses whole test suites on the agent's machine, since `standards check` runs what matters and CI runs the rest.
- **A review by fresh agents** that did not write the change. `standards review` says how many to start and what to give each: one reads the code, one uses what was built, one looks at every changed screen. `standards wait` puts what they found on the pull request. With **Review before merging** switched on in the dashboard, GitHub merges nothing of more than ten lines of code without it; a bug they found is mended or waits for you, and you alone can say otherwise. No model runs in CI and no key is stored: your own agents do it. [How it works](ARCHITECTURE.md#the-review).

```bash
standards setup agents      # adds the kit to Claude Code, Codex and opencode on this machine
standards agents check      # says whether it is there and current
```

With [devbox](https://github.com/prabhask5/devbox), it is one line of your dotfiles' `devbox.toml`: `[kits]`, `standards = "github:prabhask5/standards"`. Any other loader can follow [the kit's format](docs/agent-kit.md).

## The dashboard

An optional page of your own, in a browser and on your phone's Home Screen: one small container on a server of yours, with `standards setup dashboard` or [by hand](docs/dashboard.md). CI never depends on it. [The demo](https://ci.prabhas.io/demo) shows every page and state.

- **What needs you**, and nothing else, on the first page and as a notification: a pull request that is ready, a finding that is yours to decide, a red `main`, a failed night or release.
- **Every pull request** with its review, conversation, changes and live CI: merge, update, close, take back. Dependabot's small updates merge by themselves, if you like.
- **Runs as they happen**, each test the moment it ends; flaky and quarantined tests; how fast and how reliable CI is, over 12 weeks.
- **Releases**, and taking one back. **iPhone apps**: install, renew, share. **Machines** and your own Mac, with every command and what it printed.
- **Settings** of every repository in one place, behind a passcode or a passkey of yours.

**Claude, and whatever speaks MCP, connects to it**: *Settings → Connectors → Add custom connector* in Claude, with your dashboard's address and `/mcp`. You choose whether it may do everyday things (run again, try an app, run a command) and lasting ones (merge, release); everything it does is in the log with its name. [What it can do, and what no agent can](docs/connector.md).

It is one of a kind: self-hosted, for one person, with a demo and an iPhone app. What apps of that kind have in common is written down in [docs/one-person-apps.md](docs/one-person-apps.md), and a repository follows it by saying so in its `CLAUDE.md`. It is no part of the standard.

## Holding your repositories to it

`standards setup` makes a repository of your own, `my-standards` unless you say otherwise. It holds a copy of the framework, which keeps itself up to date, and [`standard.toml`](docs/setup.md#the-settings), which is yours. From there the **reconciler** looks at each repository you own (not forks, not archived), every six hours and whenever the settings change; with a dashboard also the moment one is created or its `main` moves:

| Step | Effect |
|---|---|
| settings | squash merges only, branches deleted after a merge, auto-merge allowed, pull requests only from collaborators |
| people | checks that nobody but you, and what acts for you, can write: open, close or merge a pull request. `[people]` names who else may |
| security | Dependabot alerts, secret scanning with push protection, private vulnerability reports (public repositories) |
| ruleset | the default branch takes only pull requests whose `ci / required` passed (or the dashboard's `standards / required`, which says the same sooner), squashed; no force pushes. Nobody bypasses it, but the dashboard where you turned ["Merge anyway"](docs/dashboard.md#set-it-up) on. Applied only once the repository calls standards, so nothing is locked out on the way |
| secrets | copies the secrets that `standard.toml` names |
| start | a repository without any workflow gets the workflow, the pre-push hook and a LICENSE on its default branch at once, an empty one too |
| files | a pull request when the workflow or the pre-push hook is out of date, which merges by itself once its checks passed |
| leftovers | deletes the branches nobody needs: a day after their pull request ended, merged or not, and two weeks after the last push where there is none. `[branches] keep` names those that stay |
| night | starts the nightly run of a repository that had none, where there is no dashboard to start it, or it did not; has what is left of a failed one checked again when standards has a newer version |
| audit | one issue that lists what the repository lacks (a description, README, ARCHITECTURE.md, …), closed when it is complete |

It changes only what differs. GitHub's Free plan has no rulesets for private repositories; the reconciler says so and goes on.

### Your own machines

Jobs run on GitHub's runners. Your `standard.toml` can send some or all of them to your own: [docs/self-hosting.md](docs/self-hosting.md). A pull request from a fork never leaves GitHub's.

## Limits

- GitHub Actions, on GitHub.com. Linux runners, and macOS for suites that need a Mac. Not Windows.
- One owner's repositories: an account or an organization. The dashboard is for one person: whoever has its passcode can merge.
- Static Linux programs in releases; other systems build theirs in a suite of their own.
- What a language has no adapter for runs as a command (`run`), which passes or fails as a whole.

## How it works

[ARCHITECTURE.md](ARCHITECTURE.md) explains every part and why it is as it is. To work on it: [docs/development.md](docs/development.md).

## License

[MIT](LICENSE)
