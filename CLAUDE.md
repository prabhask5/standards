# prabhask5/standards

The shared pipeline and repository standard for every repository of prabhask5. `README.md` is the user-facing reference (the `tests/ci.toml` format, setup). This file is for whoever changes the code.

## Layout

| Path | What |
|---|---|
| `.github/workflows/pipeline.yml` | The reusable pipeline: `plan` → levels `l0`–`l4` → `required` → `publish` → `post` → `finish` |
| `actions/stage/action.yml` | Composite action every stage job runs: toolchains, artifacts, `run_stage.py`, result upload |
| `ci/plan.py` | `tests/ci.toml` (or autodetection) → levels, release, post jobs; the sync check |
| `ci/run_stage.py` | One stage: needs check, commands, retry, error lines, flaky detection, result JSON |
| `ci/report.py` | The verdict, the run summary and the ntfy notification |
| `reconcile/reconcile.py`, `standard.toml` | Repository settings, ruleset, secrets, stub files, audit issue |
| `templates/` | Files kept identical in every repository (`ci.yml` by the reconciler; `pre-push` by the skill) |
| `.github/workflows/ci.yml` | This repository's CI: the pipeline from the commit under test |
| `tests/` | Unit tests (stdlib `unittest`, no dependencies except PyNaCl for sealing secrets) |

## Rules

- **Standard library only** in `ci/`: the scripts run on every runner before any setup. Python ≥ 3.11 (`tomllib`).
- **Every third-party action is pinned by commit**, with its version in a comment.
- **Results are files.** Each stage writes `$RUNNER_TEMP/ci-results/<id>.json` (outside the checkout, so no stage's formatter sees it) first as `failed` (so a killed job still reports), then the real result. The gate trusts only those files and the plan; job conclusions are a backstop.
- **The notification never fails a build**, and secrets never reach a stage that did not list them.
- **The stub and `tests/ci.toml` are interfaces** used by every repository. Every repository runs `@main`: adding keys is fine; renaming or changing a meaning would break them all at once.
- **The reconciler only converges.** Every step compares first and changes only what differs. It never pushes to a default branch (files go by pull request), and it deletes only what `standard.toml` names as replaced.
- GitHub limits: a reusable workflow can't loop steps, so uploads and downloads have three fixed slots each and there are five fixed levels. Matrix values reach steps as `fromJSON(inputs.stage)`.

## Verifying a change

`python3 -m unittest discover -s tests -v`, `actionlint .github/workflows/*.yml templates/ci.yml`, then `python3 ci/plan.py --check --root <some repo>` on a few real repositories, and `reconcile.py` without `--apply`.
