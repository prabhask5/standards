# standards v2: the framework

The design for the next version of the pipeline. Version 1 (the README, ARCHITECTURE.md) keeps running unchanged until every repository has moved; nothing here changes v1's behaviour. This document is the contract that v2's code, tests and migration are held to, and it changes with them, in the same pull request.

## 1. Why

In the month to 2026-12-17, the 12 repositories on the pipeline had 1,277 failed jobs, not counting the jobs cancelled by a newer push. 303 of those failed for a reason outside the code and the tests:

- Docker Hub, distribution mirrors, a crate that wasn't published yet, caches, Microsoft's apt source, ghcr.io, a VM's network.
- 139 more failed because a test leaned on the CI machine, or on a shared runner's speed.
- 96 failed with no reason in the log at all.

In the five days after the last fixes, 22 of 118 failed jobs were again outside the code. Almost all of them happened inside moi's VMs, whose setup moi owns.

Two facts explain it:

1. **Each repository builds its own test environment.** moi has ~760 lines of VM and service setup, devbox and distributed-stock-exchange each wrap every stage in their own `scripts/ci.sh`, and stellar has a script that frees ports. When that machinery fails, the failure and the fix are the repository's, even though the repository's code is fine.
2. **The pipeline only wraps commands.** It sees a shell command and an exit code. It cannot tell a Docker Hub outage from a failed assertion except by matching regular expressions against logs. It cannot run one test again, put the fastest tests first, or split a slow suite. So agents wait up to 45 minutes (moi's PRs: 14 min median, 60 min at the 90th percentile) for a run, see one failure, and push again.

## 2. Principles

These are hard rules. The planner, the code reviews and the tests hold v2 to them.

1. **A repository declares; standards does.** A repository holds its code, its tests and one file, `tests/ci.toml`, that says what its suites are and what they need (machines, services, a build). It holds no CI code: no setup commands, no wrapper scripts, no workflow besides the stub. The planner refuses any configuration that installs, starts or downloads something itself.
2. **A repository owns only real bugs.** A run is red for a repository only when its code or one of its tests is wrong. Every other failure (an outside service, a runner, a cache, a provider of standards') belongs to standards: it is retried, never shown red for the repository, and recorded as a standards bug. The goal is zero runs red for anything but the code.
3. **Hermetic by default.** A pull request's run reaches nothing on the internet directly. Everything a run needs (toolchains, packages, images, VM images, dependency caches) comes from standards' supply store, through the egress gateway. Only a new dependency in the change itself fetches from upstream, through the gateway, with retries.
4. **Agents first.** The first failure arrives in minutes. Every failure of a run is in one report that an agent reads with one command. That report has the file and line, the assertion, the output, the command that runs it alone, and what changed since the last green run. The fast tier runs before the push.
5. **Fast, and it stays fast by itself.** Standards measures every test, every run. It splits, orders and schedules them to meet each tier's time target. New tests and new repositories are fitted in with no configuration. A repository never tunes its CI.
6. **Isolated.** Each run gets a fresh runner, and machines, services and ports of its own. Caches are read on pull requests and written from `main` only. Nothing one run does is visible to another.
7. **Local equals CI.** `standards run` runs the same plan, with the same images and commands, on a developer's machine.
8. **Safe to change.** A change to standards runs every repository's CI before it is released. Repositories follow a released major version, not `main`.
9. **Observable.** Every run leaves a structured record. The standards dashboard shows the health of the whole system, and alerts on what needs a person.
10. **Runs on GitHub or on the owner's own server.** Nothing in the core (planner, runner, providers, adapters, gateway, records) depends on where a job runs. GitHub-hosted runners are one place to run jobs and the owner's server is another, chosen in `standard.toml` and per job, with the same plan and the same results (§ 4.1). Moving between them, or using both, needs no change in any repository.

## 3. What a repository writes

`tests/ci.toml`, version 2. Most repositories need a few lines; many need none (§3.4).

```toml
version = 2

# Suites: what to test. Most are found from the manifests (§3.4); write one only to say what
# standards can't see, such as what it needs.
# rust-lint, rust-deny, rust-unit: found from Cargo.toml, not written
[suite.integration]
tests = "tests/*_it.rs"           # which tests, by file
services = "tests/services.yml"   # a compose file: started before, its logs kept

[suite.restore]                   # an end-to-end scenario (§3.2)
scenario = "tests/e2e/restore.toml"
nightly = { systems = ["debian", "fedora", "arch", "rocky", "opensuse"] }

[build.moi]                       # built once per run, handed to every suite that names it
targets = ["x86_64-unknown-linux-musl", "aarch64-unknown-linux-musl"]

[release]                         # what a release is made of, and when there is one (§ 13.1)
when = "asked"
binaries = ["moi"]
packages = ["deb", "rpm"]
crates = ["cestmoi"]
```

### 3.1 Keys

| Key | What it says | Default |
|---|---|---|
| `[suite.<name>]` | a set of tests | one per language found |
| `tests` | which tests, by file glob or test-name pattern | all the language finds |
| `services` | compose files the suite needs | none |
| `machines` | VMs the suite needs, by name and system (`{ old = "ubuntu" }`) | none |
| `devices` | `mac`, `android`, `browser:<engine>` | none |
| `scenario` | a scenario file (§3.2) | none |
| `needs` | builds (`build:<name>`) the suite uses | none |
| `nightly` | what runs only nightly or on `main`: a matrix such as `systems`, or `true` | none |
| `budgets` | performance budgets, as a bench (§8.4) | none |
| `[build.<name>]` | something built once and shared | none |
| `[release]` | when there is a release and what it publishes (§ 13.1) | none |
| `[deploy]` | what `main` deploys | none |

What is not a key, by design: commands, setup, toolchains, timeouts, retries, shards, tiers, caches, paths that trigger a stage, matrices for speed. Standards works those out (§6), and a repository that wants one is asking for a framework change.

The one escape hatch is `run`, a command in the repository's own tooling (`pnpm test:visual`), allowed only where no adapter covers the runner. The planner refuses a `run` that installs, starts or downloads something (`apt`, `curl`, `docker run`, `pip install`, `systemctl`, `sudo`…), and the reconciler opens an issue for each `run` that remains, so that an adapter replaces it.

### 3.2 Scenarios: end-to-end without scripts

A scenario is steps on machines, described, not scripted. moi's restore test, today 5 shell scripts and ~760 lines of setup:

```toml
[scenario]
name = "a server restored on new hardware"
machines = { old = "ubuntu", new = "ubuntu" }
install = "build:moi"                  # the build, copied into each machine

[[step]]
on = "old"
run = "moi init --yes"

[[step]]
on = "old"
services = "tests/e2e/apps.yml"        # the apps a real server runs

[[step]]
on = "old"
run = "moi backup"

[[step]]
on = "new"
run = "moi restore --yes"

[[step]]
on = "new"
reboot = true

[[step]]
on = "new"
run = "moi verify"
expect = { exit = 0, says = "24 of 24" }
```

A step can:
- `run` a command and `expect` its exit code, what it prints (`says`, `not_says`, `matches`), or a file (`file`, `contains`);
- `wait` until a check passes, with a time limit;
- `reboot`;
- `copy` a file in or out;
- start or stop `services`;
- `break` something on purpose (`disk = "full"`, `network = "down"`, `clock = "+1d"`);
- `on` several machines at once.

Standards owns everything around the steps:
- making the machines from cached images, installing the build, routing their traffic through the gateway;
- resetting them between tries, time limits per step;
- every machine's console and journal when a step fails;
- naming the failed step, with the line that reruns the scenario from it (`standards run restore --from 5`).

A test richer than steps is written in the repository's own language with standards' client library (`standards.machines`, `standards.services`: Rust, Go, Python, TypeScript). It is still a test, with no setup code.

### 3.3 The stub

`.github/workflows/ci.yml` is the same 20 lines in every repository, kept by the reconciler. It calls `prabhask5/standards/.github/workflows/standards.yml@v2`.

### 3.4 What standards finds by itself

From the manifests, named by language so that a repository of several languages has no clash (`v2/standards_v2/discover.py`):

| Found | Suites |
|---|---|
| `Cargo.toml` | `rust-lint` (rustfmt, clippy, doc), `rust-deny`, `rust-unit` (nextest, all tests) |
| `go.mod` | `go-lint` (gofmt, vet, staticcheck), `go-unit` (go test, per package) |
| `package.json` | `js-lint` (its lint, format and typecheck scripts), `js-unit` (vitest, jest or node:test), `e2e` (Playwright, from `playwright.config.*`) |
| `pyproject.toml` | `python-lint` (ruff), `python-unit` (pytest or unittest) |
| `CMakeLists.txt` | `cmake-unit` (ctest) |
| `Dockerfile` | `image` (build and start it; its `HEALTHCHECK`) |
| `docker-compose.yml` with tests beside it | `services` for the suites that use them |

Every repository also gets `hygiene`, `secrets` (scanning), `sync` (every test file is in some suite), advisories (on lockfile changes, and nightly) and the agent kit.

A suite written in `tests/ci.toml` under a found suite's name adds to it (`[suite.rust-unit] services = …`); a new name with only `tests` runs with the language's unit runner.

## 4. The parts

```
                ┌──────────── standards ────────────────────────────────────────┐
 tests/ci.toml → │ planner ── optimizer ── scheduler (a backend, § 4.1)          │
                 │                │                │                             │
                 │          run records      runner on each job:                │
                 │                │            providers (machines, services,   │
                 │                │            images, toolchains, devices)     │
                 │                │            adapters (nextest, go, playwright…)│
                 │                │            egress gateway ── supply store    │
                 │                ▼                                              │
                 │   reporter: PR comment, gate status, ntfy, the dashboard       │
                 └───────────────────────────────────────────────────────────────┘
```

| Part | What it does | Where it runs |
|---|---|---|
| Planner | Reads `tests/ci.toml` and the manifests. Finds the suites, then the tests in them (adapters' `list`). Decides what the change affects. Writes the plan: tiers, jobs, the tests of each job. | The plan job; `standards plan` locally |
| Optimizer | Uses the run history (each test's time, failures and flakes) to split, order and size jobs to each tier's target, and to choose a time limit for every test. | Inside the planner |
| Scheduler | Starts the plan's jobs on a backend (§ 4.1): GitHub Actions' matrices, or the owner's own server | A backend |
| Runner (`standards`) | One program for CI and local runs: `plan`, `run`, `check`, `wait`, `why`, `report`. It provisions, runs the tests through adapters, retries what is retryable, and writes the run record. | Every job; developers' machines |
| Providers | Machines (Incus VMs), services (compose), images, toolchains, browsers, devices (the Mac and Android leases) | On the runner |
| Adapters | One per test runner: discover tests, run a chosen set, read their structured results (JUnit, JSON). No log parsing. | On the runner |
| Egress gateway | A caching proxy on every runner. It serves package mirrors, container registries, toolchains and dependency registries from the supply store, falls back upstream with several mirrors and retries, and records every miss. Machines and containers reach the internet only through it. | On the runner, on the VMs' bridge |
| Supply store | What runs need, gathered nightly and on `main`: VM images per system with their packages, container images, toolchains, dependency caches | GitHub's registry (GHCR), written with the run's own token; an S3-compatible store (R2, or one on the owner's server) with the self-hosted backend. A local copy in front of it on each runner |
| Reporter | Writes the PR comment, the gate's commit status (`standards/required`), ntfy pushes and run records | The report job |
| Results store | Every run record, as JSON | An artifact of each run, gathered by the reporter into the `records` branch of the standards repository, one file per repository and month; the same S3-compatible store with the self-hosted backend |
| The standards dashboard | Where everything after a push is managed: pull requests, runs, tests, quarantine, metrics (§ 12) | A Docker Compose app the owner deploys |
| Supervisor | Re-runs framework failures, sets the gate's status when a job could not, and refreshes the supply when it is stale. It talks to the backend through its interface (§ 4.1). | The webhook worker on Cloudflare (exists), or a service on the owner's server |

### 4.1 Where jobs run: backends

The core takes a plan and runs one job of it; it never asks what started it. A backend is the small part that does what GitHub Actions does today:

- receives events: push, pull request, tag, schedule;
- starts each job of the plan on a machine that fits its needs (KVM for machines, a Mac for `devices = ["mac"]`);
- cancels the jobs of a superseded push;
- reports each job's end to the reporter.

Each job is the same command on every backend, `standards job <plan> <job-id>`, and its results are the same files.

| Backend | Jobs run on | Events from | When |
|---|---|---|---|
| `github` | GitHub-hosted runners | GitHub Actions (the stub) | now; the default |
| `self-hosted` | the owner's server, one fresh Incus VM per job, registered as an ephemeral GitHub runner and deleted after the job | GitHub Actions (the same stub, other runner labels) | once the server has the cores for it |
| `standalone` | the owner's server, the same VMs | GitHub's webhooks, received by standards' own scheduler, with results posted back to GitHub as check runs (one per job, with its failures), the gate's status and the PR comment, so agents still read only GitHub | if GitHub Actions is ever left; the backend interface keeps the door open, nothing more is built for it now |

The rules that make a self-hosted runner safe and equal to a hosted one:

- **A fresh machine per job.** A job's VM is made from the supply's runner image and deleted after the job, as a hosted runner is. Nothing is reused between jobs, so isolation (§ 10) holds the same; a job never runs on the server itself.
- **Never a stranger's code.** A pull request from a fork, or from anyone who is not a collaborator, always runs on GitHub-hosted runners. Self-hosted runners are available only to the owner's repositories (a runner group), and a job's VM cannot reach the server's network beyond the gateway.
- **The same image.** The runner VM image is built by the supply job to match the hosted runners' toolchain set, and the planner refuses to place a job on a backend that lacks what it needs (KVM, a device, enough memory), so a test passing on one backend and failing on the other is a standards bug.
- **Capacity is a quota.** `standard.toml` says how many jobs the server takes at once and of what size. The scheduler fills the server first and spills to GitHub-hosted runners when it is full, busy with the owner's own work, or down, so a run is never stuck behind the server.
- **Stores move with it.** The stores sit behind one small interface with two implementations, GitHub's and S3's. With the self-hosted backend they are S3-compatible (R2), and on the server they can be a local S3 service beside the VMs; the gateway's cache then sits on the same disk. The standards dashboard reads either.

`standard.toml` chooses:

```toml
[ci.backends]
default = "github"                  # where a job goes when nothing says otherwise
self-hosted = { labels = ["self-hosted", "standards"], jobs = 6, cpus = 4, memory_gb = 8 }
prefer = { machines = "self-hosted" } # e.g. VM scenarios on the server, where nested KVM is fast
```

Nothing of a backend's appears in a repository: the stub is the same for every backend, and `tests/ci.toml` has no key for it.

## 5. A run

1. **Plan** (≤ 30 s).
   - The planner reads the change and the history.
   - It writes the plan: tier 1 jobs at once, the others as they unblock.
   - The gate status `standards/required` is set to pending, with the plan's size ("41 jobs in 3 tiers; first answer in ~4 min").
2. **Tier 1** (target ≤ 5 min).
   - Lint, format, typecheck, build and the unit suites affected by the change, split into enough jobs to finish within the target.
   - Each job writes its results as each test ends.
3. **Tier 2** (target ≤ 15 min).
   - Integration suites, services, browsers.
   - A tier 2 job starts as soon as what it needs exists (the build), not when tier 1 ends.
4. **Tier 3** (target ≤ 30 min).
   - Scenarios and machines that the change affects.
   - Every system's matrix runs nightly and on `main`.
5. **Report**, continuously.
   - The PR comment is updated as each job ends.
   - `standards wait` streams every new failure.
   - The gate turns green, red (the code or a test), or stays pending while a framework failure is re-run.

A later tier is skipped only when an earlier failure makes it meaningless, such as a build that doesn't compile. Otherwise tiers overlap and each runs to its end, so one round reports every failure.

A newer push to the same pull request cancels the older run. A cancelled run reports nothing.

## 6. Speed: what standards decides, by itself

The optimizer works from history: the last 30 days of run records for the repository, per test.

- **Splitting.**
  - Tests are bin-packed into jobs by their p90 duration, so each job of a tier finishes within the tier's target.
  - A suite that grows gets more jobs.
  - A new test with no history is estimated from its suite's median and placed in the job with the most slack. Its own time is known after one run.
  - A job never starts for less than ~90 s of work, because starting a runner costs about 30 s.
- **Ordering.**
  - Within a job, tests that failed recently on this branch go first, then the most likely to fail: changed tests, recently failed, recently flaky.
  - The first failure is found early, though every test still runs.
- **Selecting.**
  - On a pull request, only the tests the change can affect run, from the dependency graph: the Cargo workspace, Go packages, the JS project graph, the CMake targets.
  - A test is also run when it has failed together with changes to the same files in the history.
  - `main`, the nightly run and a tag run everything.
  - A change to `tests/ci.toml`, a lockfile or standards' version runs everything.
- **Scheduling.**
  - On GitHub-hosted runners the account runs at most 20 jobs at once (GitHub's free plan; 5 for macOS); a self-hosted backend adds its own capacity (§ 4.1).
  - The scheduler gives each repository a share: a running PR first, then `main`, then nightly.
  - It caps any one run's width, so one repository can't hold every runner.
- **Time limits.**
  - Each test's limit is 3 × its p99, with a floor of 30 s.
  - Each job's limit is its planned time × 2, with a floor of 5 min.
  - A test over its limit is stopped and reported with its last output, as a failure of the test.
  - A job over its limit is reported as a framework failure of the plan, and re-run once with one more split.
- **Caches.**
  - Keys come from lockfiles and toolchain versions, without configuration.
  - Each job's hit rate is recorded.
  - A cache that is missed more than it is hit is rebuilt on `main`.
- **Builds.**
  - Built once per run and handed to every job that needs them.
  - Rust has no debug info and one test binary per crate (the planner warns, and an adapter links integration test files into one binary).
  - C and C++ use ccache.

The targets (5, 15 and 30 min) and the account's limits are standards' settings, in `standard.toml`. When a repository can't meet a target even with its maximum share, the standards dashboard shows it, and the planner names the slowest tests in the PR comment.

## 7. Reliability: who owns a failure

### 7.1 Where it failed decides

Every step a job runs is tagged with its owner, by the code that runs it, not by reading its log:

| Step | Owner | On failure |
|---|---|---|
| A test the repository wrote, run by an adapter | repository | the test failed: reported with its output; red |
| Compiling the repository's code | repository | a build error: reported with the compiler's errors; red |
| A lint, format or type check of the repository's code | repository | reported per finding; red |
| A scenario step's own command (`run`, `expect`) | repository | the step failed: reported with each machine's logs; red |
| Anything a provider, the gateway, the supply, the runner or GitHub does | standards | retried; never red for the repository |

A test's verdict is the adapter's structured result, not the exit code of a shell. The adapter reports a test that crashed, timed out or was never run. A runner that ends without reporting a test it was given is a framework failure.

### 7.2 What happens to a framework failure

1. **Retried in place.**
   - A provider step is retried up to 3 times with backoff, from a clean slate.
   - The gateway falls back across mirrors, then to upstream.
2. **Job re-run.** If it still fails, the supervisor re-runs that job on a new runner (`rerun-failed-jobs`), up to 2 times.
3. **Waiting, not red.**
   - If it still fails, the gate stays pending with the reason ("standards: Docker Hub unreachable for 25 min; re-running every 10 min").
   - Standards opens or updates an issue in standards, and ntfy tells the owner once.
   - When the outside service is back, the run goes on by itself.
4. **A person is told** after 1 hour pending.
5. **The owner may merge anyway**, from the dashboard, a pull request that waits only on standards: nothing of the repository's failed. It asks once, it is logged, and no agent and no command can do it.

A run can also fail because standards itself is wrong: a provider bug, or an adapter that misread a result. That is a framework failure too. The standards dashboard counts these per provider, and the target is zero.

### 7.3 Flaky tests

- A test that fails and then passes on the same commit, in the same run, is **flaky**.
  - Only that test is run again, not its job or its suite, from a clean slate for its job.
  - The run passes, and the report names the test as flaky with its first failure.
- A test that flakes twice in 14 days is **quarantined**:
  - it keeps running and reporting, but no longer blocks merges;
  - standards opens an issue in the repository with every failure it had;
  - it leaves quarantine after 20 clean runs, or when its issue is closed;
  - quarantine is visible on the PR comment and on the standards dashboard;
  - a repository can mark a test `never-quarantine` (safety tests).

This bends the repositories' rule that a flaky test is a bug: the test is still a bug with an issue, but it stops blocking unrelated work.

### 7.4 Failures with no pull request

A failure on `main`, nightly or on a tag has no pull request to report it to, and nobody waits on it, so it gets an issue in the repository. One issue per failing test (or step), labelled `ci`:
- opened at the first failure, with the run, the commit, the test's output and the command that runs it alone;
- updated, not duplicated, when it fails again; a comment lists each further run;
- closed by standards when the test passes on `main` or in the next nightly run.

ntfy tells the owner once per issue, when it opens. A framework failure there follows § 7.2 and never opens an issue in the repository.

### Everything that opens an issue

| What | Where | Opened when | Closed when |
|---|---|---|---|
| The reconciler's audit (exists) | each repository, one issue | the repository lacks something of the standard | it no longer does |
| A failure on `main`, nightly or a tag (§ 7.4) | the repository, one per test | a repository-owned failure | it passes again |
| Quarantine (§ 7.3) | the repository, one per test | a test flakes twice in 14 days | 20 clean runs, or the owner closes it |
| A `run` escape hatch (§ 3.1) | the repository, one per suite | the reconciler finds a `run` | an adapter replaces it |
| A framework failure (§ 7.2) | standards, one per cause | a standards step still fails after retries | the next run of it passes |

Nothing else opens issues; Dependabot opens pull requests. A repository's own workflow that opens issues (moi's `nightly-issue.yml` today) is CI machinery of the repository's, and goes when the repository moves (§ 14).

### 7.5 Hermetic runs

The supply job runs in standards nightly and on every merge to `main` of any repository. It collects what every repository's plan declares:
- VM images per system with every package the scenarios install;
- every image the compose files and scenarios name;
- toolchains at the versions the repositories pin;
- dependency caches per lockfile.

It stores them in the supply store. A supply that fails keeps the previous one; no PR waits for it.

On a run, the egress gateway serves all of that locally. Machines and containers reach the internet only through it. A miss (a new dependency in the PR) goes upstream through the gateway's mirrors, with retries, and is recorded. The gateway's log of what reached upstream is part of the run record. A run that reached the internet other than through the gateway is a standards bug, found by the egress audit.

This is what ends the outside failures:

| Failure | |
|---|---|
| Docker Hub limits and CDN resets | images are in the store |
| Package mirrors | VM images already hold the packages; the gateway has several mirrors |
| NAT resets in VMs | VMs talk to the gateway on their own bridge |
| ghcr, GitHub downloads | stored |
| Crates and npm | dependency caches per lockfile |

## 8. Providers and adapters

### 8.1 Machines

- **What:** Incus VMs on the runner (KVM).
- **Systems:** Ubuntu, Debian, Fedora, Rocky, Arch, openSUSE, each in the versions standards supports.
- **Images:** built by the supply job, with SSH, an agent, the gateway's addresses and the scenario's packages.
- **A machine is:**
  - ready in under 30 s from its image;
  - reset between tries (by snapshot);
  - limited in CPU, memory and disk.
- **On failure:** the provider keeps the console log and the journal.
- **Each system is documented:** what it has, disks with or without SMART, so a test knows what to expect.

### 8.2 Services

- **What:** a compose file.
- **Before the suite:**
  - the provider reserves its ports (no port is ever fixed: each run gets free ones, given to the tests as environment variables);
  - its images come from the store;
  - `up --wait` on its health checks.
- **On failure:** its logs are kept, and also when a test was flaky.

### 8.3 Toolchains, browsers, devices

- **Toolchains:** pinned by the repository's own files (`rust-toolchain.toml`, `.node-version`, `go.mod`), served from the store.
- **Browsers:** Playwright's, at the version the lockfile names.
- **Devices:** the Mac and Android leases, as now, with a queue. A lease not given within its time is a framework failure.

### 8.4 Benches

A budget is a comparison, not a number from a shared runner:
- the bench runs the base commit and the head on the same runner, alternating, best of 5;
- a budget fails when the head is worse by more than its tolerance;
- an absolute ceiling is checked too, with headroom (×1.5) for runners.

Benches run in tier 2, on `main`, and nightly; on a PR only when the change touches what they measure.

### 8.5 Adapters

| Runner | Lists tests | Runs a set | Results |
|---|---|---|---|
| cargo-nextest | `--list` | filter expressions, partitions | JUnit |
| go test | `-list` | `-run` | `-json` |
| Playwright | `--list` | `--grep`, `--shard` | JSON reporter |
| Vitest / Jest | `--list` | file and name filters, `--shard` | JSON |
| pytest | `--collect-only` | node ids | JUnit |
| ctest / GoogleTest | `-N` | `-R` | JUnit |
| node:test | file list | files | TAP |
| Scenarios | steps | from a step | standards' own |

v1's log parsers (`ci/failures.py`) stay only for `run` escape hatches.

## 9. The agent interface

- **`standards check`.** Before a push, it runs tier 0 locally in seconds: format, lint and the unit tests the change affects. The pre-push hook and the agent kit's hook run it.
- **The PR comment.** One comment, updated in place, readable with `gh pr view --comments`:
  - every failed test with its file and line, the assertion, its output (trimmed), and the command that runs it alone;
  - flaky and quarantined tests;
  - what changed since the last green run of the branch;
  - framework incidents in one line, saying they're not the repository's.
- **`standards wait`.** Waits for the current push's run and prints each failure as soon as its job ends, so an agent fixes tier 1's failures while tier 3 runs. Exit code: 0 green, 1 the code or a test, 3 still pending on standards.
- **`standards why <run>`.** The report of any run, for an agent arriving later.
- **The agent's review reaches the pull request through GitHub.** No model runs in CI and no model key is stored there.
  1. Before the pull request opens, the kit's `review` skill has a fresh agent, one that did not write the change, read the diff against the repository's `CLAUDE.md` and spec. The author fixes what it finds, and the last review counts.
  2. The review is a file outside the change (`.qa/review.json`, which git ignores): the commit it read, which agent it was, each finding with its file and line, and whether it was fixed or left, and why. `qa` writes beside it what was run and tried (`.qa/log.json`).
  3. `standards wait`, which every agent runs after its push, posts both as one comment on the pull request, updated in place, and sets the commit status `standards/review`. It uses the agent's own `gh` sign-in and needs no hook, so Codex and opencode do the same as Claude Code.
  4. The dashboard hears of the comment from GitHub's webhook and shows it on the pull request's page.

  It is the agent's word and is shown as that, never as an approval. A review of an older commit is marked out of date; a pull request with none (Dependabot's, one made by hand) says so.
- **Everything an agent reads is on GitHub.** `standards wait` and `standards why` read the PR comment, the jobs' annotations and the failures file each job attaches to its run (`failures.json`, also reachable with `gh run download`), with the agent's own `gh` login. An agent never needs the standards dashboard or a token of its own, on any backend (§ 4.1).
- **The agent kit's rules** say: run `standards check` before pushing; after pushing, `standards wait`; fix every failure it lists before the next push; a failure marked standards' is not the repository's to fix.
- **What agents are told about standards comes with it.** The agent kit (`agent-kit.toml`, `agents/`) is the one place an agent learns how standards CI works, and it changes with v2 in the same pull requests:
  - how to write tests that standards finds and runs: where they go, one test per behaviour with a name the adapter can select, no setup code (a test declares the services or machines it needs), fakes for outside services, no sleeps or reliance on the runner's speed, scenarios instead of shell scripts for end-to-end tests;
  - the loop: `standards check` before a push, `standards wait` after, every failure fixed before the next push, standards' own failures left alone;
  - what a repository never adds: CI scripts, setup in `tests/ci.toml`, a workflow besides the stub.
- **One command puts it where agents read it.** `standards agents setup` adds the kit to an agent setup that lacks it, and does nothing where it is already there:
  - in a devbox dotfiles repository (`devbox.toml`), it adds `standards = "github:<owner>/standards"` to `[kits]`, so devbox fetches the rules, the skill and the hook into every agent;
  - anywhere else, it adds one marked import of the kit's rules to the user's agent instructions (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`), and the hook to Claude Code's settings;
  - pointed at a repository (`--repo <dotfiles repo>`), it makes the change on a branch and opens a pull request instead of writing to a checkout; it also takes out lines of that repository's instructions that repeat or contradict the kit, and names each in the pull request.
  - It runs again safely: a second run changes nothing, and `standards agents check` says whether an agent setup has the current kit.

## 10. Isolation, quotas and limits

- **Isolation:**
  - each job on a fresh machine: a GitHub-hosted runner, or a VM made for the job on the owner's server and deleted after it;
  - ports, machines, services and temporary directories per job;
  - caches read on PRs and written from `main`;
  - no shared state between runs or workflows;
  - secrets only to the jobs of the steps that name them, never to PRs from forks.
- **Quotas, per repository:**
  - concurrent jobs, per §6;
  - machines per job (CPU, memory, disk);
  - store space per repository, with the oldest entries evicted first.
- **Limits:**
  - each test, job and tier has its time limit (§6);
  - a run's total limit is 60 min, after which it is cancelled and reported as a framework failure of the plan.

## 11. Local runs

`standards run <suite>` builds the same plan for the local change, with the same images and commands:
- **Linux with KVM** (the devbox VM) runs every tier, machines included.
- **macOS** runs tiers 0 to 2 in containers; machines need Linux.

Local runs use the supply store read-only, so a laptop gets the same packages and images as CI.

`scripts/ci.sh` in devbox and distributed-stock-exchange is replaced by `standards run`.

## 12. Observability

- **Run records.** Every run writes one JSON record to the results store:
  - every test with its time, verdict, retries and owner;
  - every provider step with its time and outcome;
  - cache hits, queue time and gateway misses.

  The schema is in `v2/standards_v2/record.py`, versioned, and only grows.
- **The standards dashboard.** A Docker Compose app, deployed by whoever runs standards, under a name of their choosing. It is where everything after a push is managed: pull requests, runs, tests and quarantine, metrics, releases, and standards itself. Its features are being settled with the owner on the board "Standards dashboard: features"; this section is rewritten from it once they are. What is settled:
  - Agents read GitHub, not the dashboard (§ 9).
  - **It is for its owner alone, and asks for a passcode**, as the owner's Stellar and Feed do. It can merge and release, and a sign-in put in front of it does not cover someone who reaches the server without passing through it, on the home network for one. `/health` and `/hooks` are the only paths that answer without it.
  - **A pull request's page** shows its title and description, the diff, the comments (the agent's review among them, § 9), its CI live by tier, and whether it can merge. From it: merge, update branch, close, reopen, delete branch, revert, re-run.
  - **Pull requests and CI have one backend.** DevRex's iPhone screens for them use this dashboard's API. How the app signs in is decided with DevRex's design.
  - **Releases are made and withdrawn there** (§ 13.1): each repository's latest release, what has merged since, and a release under way step by step; Release (patch, minor, major or a pre-release) and Withdraw ask once before they go. It starts the same thing `standards release` does.
  - **Every push about CI is standards'**: ntfy's rules move here, with categories (needs you, CI, system), each instant, batched or off, and quiet hours.
  - It knows nothing of Cloudflare or of where it is deployed. Who may open it is decided in front of it; on the owner's server, dokploy-bridge puts it behind Cloudflare Access. Its compose file publishes no port to the host.
  - It reads the run records from the results store; CI never waits on it, and a dashboard that is down loses nothing.
  - **It has a health path**, open without a sign-in and never cached, for an uptime monitor:
    - `GET /health` answers `200 ok` when the dashboard does its job, and `503` with one fixed line when it does not: its database cannot be read or written, or it has taken in no run records for 15 minutes while the store has newer ones. It names no repository, run or setting, because anyone can read it. The strings are an interface: monitors match on them.
    - `GET /health/live` answers `200 ok` as long as the process serves. The image's `HEALTHCHECK` uses this one, so that an outage of the store or of GitHub is reported and never restarts the container or rolls a deploy back.
  - **What machines call is under one path**, `/hooks`: GitHub's webhooks (`/hooks/github`, their signature checked) and the runners' live progress (`/hooks/progress`, GitHub's OIDC token of the run checked). So whoever puts a sign-in in front opens two paths, `/health` and `/hooks`, and nothing else.
  - **It is one container**, so it ships both ways from the same `Dockerfile`: a compose file for any host, and an image that a platform runs as a single application. dokploy-bridge handles Dokploy's applications and not its compose services, so on Dokploy it is deployed as an application, with `access: protected`, `exempt: /hooks` and `health: /health` in its description.

- **Alerts** (through ntfy):
  - a framework failure pending over 1 hour;
  - `main` red;
  - a new quarantine;
  - a tier over its target for a week;
  - the supply stale for 2 days.

The app is in this repository (`dashboard/`): a Go server with SQLite and a Preact interface, built into one image, `ghcr.io/prabhask5/standards-dashboard`. It never sits in a run's path: CI writes records to the store, and the dashboard reads them. A dashboard that is down loses nothing.

## 13. Releasing standards

- **Versions.** Repositories call `standards.yml@v2`. `v2` is a tag that standards moves only after a canary passes.
- **The canary.** Every pull request to standards runs, besides its own tests, every repository's last green `main` commit on the pull request's code.
- **Releasing.** A release moves `v2` only when no repository is worse:
  - no test newly failing;
  - no tier slower by more than 10%.

  The reconciler moves the stubs to a new major version by pull request.
- **Rollback.** Moving `v2` back is one command, and the supervisor does it by itself when framework failures across repositories double within an hour of a release.

### 13.1 Releases of the repositories

A repository says what its releases are made of; standards makes them. There is one path for every repository, whatever starts it.

```toml
# devbox: every merge that changes what ships is a release
[release]
when = "merge"
binaries = ["devbox", "devbox-gateway"]
crates = ["devbox-core", "devbox-sync", "devbox-context"]
installer = "install.sh"
files = { "devbox-linux-{arch}" = "devbox", "devbox-gateway-linux-{arch}" = "devbox-gateway", "devbox-vm-linux-{arch}.tar.gz" = "devbox" }
```

| Key | What it says |
|---|---|
| `when` | `"merge"`: each merge to `main` that changes shipped code is the next minor. `"asked"` (the default): only when the owner asks |
| `binaries`, `packages`, `images`, `npm` | what is built and published |
| `crates` | the crates published to crates.io, in dependency order, each only when it changed |
| `installer` | the install script shipped with the release, stamped with its version |
| `files` | the names of the release's files, where installers and updaters already look for them; default `<name>-<version>-<target>.tar.gz` |

**Starting one.**
- `when = "merge"`: the merge is the go-ahead. Standards takes the next minor when a file that goes into the binaries, crates or installer changed since the last release; tests, docs and CI do not count.
- `when = "asked"`: `standards release <patch|minor|major>`, or the dashboard. Where the version is written in a manifest, standards opens the pull request that raises it, merges it when it is green, and goes on; asking for the release is the go-ahead for that merge. Nobody pushes a tag by hand.
- `--rc` makes a pre-release of either kind, which no updater takes.

**What happens.**
1. **The version is decided first**, so `main`'s run builds the binaries with it.
2. **Everything runs**: every suite, every system, and the secret scan of the whole history. A quarantined test does not block a merge but is named in the release's report.
3. **The files that were tested are the files that are published.** They are packaged, summed and attested; nothing is built a second time.
4. **They are installed as a user would**, on a clean machine of every supported system: the installer, each package, and an **upgrade from the last release** with that release's configuration and state in place.
5. **Published, what cannot be undone last.** A draft GitHub release with every file; then the crates; then the draft is made public, and "latest" is the highest version, never the newest date. Each step first looks at what is already there, so a release that stopped half way is run again and goes on.
6. **Checked from outside**: the public install command is run once on a clean machine, and the version it installs is compared.

A failure before step 5 publishes nothing. A framework failure waits and goes on by itself, as in § 7.2.

**Repositories that build on each other.** When a release publishes a crate that another managed repository uses, standards opens the pull request there that takes the new version, tested like any other. So devbox's libraries reach moi without a `crates-v*` tag or an order to remember.

**Taking one back.** `standards release --withdraw <version>`, or the dashboard: the release becomes a draft again, so installers and updaters no longer see it, its crates are yanked, and "latest" is the one before. A server that already took it is that program's own matter (devbox goes back by itself when an update fails its checks).

**Credentials.** crates.io and npm by trusted publishing (the run's own OIDC identity); no registry token is stored anywhere.

## 14. Migration

Every repository moves, in one pull request of its own that deletes its CI machinery. Afterwards a repository holds its code, its tests (fakes and fixtures included), a short `tests/ci.toml` v2, and the files the reconciler keeps (the stub, the pre-push hook). Its developer tools (generators, `stack:up` for local work, asset bakers) stay: they are the repository's own, and CI only names them where it checks their output.

### 14.1 What each kind of machinery becomes

The audit of every repository's `main` (2026-12-23), by kind:

| Machinery a repository owns today | Repositories | Becomes in standards |
|---|---|---|
| Stage wrappers (`scripts/ci.sh <stage>`, `scripts/lib.sh`) | devbox, distributed-stock-exchange, moi | suites, and `standards run` locally (§ 11) |
| Hygiene, links, secrets, personal words, tests-location checks (`scripts/check-*`), with tests of those scripts | moi, devbox, distributed-stock-exchange, feed, stellar, dokploy-bridge | the built-in `hygiene`, `links`, `secrets` and `sync` suites; a repository's own forbidden words become a `[hygiene]` list in `tests/ci.toml`, its deny lists stay secrets |
| Budget scripts (`scripts/budgets.sh`, `check-budgets.*`, `bench.sh`) | moi, devbox, distributed-stock-exchange, feed, stellar | the bench provider (§ 8.4): the repository keeps its benches and its budgets file, standards runs and compares them |
| Services set up by script or `before` (`it-services.sh`, `pnpm stack:up`, `stack-ports.sh`, log dumps `on-failure`) | moi, feed, stellar | `services` from the repository's compose files, with free ports and kept logs (§ 8.2) |
| A VM harness (`tests/e2e/{vm,lib,prepare,run,whole,whole-lib}.sh`, the KVM `udev` line) | moi | machines and scenarios (§ 3.2, § 8.1); the steps of `old-server.sh`, `whole-server.sh` and the like become scenario files |
| Image tests (`tests/image.test.sh`, `tests/image/smoke.sh`, `check-image.sh`) | compiler-ui, dokploy-bridge, shortless-yt, static, stellar, feed, distributed-stock-exchange | the `image` suite: built for each architecture, started with an empty volume, its `HEALTHCHECK` and declared probes (`[image] probes = ["/health 200"]`) |
| Browser installs (`playwright install`, `playwright-browser.mjs`, `xvfb-run`) | feed, stellar, devbox | the Playwright adapter and the browser images in the supply |
| A toolchain image (`toolchain.yml`, `build-toolchain.sh`, `pin-images.sh`) | distributed-stock-exchange | `[build.toolchain] dockerfile = "deploy/toolchain.Dockerfile"`: built by the supply job, pinned by standards |
| Releases (`package.sh`, `verify-release.sh`, `package-release.sh`, `publish-crates.sh`, `next-release.sh`, `release-on-merge.yml`) | moi, devbox | the release provider: `[release]` names binaries, packages (`deb`, `rpm`), crates and automatic minor releases; installs are verified on machines |
| A nightly-issue workflow (`nightly-issue.yml`) | moi | the issues of § 7.4 |
| Fuzzing scripts (`fuzz.sh`, the `fuzz` stages) | devbox, distributed-stock-exchange | the fuzz adapter (Go's fuzzing, libFuzzer) with a time budget per tier |
| Checks that generated files are current (`git diff --exit-code` after `pnpm tokens`, `check-generated.sh`) | feed, distributed-stock-exchange | `[generated] run = "pnpm tokens"`: standards runs the generator and fails on a diff |
| Tool installs in `tests/ci.toml` (`setup`, `tools`, `apt`, `rustup target add`, MSRV by `sed`) | all but static and get | toolchains from the repository's own files; the MSRV from `rust-version`; tools in the supply |
| Device runs (`tests/mac/bridge.sh`, `tests/agents/live/*.sh`, `chmod /dev/kvm`) | devbox | devices (§ 8.3): their scripts' steps become scenarios on `mac` and `android` |
| Secret scans of the whole history (`readiness`, `release-check`) | moi, devbox | the `secrets` suite, whole history nightly and on a tag |

### 14.2 Each repository

Lines are of machinery only, on `main` on 2026-12-23; tests and developer tools are not counted.

| Repository | Machinery today | Its `tests/ci.toml` after | Ready after phase |
|---|---|---|---|
| get | none beyond `tests/ci.toml` (20 lines) | nothing: found from `package.json` | 1 |
| static | `tests/image.test.sh` (34) | `[image] probes` | 2 |
| shortless-yt | `tests/image.test.sh` (16) | `[image] probes` | 2 |
| compiler-ui | `tests/image.test.sh` (29) | `[suite.compiler-corpus]`, `[suite.interpreter-corpus]`, `[build.wasm]` (its `build-wasm.sh` stays, as a developer tool) | 2 |
| dokploy-bridge | `check-links.mjs`, `tests/image.test.sh` (80) | `[image] probes` | 2 |
| dotfiles | none: it has no CI, by choice | none; if it is given the stub, it gets `hygiene` and `secrets` with nothing written | 1 |
| stellar | budgets, links, browser and port scripts, the image test (245) | `services` for `db`, `e2e` and `extension-firefox`; the budgets file | 3 |
| feed | budgets, hygiene, links, browser scripts, the image smoke test (427) | `services`; the `layers` as suites; `[generated]`; the budgets file | 3 |
| distributed-stock-exchange | `ci.sh` (267), the toolchain workflow and its scripts, hygiene, links, budgets, image checks and the tests of those scripts (about 1,400) | suites for unit, sanitizers, fuzz, integration, compat, fix, e2e; `[build.toolchain]`; benches; `[generated]` | 4 |
| devbox | `ci.sh` (158) and 13 other scripts, `release-on-merge.yml` (about 770) | suites; devices `mac` and `android`; `[release]` with automatic minors and crates; fuzz | 4 |
| moi | the e2e harness (about 570), `it-services.sh` (306), nine other scripts, `nightly-issue.yml` (about 1,330) | scenarios for restore, whole and systems on the system matrix; `services`; `[release]` with packages and crates | 3 |
| standards | itself | the first to move: it runs v2 on itself before any other repository | 1 |

The order is by what each needs: the small repositories first, as soon as the runner and the image suite exist; moi once machines and scenarios exist (phase 3), because its VM tests are where most of the outside failures were; distributed-stock-exchange and devbox last, because they need the most providers.

v1 is removed when no repository calls it.

## 15. Phases

Each phase ends with standards' own tests green, the canary green, and the phase's measurement on the standards dashboard (or the record files, before it exists).

| | Phase | Done when |
|---|---|---|
| 0 | **Contract.** This spec; `v2/` with the config schema and validation, suite discovery from manifests, the plan, the run record; the gate as a commit status | the planner plans every repository's v2 config from its manifests, and refuses setup commands |
| 1 | **Runner and adapters.** `standards run`, `check`, `wait`, `why`; nextest, go, Playwright, Vitest, pytest, ctest adapters; per-test results and retries; the PR comment | tier 1 of devbox and moi runs on v2 beside v1, with the same verdicts |
| 2 | **Supply and gateway.** The supply job, the store, the gateway; toolchains, images, dependency caches | a v2 run of feed reaches the internet only through the gateway |
| 3 | **Machines, scenarios and releases.** Incus provider, VM images, scenarios; the release provider (§ 13.1), which installs and upgrades on those machines | moi's restore suite passes as a scenario, its scripts deleted; a pre-release of moi goes from `standards release` to a verified install |
| 4 | **Optimizer.** History, splitting, ordering, selection, limits, quotas | every repository meets tier targets on PRs (first answer ≤ 5 min) |
| 5 | **Observability.** Results store, the standards dashboard, quarantine, alerts | the dashboard shows a month of every repository |
| 6 | **Self-hosted backend.** The runner VM image, ephemeral runners on Incus, spill to hosted, the stores on the server | a week of one repository's runs on the server, with the same verdicts as hosted |
| 7 | **Canary and release.** `v2` tag, the canary, rollback; every repository moved; v1 removed | no repository calls v1 |

## 16. Decisions taken

The questions on the whiteboard, settled here; change them in this file.

| Question | Decision |
|---|---|
| Pin to `@v2` instead of `@main`? | Yes: a moving `v2` tag, moved after the canary |
| A framework failure after retries: red or pending? | Pending with the reason; never red for the repository; the owner is told after 1 hour |
| Outside programs in providers? | Yes: providers may use Incus, Docker, a proxy image. The planner and the runner stay standard-library Python, so a plan never needs an install. |
| Replace `scripts/ci.sh` with `standards run`? | Yes |
| Where do the stores live? | GitHub's registry and a branch of standards; S3-compatible (R2) with the self-hosted backend |
| May a pull request that waits only on standards be merged? | Yes, by the owner, from the dashboard (§ 7.2) |
| Is a pull request held until an agent's review of its last commit? | Yes, for agents (§ 9); not for people or Dependabot |
| May agents call outside services while they work? | Yes, reading; and on the pull request they work on they may change its title and description and run its CI again |
| What do repositories follow before the canary exists (phase 7)? | `@v2` from the first repository on, moved by hand after standards' own v2 run and a plan of every repository are green |
| Quarantine flaky tests? | Yes, as in §7.3, with an issue for each |
| The standards dashboard behind Cloudflare Access with a token for agents? | For the owner only, with no agent token (agents read GitHub, § 9). Access is not the dashboard's concern: dokploy-bridge puts its name behind Cloudflare Access where it is deployed; the app asks for a passcode of its own (§ 12) and publishes no port |
| Can CI run on the owner's server instead of GitHub's runners? | Yes, as a backend (§ 4.1): built after the rest, chosen in `standard.toml`, with GitHub-hosted runners still the default and the fallback |

## 17. Risks

- **Size.** Standards becomes most of the CI code of 12 repositories. The canary (§13) and the framework-failure count (§12) are what keep that safe; neither is optional.
- **GitHub's limits.**
  - 20 concurrent jobs, a reusable workflow's fixed structure, and no way to retry a single matrix job from inside it.
  - The supervisor (a Cloudflare Worker reacting to `workflow_run` and `check_run` events) does what a workflow can't.
- **GHCR is GitHub's too.**
  - When GitHub is down the store is as well, but then no job starts either. The gateway keeps upstream as its fallback.
  - VM images are the largest part, kept to the systems in use, with the oldest versions evicted.
- **Affected-test selection can miss a test.** `main` runs everything, and a test that fails on `main` after passing on its PR marks the selection as wrong. That is counted as a framework failure, and the next PRs run everything until the graph is fixed.
