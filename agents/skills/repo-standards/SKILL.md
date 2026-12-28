---
name: repo-standards
description: Audit a repository against the repository standard and bring it up to it in one pull request — public-facing README, MIT LICENSE, CLAUDE.md, a complete ARCHITECTURE.md deep dive, tests that standards finds and runs, Dockerfile or install.sh, docs/development.md with dev/ infrastructure, the pre-push hook, and removal of internal artifacts. Use when creating a new repository, when a "Repository standards" issue appears, or when asked to clean up a repo or make it public-ready.
---

# Repository standard

Every repository of an account that follows the standard meets it. This skill is part of the standard's agent kit: the standards repository (below, `<kit>`) is three folders up from this file, and every link below points into it, so what you read is the standard as it is in the kit. The account and the license holder are `owner` and `license_holder` in [`standard.toml`](../../../standard.toml); the standards repository is `<owner>/standards` unless the kit came from a copy with another name (its `origin`). The standard has three layers; the repository owns two, and this skill owns the third:

- **Settings** (squash-only, pull requests by collaborators only, the default-branch ruleset requiring `ci / required`, the secrets every repository gets): applied by the [reconciler](../../../reconcile/reconcile.py), within seconds of creating a repository when its webhook is set up ([README, "Set up new repositories at once"](../../../README.md#set-up-new-repositories-at-once)), otherwise at the next six-hourly run. This skill never changes settings by hand.
- **CI and releases**: [standards](../../../README.md) itself. A repository has the workflow file [`templates/ci.yml`](../../../templates/ci.yml), the same everywhere, and says in `tests/ci.toml` only what standards cannot see.
- **Files**: this skill. Written for *this* repository, in public-facing language.

Read [the format of `tests/ci.toml`](../../../docs/ci-toml.md) before you write one.

## 1. Understand the repository first

Before you change anything, read: the manifests, `README.md`, `CLAUDE.md`/`AGENTS.md`, every workflow in `.github/workflows/`, `scripts/`, `tests/`, `git log --oneline -30`, and the visibility (`gh repo view --json visibility`). Then decide:

- **Kind:** *application* (a service or web app that runs in a container), *CLI tool* (people install a binary or a script), *library*, or *config* (like dotfiles). Applications get a `Dockerfile`; CLI tools get an `install.sh`; a repository that is both gets both.
- **Build stage:** if `docs/milestones.md` has unchecked milestones, the repository is being built spec-first. **Keep** `docs/spec/`, `docs/milestones.md`, `docs/agent-workflow.md`, `reference/` and `.claude/commands/` until its release milestone, which removes them. Don't delete them here.

## 2. Audit

Print this table before fixing anything, with one row per item: ✓ / ✗ / ⚠ and what you found.

| Item | Standard |
|---|---|
| `README.md` | For a stranger: what it is and why, a picture if it has a UI, install, usage, configuration, a link to `docs/development.md`, license. No internal notes, plans, to-dos, private hostnames or credentials |
| `LICENSE` | MIT, `Copyright (c) <first year>-<this year> <license_holder>` (one year if they are equal), with the holder from `standard.toml`. Never another name; an existing LICENSE with any other holder is changed to it |
| `CLAUDE.md` | What is particular to this repository, for agents and maintainers: layout, design rules and their reasons, how to regenerate what is committed, quirks and versions of outside programs. Short; points to ARCHITECTURE.md for how things work. **Nothing that is the same in every repository**: no test or CI commands to run before a push, no pull request procedure, nothing about the shared pipeline, nothing that contradicts or repeats the standard's [`agents/RULES.md`](../../../agents/RULES.md), which wins. Take such lines out; keep the rest and fill gaps. The same goes for `AGENTS.md`, `.claude/` and workflow documents. Commands for people are in `docs/development.md` |
| `ARCHITECTURE.md` | **Every part of the system in its full technical depth** (frontend, backend, data, background work, integrations, infrastructure and deployment, security, performance, testing and CI) with the decisions and their trade-offs. Two readers: someone evaluating the project's engineering, and a maintainer who must be able to explain any part of it. Outline in [`templates/architecture.md`](templates/architecture.md) |
| `tests/` | Every test lives here (small unit tests beside the code only where the language expects it). Tests cover the behaviour a user relies on, not just that it compiles |
| `tests/ci.toml` | Only what `standards suites` does not find by itself: what a suite needs, its own hygiene rules, `[release]` if it ships anything. No file at all when nothing is left to say |
| `ios/` and `[iphone]` | An iPhone app, where there is one: `standards iphone new` writes a first one that works (the [`iphone-app`](../iphone-app/SKILL.md) skill). Never an Xcode project, signing settings or a workflow |
| `.github/workflows/ci.yml` | Exactly [`templates/ci.yml`](../../../templates/ci.yml); no other workflow that tests, releases or runs at night |
| CI machinery | None: no `scripts/ci.sh`, no check, budget, package or release scripts, no setup action. Generators and tools people use by hand stay |
| `Dockerfile` / `install.sh` | Dockerfile: multi-stage, non-root where possible, `HEALTHCHECK`, `.dockerignore`. install.sh: POSIX sh, downloads the release and verifies `SHA256SUMS` (template in [`templates/install.sh`](templates/install.sh) here) |
| `docs/development.md` | Prerequisites with versions, setup, `dev/` infrastructure, running it, tests, the hook, CI, releasing (template in [`templates/development.md`](templates/development.md)) |
| `dev/` | What local development needs that isn't the project: `compose.yml` for databases and services, seed scripts, `dev/README.md`. Omit if nothing is needed |
| `.githooks/pre-push` | Exactly [`templates/pre-push`](../../../templates/pre-push) of the standard, executable. The reconciler keeps it and the workflow file in sync from then on |
| An agent can check all of it | The six things [below](#an-agent-can-check-all-of-it) |
| Artifacts | Nothing internal (below) |

**Internal artifacts** to remove, or fold into `CLAUDE.md` or `ARCHITECTURE.md` when they hold real knowledge: scratch and planning notes (`NOTES.md`, `TODO.md`, `PLAN.md`, `*.draft.md`, design notes that duplicate those two files); `.claude/settings.local.json`; editor directories; logs, dumps, build outputs, `.DS_Store`; committed `.env` files (keep `.env.example`); commented-out code; `console.log`/`dbg!`/print debugging; to-do and fix-me markers (open issues instead); personal paths (`/home/<user>`, `/Users/<user>`); former names of the owner; anything that names a private machine, address or account. Also check history for secrets: `gitleaks git --redact` if available, otherwise `git log -p | grep -nEi '(api[_-]?key|secret|token|passw)'`. A secret in history **stops the work**: tell the repository's owner, because it must be rotated and making the repository public would expose it.

### An agent can check all of it

[Agents check everything themselves](../../../agents/RULES.md#you-check-everything), and a person judges the design from their pictures. The software has to be built for that. A repository without screens needs only the last three, where they apply.

| | What it is | Enough when |
|---|---|---|
| 1. **An API for everything its screens do** | Whatever can be pressed can be called, with the same rules and the same words for what is wrong, described as OpenAPI (generated from the code, or held to it by a test) | A whole use of the program works with `curl` alone |
| 2. **A demo mode**, in the repositories that the row about it in `standard.toml` names, and in no other | Every screen, every state of it (empty, loading, wrong, offline, very long, much data) and every movement on invented data, in the program itself and without a sign-in or a server, told as **journeys**: a few stories somebody would really live, each from one end to the other in one world where what was done stays done, never a list of variants to jump between. What comes next is marked; *Next* does it or the person does it themselves, and nothing moves on by itself. Any step can be gone to, back to, and seen again | A picture of every state takes one script, and a new state is a new step of the demo in the same pull request |
| 3. **A local stack with invented data** | `dev/` starts what the program needs, and one command fills it: the same names, numbers and dates each time, few or many rows on request | Two runs give the same pictures |
| 4. **Stand-ins for outside services** | A small program or module for each service that is not yours, which answers as the real one was seen to and **fails on request**: slow, refused, half an answer, too many requests | Every failure the user can meet can be shown without the real service |
| 5. **A sign-in an agent can pass** | In tests and the local stack only: an account that is made with the data, or a stand-in for the mail or the passkey. A production build has no such way in, and a test says so | The end-to-end tests begin signed in, with nothing of a real account |
| 6. **No step that only a person can do** | Set-up, release and update need no clicking through a site, no code from a phone, no file edited by hand. What the outside world insists on is done once and written down | Someone with the repository and no account gets it running |

The standard's audit names the first four where the names of the files tell that they are missing (the table `audit.checkable` in [`standard.toml`](../../../standard.toml)); the last two you find out by trying. A name is not proof either: open what is there and use it.

## 3. Fix: one branch, one pull request

`git switch -c standards`. Then work through the items, in this order:

1. **Remove artifacts.** List what you are removing in the pull request.
2. **LICENSE.** Take the first year from `git log --reverse --format=%ad --date=format:%Y | head -1`.
3. **CI.** Put the workflow file in place, then take the old machinery apart, piece by piece. Nothing it checked may be lost; say in the pull request where each piece went.
   - Run `standards suites` in the repository. What it lists needs no word from you.
   - **Tests it does not list** get a suite in `tests/ci.toml`, with what they need: `services` instead of a script or a `docker compose up`, `machines` or `devices`, `needs = ["release"]` for tests that install what a release ships. A script that is itself a test (it asks a running program and fails) moves into `tests/` and becomes the `run` of a suite.
   - **Hygiene scripts**: links, leftovers, secrets, pinned Actions and unfinished work are built in. The repository's own forbidden words become `[hygiene] forbid`.
   - **Budgets**: the program that measures prints `name value`; the limits go in a file; standards compares.
   - **Generators** whose output is committed: `[generated]`.
   - **Release workflows and scripts**: `[release]`. Keep the names of the files that installers look for (`files`). Images that a release ships are its `images`, never a workflow of their own.
   - **Nightly jobs**: `nightly`. **Several systems**: `nightly = { systems = […] }` and `{system}` in `run`.
   - **Rust**: tests that must not run together (they share a port, a terminal, one server) need a group in `.config/nextest.toml`: every test is a process of its own, and a lock inside the program holds nothing back.
   - Then delete the scripts, the setup actions and the other workflows, and every mention of them in the documents.
   - Anything `tests/ci.toml` cannot say: write it in the pull request and open an issue at the standards repository. Don't keep a script for it silently.
   - **The old ruleset** may require checks that no longer exist. The reconciler replaces it while the pull request is open; `gh workflow run reconcile.yml -R <owner>/standards -f repo=<name>` does it now.
4. **Tests.** If the tests don't exercise what a user relies on, add real tests, in `tests/`, against the real code. Never write placeholder tests or tests that only assert true. How: the [`write-tests`](../write-tests/SKILL.md) skill.
   What an agent needs to check everything (the six things above) comes with them, the largest gap first. One that is a project of its own, a demo mode for a large program for example, gets an issue instead of a hurried start.
5. **Dockerfile or install.sh**, and `.dockerignore`. An image is tested as soon as there is a Dockerfile; say what it must answer in `tests/image.toml`.
6. **dev/** and **docs/development.md.** Every command in them must actually work: run them.
7. **.githooks/pre-push** (copy the template exactly, `chmod +x`). If a formatter covers `.github/` or `.githooks/`, add the two managed files to its ignore list: they must stay byte-identical to the templates.
8. **ARCHITECTURE.md**: read *all* the code first (every module, the build and deploy files, the tests). Then write the deep dive from the outline in `templates/architecture.md`. Rules for it:
   - **Complete:** every component and every non-trivial mechanism gets a section, and nothing a reader would need to explain the system is left to "see the code".
   - **Exact:** real function, file, table and endpoint names; real numbers (TTLs, limits, budgets, quotas); diagrams for structure and for flows with more than two actors.
   - **Explains why:** each significant decision as *chose X over Y because Z, at the cost of W*.
   - **True:** check every claim against the code as it is now. An existing design document is a source, not the truth; correct what drifted.
   - **Public:** no private hostnames, credentials or plans.
   - Long is fine. Split it into `docs/architecture/*.md` with ARCHITECTURE.md as the index once one file passes about 100 KB: an agent then reads the index and the area it changes. Each file opens with its area's title (`# Sync`), and code cites an area by that title as before.
   - If the design already lives in CLAUDE.md, **move** it rather than copy it, and leave the rules behind. When code cites the moved sections (`CLAUDE.md § Name`), rewrite the citations and whatever checks them in the same pull request.
   - A repository being built in milestones gets an **as-built** ARCHITECTURE.md: what exists, linking into the spec for the rest, growing with each milestone.
9. **CLAUDE.md**, then **README.md** last, since it describes the finished state. README links to ARCHITECTURE.md ("How it works").

**Language for public files:** write for someone who has never heard of the owner or their machines. Say what the project does and why, in plain words. Use no first-person plans ("I want to…", "later I'll…"), no names of private machines or services (generalize them, e.g. "a home server"), no milestone chatter. Use real commands and real defaults; never invent features.

## 4. Verify, then open the pull request

- `standards check --all`: the configuration, format, lint, hygiene and the quick suites. The rest runs on the pull request (["Tests run in CI" in the rules](../../../agents/RULES.md#tests-run-in-ci)).
- Commit, push, then open the pull request:
  - title "Meet the repository standard"
  - body: the audit table (before → after), what was removed, anything not migrated, and anything left for the repository's owner (secrets to add, rulesets to wait for)
- `standards wait`. The work is not done until it says **Green**. Fix every failure it lists before you push again.
- Don't merge: the repository's owner merges.

## A new repository

`gh repo create <owner>/<name> --private --description "<one sentence>"` (or `--public`; on GitHub's Free plan a private repository gets no rulesets). Nothing else has to be done or merged: within a minute or two ([the webhook](../../../webhook/); without it at the next six-hourly run, or with `gh workflow run reconcile.yml -R <owner>/standards -f repo=<name>`) its default branch has the workflow file, the pre-push hook and a LICENSE, and the settings and the ruleset are there. An empty repository gets its first commit this way, and one with code keeps all of it.

- **Push code you already have first, or start from what is there**: `git pull --rebase` before the first push, and from then on by pull request, because the default branch takes nothing else.
- What only the repository can say (its description, README, CLAUDE.md, ARCHITECTURE.md) is in its issue "Repository standards". Write it with this skill.
- A repository that already has other CI gets a pull request instead, which merges by itself once `ci / required` passed; take the old CI apart with this skill.
