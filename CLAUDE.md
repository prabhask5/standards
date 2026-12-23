# standards

The shared pipeline and the repository standard. `README.md` is for people using them (the `tests/ci.toml` format, setup, running your own); [`ARCHITECTURE.md`](ARCHITECTURE.md) explains how every part works and why; `docs/development.md` has the commands. This file holds the rules for changing it.

Other people's repositories call this pipeline at `@main`, so a merged change reaches all of them on their next run.

## Layout

| Path | What |
|---|---|
| `.github/workflows/pipeline.yml` | The reusable pipeline: `plan` → levels `l0`–`l4` → `required` → `publish` → `post` → `finish` |
| `actions/stage/action.yml` | Composite action every stage job runs: toolchains, artifacts, `run_stage.py`, result upload |
| `ci/plan.py` | `tests/ci.toml` (or autodetection) → levels, release, post jobs; the sync check |
| `ci/needs.py` | The stage action's first step: a stage whose need failed is written as not run, and nothing is set up for it |
| `ci/run_stage.py` | One stage: commands, retry from a clean slate, error lines, flaky detection, result JSON |
| `ci/report.py` | The verdict, the run summary and the ntfy notification |
| `reconcile/reconcile.py`, `standard.toml` | Repository settings, ruleset, secrets, stub files, audit issue |
| `templates/` | Files kept identical in every repository by the reconciler (`ci.yml`, and `pre-push`, which stays executable; `ci-v2.yml` and `pre-push-v2` for a repository that has moved to version 2) |
| `examples/` | Example `tests/ci.toml` files, each tested (`tests/test_examples.py`) |
| `scripts/adopt.sh` | Repoints a fork at its new owner (`tests/test_adopt.py`) |
| `agent-kit.toml`, `agents/` | The agent kit (format: `docs/agent-kit.md`): the rules for agents (`agents/RULES.md`), the skills (`repo-standards` with its templates, `write-tests`), the command (`agents/bin/standards`) and the hook that keeps suites in CI (`tests/test_agent_hook.py`) |
| `webhook/` | Optional Cloudflare Worker: a GitHub App's `repository` and `push` events → a reconcile dispatch for that repository, and the schedules GitHub's cron doesn't keep (the reconciler's six-hourly sweep, nightly CI) on Cloudflare's cron; `setup.mjs` deploys it, creates and installs the App and stores the deploy token in one run; CI's `webhook` job deploys it on every merge (`tests/webhook.test.mjs`, `tests/webhook-setup.test.mjs`) |
| `v2/`, `.github/workflows/standards.yml`, `actions/job/`, `docs/v2/spec.md` | Version 2: the `standards` command and the workflow that runs it, called at the tag `v2` (ARCHITECTURE.md § Version 2). `tests/test_v2*.py` run every adapter against its real tool |
| `dashboard/`, `docs/dashboard.md` | The optional dashboard: one Go program (standard library only) with a Preact interface built in (ARCHITECTURE.md § The dashboard). It reads GitHub and the runs' records, presses GitHub's buttons, and decides nothing |
| `.github/workflows/ci.yml` | This repository's CI: version 2 of the pipeline from the commit under test, then the tag `v2`, the dashboard's image and the webhook |
| `tests/` | Unit tests (stdlib `unittest`, no dependencies except PyNaCl for sealing secrets) |

## Rules

- **Standard library only** in `ci/` and `v2/`: the scripts run on every runner before any setup. Python ≥ 3.11 (`tomllib`).
- **The webhook has no dependencies** either: the platform's `fetch` and Web Crypto. It holds only the App's key, and asks GitHub for tokens narrowed to the job: running workflows in this repository, or, for the nightly schedule, running workflows and reading files.
- **Every third-party action is pinned by commit**, with its version in a comment.
- **Results are files.** Each stage writes `$RUNNER_TEMP/ci-results/<id>.json` (outside the checkout, so no stage's formatter sees it) first as `failed` (so a killed job still reports), then the real result. The gate trusts only those files and the plan; job conclusions are a backstop.
- **The notification never fails a build**, and secrets never reach a stage that did not list them.
- **A test never has to know it is being retried.** A retry starts from the state the first attempt started from: putting the runner back (`Slate` in `run_stage.py`) is the pipeline's job, not each test's. A change that lets a retry see what an earlier attempt left (a container, a file, a process, a temporary directory) is a bug, however convenient. When something a stage leaves can't be seen by the pipeline, the answer is the stage's `reset`, not cleanup inside tests.
- **The stub and `tests/ci.toml` are interfaces** used by repositories that aren't ours. Adding keys is fine; renaming or changing a meaning breaks them all at once. Document every new key in README.md's tables, and if it suits an example, show it there.
- **The owner's name appears only where `scripts/adopt.sh` rewrites it** (the pipeline's checkout and action references, the templates, `standard.toml`). The reconciler reads its own repository from `GITHUB_REPOSITORY`. `tests/test_adopt.py` fails when a new reference is missed.
- Update ARCHITECTURE.md in the same pull request as a change to how something works.
- **The agent kit changes with the standard**, in the same pull request: a change to the pipeline, `tests/ci.toml`, the templates or the reconciler that the rules or the skill describe changes them too. `tests/test_agent_kit.py` fails when a file, heading, key or toolchain they name is gone. The kit names no owner; it reads `owner` from `standard.toml`.
- **The reconciler only converges.** Every step compares first and changes only what differs. It never pushes to a default branch (files go by pull request), and it deletes only what `standard.toml` names as replaced.
- GitHub limits: a reusable workflow can't loop steps, so uploads and downloads have three fixed slots each and there are five fixed levels. Matrix values reach steps as `fromJSON(inputs.stage)`.

## Verifying a change

The tests here run on fixtures. What they cannot tell is how a change meets real repositories: `python3 ci/plan.py --check --root <some repo>` on a few of them (it only reads their `tests/ci.toml`), and `reconcile.py` without `--apply`, which shows what it would change.
