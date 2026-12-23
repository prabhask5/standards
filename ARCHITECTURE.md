# standards: architecture

This repository is two programs that share one idea: **a repository should describe itself in one file, and everything else should be derived and enforced centrally.**

- **The pipeline**: a reusable GitHub Actions workflow plus three Python scripts. It turns `tests/ci.toml` into parallel jobs, runs them with retries and flaky detection, gates the result, and publishes releases and deployments.
- **The reconciler**: a scheduled Python program that converges every repository of an account to `standard.toml`.

The constraints that shaped both:

- **GitHub Actions' static workflow model.** Job graphs, step lists and action references are fixed when a workflow is parsed, while a repository's stages are data.
- **Trust.** Each stage gets only the secrets it names. Pull request code runs with a read-only token.
- **Nothing may be silently lost.** A test no stage runs, a job that dies without reporting and a flaky pass must all be visible.

## Contents

- [The system at a glance](#the-system-at-a-glance)
- [The planner (`ci/plan.py`)](#the-planner-ciplanpy)
- [The job layout (`pipeline.yml`)](#the-job-layout-pipelineyml)
- [The stage action](#the-stage-action)
- [The stage runner (`ci/run_stage.py`)](#the-stage-runner-cirun_stagepy)
- [The gate and notifications (`ci/report.py`)](#the-gate-and-notifications-cireportpy)
- [Releases and deployments](#releases-and-deployments)
- [The reconciler](#the-reconciler)
- [The webhook](#the-webhook)
- [The stub and the pre-push hook](#the-stub-and-the-pre-push-hook)
- [The agent kit](#the-agent-kit)
- [Security model](#security-model)
- [Testing and CI](#testing-and-ci)
- [Version 2](#version-2)
- [The dashboard](#the-dashboard)
- [Limits and future work](#limits-and-future-work)
- [Glossary](#glossary)

## The system at a glance

```
 a repository                                     this repository
┌──────────────────────────────┐        ┌─────────────────────────────────────────────────────────┐
│ .github/workflows/ci.yml ────┼─uses──▶│ .github/workflows/pipeline.yml (workflow_call)           │
│   (the stub, identical       │        │                                                         │
│    everywhere)               │        │  plan ──▶ l0 ──▶ l1 ──▶ l2 ──▶ l3 ──▶ l4                │
│ tests/ci.toml ───────────────┼─read──▶│   │      └─ each a matrix of stage jobs (actions/stage) │
│ .githooks/pre-push           │        │   │                      │ results as artifacts          │
└──────────────────────────────┘        │   ▼                      ▼                               │
                                        │ required (gate, ntfy) ──▶ publish ──▶ post ──▶ finish    │
                                        │                         (tags)     (after/deploy)        │
                                        │                                                         │
                                        │ .github/workflows/reconcile.yml (6-hourly)              │
                                        │   reconcile.py + standard.toml ──REST──▶ every repository│
                                        └─────────────────────────────────────────────────────────┘
```

**Tech stack:** GitHub Actions (reusable workflows, composite actions, matrices, environments, artifacts, attestations), Python 3.11+ with the standard library only (`tomllib`, `urllib`, `subprocess`) for everything that runs in CI, PyNaCl for sealing secrets in the reconciler, bash for glue, ntfy for notifications.

## The planner (`ci/plan.py`)

The planner turns a repository into a plan: JSON describing exactly which jobs run, on which runners, in which order, with what. It's the only place where the configuration is interpreted. Everything downstream executes the plan without making decisions of its own.

### Input: configuration or autodetection

`load()` reads `tests/ci.toml` with `tomllib`. Without the file, `detect()` builds an equivalent configuration from the repository's manifests:

| Manifest | Stages produced |
|---|---|
| `Cargo.toml` | `static` (`cargo fmt --check`, `clippy -D warnings`), `rust` (`cargo test --workspace --locked`) |
| `go.mod` | `static` (gofmt, `go vet`), `go` (`go test ./...`) |
| `package.json` | `static` (install by lockfile, then whichever of `format:check`, `lint`, `typecheck`, `check` exist), `test` if a `test` script exists; pnpm, yarn or npm chosen from the lockfile |
| `pyproject.toml` / `requirements.txt` | `python` (editable install, pytest) |
| `Dockerfile` | `docker` (`docker buildx build`) |

The `static` commands of every detected toolchain are merged into one stage. Autodetected repositories skip the sync check, which needs `covers` declared by a human.

### Validation

`normalize_stage()` merges `[defaults]` under each stage and turns every list-or-string field into a list. It rejects, with a message that names the stage and the key:
- unknown keys
- unknown toolchains or triggers
- `retry` outside 0–2
- `reset` when `retry` is 0 (it runs only before a retry)
- malformed uploads
- more than 3 uploads or downloads
- a deploy stage without an environment

Errors are `PlanError`s, printed as `::error file=tests/ci.toml` annotations, so a broken configuration fails at the plan step with a precise message rather than somewhere obscure later.

`resolve_toolchain_files()` works out where each toolchain's version is pinned (`.node-version`, then `.nvmrc`, `.tool-versions`, then `package.json`; the `package.json` whose `packageManager` names pnpm, falling back to `web/package.json` for monorepos; the matching `pnpm-lock.yaml` for caching), so the setup steps in YAML are plain lookups with no logic.

### Matrices

`expand_matrix()` turns one stage into one job per entry:

- `matrix = { a = [..], b = [..] }` is a cartesian product, built by folding the keys.
- `matrix = { include = [...] }` is an explicit list.
- `matrix-from` reads values out of a file with a regex, optionally starting after an anchor string (`after = "projects:"`). This is how Playwright projects become jobs without running Node in the plan job.

Each job gets `{matrix.key}` substituted recursively through every string (commands, runner labels, artifact names), `MATRIX_<KEY>` environment variables, a human label (`e2e (webkit)`) and a stable id (`e2e-webkit`) used for result files and artifact names.

### Levels

GitHub Actions can't create jobs at run time, and a job's `needs` must name jobs that exist in the YAML. So the plan places stages into a **fixed number of levels**. `levels_of()` computes each stage's depth: 0 without needs, else 1 + the deepest of its needs. It detects cycles with the path that forms them, and refuses more than 5 levels. Each level becomes one matrix job in the workflow, and all stages of a level run in parallel.

The cost: a level waits for the *whole* previous level, not only for its own needs. That's acceptable because the plan is wide rather than deep (typically `static`/`unit`/`build` at level 0, everything needing `build` at level 1).

A need on a stage that this mode doesn't run (a nightly stage needing a CI-only build) is dropped rather than refused. The same configuration serves every mode.

### Selection by mode

| Mode (from the event) | Stages |
|---|---|
| `ci`, pull request | `on` contains `pr`, plus stages whose `paths` match a changed file |
| `ci`, push to `main` | `on` contains `main`; then deploy stages as post jobs |
| `nightly` (schedule or manual) | `on` contains `nightly` |
| `release` (tag) | the matching `[[release]]` channel's `stages`, then `after` as post jobs |

For releases, `release_channel()` matches the tag with `fnmatch` across channels, so a repository can have `v*` for its app and `ssh-v*` for a client released separately. `version_of()` reads the version from `Cargo.toml` (package or workspace), `package.json` or a command, and the plan refuses a tag that doesn't match it. A suffix (`v1.2.0-rc.1`) makes a pre-release that is never marked latest.

### The sync check

`sync_problems()` holds `tests/` and the configuration together, which is how tests "stay in sync with CI":

1. Every tracked file matching the test-file globs (default `*.test.*`, `*.spec.*`, `*_test.go`, `test_*.py`, `*_test.py`, `*.bats`, `tests/*.rs`; fixtures, `testdata`, `node_modules` and snapshots excluded) must be **inside `tests/`**, unless `[sync] allow-outside` lists it.
2. Every test file in `tests/` must be **matched by some stage's `covers`**.
3. Every `covers` glob must **match at least one file**, so a renamed or deleted suite doesn't leave a stage that tests nothing.

Globs are compiled by a small `glob_to_regex()` (`**/` crosses directories, `*` does not, `{a,b}` alternates) rather than `fnmatch`, whose `*` crosses `/`. The file list is `git ls-files`, so ignored and untracked files don't count.

The plan job writes sync problems as annotations on the offending files but doesn't fail (`--sync-ok`). The stages still run and report, and the **gate** fails. That way a missing `covers` costs one line of configuration, not a rerun of everything.

### Output

`plan.py` writes GitHub step outputs: the whole plan, then `l0`–`l4` as `{"include": [...]}` matrices with `has_l0`–`has_l4` flags, `post` and `release`. It also writes a job summary listing levels and sync problems. `--check` validates locally and prints the stages, which is what the README's one-line check uses.

## The job layout (`pipeline.yml`)

```
plan ─▶ l0 ─▶ l1 ─▶ l2 ─▶ l3 ─▶ l4 ─▶ (cancelled) ─▶ required ─▶ publish ─▶ post ─▶ (cancelled-late) ─▶ finish
```

- **plan** decides the mode from the event (`schedule` → nightly, tag push → release, else ci, unless the caller passed `mode`). For a pull request it reads the changed files through the API (`gh api …/pulls/N/files --paginate`). Then it runs the planner.
- **l0–l4** are identical except for their `needs` and matrix. Each is `if: !cancelled() && has_lN`, so a level with nothing to do is skipped and a failure in one level doesn't stop independent stages in the next. Every job runs `strategy.fail-fast: false`, takes its `runs-on` and `timeout-minutes` from its matrix entry, and is named by its label, so the pull request shows `ci / e2e (webkit)`.
- **required** always runs. It fails at once if the plan failed (a broken `tests/ci.toml`). Otherwise it downloads every result and runs `report.py`. This is the one check a ruleset requires. Jobs can be added or removed in `tests/ci.toml` without touching repository settings.
- **cancelled** and **cancelled-late** (both shown as `if cancelled`) are `if: cancelled()` and run only in a cancelled run, one before `required`, one before `finish`; their result is how those two learn of the cancel (see [the gate](#the-gate-and-notifications-cireportpy)). `cancelled()` can't go in an `env`, and `required` and `finish` keep running after a cancel (`if: always()`) without being cancelled themselves, so a step of theirs can't rely on it: a job's `if` sees the run's state.
- **publish** (tags, after a green gate), **post** (release `after` stages, and deploy stages on `main`) and **finish** (one notification for the whole release or deployment): see [Releases and deployments](#releases-and-deployments).

Each job asks only for the permissions it needs. Levels and the gate get `contents: read`. `publish` gets `contents: write`, `packages: write`, `id-token: write` and `attestations: write`. `post` additionally gets `deployments: write`. The caller (the stub) grants the maximum, because GitHub refuses to start a nested job that asks for more than its caller granted.

## The stage action

`actions/stage/action.yml` is a composite action, the step list every stage job runs. Before it, the job checks the repository out at the stage's `fetch-depth` (1 by default; 0, the whole history, for a stage that compares with `origin/main`).

**Nothing outside a stage's own commands turns its job red by chance.** Every step of the action that fetches from the network (the results of earlier stages, each toolchain, the registry login, the stage's downloads and uploads, its result) is there twice: the first try with `continue-on-error`, the second only when the first failed, and then a failure is a real one. `continue-on-error` covers an action's post step too (checked: a throwaway action that failed its first try and its post step left the job green, `conclusion=success`), so a cache that cannot be saved after a stage passed no longer fails the job; moi's nightly went red that way once, on setup-zig's cache upload (`fetch failed`). `rust-cache` never fails a job at all, and rustup and apt try once more after 15 s. The gate, `finish` and `publish` fetch their artifacts, and log in to ghcr.io (which answered `EOF` twice in distributed-stock-exchange), the same way. A failed first try still leaves its error annotation on the job: noise, not a verdict.

0. **apt** (Linux): the runner's Microsoft sources (`microsoft-prod`, `azure-cli`) are removed, since no stage asks for .NET or PowerShell and `packages.microsoft.com` answered 403 to an `apt-get update` in moi's nightly, which failed the update and the stage. Then the timeouts: `/etc/apt/apt.conf.d/99-ci-timeouts` makes every `apt` in the job, including the ones tools run for themselves (`playwright install --with-deps`), give up on a stalled mirror connection after 30 s and retry, up to 5 times. One stalled Ubuntu mirror once held a stage for 18 minutes until its time limit.
1. **Download earlier results** (`ci-result-*`, merged) into `$RUNNER_TEMP/ci-results`, so the runner can see whether its needs passed.
1. **Its needs passed** (`ci/needs.py`), before any download or toolchain. When a stage this one needs failed or was not run, it writes this stage's result as `skipped` ("Not run: build failed."), adds a notice, and says `run=false`; every step below is conditional on it, so the job sets nothing up and ends without failing: the gate reads the result and names the stage that failed. Before this step existed, the toolchains were set up and the downloads ran first, so when feed's `build` failed all ten jobs that needed it went red with "Artifact not found for name: build", each after its own setup. A `standards-ref` older than `needs.py` (a pinned repository; the action itself always comes from `main`) gets `run=true` and the old check in `run_stage.py`.
2. **Toolchains**, each step conditional on `contains(fromJSON(inputs.stage).setup, '<name>')`:
   - Go via `setup-go` with the module's version file
   - Rust via `rustup` and the repository's `rust-toolchain.toml` (or stable), cached by `rust-cache` keyed by stage
   - pnpm via `pnpm/action-setup` with the right `package.json`
   - Node via `setup-node`, with the pnpm store cache keyed by the lockfile the planner found
   - Zig, Buildx, `taiki-e/install-action` for `tools`, `apt-get` for `apt`
   - Rust's build cache (rust-cache): one cache per job (`shared-key` is the job's id; the jobs of a matrix raced to save one key, "Unable to reserve cache"), for every directory with a `Cargo.lock` (`plan.cargo_workspaces`; the default, the root only, cached 1 KB for compiler-ui, whose Rust is in two directories), saved only from the default branch (`save-if`), so a pull request starts from main's cache and the repository's 10 GB are not filled and evicted by branches. After the stage, always, `target/tmp` (cargo's `CARGO_TARGET_TMPDIR`: tests' own files, state and not cache) is removed with `sudo`: files a container wrote there as root failed rust-cache's tar with `Permission denied`, so moi's `integration` never saved a cache and built from cold every time. `run_stage.py` sets `CARGO_PROFILE_DEV_DEBUG=0`, `CARGO_PROFILE_TEST_DEBUG=0` and `CARGO_INCREMENTAL=0` for a stage with `rust` unless its `env` sets them: moi's `cargo test --no-run` made 13 GB of `target/` with line tables (73 test binaries of 160 MB) and 4.6 GB without, in 2m52s instead of 4m07s on two cores, and a panic still names its file and line.
   - QEMU before Buildx, so a builder can target emulated platforms (images for arm64 on an amd64 runner)
   - `docker`: the daemon pulls Docker Hub's images through Google's copy of it, `mirror.gcr.io`, first (`registry-mirrors` in `/etc/docker/daemon.json`, then a restart, before Buildx and the ghcr login so neither is disturbed). The daemon goes to Docker Hub itself for an image the mirror lacks or when the mirror fails, so a mirror can only add a way, never take one away. Why: Docker Hub refused every anonymous pull of a moi run for two minutes (`unauthorized: incorrect username or password` with no login at all, 8 jobs, 2026-12-16), and it limits anonymous pulls by address, which a hosted runner shares. The step never fails a job: a daemon that does not come back with the mirror is put back as it was.
   - `ghcr`: a login to the GitHub Container Registry with the job's own token, for stages that run inside an image the repository publishes (a toolchain image, say). Every stage job has `packages: read` for this; the stub grants it.
3. **Downloads** the stage asked for (three fixed slots).
3. **`cache`**, the stage's own paths kept between runs (`actions/cache/restore`, key `stage-<job id>-<sha>`, restored by prefix from the newest of the branch's or the default branch's), saved after the stage from the default branch only (`actions/cache/save`), as rust-cache is. Why: distributed-stock-exchange's toolchain image runs ccache in `build/.ccache`, which every job filled from empty, so every job compiled the whole project. `run_stage.py` keeps these paths out of the snapshot and the reset (they are a cache, not state), and enters a new directory that holds one (`build/`) instead of removing it whole.
4. **The stage**: `run_stage.py`, named by the stage's label.
5. **Uploads** (three fixed slots), each conditional on its `when` and on the run step's outcome. `if-no-files-found` is `error` for success uploads, since a missing build output is a bug, and `ignore` for failure and always uploads, since a crash may have produced nothing.
6. **Keep the result** as artifact `ci-result-<id>`, always. This upload and the stage's own `upload` slots use `overwrite: true`: on *Re-run failed jobs* both attempts would otherwise keep an artifact of the same name, and the gate could read the first attempt's result (it once gated a re-run e2e that passed as failed).

Why composite, and why taken from `main`: a reusable workflow can't contain a loop or a "step template", so the step list would otherwise be pasted into six jobs. A composite action keeps it in one place. But `uses:` can't take an expression, and a reusable workflow's local paths (`./…`) resolve against the *caller's* repository. So the action is referenced as `prabhask5/standards/actions/stage@main`, while the Python scripts follow `standards-ref` (they're checked out at that ref). The action only sequences steps; behaviour lives in the scripts.

Why `fromJSON(inputs.stage)`: matrix values reach a composite action only as inputs, and inputs are strings. The whole job is passed as JSON and parsed per expression.

## The stage runner (`ci/run_stage.py`)

The runner executes one stage and **always leaves a truthful result**:

1. **Write a pessimistic result first**: `failed`, "the job stopped before the stage finished (timeout or cancelled)", marked `unfinished`. If the job is killed by its timeout, the result upload (`if: always()`) still finds this file, and the gate reports a timeout instead of "no result". Every later result replaces the file without the mark, so in a cancelled run the gate can tell a stage the cancel stopped from one that failed.
2. **Check needs**, as `needs.py` already did before the job set anything up (the same function, `skip_if_blocked`). If any stage this one needs has a `failed` or `skipped` result, write `skipped: Not run: build failed.` and exit 1, so the gate names the root cause rather than ten cascading failures.
3. **Secrets:** `SECRETS_JSON` (the whole `secrets` context, passed by the workflow) is removed from the environment, and only the names the stage lists are put back.
4. **A snapshot**, before anything of the stage runs (always, since an outage is tried again even with `retry = 0`; about a second for moi's 2,713 paths): Docker's containers, networks and volumes by id; every path in the checkout except `.git` and the caches (below), with HEAD and the tracked files that already differ from it; and a copy, outside the checkout, of each file git cannot give back (untracked files such as downloaded artifacts, and tracked files changed before the stage), up to 2 GiB.
5. **Attempts.** Each attempt runs `before`, then `run`, with a `TMPDIR` (and `TMP`, `TEMP`) of its own, a short directory under `/tmp` so that Unix socket paths stay under their 108 bytes, and a `RUNNER_TEMP` of its own under the real one. Commands go in order through `bash -eo pipefail -c`, each in a process group of its own. Output is streamed to the job log line by line and kept (bounded to the last ~20,000 lines) for analysis. A failure in `before` is a setup failure, at any attempt: it isn't a flaky test, so it's reported as setup and not retried. **Outages** are the exception, below. When `run` fails, the `on-failure` diagnostics run (before the reset, so they see the failed state), and the next attempt starts, up to `retry` times, inside a collapsed log group. **Services** (`services`, compose files) start after `before`, as part of setup: the host ports they publish that lie in Linux's range for outgoing connections (`/proc/sys/net/ipv4/ip_local_port_range`) are reserved with `sysctl net.ipv4.ip_local_reserved_ports` and waited for until no connection holds one (up to 2 minutes), because a connection the runner made a moment before can hold one, and `docker compose up -d --wait` then fails (stellar's stack on 54321 and 54322; its `scripts/stack-ports.sh` did this by hand). Then `up -d --wait`; a failure is setup, so a registry outage is tried again and nothing else is. Their logs (`logs --no-color --tail 300`) are printed whenever the stage's `on-failure` would be. The clean-slate reset removes their containers like any other. A `run` that passes but whose test runner says it retried tests itself (Playwright's `N flaky`) gets its `on-failure` diagnostics too: the stage is green, and what the services said while a test failed is the only way to find out why (stellar's Realtime delivered nothing for 2.6 minutes, and its logs were never printed).
6. **The reset**, before each retry, in a log group of its own (`Reset before attempt 2 of 2`) that lists what it did and how long it took. **A test never has to know it is being retried**: a retry that inherits the first attempt's containers and files can't tell a flaky test from a broken one, as moi's `main` showed (run 48434943121: a test that set up a fresh AdGuard Home found the one attempt 1 had set up). So the runner goes back to the snapshot:
   1. the stage's `reset` commands, for what the pipeline can't see (a fixed directory outside the checkout, a service on the host);
   2. every process group a command started is sent `SIGTERM`, then `SIGKILL` (a server left in the background holds ports and files);
   3. Docker, when it was running at the snapshot: containers that are new are removed with their anonymous volumes (`docker rm -fv`, which also stops them), then new networks and new volumes. Images stay: they are a cache, not state;
   3. Incus: instances (VMs and system containers, in every project) and custom storage volumes that are new are deleted (`incus delete --force`), through `sudo -n` where it works. When Incus was not installed at the snapshot (a stage that installs it, as moi's restore end to end does), everything in it is new. What `incus admin init` makes (the default network, pool and profile) stays, since a retry finds Incus installed and does not make them again. Why: moi's restore end to end makes VMs with fixed names, and on 2026-12-16 an attempt tried again after Arch's mirror timed out failed at `incus init` with `This "instances" entry already exists`, the first attempt's VM; moi's own script had begun to clean up after itself, which is the pipeline's job.
   4. the checkout: HEAD is moved back if a test committed, tracked files that now differ (and didn't at the snapshot) are checked out from HEAD, every path that wasn't there is removed, directories that were are made again, and the files copied aside are put back where they are missing or changed (size or modification time). What a container wrote as root is removed with `sudo -n`;
   5. the previous attempt's temporary directories are removed, and the next attempt gets new ones.

   **Kept: the caches.** A directory that git ignores and whose name is a cache of one of the stage's `setup` toolchains stays whole, whenever it appeared: `target` for `rust` (cargo's build output; rust-cache restores it), `node_modules` and `.pnpm-store` for `node` and `pnpm`, `.venv` and `__pycache__` for `python`, `.zig-cache` and `zig-cache` for `zig`. They are rebuilt from the same inputs, so they carry no state between attempts, and keeping them is what makes a retry cost seconds rather than a rebuild. Inside a kept `target`, `tmp` (cargo's `CARGO_TARGET_TMPDIR`, where tests write their own files) is state and goes. Caches outside the checkout (`~/.cargo`, the pnpm store, Go's module cache, browsers) are left alone, like the rest of the home directory, `/tmp` and the host's services: that is what `reset` and the per-attempt `TMPDIR` are for.

   **A reset that fails fails the stage**, with the first attempt's errors and the reason (`The reset before attempt 2 failed: …`), and it is never retried on a dirty runner. Not covered, and said so: VMs of libvirt or QEMU started by hand (Incus's are covered), a process that left its process group (a daemon that calls `setsid`), containers that existed before the stage and were changed by it, and the host outside the checkout and `TMPDIR`. A reset on a stage like moi's `integration` (13 containers, 3 networks, 6 volumes) took 1.6 s, and the snapshot of its 2,713 paths 1.1 s; a stage without Docker takes well under a second.
   **Outages.** An attempt that failed (in `before` or `run`) because a service outside the repository did is tried again after a wait, through the same reset: `outage()` reads the last 400 lines of the attempt's output for an image registry refusing a pull (`Error response from daemon … https://<registry>/v2/…`, `toomanyrequests`) or a Linux package mirror failing (apt's `Failed to fetch … unexpected size / Mirror sync / timed out / 5xx`, pacman's `failed retrieving file … from <mirror>`, dnf's `Curl error` and `Status code: 5xx`, zypper's `Download (curl) error`, apk's network errors). A 404 is not an outage: a package that does not exist is the code's mistake. Only the end of the output is read, because the cause of a failure is printed last, and a test may print such a line on purpose long before. The waits are 30 s and 90 s (two more attempts; `CI_OUTAGE_WAITS` in tests); they don't use the stage's `retry`, and they apply to `before` and to stages with `retry = 0` too, because what failed was not the code. Seen on one moi run (2026-12-16): Docker Hub refused every pull for two minutes (7 `systems` jobs, with `retry = 0`, and `integration`, whose images are pulled in `before`), Arch's mirror timed out and Ubuntu's security mirror served a package list mid-sync. An attempt that passes after an outage is `passed` (or `flaky` if the code also failed once) with `outages` in its result; a stage that still fails carries `outage`, its annotation and summary name the cause, and the gate groups it.
7. **Verdict:**
   - **passed**: first attempt green, and the test runner reported no flaky tests of its own.
   - **flaky**: a later attempt passed, *or* a passing attempt's output shows the runner retried tests itself. `reported_flaky()` recognizes Playwright's `N flaky` summary with the test lines under it, and `FLAKY` lines from nextest-style runners. The result carries the first failure's command and error lines.
   - **failed**: every attempt failed. The result carries the failing command and the last attempt's error lines.

**Failed tests.** When an attempt fails, `failures.py` reads the test runner's own report of its failures: libtest's `---- name stdout ----` blocks under the `Running tests/x.rs (…)` that names their binary, nextest's `FAIL [ …s] binary name`, Go's `--- FAIL: TestX` (a subtest's parent is not a failure of its own) under the package of its `FAIL` line, Playwright's `1) [project] › file:line:col › title`, Vitest's `FAIL file > suite > name` and Jest's `● suite › name`, pytest's `FAILED file::test`, unittest's `FAIL: test (module.Class)`, node:test's `not ok N - name`, GoogleTest's `[  FAILED  ] Suite.Name` and CTest's `N - Suite.Name (Failed)`. Each failed test is kept once (libtest names it twice) with its own lines and the command that runs it alone (`cargo test --test x -- --exact name`, `go test -run '^TestX$' pkg`, `npx playwright test file:line --project=p`, …), up to 100. When there are any, they are the result's `errors` and `failed_tests`, one `::error` annotation each (nine; GitHub keeps ten a step) and a list in the summary, in place of the error-looking lines below. Why: moi's `unit` failed on 2026-12-16 with twelve lines of `moi: error: …`, which moi's tests log on purpose while passing, and the failed test four thousand lines further down; job summaries are not in the API (a check run's `output.summary` is empty), so an agent waiting on CI read those annotations, fixed what they showed and pushed again, one failure at a time. For the same reason `cargo test` and `cargo nextest run` in a stage's commands get `--no-fail-fast` (`keep_testing`): cargo stops at the first test binary that fails, and the failures of the binaries after it were found one push later. `keep-going` does the same for a stage's commands: each runs, and each that failed is named in `failed_commands`.

**Error lines.** When no test runner named a failure (a linter, a build, a script), `error_lines()` strips ANSI colours and timestamps. It keeps up to 12 distinct lines matching patterns that mean failure across the supported toolchains: `error:`, `error[E0308]`, `FAIL`, `--- FAIL:`, `panicked at`, `AssertionError`, `Traceback`, `npm ERR!`, `Expected:`/`Received:`, `N failed`, `exit code N`, `✗`/`×`. It skips known false positives (`0 failed`, `warning:`). If nothing matches, it uses the last 15 lines. If the only lines that match say nothing but that something failed (`exit status 1`, `exit code 2`), the 15 lines before the first of them come with them: devbox's `static` summary once said only `exit status 1`, while golangci-lint's own line above it (`… is unused (nolintlint)`) was the cause. These lines are what makes a failure readable without opening the log.

Each verdict is also written where people look: a `::warning`/`::error` annotation (newlines encoded as `%0A`) and a job summary section.

Results live in `$RUNNER_TEMP/ci-results/`, outside the checkout. Earlier they lived in the workspace, and a repository's `prettier --check .` found them and failed the build.

## The gate and notifications (`ci/report.py`)

**Inputs:** the plan, the result files, `CANCELLED` (whether the `cancelled` job, or `cancelled-late` for `finish`, ran), and (in `finish`) the conclusions of `required` and `publish`.

**Verdict:**
- For every planned stage (only the level stages in the gate; post stages are judged in `finish`) it takes the result file, or `missing` ("did not start or did not report") when there's none, for example when a toolchain setup step failed before the runner started.
- Sync problems become a failing `ci-sync` entry.
- Overall: **failed** if anything failed, was skipped, is missing, or a sync problem exists. **flaky** if anything was flaky. Otherwise **passed**. Only `failed` and `cancelled` make the gate fail.
- **cancelled** when the run was: on pull requests the stub's `concurrency` cancels a run still in progress when a newer push arrives, and a person can cancel any run. The gate (`if: always()`) still runs, and before this it found the `failed` results the stages write before they start and notified a failure for every push (moi's `step-11-whole-proven`: 15 cancelled runs in 40 minutes, each one a false ❌). Now a stage the cancel stopped (its result still `unfinished`) or that never started (`missing`) is **not run** (⏹️), a stage that finished keeps its result, a real failure included, and the summary says the run was cancelled. **No notification**, whatever `NOTIFY` says, even when something failed before the cancel: after a newer push, that run reports. The gate still exits 1, so `ci / required` never passes on a run that didn't finish. `finish` does the same for a cancelled release or deployment, and ignores the other jobs' conclusions, which are the cancel's. The signal is the run's `cancelled()`, not the levels' results: a job that ran out of time may end `cancelled` too, and that one must still be reported.

**Summary:** a table of every stage (icon, attempts, duration), then one section per outage that failed stages ("🌐 Docker Hub refused the image download (8 jobs)", each job with its first error line, and that a re-run is the fix), a section per other failure (command and error lines), the stages that passed after an outage, and a section per flaky stage (the first attempt's errors, or the tests the runner retried).

**Outages are one line, not one per job.** A failure the stage runner put down to an outside service (`outage` in its result) is grouped with the others of the same cause, in the summary and in the notification, ahead of the code's own failures: eight jobs Docker Hub turned away would otherwise fill the notification's three failure slots and hide a real one. The title names the cause (`CI failed: Docker Hub refused the image download +1`).

**Notification:** one POST to `NTFY_URL`, designed to read well as **plain text** on a phone (ntfy's apps show Markdown as raw asterisks):

```
✅ moi · #57 · CI passed                ❌ moi · #57 · CI failed: unit
Add the sync check to CI                Add the sync check to CI
✓ static · unit · build · image         ✗ unit  ›  cargo test --locked
                                           test parity::resources::hot_cpu ... FAILED
                                        ✓ static · build
```

- The emoji is not in the title: ntfy draws the `Tags` header's emoji (`white_check_mark`, `warning`, `x`) in front of it, so the title stays `repo · where · headline`. The headline names the first failing stage, or counts the flaky ones.
- The title is RFC 2047-encoded, because HTTP headers are Latin-1.
- The body holds, in order: the pull request title or commit subject; each failure with its command and first two error lines; each flaky stage with its first error; then the stages that passed.
- Priority is 2, 3 or 4. Two action buttons: **View run** (also the tap target) and, on pull requests, **Open PR**.

`NOTIFY` selects `all`, `problems`, `failures` or `none`. Releases and deployments set the gate's to `none` and notify once from `finish`. A notification is tried up to four times: ntfy.sh answers `429 Too Many Requests` when a topic gets many messages at once (seen in moi, devbox and distributed-stock-exchange), and a runner's network can drop. Between tries it waits what `Retry-After` says (seconds or a date, at most a minute), or 5, 15 and 30 seconds; a refusal (another 4xx: a wrong token, a bad topic) is not tried again. A notification that is not sent is a warning and never fails the build.

## Releases and deployments

**publish** runs on a tag whose channel's stages passed the gate. Its condition starts with `!cancelled()`: without a status function, GitHub skips a job when any job in its chain was skipped, and a release always leaves some levels empty. A release whose gate passed but whose publish was skipped is reported as failed, never as published.

1. Download every artifact, and copy the channel's `artifacts` into one directory.
2. Expand the `assets` globs. Write `SHA256SUMS` by file name (installers verify by name after downloading).
3. **Attest** every file with `actions/attest-build-provenance`. The signed provenance (Sigstore, through GitHub's OIDC token) is verifiable with `gh attestation verify`.
4. `gh release create <tag> --verify-tag` with generated notes (or the channel's own `notes` text), a title with `{repo}`, `{tag}` and `{version}` replaced, `--prerelease` for suffixed tags, and `--latest` or `--latest=false` per channel. A secondary channel (a client released on `ssh-v*` tags) never takes "latest" away from the main release.
5. **Images:** for each `images` entry, `docker buildx build --push` for the listed platforms (default amd64 and arm64), tagged with the version and, for latest releases, `latest`, with the entry's `build-args` (`{tag}` and `{version}` replaced by the planner). Builds carry `--provenance=mode=max` and an SBOM, plus OCI labels, including `org.opencontainers.image.source`, which links the GHCR package to the repository so it appears under the repository's Packages.

A channel with `github-release = false` (a tag that only publishes crates, say) skips steps 1 to 4: nothing is downloaded, attested or released, and its stages and `after` stages still run.

**post** runs release `after` stages (such as `cargo publish` with `CARGO_REGISTRY_TOKEN` in the `crates-io` environment) and, on pushes to `main`, deploy stages. Each job sets `environment: { name, url }` from its stage, so GitHub records a Deployment, shows it in the repository's Deployments with its URL, and enforces the environment's protection rules and environment-scoped secrets.

## The reconciler

`reconcile/reconcile.py` holds every repository of `owner` (from `GET /user/repos?affiliation=owner`; forks and archived repositories excluded) to `standard.toml`. It runs from `reconcile.yml`:
- every six hours (minute 17): from the webhook's Cloudflare cron, and from GitHub's own cron as a fallback. It was hourly: about 40 calls per repository, 480 an hour for twelve, on the owner's token, which their own `gh` and their agents' `gh pr checks --watch` share; what must be at once comes by event
- on any merge touching the standard, the reconciler or the templates
- on demand, for one repository or as a dry run
- from the webhook, for one repository: when it is created, and on each push to its default branch

Runs queue per repository (`concurrency: reconcile-<repo>`, and `reconcile-all` for whole runs). GitHub keeps only one pending run per group and drops the older one, so with a single group a burst of pushes in several repositories would lose some of their runs.

**Convergence, not scripts.** Repositories are listed with `GET /user/repos`, then each is read in full with `GET /repos/{owner}/{repo}`, because the list returns abbreviated objects without merge settings or `security_and_analysis`, and comparing against those made every run rewrite everything. Each step reads the current state, computes the difference, and writes only that. A compliant repository costs only reads. A run without `--apply` prints the same writes it would make (`(dry run) ruleset: create …`), which is how a change to the standard is reviewed before it touches anything.

| Step | Reads | Writes when different |
|---|---|---|
| `settings` | the repository | `PATCH /repos` with only the differing keys (merge methods, squash message source, delete-branch, auto-merge, `pull_request_creation_policy: collaborators_only`) |
| `security` | vulnerability alerts, private reporting, `security_and_analysis` | enable each that is off (secret scanning only where free: public repositories) |
| `ruleset` | `GET /rulesets`, then the full ruleset | create or replace `standard: default branch` (below); delete rulesets the standard names as `replaces`; delete classic branch protection |
| `secrets` | the variable `STANDARD_SECRETS` | seal each value with the repository's public key (libsodium sealed box, PyNaCl) and `PUT` it; then record a 16-hex SHA-256 of the values in the variable. Secrets can't be read back, so the digest is how "unchanged" is known without rewriting them every hour |
| `files` | each managed file on the default branch, content and mode | one commit on branch `standard/files` through git's data API (a tree with each file's content and mode, a commit, the ref), then a pull request: "Use the shared pipeline" when the stub is among the files, else "Keep the standard's files up to date"; once the default branch matches (through that PR or another), close the PR and delete the branch |
| `audit` | the default branch's tree, `LICENSE` | open, update or close one "Repository standards" issue with a checklist of missing items (`a | b` means either; LICENSE must name the right kind and holder) |

**The ruleset:**
- targets `~DEFAULT_BRANCH`, `enforcement: active`, **no bypass actors** (the owner included)
- rules: deletion, non-fast-forward, required linear history; a pull request with 0 required approvals (solo maintainers can merge their own PRs) and `allowed_merge_methods: ["squash"]`
- required status check `ci / required`, bound to the GitHub Actions app (`integration_id` 15368), so no other app or a commit status can spoof it

Comparing a live ruleset with the desired one is done on a normalized form (rule types with only the parameters the standard sets), because GitHub adds defaults that would otherwise look like drift.

**The readiness gate.** Requiring `ci / required` on a repository whose CI doesn't produce it would make every PR unmergeable. `pipeline_ready()` allows the ruleset only when the default branch's `ci.yml` calls the pipeline, or when the repository has no workflows at all (the stub PR then produces the check). A third case covers the migration itself: an open pull request from a branch of the repository whose `ci.yml` calls the pipeline. That pull request produces `ci / required` but not the old CI's checks, so the old protection would keep it from ever merging; the reconciler swaps in the standard ruleset while it is open (the run says `#n brings the shared pipeline`). Pull requests from forks and the reconciler's own `standard/files` branch don't count: the reconciler opens that branch on every repository, and counting it would switch protection on repositories nobody has started migrating. Until one of these holds the repository keeps its old protection, and the run says so (`waiting: its CI is not the shared pipeline yet`).

**Per-repository exceptions** (`[repos.<name>]`): `skip` steps, `leave` settings GitHub doesn't offer that repository (auto-merge on a private repository on the free plan), a different `files` map (the community-files repository), `audit_exempt` entries. GitHub answers `200` to a settings change its plan doesn't allow and quietly keeps the old value; `step_settings()` compares the answer with what it sent and names any such setting, since otherwise every run would send it again.

**Failure handling.** API errors are per step and per repository: one repository's 403 doesn't stop the others. Each is an `::error` annotation, and the run fails with `pipefail` so a scheduled failure notifies through ntfy. Without a `STANDARDS_TOKEN` (a fresh fork) the run skips with a notice instead of failing hourly.

## The webhook

A personal account has no webhook of its own that fires when a repository is created: only organizations have one, and GitHub Apps. `webhook/worker.js` is the receiver for such an App. It also hears pushes, so a repository is checked again as soon as its default branch changes. And it keeps the schedules, because GitHub's own cron doesn't: GitHub documents that scheduled runs are delayed under load and may be dropped. In this repository's first day not one hourly reconcile ran, and of the 07:23 nightly runs in five repositories, one started, 21 hours late. It is a Cloudflare Worker: a receiver must be reachable at all times, Cloudflare's cron triggers keep time, and Workers are free at this volume and need no server.

**A delivery.**
1. The Worker checks `X-Hub-Signature-256`: an HMAC-SHA256 of the raw body with the webhook secret, compared in constant time. A delivery that fails the check gets `401`, and nothing is called.
2. `target()` decides what to reconcile. A repository that is `created`, `transferred` in or `unarchived` gets that repository. `installation_repositories.added` gets the one added repository, or every repository when several were added. `installation.created` gets every repository. A `push` to the repository's default branch gets that repository, so the issue and the reconciler's pull request close as soon as the files land; pushes to other branches, tags and branch deletions are ignored. Everything else is ignored with a `200`, so GitHub doesn't retry it. The standards repository itself is skipped.
3. The Worker signs a JWT for the App: RS256 through Web Crypto, issued a minute in the past for clock drift, nine minutes left. It exchanges the JWT for an installation token that GitHub limits to **Actions: write on the standards repository only**, although the App is installed everywhere.
4. With that token it dispatches `reconcile.yml` on `main` with `repo=<name>`. That is the same run as *Run workflow* by hand, using the reconciler's own token and its convergence. The Worker answers `202`, or `502` with GitHub's answer when the dispatch is refused, which GitHub shows under the App's *Recent Deliveries*.

**Schedules.** `wrangler.jsonc` gives the Worker two cron triggers, and its `scheduled()` handler tells them apart by `event.cron`. Both ask `GET /app/installations` with the App's JWT and use the installation on `OWNER`'s account (a `--var` at deploy), or the only one.
- **Every six hours** (`17 */6 * * *`): a token narrowed as for a delivery, then `reconcile.yml` dispatched with `repo` empty, which means every repository.
- **Nightly** (`23 7 * * *`): a token with `actions: write` and `contents: read` on every repository. One GraphQL query per hundred repositories reads `HEAD:tests/ci.toml` of each, with its archived flag and default branch, so the run stays far below a Worker's limit of 50 outgoing requests on the free plan. `hasNightly()` looks for an `on = [...]` line naming `nightly`, and each such repository gets `ci.yml` dispatched on its default branch with `mode=nightly`, the same as *Run workflow* by hand.
- Each run logs one line (`sweep: reconcile started`, `nightly: devbox started, moi started`) to the Worker's logs.
- GitHub's own cron lines stay in `reconcile.yml` and the stub as a fallback for copies without the webhook. When one does fire, a repository gets a second, identical run: duplicate work, never a wrong result.
- `reconcile.yml` sends its failure notification for every run nobody started by hand: GitHub's schedule, and any run whose actor is a bot (the App's).

**Status.** `GET /` asks `GET /app` with the App's JWT and compares the App's events and permissions with `NEEDS`: the `repository` and `push` events, `actions: write` and `contents: read` (a write permission covers a read). The answer is `ready (App <slug>)`, or `the App <slug> lacks …`, kept for five minutes. `setup.mjs` decides on it.

**Setup.** `webhook/setup.mjs` does everything in one run, from a clone of the standards repository. Owner and repository come from `git remote get-url origin`, and `GET /users/{owner}` says whether the owner is an organization.
1. **Cloudflare.** `wrangler whoami` runs first, then `wrangler login` in the terminal if needed: the deploy captures wrangler's output, and wrangler refuses to log in from a command whose output is captured. The account id comes from `whoami`; with several accounts the script asks which. `wrangler deploy --var OWNER:<owner> --var STANDARDS_REPO:<repository>` deploys, cron triggers included, with that id in `CLOUDFLARE_ACCOUNT_ID`, and the Worker's URL is read from the output.
2. **The App, by GitHub's manifest flow.** The script listens on `127.0.0.1` at a random port and opens the browser there. Its page posts the manifest to `github.com/settings/apps/new?state=<random>`, or the organization's equivalent.
   - The manifest holds the Worker's URL as the webhook, the script's own `/done` as the redirect, private visibility, the `repository` and `push` events, and the permissions `actions: write`, `contents: read` (required for push events; the nightly schedule reads `tests/ci.toml` with it) and `metadata: read`.
   - GitHub creates the App and redirects the browser to `/done?code=…&state=…`. A different state is refused.
   - The script exchanges the code at `POST /app-manifests/{code}/conversions`. That endpoint is unauthenticated, and its code is single-use and expires within an hour. The answer holds the id, a PKCS#1 private key and the webhook secret.
   - The script converts the key to PKCS#8 (Web Crypto imports only that) and stores all three with `wrangler secret put` through standard input.
   - The answer to the browser is a redirect to the App's install page.
3. **Installation.** The script polls `GET /app/installations` with the App's own JWT until an installation exists. It says so if `repository_selection` isn't `all`, because the App would miss new repositories. Before all of this, the script reads the Worker's status. A Worker whose App has everything keeps it, unless `--new-app`. One whose App lacks something gets a new App, because GitHub has no API to change an App's permissions, and the script prints the old App's settings page for deleting it. The new App's secrets replace the old one's in the Worker, so the old App's deliveries then fail their signature check, harmlessly.
4. **Deploys.** The script opens Cloudflare's token template URL, with `workers_scripts: edit` and `account_settings: read` filled in. It reads the pasted token without echoing it and checks it at `GET /user/tokens/verify`, then stores it and the account id as repository secrets with `gh secret set`.

**Deploying.** The standards repository's own `ci.yml` has a `webhook` job in the environment `webhook`, with the two secrets. After CI passes on a push to `main` it runs `wrangler deploy` with the same two `--var`s (`OWNER` from `GITHUB_REPOSITORY_OWNER`), so the cron triggers deploy with it. Secrets set with `wrangler secret put` survive a deploy, so the App keeps working. Each deploy is a GitHub Deployment. In a copy where the webhook isn't set up, the token is missing and the job says so and succeeds.

`tests/webhook-setup.test.mjs` runs the script for real against stand-ins: an HTTP server playing GitHub's and Cloudflare's APIs, and `wrangler`, `gh` and a browser on `PATH` that record what they were given. The browser follows the manifest page, tries a forged state, then takes GitHub's redirect.

**Trust.** The App's private key could mint tokens that run, cancel or re-run workflows in every repository it is installed on. It lives only in the Worker's encrypted secrets. The Worker asks GitHub for less than the App may have: a delivery and the hourly run get a token for running workflows in this repository only; the nightly run gets one that can run workflows and read files everywhere, and uses it for one read-only query and the nightly dispatches. No route or schedule uses a token for anything else. The reconciler's own token, the one with administration rights, never leaves this repository's secrets.

## The stub and the pre-push hook

**The stub** (`templates/ci.yml`) is identical in every repository, which is what lets the reconciler manage it. It subscribes to every event the pipeline understands:
- pull requests and pushes to `main`
- all tags
- a nightly cron
- `workflow_dispatch` with a mode and free-form args

It calls the pipeline with `secrets: inherit`. `concurrency` cancels superseded runs on pull requests only, so pushes to `main` and tags always finish, and nightly runs get their own group. `run-name` labels tag runs as `Release <tag>` in the Actions list.

**The hook** (`templates/pre-push`) is the same file in every repository, so the reconciler keeps it like the stub. Its template is executable in git, and the reconciler gives each managed file its template's mode (`mode_of()`): a hook git won't run is out of date too. The contents API can't set a mode, which is why `step_files` commits through git's data API. It is bash with an inline Python 3.11 snippet that reads `[quick] run` from `tests/ci.toml`. It skips pushes that only delete refs, runs each command, and stops at the first failure with the way to bypass it. A broken `tests/ci.toml` doesn't block the push; CI reports it.

## The agent kit

The standard is also a set of habits for whoever changes a repository, and coding agents follow written rules only as well as they are written. So the standard carries them itself, as an **agent kit**: [`agent-kit.toml`](agent-kit.toml) at the root names the rules (`agents/RULES.md`), the skills folder (`agents/skills/`) and the hooks. A loader such as devbox fetches the repository, keeps it whole, adds the rules to the agent's instructions, offers the skills and registers the hooks, with `{kit}` in a hook's command replaced by the kit's path. The format, and what a kit may not do (run code at install, set git config), is [`docs/agent-kit.md`](docs/agent-kit.md). *The kit lives here rather than in each person's dotfiles because it describes this repository: a change to the pipeline or the templates changes the rules and the skill in the same pull request. The cost is a second interface to keep stable, so the format is versioned.*

- **The rules** say what is the same in every repository that follows the standard: a repository's own `CLAUDE.md` holds only what is particular to it and loses where it contradicts them; work ends in a pull request whose `ci / required` passes; tests run in CI, and locally only one test by its name.
- **The `repo-standards` skill** audits a repository and brings it to the standard in one pull request. It links to the files here by relative paths (`../../../templates/ci.yml`, `../../../ci/plan.py`), so an agent reads the standard of the kit it loaded, not a copy, and it names no account: the owner and the license holder come from `standard.toml`, so a fork's kit is the fork's.
- **The hook** `agents/hooks/tests-stay-in-ci.py` is Claude Code's `PreToolUse` hook for Bash. It splits the command as a shell would (quotes, here-documents, comments, redirections, `&&`, `bash -c`, wrappers such as `timeout` and `<tool> -- <command>`) and refuses one that runs a whole suite: `cargo test` without `--exact`, `go test` without `-run`, `pnpm test` without a name filter, `pytest` without `::` or `-k`, `python3 -m unittest` without full test names, `ctest` without `-R`, `make test`. It also reads the `tests/ci.toml` of the repository it runs in (from the hook's `cwd`, walking up to the repository root) and refuses the scripts its stages run, by their path from any folder (`../scripts/e2e.sh` too), with `{matrix.x}` standing for any name; a script that `[quick]` also runs is let through, since the pre-push hook runs it anyway. `scripts/ci.sh` is refused everywhere, as the usual name for a stage runner. `OWNER_ASKED=1` in front lets a command through. Exit 2 refuses, with the reason and the form that runs one test on stderr. *Anything it cannot parse it lets through, and a broken `tests/ci.toml` only drops the stage scripts: it is a guard against a habit, not a sandbox, and must never stop work it does not understand.*

`tests/test_agent_kit.py` keeps the kit honest: the manifest follows the format, and every relative link in the rules and the skill leads to a file (and heading) here, every `tests/ci.toml` section, key and toolchain they write exists in the planner or the README, and no file of the kit names the owner.

## Security model

- **Pull request code runs with `contents: read`**, and pull requests can only be opened by collaborators (the reconciler's setting), so untrusted code never runs with write tokens or secrets.
- **Least secrets:** the full `secrets` context reaches the runner only to be filtered. A stage's commands see only the secrets it names. Values are masked in logs by Actions because they come from the `secrets` context.
- **Pinned dependencies:** every third-party action is pinned by commit SHA, and the Python scripts use only the standard library.
- **Supply chain of releases:** checksums plus build provenance attestations for files, provenance and SBOMs for images.
- **The reconciler's token** is the most powerful credential involved: administration of every repository. It lives only as a secret of this repository, is used only by `reconcile.yml`, and should be a fine-grained token with an expiry. A failed scheduled run notifies, so an expired token is noticed.
- **The webhook's App** can only run workflows, and the Worker narrows each token to this repository ([The webhook](#the-webhook)).
- **No bypass on `main`** for anyone means a compromised account session still has to go through a pull request and CI to change a default branch.

## Testing and CI

| Test file | Covers |
|---|---|
| `tests/test_plan.py` | globs; autodetection for Rust, pnpm and empty repositories; a full configuration (matrix expansion and substitution, levels, `paths` on PRs, nightly, releases with version checks, pre-releases, unmatched tags, titles, notes, build arguments and channels without a GitHub release); the sync check (uncovered, stray, dead globs, `allow-outside`); validation errors (unknown key, unknown need, cycles, deploy without environment, bad setup); `matrix-from` |
| `tests/test_run_and_report.py` | the runner as a subprocess: pass, flaky on retry with the first errors, failure after retry, no retry, blocked by a failed need, only listed secrets visible, runner-reported flaky tests, results kept out of the checkout; the needs checked first (`needs.py`: a stage whose need failed is written as not run, says `run=false` and exits 0); the clean slate: files left in the checkout, `TMPDIR` and `RUNNER_TEMP` gone, tracked files restored, untracked files from before the stage put back, `before` run again for each attempt (and a failing `before` not retried), the caches kept and cargo's test directory not, `reset` commands run and a failing one stopping the retry, a background process stopped, and Docker containers and volumes of the first attempt removed while one from before the stage stays (where Docker runs: CI); error-line extraction (a bare `exit status 1` brings the lines before it); the notification tried again on 429 (as long as `Retry-After` says), on no network, and not on a refusal; the gate's verdicts and the notification text; a cancelled run (by a newer push, by hand, after a real failure): no notification, not run instead of failed, still not passing, and a runner killed mid-stage leaving its result `unfinished` |
| `tests/test_reconcile.py` | every step against a fake GitHub that records writes: only differing settings sent, compliant repositories untouched, ruleset creation with replaced rulesets and classic protection removed, an existing matching ruleset kept, the readiness gate (waits for other CI; immediate without CI), the private-on-Free case, the stub PR opened and closed, the audit issue listing and closing |
| `tests/test_examples.py` | every file in `examples/` plans in every mode with a clean sync check, in a synthesized repository |
| `tests/test_agent_kit.py` | `agent-kit.toml` against the format; every link, heading, `tests/ci.toml` key and toolchain the rules and the skill name exists here; the gate they name; no owner in the kit |
| `tests/test_agent_hook.py` | the hook as Claude Code runs it: suites and stages refused, one named test and everything else let through, the scripts of a repository's stages refused (from a folder below, too; `[quick]` scripts let through), a broken `tests/ci.toml`, input it does not understand |
| `tests/test_adopt.py` | `scripts/adopt.sh` repoints a copy to another account (pipeline, templates, the hook, `standard.toml`), keeps only its own and the `.github` per-repository entries (renamed to the copy), and keeps the license |
| `tests/webhook.test.mjs` | the Worker in Node with GitHub stubbed: which events reconcile what (pushes included), a signed delivery dispatching the reconciler with a narrowed token, bad signatures, ping, ignored events, the standards repository itself, missing secrets, a refused dispatch; the JWT's header, claims and signature; the status (what an App lacks, the five-minute cache); both schedules (the owner's installation, the narrowed tokens, one GraphQL read, which repositories have nightly stages, dispatches on each default branch) and the `scheduled` handler |
| `tests/webhook-setup.test.mjs` | `setup.mjs` end to end against stand-ins (GitHub's and Cloudflare's APIs, the Worker's status, `wrangler`, `gh`, a browser): an App that lacks something replaced (with the old one's page to delete it), one that has everything kept; deploy with the account and both `--var`s, the manifest and its forged-state refusal, the App's secrets (key as PKCS#8), waiting for the installation with the App's JWT, the checked Cloudflare token stored with `gh`; remote parsing, account ids, the token page |

This repository's own `.github/workflows/ci.yml` runs the pipeline **from the commit under test** (`uses: ./.github/workflows/pipeline.yml`, `standards-ref` = the PR head), so a change to the engine is exercised by the engine before it merges. The stages: `static` (byte-compiling, the agent hook included, actionlint, `bash -n` on the pre-push hook), `unit` and `webhook`; after CI on `main`, `webhook-deploy`.

## Version 2

The pipeline that replaces everything above, one repository at a time: a repository writes its tests and next to nothing else. Its contract is [docs/v2/spec.md](docs/v2/spec.md); this is how it is built. The code is `v2/standards_v2/` (standard library only), one program for CI and for a computer: `v2/standards.py`, on an agent's `PATH` as `standards`.

- **A run** (`.github/workflows/standards.yml`): `plan` → `run`, one job for each runner → `collect` and `again`, only when a job failed or was lost → `required`, the check the ruleset asks for. The plan resolves the `v2` tag to a commit once and every job uses that one. A job for one runner may hold several suites (`runner.together`): the quick ones share, by what each took lately, because a runner takes longer to come than they take to run.
- **Who owns a failure** follows from where it happened (`job.py`): in a provider's step (a download, a toolchain, a service's start) it is standards', and the job is tried again on a new runner; in a test, or in building the code, it is the repository's. Each failed test runs once more by itself: one that passes then is flaky and does not fail the run.
- **Adapters** (`adapters/`) read each runner's own report, never its log, and give every test its name, file, line, message and the command that runs it alone.
- **History** (`history.py`) is one JSON file in the Actions cache, written by `main`: what each test and suite took, flakes, quarantine. *Chose the cache over a branch or a store because it needs no permission and no upkeep, at the cost of a repository that is quiet for a week starting without one: its first run is then planned like a new repository's.*
- **The report** (`report.py`) is one comment, changed in place, plus annotations and `failures.json`. **Changed lines no test runs** (`coverage.py`) come from what each runner can say by itself: Go's profile, node's lcov, Vitest's coverage where the project has it, and for Python `sys.monitoring` in the test's process and every Python it starts. It informs and never fails a run.
- **For agents**: `wait.py` follows a run and prints each failure once, from the jobs' records, or from the annotations and the comment where the store of artifacts cannot be reached; `review.py` says what to give a fresh agent and posts what it wrote with the status `standards/review`; `agents.py` puts the kit where agents read it; `tidy.py` removes build output of older versions, and of checkouts nobody builds.
- **The channel**: repositories call the tag `v2`. The `channel` job of this repository's CI moves it, forward only, once everything passed on a commit of `main`.
- **The parts before a run**: `config.py` reads `tests/ci.toml` version 2 and refuses what a repository may not say (setup, scripts, retries), all mistakes at once; `discover.py` finds suites from the manifests, tracked files only, named by language (`rust-unit`, `js-lint`); `optimize.py` splits a suite by its tests' times into the fewest jobs that meet the tier's target; `plan.py` leaves out what a change cannot affect, and runs a suite in doubt; `backends.py` says where each job runs (GitHub's runners, or the owner's server by `standard.toml`'s `[ci.backends]`; a fork's pull request never leaves GitHub's); `record.py` is the run record's schema.

The modules are a package (`standards_v2`) so that their names don't collide with `ci/`'s in one test process.

## The dashboard

`dashboard/` (setting it up: [docs/dashboard.md](docs/dashboard.md)). One Go program with its interface inside, one data directory, one owner.

**It decides nothing.** GitHub holds the pull requests and runs, and standards' records (the `standards-record` artifact of each run) say what failed and whose it was. The dashboard reads both and presses GitHub's own buttons. Take it away and CI works the same, which is why agents never read it.

| File | What |
|---|---|
| `state.go` | The watcher: reads every repository every five minutes, and one pull request or repository again when a webhook names it. Holds all of it in memory and in `cache.json`, so a restart shows what was known |
| `github.go` | The GitHub client: App tokens, conditional requests (an unchanged answer costs no quota), artifacts, webhook signatures, the manifest that makes the App |
| `api.go`, `actions.go` | What the page asks for, and what it can do. Every action reads its pull request again first, and is written into `audit.jsonl` with who asked and how it ended |
| `numbers.go` | Tests and weekly metrics, worked out from the records when asked |
| `notify.go` | Pushes through ntfy: three kinds, each at once, collected or never, with quiet hours |
| `hub.go` | One event stream for each open page. It carries names ("this pull request changed"), not data: the page reads again what it shows |
| `store.go`, `auth.go` | Files in `DATA_DIR`, each written whole and moved into place; the passcode (PBKDF2), sessions (kept as hashes), and the slowing down of guesses |
| `web/` | The interface: Preact, no router or chart library, 52 KB gzip |
| `fakegithub/` | The invented GitHub of the tests |

**A run held up by standards is not red.** Its record says `pending`; the pull request then reads "Held up by standards", and "Merge anyway" merges it through the App's bypass of the ruleset, which reaches pull requests only and never a push. The dashboard refuses it when any job of the change itself failed.

**Quarantine by hand** is the repository variable `STANDARDS_QUARANTINE` (`{"add": [...], "release": [...]}`), which the dashboard writes and every run reads next to the history (`v2/standards_v2/history.py`). A test a repository marks `never-quarantine` decides whatever the variable says.

**Security.** The first visit needs a key from the container's log. A session is a random token in an `HttpOnly`, `SameSite` cookie, and a request that changes something must come from the dashboard's own page. Webhooks count only with GitHub's signature. The App's key stays in `DATA_DIR`. The image is the program alone, without a shell, as a user without rights.

## Limits and future work

- Five levels and three uploads/downloads per stage are fixed by the YAML. Raising them is mechanical.
- The stage action always comes from `main` (see [The stage action](#the-stage-action)).
- `paths` relies on the pull request files API, which lists at most 3,000 files.
- Without the webhook, the reconciler and the nightly stages depend on GitHub's cron, which runs late or not at all. With it, a delivery that fails (the Worker down, GitHub's dispatch refused) is not retried by GitHub; the next hourly run catches it.
- Windows runners aren't supported by the setup steps.

## Glossary

- **Stage**: one named unit of CI work in `tests/ci.toml`, run as one job (or one per matrix entry).
- **Level**: the set of stages at the same dependency depth; one matrix job in the workflow.
- **Gate**: the `required` job; its check, `ci / required`, is what rulesets require.
- **Flaky**: failed, then passed on a retry (ours or the test runner's).
- **Reset**: what the runner does before a retry, to be as it was before the stage began.
- **Agent kit**: a repository with an `agent-kit.toml`, whose rules, skills and hooks a loader gives to coding agents.
- **Sync check**: the rule that `tests/` and `tests/ci.toml` agree.
- **Stub**: the identical `.github/workflows/ci.yml` every repository has.
- **Reconciler**: the scheduled program that converges repositories to `standard.toml`.
- **Sealed box**: libsodium's anonymous public-key encryption, which GitHub requires for secret values written through the API.
