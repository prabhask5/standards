---
name: repo-standards
description: Audit a repository against the repository standard and bring it up to it in one pull request — public-facing README, MIT LICENSE, CLAUDE.md, a complete ARCHITECTURE.md deep dive, tests/ with tests/ci.toml for the shared pipeline, Dockerfile or install.sh, docs/development.md with dev/ infrastructure, the pre-push hook, and removal of internal artifacts. Use when creating a new repository, when a "Repository standards" issue appears, or when asked to clean up a repo or make it public-ready.
---

# Repository standard

Every repository of an account that follows the standard meets it. This skill is part of the standard's agent kit: the standards repository (below, `<kit>`) is three folders up from this file, and every link below points into it, so what you read is the standard as it is in the kit. The account and the license holder are `owner` and `license_holder` in [`standard.toml`](../../../standard.toml); the standards repository is `<owner>/standards` unless the kit came from a copy with another name (its `origin`). The standard has three layers; the repository owns two, and this skill owns the third:

- **Settings** (squash-only, pull requests by collaborators only, the default-branch ruleset requiring `ci / required`, the ntfy secrets): applied by the [reconciler](../../../reconcile/reconcile.py), within seconds of creating a repository when its webhook is set up ([README, "Set up new repositories at once"](../../../README.md#set-up-new-repositories-at-once-optional)), otherwise at the next six-hourly run. This skill never changes settings by hand.
- **CI, releases, deployments**: the [shared pipeline](../../../.github/workflows/pipeline.yml). A repository has the stub `.github/workflows/ci.yml` (from [`templates/ci.yml`](../../../templates/ci.yml)) and describes itself in `tests/ci.toml`.
- **Files**: this skill. Written for *this* repository, in public-facing language.

Read the README section ["`tests/ci.toml`"](../../../README.md#testscitoml) before writing one, and the [examples](../../../examples/).

## 1. Understand the repository first

Before you change anything, read: the manifests, `README.md`, `CLAUDE.md`/`AGENTS.md`, every workflow in `.github/workflows/`, `scripts/` (many repos have `scripts/ci.sh <stage>`), `tests/`, `git log --oneline -30`, and the visibility (`gh repo view --json visibility`). Then decide:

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
| `tests/` | Every test lives here (small unit tests next to code only where the language expects it, listed in `[sync] allow-outside`). Tests cover the behaviour a user relies on, not just that it compiles |
| `tests/ci.toml` | Every CI job the repository needs, as stages; `covers` for every test; `[quick]` for the hook; `[[release]]` if it ships anything; `python3 plan.py --check` clean |
| `.github/workflows/ci.yml` | Exactly the stub from [`templates/ci.yml`](../../../templates/ci.yml) of the standard; no other CI, release or nightly workflows (they move into `tests/ci.toml`) |
| `Dockerfile` / `install.sh` | Dockerfile: multi-stage, non-root where possible, `HEALTHCHECK`, `.dockerignore`. install.sh: POSIX sh, downloads the release and verifies `SHA256SUMS` (template in [`templates/install.sh`](templates/install.sh) here) |
| `docs/development.md` | Prerequisites with versions, setup, `dev/` infrastructure, running it, tests, the hook, CI, releasing (template in [`templates/development.md`](templates/development.md)) |
| `dev/` | What local development needs that isn't the project: `compose.yml` for databases and services, seed scripts, `dev/README.md`. Omit if nothing is needed |
| `.githooks/pre-push` | Exactly [`templates/pre-push`](../../../templates/pre-push) of the standard, executable. The reconciler keeps it (and the stub) in sync from then on; the repository's own checks go in `[quick]`, never in the hook |
| Artifacts | Nothing internal (below) |

**Internal artifacts** to remove, or fold into `CLAUDE.md` or `ARCHITECTURE.md` when they hold real knowledge: scratch and planning notes (`NOTES.md`, `TODO.md`, `PLAN.md`, `*.draft.md`, design notes that duplicate those two files); `.claude/settings.local.json`; editor directories; logs, dumps, build outputs, `.DS_Store`; committed `.env` files (keep `.env.example`); commented-out code; `console.log`/`dbg!`/print debugging; to-do and fix-me markers (open issues instead); personal paths (`/home/<user>`, `/Users/<user>`); former names of the owner; anything that names a private machine, address or account. Also check history for secrets: `gitleaks git --redact` if available, otherwise `git log -p | grep -nEi '(api[_-]?key|secret|token|passw)'`. A secret in history **stops the work**: tell the repository's owner, because it must be rotated and making the repository public would expose it.

## 3. Fix: one branch, one pull request

`git switch -c standards`. Then work through the items, in this order:

1. **Remove artifacts.** List what you are removing in the pull request.
2. **LICENSE.** Take the first year from `git log --reverse --format=%ad --date=format:%Y | head -1`.
3. **tests/ci.toml.** Make each existing workflow job a stage, with the same commands, toolchains, needs, artifacts, secrets and matrix. Keep their `scripts/ci.sh <stage>` calls, so CI and local runs stay the same. Nightly jobs get `on = ["nightly"]`, plus `paths` if they also ran on pull requests touching those paths. Release workflows become `[[release]]` entries (one per kind of tag; `notes`, `title` with `{version}`, image `build-args` and `github-release = false` cover what custom release workflows did; see the release examples in the README). Deployments become stages with `on = ["deploy"]` and an `environment`. Then delete the old workflow files and add the stub. Run [`ci/plan.py`](../../../ci/plan.py) from the kit, `python3 <kit>/ci/plan.py --check`, in the repository and fix every sync problem.
   - Anything the old workflows did that `tests/ci.toml` can't express: say so in the pull request. Don't drop it silently.
   - Check the repository's own hygiene scripts too, and extend their tests with each change. They must allow `<owner>/standards/.github/workflows/pipeline.yml@main` (and nothing else unpinned), `ARCHITECTURE.md`, `docs/development.md` and the executable `.githooks/pre-push`. A personal-identifier denylist may allow the owner's name only in LICENSE and repository URLs: then don't add it anywhere else, the README's license line included.
   - What migrations have needed, so far:
     - **Service containers** (`services:` in a job): the pipeline has none. Start the same images in `before` with a script that waits until each answers (`scripts/it-services.sh up|env|down`), which also makes the suite runnable locally.
     - **The runner image.** The pipeline defaults to `ubuntu-24.04`. A job that ran on `ubuntu-latest` (26.04) keeps `runs-on = "ubuntu-26.04"` in `[defaults]` when anything depends on the OS build: Playwright installs WebKit per Ubuntu release, and the WebKit suites behave differently on each.
     - **Setup comes before `before`.** Toolchain setup makes network connections first, so a port reservation that had to come first must also wait until no socket holds the port (`scripts/stack-ports.sh`).
     - **A retry starts from a clean slate** ([`retry` and `reset`](../../../README.md#testscitoml)), so a test never has to know it is retried: before it, the pipeline removes the containers, networks and volumes, the files in the checkout (except the setup's caches, such as `target/` and `node_modules/`) and the processes the first attempt left, gives each attempt its own `TMPDIR`, and runs `before` again. Write no cleanups or re-runnable setup into tests or `before` to survive a retry. Keep what a stage writes in Docker, the checkout or `$TMPDIR`; for anything else (a fixed directory, a service on the host) give the stage a `reset` command.
     - **Playwright:** `matrix-from` the config's projects, install only that project's browser, `retry = 0` (Playwright retries per test and reports "N flaky", which the pipeline reads), and upload the report `when = "always"`.
     - `fetch-depth = 0` for a stage that diffs against `origin/main` or reads tags; `setup = ["ghcr"]` to pull an image the repository publishes; `qemu` before `buildx` for other architectures; `runs-on = "{matrix.runner}"` for native arm64 runners.
     - Tests named outside the default patterns (`*_test.cpp`, `*-test.sh`, `*_fuzz.cpp`) go in `[sync] test-files`, so the sync check holds them to a stage too.
     - Release workflows that can't be proven with a tag yet stay as they are; say so in the pull request. A workflow that follows CI by name (`workflow_run: workflows: [CI]`) keeps working: the stub is named `CI`.
   - **The old ruleset** requires the old CI's check, which the new pipeline doesn't produce. While the pull request is open the reconciler replaces it with the standard one; run [`reconcile.yml`](../../../.github/workflows/reconcile.yml) with `gh workflow run reconcile.yml -R <owner>/standards -f repo=<name>` instead of waiting for the hour.
4. **Tests.** If the tests don't exercise what a user relies on, add real tests, in `tests/`, against the real code. Never write placeholder tests or tests that only assert true. Every new file must be covered by a stage.
5. **Dockerfile or install.sh**, and `.dockerignore`. Images and binaries are published by the pipeline's `[[release]]` (`images = [...]`, `assets = [...]`).
6. **dev/** and **docs/development.md.** Every command in them must actually work: run them.
7. **.githooks/pre-push** (copy the template exactly, `chmod +x`), and the `[quick]` list: format, lint and typecheck only, seconds in total. If a formatter covers `.github/` or `.githooks/`, add the two managed files to its ignore list: they must stay byte-identical to the templates.
8. **ARCHITECTURE.md**: read *all* the code first (every module, the build and deploy files, the tests). Then write the deep dive from the outline in `templates/architecture.md`. Rules for it:
   - **Complete:** every component and every non-trivial mechanism gets a section, and nothing a reader would need to explain the system is left to "see the code".
   - **Exact:** real function, file, table and endpoint names; real numbers (TTLs, limits, budgets, quotas); diagrams for structure and for flows with more than two actors.
   - **Explains why:** each significant decision as *chose X over Y because Z, at the cost of W*.
   - **True:** check every claim against the code as it is now. An existing design document is a source, not the truth; correct what drifted.
   - **Public:** no private hostnames, credentials or plans.
   - Long is fine. Split it into `docs/architecture/*.md` with ARCHITECTURE.md as the index only when one file would pass about 2,000 lines.
   - If the design already lives in CLAUDE.md, **move** it rather than copy it, and leave the rules behind. When code cites the moved sections (`CLAUDE.md § Name`), rewrite the citations and whatever checks them in the same pull request.
   - A repository being built in milestones gets an **as-built** ARCHITECTURE.md: what exists, linking into the spec for the rest, growing with each milestone.
9. **CLAUDE.md**, then **README.md** last, since it describes the finished state. README links to ARCHITECTURE.md ("How it works").

**Language for public files:** write for someone who has never heard of the owner or their machines. Say what the project does and why, in plain words. Use no first-person plans ("I want to…", "later I'll…"), no names of private machines or services (generalize them, e.g. "a home server"), no milestone chatter. Use real commands and real defaults; never invent features.

## 4. Verify, then open the pull request

- Run `plan.py --check` and `bash -n .githooks/pre-push`; the hook runs the `[quick]` commands on push. Don't run the test suite or any CI stage locally: the pull request runs them (["Tests run in CI" in the rules](../../../agents/RULES.md#tests-run-in-ci)).
- Commit, push, then open the pull request:
  - title "Meet the repository standard"
  - body: the audit table (before → after), what was removed, anything not migrated, and anything left for the repository's owner (secrets to add, rulesets to wait for)
- `gh pr checks --watch`. The work is not done until `ci / required` is green. Fix failures from the job summaries; they name the stage, command and first error lines. Reproduce only the failing test, rerun only that test after the fix, then push.
- Don't merge: the repository's owner merges.

## A new repository

`gh repo create <owner>/<name> --public` (or `--private`; on the free plan private repositories get no rulesets). The reconciler then applies the settings, opens the pull request with the stub and the pre-push hook, and the standards issue: within seconds through the [standards webhook](../../../webhook/), or within the hour without it. If nothing has happened after a minute, `gh workflow run reconcile.yml -R <owner>/standards -f repo=<name>` does it now. Then run this skill for the files. Merge that pull request first or include both files in yours; either way, the first green `ci / required` makes the ruleset satisfiable.
