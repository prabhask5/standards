# standards: architecture

One idea: **a repository should hold its code and its tests, and everything else about checking them should be worked out, set up and repaired in one place.** Two programs come of it:

- **The pipeline**: a reusable GitHub Actions workflow around one Python program, `standards`, which is also the command on your computer. It finds a repository's tests, prepares what they need, runs what a change can affect, decides whose failure a failure is, and publishes releases.
- **The reconciler**: a scheduled Python program that keeps every repository of an account as its owner says: `standard.toml` of their own standards repository over [`defaults.toml`](defaults.toml).

What shaped them:

- **A failure belongs to somebody.** In a month of the pipeline before this one, a quarter of the failed jobs of twelve repositories failed for something that was in no repository: registries, mirrors, runners. A check that is red for that teaches people and agents to press "run again". So red is reserved for the code and its tests.
- **A repository that sets up its own CI owns its failures.** Setup commands, retries and scripts are therefore not options; what a test needs is declared, and the setup is code here, with tests of its own.
- **Whoever reads the result may be an agent.** Everything that failed is said once, together, with a command that shows it again.

## Contents

- [The system at a glance](#the-system-at-a-glance)
- [A run](#a-run)
- [What it finds by itself](#what-it-finds-by-itself)
- [The plan](#the-plan)
- [Providers](#providers)
- [Adapters](#adapters)
- [Whose failure it is](#whose-failure-it-is)
- [Flaky tests and quarantine](#flaky-tests-and-quarantine)
- [After a failed night](#after-a-failed-night)
- [The report](#the-report)
- [On a computer](#on-a-computer)
- [Releases](#releases)
- [Where jobs run](#where-jobs-run)
- [iPhone apps](#iphone-apps)
- [The reconciler](#the-reconciler)
- [Who starts what](#who-starts-what)
- [The workflow file and the pre-push hook](#the-workflow-file-and-the-pre-push-hook)
- [A copy of the framework](#a-copy-of-the-framework)
- [Setting it up](#setting-it-up)
- [The canary](#the-canary)
- [Whose night it was](#whose-night-it-was)
- [The agent kit](#the-agent-kit)
- [The dashboard](#the-dashboard)
- [Security model](#security-model)
- [Testing and CI](#testing-and-ci)
- [Limits](#limits)
- [Glossary](#glossary)

## The system at a glance

```
 a repository                          this repository, at the tag v2
┌──────────────────────────┐         ┌──────────────────────────────────────────────────────┐
│ .github/workflows/ci.yml ┼──uses──▶│ .github/workflows/standards.yml                      │
│ tests/ci.toml (if any)   │         │   plan ─▶ run (a job each) ─▶ collect ─▶ again       │
│ its manifests and tests  ┼──read──▶│              │ actions/job + ci/standards.py job      │
└──────────────────────────┘         │              ▼                                       │
        ▲        ▲                   │          required ─▶ publish (releases)              │
        │        └── comment, check ─┤                                                      │
        │                            │ .github/workflows/reconcile.yml                      │
        └── settings, files ─────────┤   reconcile.py + standard.toml                       │
                                     └──────────────────────────────────────────────────────┘
```

Everything that decides something is Python in `ci/` (3.11 or newer, the standard library only, because it runs on every machine before anything is installed). The workflow and the action are the parts GitHub needs in YAML, and nothing more.

| Module of `ci/standards_ci/` | What it does |
|---|---|
| `config.py` | Reads [`tests/ci.toml`](docs/ci-toml.md) and refuses what a repository may not say, all mistakes at once. A key stays for good: `tests/keys.json` has every one there ever was, and a test holds `config.py` to it |
| `discover.py` | Finds the suites |
| `plan.py`, `optimize.py`, `backends.py` | Which suites run, in how many jobs, for how long, where |
| `runner.py` | Which jobs share a machine, and what each machine is prepared with |
| `job.py` | One job from start to end, and the verdict of each of its tests |
| `providers.py` | What tests need: toolchains, dependencies, browsers, services, builds |
| `adapters/` | One for each test runner |
| `builtin.py` | The checks nobody asks for |
| `record.py`, `report.py`, `history.py` | What a run leaves: its record, its report, what each test did lately |
| `hired.py`, `machine.py`, `worker.py`, `apple.py`, `outside.py` | A machine that stays: the command, its own side, what works there, and what a Mac needs ([§ Machines](#machines)) |
| `wait.py`, `review.py`, `pictures.py`, `agents.py`, `tidy.py`, `coverage.py`, `changes.py` | The command on a computer |
| `release.py` | Releases |

## A run

`plan → run → (collect → again) → required → (publish)`, in `.github/workflows/standards.yml`:

- **plan** resolves the tag `v2` to a commit, and every later job uses that one, though the tag may move meanwhile. It works out the mode (pull request, `main`, night, release), reads the history from the cache, writes `plan.json`, and gives the workflow its matrix.
- **run** is one job for each entry. It checks out the repository, prepares the machine (`actions/job`) and calls `standards job <ids>`. A failure in the repository's code or tests ends the job red. A failure of standards' own ends it *green*, with the output `again`, and so does one that [may be the machine's](#whose-failure-it-is): the check of that job is not what counts, and GitHub calls a run failed for one red job, whatever a second one said.
- **collect** and **again** exist only when a job failed or was lost. `collect` compares the plan with the results; a job without a result, or with a failure of standards' own, starts over in `again` on a new machine, and waits there for an outage to end: 5, 10, 15 and 20 minutes between its tries. Of a job with failures in doubt only those tests run there, and not at all when something else failed for sure: the run is red then anyway. *`collect` runs after anything but a success: GitHub has a third word for a job it never found a machine for, as it does with its Macs on a busy day.*
- **required** reads every result, writes the report and is the one check a ruleset asks for. It ends green only when everything of the plan passed. *One check instead of many, so that suites can come and go without a change of settings.* Where [the dashboard](#the-gate-without-a-machine) says it first, nobody waits for this job.
- **publish** makes the release, when there is one. It reads the results itself and does not wait for `required`: a machine less to wait for.

`actions/job` is a composite action, because a reusable workflow has no other way to keep one list of steps for two jobs. Each step that fetches something is there twice, the second time only if the first failed. Before anything else it takes away what a hosted machine brings that has failed jobs before: apt sources of Microsoft's, apt's endless wait for a stalled mirror, and its giving up at once where another apt still holds the lock (one of a try that ran out of time); it lets conntrack keep late packets, and gives Docker a mirror of Docker Hub.

**Caches** hold packages and build output, keyed by lockfile, system and suite, so the parts of a split suite share one. They are read everywhere and written from the default branch only, so a pull request starts from `main`'s and leaves nothing behind. A cache never fails a job.

## What it finds by itself

`discover.py` reads tracked files only. A project is a folder with a manifest at the root, or with a lockfile (or a `go.mod`) of its own anywhere else; folders that hold test data or other people's code are left out. Each project gives the suites of its language ([the table](docs/ci-toml.md#what-is-found)). A suite in `tests/ci.toml` with the same name adds to the found one: its keys win, the rest stays.

### Checks nobody asks for

`builtin.py` has the checks of every repository, whatever its language: leftovers, conflicts, unfinished work, pinned Actions, links and headings, sections a guide is cited by, words the repository forbids and words of a private list, and **`sync`**: a test file that no suite would run, or a Rust file no `mod` line names, is a test nobody runs. A word of the private list is found but never repeated in what is said, because logs are public.

The secret scan of a change reads the change's own commits: what a branch added to `main`, and after a merge what the push brought. The whole history is read at night and before a release. An old finding is therefore an issue in the morning, never a red `main` for a change that has nothing to do with it; one that is a made-up value goes into the repository's `.gitleaks.toml`.

## The plan

**Which suites.** A change is what differs from `main` as it is now (the first parent of the merge GitHub tries). *GitHub's own word for the base may be as old as the pull request, and then what others merged since counted as its change.* On a pull request a suite is left out only when the change certainly cannot matter to it: prose changes no code, a file inside one project is that project's, advisories depend on lockfiles. In doubt it runs; a change of `tests/ci.toml` runs everything. Within a suite, Go packages and Rust crates that cannot be affected are left out by their dependency graph. Nights and releases run everything, and `main` what [its pull request did not](#what-main-does-not-run-again). With `before-merge` in `standard.toml` a pull request also runs the suites its repository keeps for `main` (`nightly = true`, `first = "main"`), where the change can matter to them. *What runs only after the merge can only fail there: of the red runs of `main` in the last days of 2026, some had a suite in them that no pull request had seen. It costs those pull requests the time of their slowest suite. A setting of the owner's and not another meaning of `nightly`: a copy of standards without it goes on as it was.*

### What `main` does not run again

Where a commit of `main` has the very content (the git tree) that its pull request was tried with, and that run was green, a suite of which every part passed there is not run again (`merged.reuse`). Its record is taken over into `main`'s, marked with the run it is from (`reused`) and with no machine time of its own, so the history, quarantine and the dashboard know what they knew before. *Two of three merges had the content that had just passed, and running it all again took the machines from the pull requests that waited: jobs waited longer than they ran.*

A change that is only what standards itself brings (`[files]` in `standard.toml`), in the version that runs, gets the quick checks alone, on its pull request and on `main`: that version was tried here with every test before the tag moved. On `main` only where the commit before passed, because GitHub drops a waiting run for a newer one, and what it was to test would go untested; and not where something is released. *One changed line of the workflow ran every suite of ten repositories, 60 jobs at once, right after the trial had run them all.*

A release takes over the same way what passed for the very commit it is made of: on `main`, or where that run is not green yet or was never made, on the pull request with that content (`merged.released`). It then only builds and publishes. *It ran everything a third time, after the pull request and `main`, and could only find what those two had not: a test that fails now and then, or a machine.*

These run all the same: what the pull request did not run, another system or architecture, the checks that read the change itself (`hygiene`, `secrets`, `sync`, clang-tidy), an iPhone app, which `main` hands over. Every night runs everything on `main`. It is what finds a test that fails now and then, and what fills the caches again.

**Tiers.** Lint and unit tests are tier 1, what needs services, browsers or a release's files tier 2, virtual machines tier 3, with targets of 5, 15 and 30 minutes. They all start at once; when machines are few, tier 1 comes first, because the first failure is what somebody waits for.

### Splitting and time limits

From the history, `optimize.py` puts a suite's tests into the fewest jobs that end within the tier's target, longest first, at most eight, and none for less than 90 seconds of work. What counts is how long the whole suite kept machines busy lately (`work`), and not the sum of its tests: a runner may run several at once, tests made in a loop share a name, and one that was renamed is in the history for a while. A suite is never split into more parts than its longest test allows to end sooner. *One test of 21 minutes got two machines, the second with nothing to run; and a suite that was measured by its tests' names was taken for a fifth shorter than it was.* Every job of a split suite computes the same division from the same list and takes its part, so nothing has to be handed around. Browser tests too: the job lists them with Playwright and gives it back its part (`--test-list`), whole files for a project. *Playwright's own `--shard` counts tests, and one in WebKit takes several times as long as in Chromium: one part of eight took 41 minutes and the others 16.* It stays where a suite runs each test by itself (`fullyParallel`). A new test is taken for as long as the middle one. In a job, what failed last comes first.

Quick suites share a machine (`runner.together`), because a machine takes longer to come than they take to run: lint and unit tests of up to a minute, and apart from them suites with services, browsers or images of up to two. An image is built first, from a checkout nothing has touched. What measures, needs a device or a release's files, or makes virtual machines has a machine to itself.

A test may take five minutes, a job three times what it took lately, or a generous fixed time while nothing is known, which is also while it never passed. *A suite that failed in its first second had ten minutes from then on, and took forty.* When a command's time is over, everything it started ends with it, also what moved to a session of its own (`shell.py` finds it by a mark in its environment), and a command that has ended is not waited for because something it left running still holds its output. *A test runner starts its server in a group of its own: ending the command's group alone left the server, and the job waited for its output for 40 minutes.* The log says every five minutes what is still running. *A repository cannot set any of this: a limit somebody chose once is wrong a year later, in both directions.*

## Providers

What a suite needs before its first test is *provided* (`providers.py`), each piece as a named step with its owner, standards, tried three times from a clean state: the toolchain the repository's own files pin, its dependencies by lockfile, browsers of the version the lockfile names, compose files up and healthy, services by name on free ports, builds, the files a release would have.

Whatever a step starts it also registers the end of; the end runs whatever happened. Ports are free ones wherever the file allows it, and a fixed port is reserved first, because an outgoing connection may hold it.

The repository's own part of the preparation is told apart: code that does not compile, or a lockfile that does not match its manifest, is raised as `Theirs` and reported like a failed test.

### Virtual machines

`machines.py` makes the machines of a [scenario](docs/ci-toml.md#scenarios) with Incus and KVM, from each distribution's own cloud image. `ci/machine/prepare.sh` then makes the image what the distribution's installer leaves: sshd and the usual tools, firewalld running and SELinux enforcing on Fedora, Rocky and openSUSE, Arch brought up to date. It ends with 100 to be run again after a reboot. *An image is not a server: tests that ran on bare images missed what a firewall and SELinux do to a program.*

- **A machine is reached through Incus's agent, never over the network**, so a test may do to the network what it wants. Under SELinux the agent runs from a labelled copy; nothing of the policy is loosened.
- **The bridge is always `standards0`, 10.87.0.1**: a machine keeps what it is told of it, and a server rebuilt from another's backup finds the same.
- **A machine starts from last night's** when the [supply](#the-supply) has one for its system: already prepared, so in about a minute instead of four or five, and with nothing asked of a distribution's mirrors. It is given a machine-id and host keys of its own and restarted, because two copies in one network must not be taken for each other. Without one, or when it does not start, one is prepared on the spot, which takes nothing of the time the steps have. *The day openSUSE had a new image, two machines took 19 of a scenario's 20 minutes to prepare, and a release failed with a test that was cut off after half a minute.*
- **Making and preparing are a provider's steps**, each tried again on a new machine; what a script of the scenario does is the repository's. When a step fails, what the machines say of themselves (failed units, warnings, memory, disk) is kept beside the report.
- **A failed scenario runs once more from the start**, since a step alone has nothing to stand on.

### The gateway

`ci/gateway.py` is a small server on the runner that Docker, package managers and virtual machines ask first:

- **Docker Hub's images** from Google's copy, else Docker Hub, else `standards-supply`, the store the [nightly supply](#the-supply) fills. Docker itself falls back to the internet when the gateway has nothing.
- **Packages over plain HTTP** (Ubuntu, Debian, openSUSE) from the distribution's mirrors in turn. What has a version or digest in its name is fetched once; indexes are asked for each time, and when no mirror answers, the last one that was good is served with the packages it names. They are kept for the next run in the Actions cache, 600 MB for each job at most. HTTPS goes through as it is, with the connection tried again.
- **`/outside`**, a page that stands for the internet when a test asks whether a machine gets out. *A real site tested that and the site.*

Nothing has to trust it: package managers check signatures and Docker checks digests, so a wrong answer is refused by who asked. When it does not start, everything goes to the internet as before.

### The supply

`ci/supply.py`, every night in this repository's own run, keeps what tests download in one package of GitHub's registry, `standards-supply`, with a tag for each thing:

- **Every image of Docker Hub that a test asked for lately.** Each job's record names the images its runner's gateway was asked for (`images`), so the list makes itself, whatever the image is written in: a compose file, a Dockerfile, a script. Only what is new or has changed is copied.
- **A prepared virtual machine for each system**, named by what prepares it: a change to `ci/machine/` is another tag, so an old machine is never taken for a new one. One older than three days is not used, because a rolling system's mirrors no longer have the packages it knows of.

Nothing waits for the store: it is asked last for images, and a machine it does not have is prepared as before. *A registry that cannot be reached is then a slower run, not a failed one.* The package has to be public once, by hand, for the other repositories to read it (GitHub has no API for that); until then they do without.

## Adapters

One for each runner, with one task: run these tests and say what became of each, from the runner's own report (JUnit, JSON, `go test -json`, TAP), never from its log. A result has the test's name, file, line, message, output, and the command that runs it alone. An adapter can also run a chosen few tests, which is what a second look at a failure needs.

- **nextest** runs each Rust test in a process of its own. A lock inside the program holds nothing back there; tests that must not run together say so in `.config/nextest.toml`.
- **Go** runs with the race detector, and half as many packages at a time as there are processors, because tests that measure time fail on a machine with nothing left for them.
- **command** is for everything else: it passes or fails as a whole.

**Lines of a change that no test runs** (`coverage.py`) come from what each runner can say by itself: Go's profile, Node's and Vitest's, and `sys.monitoring` for Python, in every Python a test starts. It informs and never fails a run.

### Images

`adapters/image.py` builds a Dockerfile as it ships, starts it with nothing but its defaults, waits for it, and asks what `image.toml` says ([the keys](docs/ci-toml.md#images)). Checks with settings of their own get containers of their own. The size is that of the compressed layers, which is what a server downloads.

Building an image downloads as well as compiles, and from outside the two look the same. So a build that fails is tried once more, and one that fails again is compared: when the Dockerfile of the commit the change starts from does not build now either, something outside is gone and it is standards' to try later; when it does build, it is the change's.

### Budgets

A number measured on a hosted machine says as much about the machine as about the program. So a number over its budget (`adapters/bench.py`) starts a comparison: the commit the change starts from is checked out beside it, and both are measured again on the same machine, the best of each counting. Only a change that is more than a tenth worse than its base fails, and only when its best is not as good as the base's worst: while the two overlap they are measured again, five times at most, and a number that still comes and goes is the machine's. Where the base is over its budget too, the machine cannot hold that budget and its numbers jump: then only twice as bad is worse, and the test says that this machine could not tell. Outside a pull request the base is the commit before. Where nothing but workflows differs from the base, nothing is compared: it is the same program. *When a new version of standards was tried, a slow machine made one repository measure itself against itself for 57 minutes instead of ten, and the tag waited for it.* The program that measures is the change's for both, so a new one can be compared too. With nothing to compare, a time never fails and a size or a count does.

What fails after all that is measured [on a new machine](#whose-failure-it-is) before it is red, on a pull request too. *A budget failed on `main` with 12,829 µs where the same code had held it on the pull request: the machine they shared was the slow one, all the time.* Budgets are never quarantined: one that did not decide would be none. **At night and for a release the base is the last night that was green** (`night.last_green`), not the commit before: *a suite that runs only then would let pass whatever an earlier merge of the same day made slower.* An iPhone app's are not measured again, because GitHub has few Macs.

## Whose failure it is

It follows from where it happened, never from the words of a log (`job.py`):

| It happened in | It is | What follows |
|---|---|---|
| a test, a check, a compiler | the repository's | red, reported |
| an image whose base commit does not build now either | nobody's | the same as the next row |
| a provider's step | standards' | tried again there, then on a new machine, then the run waits |
| an adapter that broke, a machine that was lost or ran out of its time | standards' | the same |

A failed test runs **once more, alone**. If it passes it is flaky. Tests of Playwright, Vitest or Jest that did not start at all are started once more too, and what a server of theirs said last is the reason given. More than ten failures at once are broken code, not chance, and none is run again; neither is a check, whose answer would be the same.

**On `main`, what passed on the pull request gets a third try, on a new machine.** A suite may run on `main` although the merge has the very content its pull request was tried with (a release, for one), and then a test that passed there and fails here failed for something that is not in the code: the machine, the hour, chance. The plan finds that out (`merged.py`): both runs write down the git tree they had, and where they are the same the plan has the names of the tests that passed. When all that failed in a run is in doubt like that, those tests run once more in `again`. One that passes there is flaky; one that fails there too is red, as is everything else when the trees differ. *The first retry is on the same machine and right away, so a machine that is slow is slow twice: of the red runs of `main` in the last days of 2026, half had failed so, with code that had just passed.* `standards wait` says such a failure as in doubt, and as a failure only when the new machine did not clear it.

A run in which nothing of the repository's failed and something of standards' did is `pending`, never `failed`.

## Flaky tests and quarantine

`history.py` keeps one JSON file per repository in the Actions cache, written by `main`'s runs with what the pull request of each merge saw: the last 20 durations of each test, its flakes of the last 14 days, how many clean runs it has had. A test that flakes twice in 14 days is **quarantined**: it runs and is reported, but does not decide. Twenty clean runs in a row end that. `never-quarantine` and the variable `STANDARDS_QUARANTINE` override it. A test that is let out by hand begins anew: its flakes from before do not count, and two new ones bring it back. *Let out for good, a test that still flakes would stop merges for ever.* The plan names the quarantined tests to the jobs, so that one of them that fails does not turn its job red, and with it the run.

**A flake on a pull request counts when it is merged**, once, from the last run it had. *GitHub keeps a pull request's cache from `main`, so these flakes were forgotten, though most tests flake there first. Those of a pull request that is still open do not count, nor those of its earlier pushes: a test that is being written flakes until it is right.*

*Chose the cache over a branch or a store because it needs no permission and no upkeep, at the cost that a repository quiet for a week starts without one: its next run is planned like a new repository's.*

## After a failed night

A night runs what no pull request and no merge does, so it is where a suite fails that nobody saw fail. The merge that mends it does not run that suite either, and the next night is a day away. *Until this was here the night stayed "failed" over a mended repository, and the only way to know was the whole night once more, every suite on every system for one of them.* So what failed runs again by itself, alone (`night.py`).

**What is left** stands in the night's issue, below what a person reads, as a line only programs see: the night's run, commit and standards' version, each suite that failed or could not be finished (with its system, as `restore@fedora`), what has passed since and in which run, and the check that was asked for last. *It is there and not in the dashboard, a cache or a branch, because an issue needs GitHub alone, is changed by every run that has a say, and goes when the night is over.* Only an issue a run wrote is read: anybody may open one that looks like it.

**A run of `main` settles it as it ends**, and so does a check (the job `required`, step `night`, with a checkout of the default branch as it is now):

1. **What passed is taken off**, with the run that proved it. A pass counts on a commit that has the night's in its history. It is `main`'s own, or its pull request's where [`main` took that over](#what-main-does-not-run-again), for the same suite on the same system with all its parts. A pass on the night's own commit is a flake and proves nothing, unless standards has a newer version since. What does more at night than on `main` (the secret scan, clang-tidy, fuzzing) is proved by a check only.
2. **What is no suite any more** has nothing left to prove, and is said so.
3. **Is nothing left, the issue closes** with a link to each proof. No run starts for that.
4. **Else what a merge can matter to is checked.** `touched`, the plan's own rule for pull requests, is asked for what changed since each suite was last tried, not for the last merge alone; so several fixes add up, and what failed on this very code is not tried again.

A night that ends after a fix was merged does the same with what `main` ran since. While a run of `main` still goes on, the word is left to that one.

**The check** is a run of `ci.yml` of its own: "Nightly fix: browser, restore@fedora", with the inputs `suite` and `night`. The caller's job `nightly-fix` starts it, which exists only while there is something to check. *A called workflow may not ask for more rights than its caller gives, and a job that asks for the right to start runs would keep every repository with an older `ci.yml` from starting at all.* It runs the suites as the night does (`whole_history`), has the mode `one`, so it is in no number and turns neither `main` nor a gate, and its closing job is called `nightly fix`. There is one at a time: a newer one takes the place of one that runs (`concurrency`), on the newer commit and with all that one still had to prove, and only where something was merged that can matter. What goes on is read from the runs themselves, because the reconciler and the button start checks too. *A Mac's suite of 30 minutes was ended after 24 by a second check of the same commit.*

- **It fails**: the issue then names what still fails, with this run's report. What passed stays passed.
- **It was cancelled**: nothing changed. The next merge that can matter starts it again.
- **It could not be finished**: that is no failure. The dashboard starts it again as [any such run](#what-it-starts-and-ends-by-itself); without one the reconciler does, at its next round.

**The reconciler** (step `night`) starts a check without a merge where standards itself has moved on: the night may have failed for something that was mended here. It runs whenever the tag moves, and has everything that is left checked.

**The dashboard** only shows all this. Each run's record says what it said of the night (`night`), so Home, the repository's row and the night's page need nothing else (`night.go`) but the night's issue, which has whose failure it was (`judged`), and the button *Check the fix* starts the same run. `nightly` in the API stays `failed`, as the run did; how it stands since is in the new field `after`.

## The report

`required` writes, from the jobs' records (`report.py`):

- **One comment** on the pull request, changed in place: each failure with its place, message, output and command (the message says what was compared or waited for, not only that it differed: a test that flaked has nothing else left to look at), then flaky and quarantined tests, what standards could not finish, and the lines of the change no test runs.
- **Annotations**, which are all there is for a reader who cannot fetch artifacts.
- **An issue**, for runs no pull request shows: one for `main`, one for the nights, one for releases, closed when that kind of run passes again. The one of a night closes sooner, once [what failed has passed on newer code](#after-a-failed-night).

### Live results

A run's report comes when a job ends. Until then a job tells the dashboard, and nobody else, what it is at (`live.py`): each step that gets its machine ready, by name, time and whether it went well, and then what each test did as it ended. It reads its test program's output line by line, knows how each program says that a test has ended, and posts what is new every two seconds. *GitHub has no webhook for a step of a job.* What a step printed is not sent: it is in the record.

- **It decides nothing.** What became of a test is read from the program's own report afterwards. A line that is not understood is left out, a dashboard that does not answer three times is not asked again, and without one nothing is sent.
- **Who may send.** The plan, the one job in which nothing of a repository runs, shows the dashboard a word GitHub signed for it (an OpenID token, whose `job_workflow_ref` has to be standards' own workflow). The dashboard gives back a token for that run alone, an HMAC over its number, which the jobs find beside the plan. *The jobs do not get GitHub's word: it would let a repository's code sign as the repository anywhere.* Somebody who reads that token can at most show made-up test names beside one run for as long as it goes on.
- **Its address** is the secret `STANDARDS_DASHBOARD`, set once in this repository and copied by the reconciler. *An address is no secret, but a variable is printed in every public log.*

### The run record

`record.json` in the artifact `standards-record`, kept 90 days: every job, test and step with its time and verdict, the git tree that was tried, and which functions of which version of standards each job used ([what for](#the-canary)). Its schema (`record.py`) only grows. The dashboard and `standards why` read it. A run that is started again leaves one for each attempt, and GitHub keeps them all: the newest is the run's, and one from before the attempt began says nothing of it.

### Waiting for a run

`standards wait` prints each failure as soon as its job ends, from the jobs' own records, so that a first failure can be worked on while the slow suites still run. Where artifacts cannot be reached it reads the annotations. It ends as soon as [the dashboard](#the-gate-without-a-machine) says that everything passed. Its exit code says whose turn it is: 0 nobody's, 1 yours, 3 standards', 4 a reviewer's. `standards why` reads the same records of one run, eight at a time, and says on standard error what it reads: *a run of a hundred jobs took minutes without a word.*

### The review

A change of more than ten lines of code is looked at by **fresh agents** before it is merged: agents that did not write it and know nothing of how it came about. No model runs in CI, and no key for one is stored there: whoever wrote the change starts them.

1. **`standards review`** (`review.py`) says how many to start and what to give each. Up to a hundred lines one agent does it all; beyond that there is one for each part: **the code**, **its use** (somebody runs it as its user would), and **the design**, where a screen changed. What each looks for is in `agents/review/`. *A list each repository keeps would be thirteen lists: a kind of mistake that got past them becomes a line there, for all at once.* A connected agent without a shell reads it with `standards_read` (`review`).
2. **Each writes a file** in `.qa/`: what it did, and its findings, each with what shows it (an input, the steps, a picture). Whoever wrote the change goes through them: `fixed`, or `left` with a reason. **What is marked `must` cannot be left**: it is mended, or it counts as open and is the owner's to decide.
3. **`standards wait` posts it** as one comment. A line in it nobody sees holds the same as data. What was fixed after the review may be ten lines; more is reviewed again. What a merge brought in from the base does not count, because it was reviewed where it was written.
4. **The dashboard reads the comment** (`review.go`) and says on GitHub, in a check of its App's, `standards / review`, how it stands: *Reviewed by fresh agents*, *Waiting for a review*, *1 finding is open*, or *No review needed*. The rule of every repository asks for that check ([the ruleset](#the-reconciler)), so a merge waits for it wherever it is pressed. *Agents merge at GitHub and not on the dashboard: held there alone it would have held nobody. It used to be a commit status that `wait` set, which nobody asked for: of some seventy pull requests in a week one had a review on it, and none the status, which a session on claude.ai may not set.*

- **Whose comment counts**: one of somebody who may write to the repository. In a public one anybody can leave what looks like a review.
- **Which commit it is of**: the one it names. Where GitHub itself has taken in the base since ("Update branch"), it holds: the merge is GitHub's own (`web-flow`), and what came in is on the base already.
- **What needs none**: ten lines of code or fewer (`CODE` says what is code: styles are, lock files are not), and what Dependabot or the dashboard's own App made all of. Any other App may be a coding agent. A commit of somebody else on top of Dependabot's, or of nobody GitHub knows, needs one.
- **The owner alone gets past it**, with *Merge without a review* or *Merge with 1 finding open*: in a browser that is signed in, with neither a token nor a connected agent, and it is in the log. CI has to have passed all the same. "Merge anyway" merges nothing for an agent whose review is due.
- **When the owner is asked**: at once for an open finding, and an hour after CI has passed where nobody came to review it. Then it is on Home, and is told once.
- **It is a switch** in Settings, off at first. An agent may turn it on, and only a browser turns it off. It holds agents that forget, and not one that means to cheat: with the owner's own sign-in it could write a review as well.
- **The framework's own repository** shows the same on the dashboard, but its rule does not ask for the check: what mends the dashboard must not need it.

### The pictures

Whoever judges a design does it from pictures, so a change that touches a screen (`SCREEN` in `pictures.py`: components, styles, pages, not tests) wants them, as it wants a review: `standards wait` ends with 4 while there are none, and a line in `.qa/pictures/none.txt` says why there need be none. An agent leaves them in `.qa/pictures/<screen>/<phone|computer>-<day|night>-<chromium|webkit>.png`; one comment shows them, a table for each screen, and says which of the eight were not taken.

GitHub's API takes no picture for a comment, so they are pushed to a branch of their own, `standards/pictures-<number>`: one commit without a parent, which shares nothing with the code, has no workflow and so starts none, and which the comment names by its hash, so that a picture never changes under a comment. The reconciler removes the branch two weeks after the pull request ended. *A folder in the repository would put every picture into its history for good; an artifact cannot be shown in a comment.* What was posted from one branch and not taken again does not count for the next (`.posted.json`).

In a private repository GitHub shows such a picture only on its own pages, to a browser it knows. The dashboard therefore fetches it (`/api/v1/pictures/…`, only for whoever is signed in, only kinds that cannot hold a script) and gives its own address in what it shows (`links.go`).

### Machines

A computer can be too small for a build, an app with its services or an emulator, or no system for an iPhone. `standards machine` gives whoever works in a checkout a runner of GitHub's that stays ([docs/machines.md](docs/machines.md), for its users and as the interface). It starts the repository's `ci.yml` with `system`, `address` and `session`; that calls [`machine.yml`](.github/workflows/machine.yml), one job that gets the repository's tools ready and then does what it is told. *It is for any agent: it asks for nothing but a sign-in of `gh`, and knows nothing of what program the agent runs in.*

- **Neither side can be called, so both call a host.** For `standards machine` that is the dashboard (`dashboard/line.go`), which passes on commands, output and files and understands none of it. *A tunnel would need a program and an account on both sides; plain requests that wait up to 25 seconds go through every proxy an agent's sandbox has.* Any program can be a host of its own by the same interface, with its own worker on the machine. standards names none.
- **Which run it is, GitHub says.** The job shows its host an OIDC token, made for that host, and gets a key of its own for it. *Nothing secret can be in the inputs, which anybody can read where a repository is public, and a key kept in each repository would be one more to lose.* The token names the workflow file, so no other workflow of the repository, a pull request's least of all, can be taken for a machine.
- **Whose machine it is, a fingerprint says.** The command makes a secret and starts the run with its SHA-256; the dashboard lets in whoever has the secret. *So who may start a workflow in the repository, and nobody else, has the machine, without another sign-in: an agent in a new sandbox works at once.* The dashboard takes only machines of repositories it watches.
- **It has no secret and no right but to read its repository.** What vouches for it at GitHub is taken out of the environment before anything of the repository or of a host starts. Whoever can start it can already push.
- **The checkout goes as a git bundle** (`hired.py send`) of a commit that holds what is not committed too, with only what the machine does not have; there the worker makes it uncommitted again (`worker.py take`), so that `git status` says the same on both sides. What git ignores is not sent.
- **A machine that was asked for is not asked for twice.** Until its first word only GitHub knows of it, so the command asks there whether its run still waits, and goes on with it. *An agent's shell ends a command after some minutes, and a Mac can take longer: each new try would have put another one into the queue.*
- **A port is a command** (`door.py`). `standards machine open` listens here, and each request goes there as what a command reads; bash carries it to the port and prints the answer, which streams as any output does. *So nothing between the two had to learn of ports, it works in a virtual machine without a network, and a program that runs there needs nothing installed.* Each request asks for its connection to be closed after it; a WebSocket is refused.
- **`up` is a suite's own scenario, without its end** (`machine.py up`): the same providers and the same adapter, and the machines are not taken away. *What a session breaks by hand and what CI tests are then the same server.* What is run `--in` one goes through `incus exec`, as its steps do.
- **A machine outlives the dashboard** (`remember.go`). Each line is a file in the data directory, written before anybody is answered where work was given, taken or ended, and within a second otherwise; what a command prints is beside it. *The dashboard is replaced with every merge that changes it, several times on some days, and each time all machines ended, with hours of work.* While two versions answer beside each other for a moment, a line is read again the first time it is asked for. A proxy's own 404 meanwhile is not the dashboard's. What a dashboard that died without a word had not written yet is said to be lost, and the output goes on after it.
- **A server is no work.** It would keep a forgotten machine for six hours. So it is said to be one (`--serve`), and only requests to it count.
- **A held machine is not taken when CI waits** (`--hold`): *an agent that tries an app thinks between two commands, and the app was gone after a minute.* It is a runner less for CI, so an hour is the most, and one at a time.
- **The owner runs commands too** (`command.go`), as any agent does: the dashboard is then both the host and the one who asks. The command goes to the machine that is there for the repository, branch and system. On one the page asked for, the branch's newest commit is checked out first, unless another command runs on those files (a private repository's machine cannot fetch: it has the newest from when it started, and says so); an agent's checkout is left as it is, for there may be work in it.
- **The owner sees them**, and CI's runners never, on the page Machines (`machines.go`): what GitHub says of each run, and what the line knows of who has it. Stop cancels the run and tells whoever uses it at once. A machine with a host of its own is there too, without what it does.
- **What is said twice counts once.** Output has its offset and work a word of its asker's, so a letter whose answer was lost is sent again.
- **A program of a host's own** runs only once `gh attestation verify` says that this pipeline built it from a repository of the same owner.
- **What is said on it stays between the two.** The worker's output goes to a file, and its last words to the host: a run's log may be public.
- **It uses the providers of CI** (`machine.py prepare`): every toolchain, package and browser any suite of the repository needs, and the build cache of the heaviest. What fails is told and the machine comes anyway, because somebody may want it to mend just that.
- **It ends** when the worker does, after ten minutes without a command (the time of a file that the worker touches, so that one that hangs ends too), after 5 hours 50, or when the run is cancelled; `on-machine close` tells the host in every case.
- **It is no CI.** Its run is called `Machine (linux)`, and by that name `wait`, the canary and the dashboard leave it out. In the caller it is a job of its own beside `ci`, so that no check named `ci / required` comes of it, not even a skipped one, which GitHub would take for a pass.
- **A Mac is asked for, not waited for** (`hired.py`, `PATIENCE`). After 3 minutes the command ends with 3 and the request stays: the dashboard keeps its place for 35 minutes, and the Mac waits 25 for its first command. *GitHub has five Macs for an account at once; agents sat before a silent command for half an hour, or gave up and lost their place.* There only Xcode, an iPhone and AXe are got ready, because every other toolchain of the repository was minutes more before the first command.
- **A pull request comes first.** GitHub cannot put one job before another, so the dashboard is asked before one is started: there is no room while a job of CI waits for a runner, or with 10 machines of Linux or 3 Macs there. One that has had no work for a minute is sent away when CI waits, or for as long as it took to get ready, or as its longest command, ten minutes at most (`patience`): *a test server that was ten minutes in the making was taken from somebody who thought for two.*
- **Where none is free there is a line** (`waiting.go`). A place is a machine's line from the beginning, in the state `queued`, so a command lies there already, a new version of the dashboard keeps it, and whoever was cut off goes on with it by the secret they have. The dashboard asks for the machine itself when it is somebody's turn (`givesOne`), and not whoever waits, who may be cut off at that moment; that they may write to the repository was shown once, as for another service. *An agent that was refused tried again every minute or gave up, and whoever asked at the right moment got the machine that another had waited for.* The order is CI, then who the owner put to the front, then one turn for each repository after the other. A place nobody asked for in ten minutes goes (`placeKept`); the owner's own stays, because his commands need nobody there. What GitHub gives up on before the machine said a word has its place again (`dropped`), five times at most.
- **Why there is none is said in parts** (`places`, `notNow`): each of those that have machines says its own, and whether waiting changes anything about it. Only where that is true of none of them does nobody wait.
- **The free minutes are counted from the jobs** (`dashboard/machines.go`). *GitHub tells what is used only to a person's own token, and the dashboard signs in as an App.* Whoever opens the page sees the last count, and it is counted again behind it once that is five minutes old; only before a private repository's machine starts is the answer waited for. *GitHub needs six seconds for it, and the page stood empty for as long.*

**Machines of other services** (`dashboard/services.go`, `sources.go`, `away.go`; [for its users](docs/machines.md#other-services)) speak over the same line, and whoever uses one notices nothing. *GitHub ends a job after six hours, and a machine is its runner; what takes longer had nowhere to run.*

- **The dashboard looks after them**, because nobody else does: it starts one, tells it to begin (a script with its key, which needs no proof of a run), and every three seconds has each be as it should: gone, asleep, or awake. *A service's own timer goes by the network or the load, and our worker's question for work is network: only the line knows whether there is work.*
- **It sleeps between two pieces of work**, memory and all. From the moment it is to sleep it is given nothing any more and told to ask every two seconds only (`nap`): *work that is handed to a machine that stops this moment is lost, and an answer it waits for never comes.* Its worker never gives up by the clock, which stood still.
- **A service is an interface of eight calls** (`service`), written after its own description. *The tests cannot reach the real ones, so connecting one is the test: everything a machine needs is tried there, step by step before the owner's eyes, and only what went through is used.* `sources_test.go` has both as they say they answer, with real programs that are really stopped.
- **Nothing can cost money.** The hours are counted here where a service does not tell them, and nothing starts past 95 %. InstaBox wants a card, so it is asked for the plan before each machine.
- **Nothing is left behind.** A machine's name says which dashboard and which line it belongs to. Before one is started, and every half hour, whatever is there under this dashboard's name and has no line is removed. A key that is replaced or disconnected is kept, and used for nothing else, until its account has none left: it alone can remove them.
- **Who may start one, a name in the repository says** (`hired.py _away`): `refs/standards/machines/<machine>-<fingerprint>`, which only somebody can push who may write there. *At GitHub the start of the workflow is that proof, and here there is none.* It holds an empty commit, starts no workflow, and is taken away at once.
- **What a runner of GitHub's brings, `outside.py` puts there**: packages, Docker, Node, Go and Rust, each checked against the sum its maker gives, and Cargo's tools. The providers do the rest, as everywhere.
- **GitHub Codespaces are not among them.** *They end after four hours without somebody typing, and whatever runs in one can read a token that may write to the repository.*

**Where the dashboard cannot be reached, GitHub carries it** (`post.py`, `dashboard/post.go`). A chat on claude.ai reaches GitHub and the registries of packages, and what its owner allows. `hired.ask` is the one place through which a command speaks to the dashboard; where the network says that nothing goes out to that address (and not where the dashboard is only away), it writes the question as a commit to `asks/<id>` in the owner's private repository `standards-line`. GitHub's webhook tells the dashboard, which puts the question to its own `/hooks/machines`, with the proof that came in it, and writes the answer to `answers/<id>` with git's objects over the API; the command sees the branch move. *An issue or a gist would need a token for the API, which such a chat does not have: git is what it has. And the Mac asks nobody at GitHub: the dashboard has the webhook anyway.* The dashboard's list of repositories and the reconciler leave that repository out.

**The owner's own Mac** (`mac/bridge.py`, `mac/lock.c`, `dashboard/mac.go`, `dashboard/pipe.go`, `ci/standards_ci/mymac.py`; [for its users](docs/mac.md)) speaks over the same lines. *An iPhone needs a Mac, GitHub has few, and the owner's stands idle.* What is different follows from its being somebody's own computer.

- **The bridge has the list**, and three others only repeat it: the command (which imports the bridge's file for it), the dashboard (by what the Mac says of itself), the page. *Whoever takes over the dashboard or a session can then ask for no more than before.* For the same reason the bridge's code comes from the standard's repository at `v2` and never from the dashboard, and what a longer `LIST` adds is done only after the owner's yes, which names words this very file has.
- **It is one file for macOS' own Python 3.9** with nothing to install beside it. *Whatever else it needed would be one more thing that breaks on somebody's Mac.* Node, pnpm and AXe it fetches itself, by their sums, into its folder: *the owner's own are of whatever version they are, and a checkout names the one it needs.*
- **An app's code is run by one function** (`start_locked`), and the trial at each start calls the same. *A trial that ran Node another way passed where an app then could not run.* The rules begin with `deny default`; the folder itself cannot be unlinked, and only the part above it is resolved, so a link in its place leads nowhere. What it prints goes through a pipe, because Node ends when it may not look at the file it writes to. npm's registry is reached over a proxy of the bridge's (`Door`): *a sandbox knows ports, no names.* pnpm 12 has its locks in folders of `/tmp` that no variable moves (`pnpms`): the bridge makes these itself, so that nobody puts a link there, and opens them alone. FSEvents stays closed, and the trial listens to it: *with it open, a program behind the lock heard the names of 180 files that changed all over its owner's home, though none of the ones it could look for.* The same goes for a build of Xcode's, which does without. What watches files looks by itself instead (`POLLS`, which each Node there loads first): Chokidar and Watchpack have a variable for it, Next's Turbopack only a setting of the app's (`watchOptions.pollIntervalMs`), so that is given where its server is loaded. Without it that server ends (`unable to start FSEvent stream`), and Node's own `fs.watch` says `EMFILE`. *The trial had only asked pnpm for its version, and no app on pnpm 12 could be installed. It installs a package now.*
- **A build of Xcode's is locked in as well** (`build_rules`): macros, package plugins, manifests and scripts are code of the app's. It has no way to the Simulator's service, which would start any program for it outside the lock; the icon compiles without. Xcode's tools write in the temporary folder of whoever is signed in, whatever they are told: there the lock opens what is new and keeps closed what was there when the build began and what is named as apps name theirs. A folder of its own there is named for them (`DIRHELPER_USER_DIR_SUFFIX`), which only some go by.
- **What Xcode 27.2 does otherwise**, and the bridge minds: its `simctl list` has two iOS 27.2, the first for one new iPhone alone (`best` takes the newest that has a numbered one); `simctl launch --stdout` wants the file as the Mac names it, and with the iPhone's name for it the app does not start, for which it only says *No such process*; and a build for tests links some parts with `swiftc`, which knows `-Xlinker` and not `-Wl,`.
- **The lock of an iPhone app** is put into its binaries after the build, outside the reach of the app's own code: a load command in each of them, and `standards-lock.dylib` with `lock.bin` beside each one that runs by itself (`with_lock`, `lock_bundle`). dyld runs a library's constructor before the code of whatever loads it, so also an embedded framework comes after. *An environment variable would do for `simctl launch`, but not for a widget, a test's runner, or an app that a link or a notification starts.* The rules are compiled on the Mac (`sandbox_compile_string`), since a Simulator has nothing that does, and handed to the kernel by the call libsandbox itself makes. Where any of it fails the app ends. The project is made by the session (`iphone.write`), so what it says is never trusted: the settings that matter are on the command line, and the tests run from a list the bridge writes itself.
- **A session is a line** that is `mine` and is ready from the beginning. All of them are one computer's, so the bridge asks once for all (`/hooks/mac/next`) and the dashboard gives a command out when there is room (`macWhy`): iPhones at once, one command for an iPhone at a time, not while it is paused, asleep, on battery. `/next` of a single line is closed to it: nobody asks there whether it may begin.
- **Who may use it, a name in the repository says**, as for the machines of a service, and only a repository the dashboard watches and the owner did not take out.
- **Its log** (`macLog`) is made from the lines' commands and from `Mac.Log`, which the dashboard writes by comparing what the bridge says of itself with what it said before (`notesNews`): the bridge sends no log. An older page is asked for with `until`, the moment somebody left the newest one, and what runs or waits is on the first page alone, so no other page moves while more happens.
- **It sleeps, and that is no fault.** It is asleep when nothing was heard for 75 seconds, and off when it said that it goes. What waits, waits; nobody is notified.
- **Ports are one stream of letters each way** (`pipe.go`, `bridge.Pipe`, which both sides use): number, kind, length, bytes, over requests that wait. *The way of a hired machine, a request as a command, has no WebSocket and starts a program for each.* The dashboard keeps two heaps in memory and understands nothing; each answer names the heap, so that both sides close what was open when it is a new one. The Mac opens a port of its own only for the session that has it, and calls only servers that session started. Each tunnel has a pipe of its own, by the number of its work (`bridge.Tunnel`, `mymac.Side`): a checkout can have several, and how one ends is nothing to the others. Its letters have numbers: what is sent again because an answer was lost comes once, and what was fetched stays until the other side says that it came. Only work that is a tunnel and goes on has one, and at each call the Mac looks whether the port is still a server of that session. *With one for all of a checkout, whichever asked first got what was for another.* A command or a Mac from before that says nothing of `pipe`, and then the two have the one of the session. A port has one tunnel of a checkout at a time, by a lock that goes with its process, so the Mac lets a new one take the place of one that was killed.
- **iPhones are copies of one that is warm.** A new one works for a minute on what it does once in its life. The self-test keeps the one it tried, and each session has a copy. One can be on and never say what is on its screen ("No translation object returned"), which nothing but another start ends: after 40 s it is started again, twice at most (`wakes`); one that is still starting says so, and is waited for and left alone, since one that was stopped in the middle of its start hung the next time, and where a copy stays like that the self-test throws the kept one away and makes a new one from nothing.
- **What stands on the screen is looked at before a picture is given.** Safari cannot be locked in: it loads no library. A page can lead it to a device in the owner's home, so the address it shows is read before and after, and such a page is closed.

**Its disk has a limit**, 20 GB unless the owner says otherwise (`disk` in the settings, `makes_room` in the bridge). The bridge measures with `du` every ten minutes, and at once where the disk has grown by 0.2 GB near the limit, which it asks every 15 seconds and which costs nothing. Over it goes, in this order: what ended sessions left; the copies of sessions that had no command for two minutes and have no iPhone on, the oldest first and no more than it takes; the tools, where nothing is at work; and then the commands of the largest session are stopped, which hear why. *The bridge only names the sessions that have to go (`goes`): the dashboard ends them, unless a command came meanwhile, and the copy goes once the Mac hears of that. So nobody's checkout is taken away while a command for it is on its way.* While it is `full`, nothing new begins but `get`. It can be over for a moment, by what is written between two looks, and `du` counts an iPhone that is a copy of another whole, so what is really taken is less.

`TestTheMac` in `dashboard/mac_test.go` does all of it on a Mac of GitHub's: it connects it with the real line, uses it from a checkout with the real command, and tries to get out from a package's script, from an app, and by asking for what is not on the list, past the command's own check and past the dashboard's.

In this repository `machine-try` runs a machine that is its own host (`tests/fakes/machine/host.py`): the workflow, the token and its signature are GitHub's own. A push tries a Linux machine and the night a Mac as well: *GitHub has few Macs, and gives a job up that found none in 15 minutes. `main` was red for it, and the tag stayed where it was.* An address `http://127.0.0.1:…` does the same in any repository. `dashboard/line_test.go` runs the command, the dashboard and the machine's side together.

## On a computer

`standards check` is the same plan and the same adapters, in the checkout, without installing toolchains. It takes the suites of tier 1 that the change can affect and prints failures as CI does.

### One suite

`standards run <suite> --on ci` (`remote.py`) runs one suite on GitHub's machines from the checkout as it is. It makes a commit of the working tree with an index of its own, so branch, index and files stay as they are, pushes that as `standards/run-<random>`, starts `ci.yml` there with the inputs `suite` and `tests`, follows it as `wait` does, and removes the branch. The reconciler removes one that was left behind after a day. The dashboard starts the same run on any branch.

Such a run has the mode `one`: the suite runs whatever its `nightly` says, on its first system or the one named. *Its gate is called `one suite` and never `required`: a run of one suite would otherwise turn the required check of that commit green.* It writes no history and opens no issue. Several suites have commas between them, each with its system where it needs one; [the check of a failed night](#after-a-failed-night) is such a run.

### Small builds

Build output is what fills a development machine. CI builds Rust with line tables only and nothing incremental; the rules tell repositories to do the same and to keep one test binary (seventy of them were 13 GB). `standards check` removes output that older versions of a toolchain or of dependencies left, and `standards tidy <folder>` what nobody has built for two weeks.

## Releases

`release.py`, in jobs that share nothing but files: `plan` decides the version, `release-files` and `release-images` build beside the tests, `publish` waits for `required`.

- **The version comes from the tags.** It is stamped into the manifests and lockfile of the checkout that is built and never committed. *A version in a file needs a commit for each release, which on a protected branch is a pull request and a second run of everything.* The manifest's version is the lowest the next release may have: raising it, or asking for a major, is how one starts. Counting goes on from the nearest release in the commit's history, not from the highest number: *a repository that began to count again has higher numbers behind it, and after a major from the button the manifest still says the old one.* A number that has a tag is never given again (crates.io keeps a version for ever): the next one of the same major that is free is.
- **A release that was asked for is not lost.** It waits in a line of its own (`concurrency` in `templates/ci.yml`): GitHub keeps one waiting run in each and drops it for a newer one, so in one line with the merges a merge right after the button took the release away. A nightly started by hand has the nights' line for the same reason, and does not hold up what a merge releases. Two that are made at once have two numbers: `plan` looks at what else is being released (`under_way`), and a number that is then not used is no harm. The latest release is the one of the newest commit, whichever ends last.
- **A release that says it has crates and cannot publish them stops first** (`can_publish`): before the draft, with what to do in the release's issue. *Otherwise it would go out without them, and only the log would say so.*
- **What ships decides, with `when = "merge"`.** Tests, documents and CI's files are not shipped, and a merge of only those is no release.
- **Each architecture is built on its own kind of machine**, static, and the program's `--version` is asked before anything is published.
- **What cannot be undone comes last.** A draft with every file, sums and attestations; then the crates, in the order they need each other, each only if its files changed since it was last published or a crate it needs did; then the draft becomes public. Every step looks first at what is there, so a release that stopped halfway goes on when it is run again, or with the next one of the same number: a draft nobody has seen is made again, of the commit that is released.
- **No release waits for a Mac.** What needs one runs at night. *The first release of the `standards` command passed everything else and waited four hours for a Mac of GitHub's, for a suite that tries nothing of the command.*
- **A release's images are part of it.** *A repository that built them in a workflow of its own, after the release, had a release that could not be deployed for ten minutes, and nobody was told when they failed.* `release-images` writes each as a file, on a machine of its own architecture: a job that runs a repository's Dockerfile has nothing to push with. `publish` joins the architectures into one image (`join`: an image index over what was built, so its digest is known before anything is pushed and is what the attestation names), and pushes it under its version once the draft is there and before the release is public; `latest` moves after that, and only when the release is the latest. `gh attestation verify oci://ghcr.io/<owner>/<image>:<version> --owner <owner>` says where one was built.
- **Checked from outside**: the public files are downloaded and compared.
- A release that lacks a file the one before had is refused. Installers and updaters look for files by name, and a name that is gone breaks them silently. The exception is a file that `[release]` of `tests/ci.toml` declared at the last release's tag and does not any more (`dropped`): somebody took it out on purpose, and the notes name it. One that is still declared and was not built, and one that neither declares, stay refused.

## Where jobs run

`backends.py` gives each job its runner labels: GitHub's Ubuntu machines (the newest for Playwright, whose WebKit is built for each), Arm for an image's second platform, a Mac for `devices = ["mac"]`. With `[ci.backends]` in `standard.toml`, some or all go to machines of the owner's ([docs/self-hosting.md](docs/self-hosting.md)). Nothing else knows the difference. A pull request from a fork never leaves GitHub's machines.

## iPhone apps

A repository has an iPhone app when it has a folder `ios/` and `[iphone]` in `tests/ci.toml` ([docs/iphone.md](docs/iphone.md), for who writes one). Nothing here has a list of apps; `tests/test_iphone.py` fails on a name of one.

```
repository ──▶ pipeline, on a Mac ──▶ job `app` ──▶ dashboard: ci/built     not signed yet
                     │                                   ▲  │
                     └─ main is green ─▶ job `app version`  │  ci/work, ci/file, ci/signed
                                            │ tag iphone-v1.5.0
                                            ▼               ▼
                                      the dashboard ─▶ iphone.yml    in standards ─▶ App Store Connect
                                            ▲               the one place with Apple's keys
     try, go back, an iPhone was added ─────┘
```

**Building and signing are apart.** The Mac that runs an app's code has no key and may write nothing. The job that has Apple's keys runs nothing of an app: it takes a zip apart, writes property lists and calls `codesign`.

**The project is made, not kept.** `ci/standards_ci/iphone.py` writes `App.xcodeproj` into the runner's temporary folder: a property list whose targets are folders Xcode reads by itself (`PBXFileSystemSynchronizedRootGroup`), so no file is named in it, and a Swift package `Kit` with `Core/` and the modules every app gets: `Standards` (`iphone/Standards/`), and `Wire` (`iphone/Wire/`), which `Core` can import and Linux builds too. `ios/Shared/` is one folder that the app and each of its parts build. *`Core` cannot hold what an app and its widgets both show: it has no SwiftUI, and a package's files lie elsewhere.* Names, Info.plist, rights and the scheme follow from `[iphone]` and the folders that are there. The same input gives the same bytes. Paths in what a compiler says are put back to the repository's (`ours`).

**What is installed has no steps.** The condition `STEPS` is set for the simulator (Debug) and in the released build of a pull request, which becomes its preview; the one of `main` has it nowhere, and leaves out the files of `App/Demo` that are no Swift (`released`). `Standards.demo` follows the same condition. `iphone-lint` names code of the steps that stands outside it, `iphone-build` looks into what `main` hands over for their files, and signing takes `steps.json` out of a version that was built before this and comes back. *An app that opens invented data in somebody's hand is a second app nobody asked for, and whoever an app is shared with would meet it first.* Swift files stay in the build, where `#if STEPS` empties them: an app whose steps are not in it still builds. The simulator's Info.plist is a file of its own (`App-Debug.plist`) for the one thing that differs: it may ask a server on this computer without a certificate.

**`Wire`** is the client of what [Apps for one person](docs/one-person-apps.md) says of an app's API, its messages and its signal. It is here because that contract is, and so that one correction reaches every app with its next version. It names no app and depends on nothing but Foundation; the network, the keychain and the time are given to it. Its tests are the suite `wire`, on Linux (`iphone/Package.swift`). What it decides:

- **What the server said and what was done here are kept apart** (`Shelf`). What is shown is the one with the other laid over it, field by field, so a refusal goes back by itself and another device's change of another field stays. What the server took is laid over until a pull that began afterwards has come. *Written into the server's rows at once, it was overwritten by a pull that was already on its way.*
- **A pull that begins anew and was cut off begins anew**: its first page forgets one before it, and its marks count from its last page on.
- **A record is written before it is shown**, with its length and a sum: one that was cut off at the end is dropped. After a damaged one the others are still read, the file as it was is kept beside, and the marks go, since the lost one may have held rows. A file of a newer version is refused at every opening until the owner wants to go on without it, and one that cannot be read is left alone: neither is ever written over, or taken for an empty one.
- **An outbox belongs to who is signed in** (`Shelf.outbox`): it asks the shelf for what waits in the name of that life, and after `clear()` there is nothing for it. *One that somebody forgot to stop sent the next account's words to the server of the one before.*
- **A file has one shelf**: one for each path in a process, and a lock beside the file, which the system lets go when the process ends, for another. *Two of them each wrote where they thought the end was.*
- **One change that cannot go through holds up only its own rows** (`Outbox`). Without signal all wait. An answer that takes nothing, the second time in a row, or none at all, the fourth, has half of them sent, then one by one; one that goes on like this alone steps aside, is named, and is tried again for ever. What says nothing of a change is no signal alone: a server that falls over one may say nothing of it either. While nothing at all is taken there is one request for each pause, and it grows for all of them together. A server that leaves one out of its answer has stopped there, or the later of two changes to a row would come first.
- **Only the server's own word is final**, an error in the one shape its errors have. What a proxy says in its place, a 404 or a 401 too, ends no token and nothing that waits.
- **No answer to a change is not "not done"** (`Trouble.unanswered`), unless the request surely never left. An answer that could not be written down is written later, and what it is about is not sent again for it.
- **A server that says how long to wait is not asked sooner**, whatever is pressed.
- **A stream that ends at once counts as a failure**, or a server that hangs up after `ready` would be asked every second for ever.

**The suites** (`adapters/iphone.py`) run on one Mac after another, in one order, because they share two builds: as it is released, for an iPhone (`iphone-build`), and for the simulator, for the rest. An app that does not build fails once. Before the first test, one of Apple's own apps is opened until it opens at once: a simulated iPhone that was turned on for the first time is busy for minutes. `xcodebuild` collects no logs of the iPhone after a failure (`-collect-test-diagnostics never`): that takes ten minutes, and the failed test runs again by itself anyway. For `iphone-budgets` the app measures itself (`iphone/Standards/Measure.swift`, only in what is built for a simulator): the time from its start to its first frame, and how late its frames were while a finger scrolled. *Apple's `measure` gave no numbers for an app that is not signed, and no word why.* What needs no Mac runs on Linux: the format, and `Core/` as a package. A pull request runs them when `ios/`, the icon or `[iphone]` changed; `main` runs those on a Mac only for what the last version does not have (`iphone.changed`, from the tag on).

**`standards iphone open`** is the same build and the same iPhone for whoever wants to use the app: on a Mac here, anywhere else over a [machine](#machines), whose `PATH` has `standards`. It starts at the app itself or at a step of the demo, moving unless `--still` is said.

**The pictures** (`looks.py`). `iphone-look` opens the app at each step of its demo with `-still`, by day and by night, waits until two pictures in a row are the same, and compares each, at a width of 603, with main's last one: a colour 16 of 255 apart is the same, and so is a picture in which fewer than 0.02% of the pixels differ. Main's are fetched before anything of the app runs. A job of its own, which runs nothing of the repository's, keeps main's on the branch `standards/pictures-iphone` and puts a pull request's on `standards/pictures-iphone-<number>` and in one comment. A picture that changed is never red: it is design. A step at which the app ends by itself is.

**Versions.** `1.N.P` for each app, by its tags `iphone-v…`: a green `main` that changed the app is the next N, going back the next P. A tag and never a GitHub release: "latest" stays what the repository releases. Every signing has a higher build number, which the dashboard counts; iOS compares that one.

### Signing

`.github/workflows/iphone.yml` runs `standards iphone sign` (`signing.py`), started by the dashboard for a tag and for what somebody pressed, and every hour. Until `standards setup iphone` has been run (it keeps `APPLE_MEMBERSHIP` last) it asks for no Mac, and an iPhone that was added is told that Apple’s key is missing and how to get it. **It decides what is due itself.** What somebody pressed is only written down at the dashboard first. It reads what the dashboard has, which versions the repositories tagged and which iPhones Apple knows, and does what is missing: a version that was tagged, one that came back (a tag on an older version's commit is signed again from that version's file), an iPhone that was added, a signature with 45 days left, a preview somebody wants. So a run that was missed or stopped is done by the next one, runs that wait are one (the `concurrency` group), and nothing about a private repository has to stand in an input. A first job on Linux looks whether anything is due, so a Mac is only taken for work.

One signing: take the app and check its fingerprint; Apple's side; write in the version, the build number, the app's own key and the end; sign every part inside, then the app; check it as an iPhone would (each signature, each right against its profile, each iPhone in it); give it to the dashboard, which shows each step on every open page.

- **A preview gets a preview's name here** (`dress`), whatever it was built as: its own name at Apple, keychain, links and pushes. A pull request cannot come out as the app.
- **Apple's side** (`appstore.py`) looks first and makes only what is missing: iPhones, names, rights (those `[iphone]` no longer asks for are taken back), profiles (one for each name, called after what is in it, so an unchanged one is used again) and the certificate. There is **one key**, the owner's, in the secret `APPLE_SIGNING_KEY`; its certificate is found at Apple by that key, and two months before it ends a new one is made for the same key, so no secret ever has to be stored again. Whoever issued it is fetched from the address in the certificate, because `codesign` needs that beside it and a new Mac may lack Apple's newest.
- **No app group.** Apple's API cannot make one. The parts of an app share a keychain group instead, which needs no registration.
- **What fails is said where it helps**: new terms, a revoked key and a right Apple has to allow are named on the app's page with the link, and the next run tries again. What fails for a moment is tried after one and five minutes, then every hour; the third time in a row is a push. One app never holds up another.
- **The log names an app by its number**, because it is public (`test_no_app_is_named_in_the_log`).

### Onto an iPhone

The dashboard keeps the apps, their files and the iPhones (`dashboard/shelf.go`): `apps.json` and the folder `apps/` in its data directory, under one lock, so that nothing in it can be half true. Ten versions of an app are kept, a preview for 30 days or one day after its pull request has ended, and of what `main` built without a version the last three.

**It was a page of its own, on Cloudflare's edge, until the dashboard had everything it needed.** Two sign-ins, two looks and two stores told each other what they had, with keys and repeats of their own. The one thing lost is that an app can be installed while the owner's server is off.

**An app is there because a run says so.** The first run that hands over an app with an ID ties it to its repository, by the repository's number at GitHub.

**Installing** is Apple's `itms-services` link to a property list, and iOS fetches that and the app without any cookie. So a press makes an address with a secret in it that is good for ten minutes, for one build (`/hooks/apps/i/…`). iOS says nothing about how it goes. What the page shows comes from what is known: the bytes it took, which go through the dashboard, and the app itself, which says when it is opened which version it is (`/hooks/apps/u/…`). An iPhone that has not asked for the file after two minutes did not take the link, and the page says so with the usual reasons.

**Adding an iPhone**: iOS lets no page read its number, but answers a profile that asks for it (*Profile Service*), after the owner installs that in Settings. The answer goes to an address that was made for it and is good once. That address is tied to the browser that asked for it, so the page that is open, in the Home Screen's window too, goes on by itself and knows from then on which iPhone it is on. *A cookie, as the page before had one, is Safari's alone: the Home Screen's window would not have it.* A browser can also be told which iPhone it is on.

**On a computer** nothing can be installed. *Send to my iPhone* sends a notification to every browser that is on an iPhone, and pressing it opens the app's page there.

What waits for the owner and what is worth a push is worked out from the same (`dashboard/iphone.go`): a version that is new, an iPhone that is ready, 30, 14, 7, 3 and 1 days left, trouble, Apple's membership (`APPLE_MEMBERSHIP`, a variable, because Apple's API does not say when it ends).

**Release** is a run of the default branch, for what a red one left without a version.

**From a checkout** (`ci/standards_ci/desk.py`, `dashboard/desk.go`): `standards join`, `standards iphone apps|try|send|back`. The command shows that it may as it does for a machine, by a name pushed to that very repository, and the dashboard does the connector's action for it. *Whoever may push there can already do as much; so an agent needs no token.* `fromCheckout` names all of it, and nothing in it merges, releases or takes back: `back` and [sharing](#sharing-with-chosen-people) need an API token. *A checkout can be anybody's, and names its own standards: so that token goes only where this computer was told (`desk.ours`), and never into the repository that carries questions over GitHub.* It is shown anew each time, whatever machine of the same name there is. For `join` the dashboard looks for a repository made a moment ago, for whoever has shown that they may write there, and says where the App has to be let in.

### Sharing with chosen people

A person is a name, a link and a set of apps (`dashboard/people.go`, in `apps.json` beside the apps). **What is signed follows from it**: `/hooks/apps/ci` says of each app which iPhones it is for, `signing.py` makes a profile for just those (`whose`), and an app is signed again when an iPhone is missing in it. The owner's iPhones have everything; previews are signed for those alone. *One profile with every iPhone would let whoever got one app install all of them.*

**Their page** is `/get/<code>` (`guests.go`, its files in `dashboard/get/`): plain HTML, CSS and JavaScript, no build, nothing shared with the interface, because it is the one page that strangers open. It signs in nowhere. The code is 40 bits, and an address that tried twenty wrong ones in a minute gets no answer for the rest of it, right or wrong (where the proxy in front lets a caller write `X-Forwarded-For`, only the length of the code holds). It says nothing else about the dashboard. The first iPhone that answers the profile is bound to the link; that browser gets a cookie. Another browser with the same link sees whose it is and no app, until the profile says that it is the same iPhone; another iPhone waits for the owner. *A link is forwarded sooner or later.*

**How an app stands** is worked out for each app and never kept: not there, there, older than the newest, ending within 30 days, ended, not shared any more. iOS says nothing about what is installed, so an app that was fetched whole counts as installed until it says itself which version it is; "not opened yet" is what the owner sees until then.

**Which iPhone asks** (`which`). The key inside an app is the same in every copy, so it shows the app and not who has it, and what an app says of itself anybody can say. So **nothing can be fetched with it once the app is somebody's too**: *Install* in the app leads to a page, where a cookie shows more. What is guessed decides only what an app is told. The first time it is opened it is taken to be the iPhone of that model which fetched it and was not opened since; of two, the one whose page was open in the same network within the last minutes, where the other's never was. Where it can still be both, neither is assumed: it hears what both may know, and closes when neither has it any more. (Whoever says a model that is somebody else's hears of versions and what is new in them, and no more.) *A guess that was kept closed Sam's app when Mia's was stopped.* `/get/mine`, where Install leads then, learns it from Safari's cookie. The owner's own iPhones fetch from inside the app as before, if they were known before anything was shared or once the owner said yes on that page, which a link alone cannot do.

**When sharing stops**, the app's own question (`/hooks/apps/u/…`) is answered with `closed` and the owner's first name, and `Updates.closed` keeps that over a restart. Nothing can take an app from an iPhone. Of an iPhone that is off, the fingerprint of its number is kept for 400 days, longer than any signature, so that its apps can still be told. An iPhone of the owner's is never told so.

**Notifications** go to whoever put the page on their Home Screen, once for each thing, between 9 and 21 o'clock where they are.

**The train** is drawn on one canvas (`scene.js`) that asks for a frame only while something moves, and stands still for whoever asked for less motion. `/get/demo` has every state of the page (`demo.js`), and `tests/get.spec.ts` opens all of them and measures that a page at rest draws nothing.

From the command and from a chat (`sharing.go`) it is the same requests as from the page. They last, so the command needs an API token, and a chat the second switch.

### Setting it up

`standards iphone setup` (`ci/standards_ci/phones.py`) is run once, by the owner, for every app there will ever be. It asks for Apple's API key and the day the membership renews, and tries each before it keeps it. What it makes: the environment `iphone` of this repository, which only the default branch may use, with Apple's keys and the signing key. The second time it asks only for what is missing. Last it asks for the key for notifications, which may be left out ([How it reaches an iPhone app](#how-it-reaches-an-iphone-app)): that one goes on to the dashboard, and only its ID says there whether it is another. The signing key is never made anew by it: a certificate belongs to one key.

### Who believes whom

| Who | Shows | May |
|---|---|---|
| The job `app` of any repository's run | GitHub's word (OIDC): the owner's repository, by standards' `standards.yml` | Hand over an unsigned app of its own. The first one ties an app's id to its repository, by number, so a renamed one keeps it; another repository's is refused, and that run is red |
| `iphone.yml` | GitHub's word: standards itself, on `main` | Everything under `/hooks/apps/ci` |
| An iPhone that is being added | An address that is good once, for half an hour | Say its number, model and iOS |
| An app on an iPhone | The key signed into that version | Ask what is newest, and say what it is; get an address where it is rung, on an iPhone that is known |
| The server of an app | An address its app gave it, and the signature of the key the app named | Send a notification to that one app |
| iOS | A link that ends after ten minutes | Fetch one file |
| Somebody apps are shared with | The code in the link, and the cookie of the browser whose iPhone answered the profile | See and install the apps that are shared with that iPhone, take it off again, be notified |

Tests: `tests/test_iphone.py`, `tests/test_phones.py` (the setup, with somebody who mistypes), `tests/test_signing.py` (against `tests/fakes/iphone`, a stand-in for Apple with a certificate authority of its own, and a year that goes by in a test), and `tests/iphone/hello.py`: at night an empty folder becomes an app with the one command and goes through every suite and through Apple's own `codesign` on a Mac.

## The reconciler

`reconcile/reconcile.py` holds every repository of `owner` (those the App sees, or `GET /user/repos?affiliation=owner` with a token; forks and archived ones excluded, and those `repositories` leaves out) to the [standard](#a-copy-of-the-framework). It runs from `reconcile.yml`:
- when `v2` moves to a commit that changed `templates/`. The files it brings are the tag's, not main's: a `ci.yml` that names an input the tag's pipeline does not have cannot start, and GitHub reports no check at all then
- every six hours: from [the dashboard](#who-starts-what), and from GitHub's own cron as a fallback. It was hourly: about 40 calls per repository, 480 an hour for twelve, on the owner's token, which their own `gh` and their agents' `gh pr checks --watch` share; what must be at once comes by event
- on any merge touching the standard, the reconciler or the templates
- on demand, for one repository or as a dry run
- from the dashboard, for one repository: when it is created, and on each push to its default branch

Runs queue per repository (`concurrency: reconcile-<repo>`, and `reconcile-all` for whole runs). GitHub keeps only one pending run per group and drops the older one, so with a single group a burst of pushes in several repositories would lose some of their runs.

**Convergence, not scripts.** Repositories are listed with `GET /user/repos`, then each is read in full with `GET /repos/{owner}/{repo}`, because the list returns abbreviated objects without merge settings or `security_and_analysis`, and comparing against those made every run rewrite everything. Each step reads the current state, computes the difference, and writes only that. A compliant repository costs only reads. A run without `--apply` prints the same writes it would make (`(dry run) ruleset: create …`), which is how a change to the standard is reviewed before it touches anything.

| Step | Reads | Writes when different |
|---|---|---|
| `settings` | the repository | `PATCH /repos` with only the differing keys (merge methods, squash message source, delete-branch, auto-merge, `pull_request_creation_policy: collaborators_only`) |
| `people` | who can write | Reads the collaborators and the open invitations. Anybody but the owner and `[people] may_write` fails the run and is named on the dashboard (not in the public log). *It takes nobody's access away: the owner gave it.* |
| `security` | vulnerability alerts, private reporting, `security_and_analysis` | enable each that is off (secret scanning only where free: public repositories) |
| `start` | the workflows on the default branch | where there are none, one commit on it with the managed files, and a LICENSE if there is none. An empty repository gets its first commit this way. *A pull request would wait for somebody, and there is neither a check it could pass yet nor a rule that asks for one.* A branch that is protected, or other CI, leaves it to `files` |
| `ruleset` | `GET /rulesets`, then the full ruleset | create or replace `standard: default branch` (below); delete rulesets the standard names as `replaces`; delete classic branch protection |
| `secrets` | the variable `STANDARD_SECRETS` | seal each value with the repository's public key (libsodium's sealed box, `seal.py`) and `PUT` it; then record a 16-hex SHA-256 of the values in the variable. Secrets can't be read back, so the digest is how "unchanged" is known without rewriting them every hour |
| `files` | each managed file on the default branch, content and mode | one commit on branch `standard/files` through git's data API (a tree with each file's content and mode, a commit, the ref), then a pull request: "Use the shared pipeline" when the stub is among the files, else "Keep the standard's files up to date"; once the default branch matches (through that PR or another), close the PR and delete the branch. At a later run the PR is merged when its check passed and it holds nothing but managed files: what it brings was tried on every repository before the tag moved |
| `leftovers` | the branches, and the pull requests they had | delete those nobody needs: one whose pull request ended, merged or not, a day later, if it still holds what the pull request had (GitHub keeps that with the pull request, and its page brings the branch back); one no pull request has, two weeks after its last push; those of standards' own runs (`standards/run-…`) after a day, and a pull request's pictures (`standards/pictures-…`) two weeks after it ended. Never the default branch, a protected one, one an open pull request comes from or goes into, or one that `[branches] keep` names. The log says which commit each was at |
| `night` | the nightly runs of the last 30 hours, where `ci.yml` calls the pipeline; the issue of a night that failed | start one where there was none; [check what is left](#after-a-failed-night) of a failed one where standards has a newer version, or could not finish the last check |
| `audit` | the default branch's tree, `LICENSE` | open, update or close one "Repository standards" issue with a checklist of missing items (`a | b` means either; LICENSE must name the right kind and holder), and of what keeps an agent from checking everything by itself (`[audit.checkable]`: asked only of a repository with screens, as far as the names of its files tell) |

**The ruleset:**
- targets `~DEFAULT_BRANCH`, `enforcement: active`, **nobody bypasses it** (the owner included), but the dashboard's App while "Merge anyway" is on, and that in `pull_request` mode only
- rules: deletion, non-fast-forward, required linear history; a pull request with 0 required approvals (solo maintainers can merge their own PRs) and `allowed_merge_methods: ["squash"]`
- required status check `ci / required`, bound to the GitHub Actions app (`integration_id` 15368), so no other app or a commit status can spoof it; or `standards / required`, bound to the dashboard's App, while the dashboard is there to say it; and `standards / review`, bound to the same App, while [the review](#the-review) is switched on there

**Whose check it is.** The dashboard writes the variable `STANDARDS_GATE` of the standards repository, `{"app": 123456, "repos": ["alex/atlas"]}`: its App and the repositories it says [the gate](#the-gate-without-a-machine) in, with `"review": true` where [the review](#the-review) is asked for as well. `dashboard_gate()` reads it and asks the dashboard whether it is there (`GET /hooks/gate`, four times in half a minute). If so, the rule of those repositories asks for the dashboard's check, else for the job's, which needs nobody. *A dashboard that is gone would leave every pull request without the check its rule asks for, so the rule goes back by itself, at the reconciler's next run.* The standards repository always has the job's: what mends the dashboard must not need it. So has the framework itself where it stands beside a copy of the owner's (its CI calls `./.github/workflows/standards.yml`): it mends the dashboard just as well, and nobody but itself calls its workflow, so its runs are known as standards' by that line and not by who else calls them. *While they were not, its rule asked for a check that never came, and no pull request there could merge, the one that mends it included.*

**"Merge anyway"** is a switch in the dashboard's Settings, and the reconciler does what it says. *The dashboard asks for no right to change a branch rule, so nothing that goes wrong in it switches the protection off or lets in an App the owner did not install.*
1. The dashboard writes the variable `STANDARDS_MERGE_ANYWAY` of the standards repository, `{"app": 123456, "on": true}`, and starts `reconcile.yml`.
2. `merge_anyway()` reads it. What cannot be read changes nothing, and the run fails.
3. `step_ruleset` lets that App through, or nobody when it is off. GitHub answers 422 for an App that is not installed on the repository, so nobody can name a stranger's; the rule is then kept without it. *Whose App it is cannot be asked: the dashboard's is private, and `GET /apps/{slug}` answers 404 even to a token of its owner (seen 2026-12-25). A private App can be installed by its owner only.* Where the variable was never written, an App that is let through already stays. A person, or a bypass that would allow pushes, never does.
4. The checklist says which Apps the rule lets through (`apps`), and Settings shows from it how far it is.

Comparing a live ruleset with the desired one is done on a normalized form (rule types with only the parameters the standard sets), because GitHub adds defaults that would otherwise look like drift.

**The readiness gate.** Requiring `ci / required` on a repository whose CI doesn't produce it would make every PR unmergeable. `pipeline_ready()` allows the ruleset only when the default branch's `ci.yml` calls the pipeline, or when the repository has no workflows at all (the stub PR then produces the check). A third case covers the migration itself: an open pull request from a branch of the repository whose `ci.yml` calls the pipeline. That pull request produces `ci / required` but not the old CI's checks, so the old protection would keep it from ever merging; the reconciler swaps in the standard ruleset while it is open (the run says `#n brings the shared pipeline`). Pull requests from forks and the reconciler's own `standard/files` branch don't count: the reconciler opens that branch on every repository, and counting it would switch protection on repositories nobody has started migrating. Until one of these holds the repository keeps its old protection, and the run says so (`waiting: its CI is not the shared pipeline yet`).

**Which repositories** (`repositories`, `leave_out`): all but some, or some alone. The owner says so in `standards setup`, `standards settings` or the dashboard, and before that nothing is done in any. One that is left out loses its workflow file, its rule, its checklist and the copied secrets at the reconciler's next look (`setup.leave`), and what still waited to run there is cancelled. Nothing else of it is touched. The dashboard goes by the workflow file: a repository without it has no runs there, from before neither, sends no notification and holds up no machine (`leftOut`).

**Per-repository exceptions** (`[repos.<name>]`): `skip` steps, `leave` settings GitHub doesn't offer that repository (auto-merge on a private repository on the free plan), a different `files` map (the community-files repository), `audit_exempt` entries. GitHub answers `200` to a settings change its plan doesn't allow and quietly keeps the old value; `step_settings()` compares the answer with what it sent and names any such setting, since otherwise every run would send it again.

**Failure handling.** API errors are per step and per repository: one repository's 403 doesn't stop the others. Each is an `::error` annotation, and the run fails with `pipefail`: the dashboard tells the owner once for each time it breaks and once when it works again (`reconciler.go`), and GitHub mails whoever has none. Where there is no App and no `STANDARDS_TOKEN`, or no `standard.toml` (the framework itself), the run skips with a notice.

## Who starts what

A personal account has no webhook of its own that fires when a repository is created: only organizations have one, and GitHub Apps. And GitHub's own cron keeps no time: scheduled runs are delayed under load and may be dropped. (In this repository's first day not one hourly reconcile ran, and of the nightly runs in five repositories one started, 21 hours late.) The dashboard has the owner's App and is there all day, so it starts what has to be started (`dashboard/keeper.go`):

- **the reconciler, for one repository**: one that is `created`, `transferred` in or `unarchived`, one the App was just installed on, and each push to a default branch, so that the reconciler's pull request and its issue close as soon as the files land. Not for the standards repository itself, nor for `standards-line`. For several at once, for all of them. Everybody can read the runs of a public repository, so a private one is asked for by its number, and the reconciler has GitHub put stars where its name would stand (`github.hides`);
- **the reconciler, for all of them**, every six hours;
- **the nights**, at 07:31 UTC: `ci.yml` with `mode=nightly` in every repository that calls standards, has no night yet and is not left out (`skip = ["nightly"]`). What was started is written down, so a restart starts nothing twice, and a dashboard that was off makes up for it for eight hours;
- **the run that signs an iPhone app**, when a version of one is tagged;
- **the update** of a copy of the framework: it looks every ten minutes for a version, and starts it once for each (again after six hours, had it broken off).

Without a dashboard GitHub's schedule does it: `reconcile.yml` and `update.yml` have a `cron` of their own, and the reconciler starts the night of a repository that had none for 30 hours. *It was a Worker at Cloudflare with an App of its own, before the dashboard could do it: one more account, one more key and one more place to look at.*

## The workflow file and the pre-push hook

**`templates/ci.yml`** is identical in every repository, which is what lets the reconciler manage it: pull requests, pushes to `main`, tags, and *Run workflow* with a mode, which is also how the night is started. It calls the workflow at the tag `v2` with `secrets: inherit`, and grants the most any job of it may ask for, because GitHub refuses a nested job that asks for more than its caller has. A newer push replaces the run of a pull request; runs of `main` and of tags always finish.

**The tag `v2`** is moved by the `channel` job of `canary.yml`, forward only, once everything passed on a commit of `main` and two looks at the repositories that call it found nothing worse:

- **`ci/neighbours.py`**, on a pull request here too: each public one is cloned, planned and given the checks every repository gets, by the version it calls now and by the new one. What passes with the old and fails with the new holds the tag back.
- **`ci/canary.py`**, after `main` passed: their own tests, in [the canary](#the-canary).

*A tag instead of `main`: a mistake here would otherwise stop every repository the moment it is merged.*

**`templates/pre-push`** runs `standards check`. It lets a push through that only deletes, and does nothing on a machine without the command. The reconciler keeps its executable bit (`mode_of()`), which is why files are committed through git's data API.

## A copy of the framework

Everybody's repositories call a standards repository of their owner's own, `my-standards`. It holds the framework (`own.py`: the pipeline, the reconciler, the templates, what agents are told, its documents), a file `framework.json` that says of which commit and lists every file of it, and the owner's `standard.toml`. Where a file names the repository that is called, the copy names itself.

*Calling the framework's own repository would be simpler, and would leave everybody on whatever its owner merges next. In a copy, a version is tried on the repositories it is for before they use it, the settings lie beside what reads them, and nothing of an account depends on somebody else's.*

`ci/update.py` runs in the copy (`update.yml`):

1. **A change of the settings alone** takes the tag along at once: nothing in them can break a pipeline, and a switch should count from the next run on.
2. **The framework's tag has moved**: its files are fetched at that commit, and that version itself writes them over the ones that are there (`own.py --into`). What it no longer has goes, `standard.toml` stays. What Python makes of the files there (`__pycache__`) goes, too: committed, it would differ with every version, and the canary would take each one for a change of the whole pipeline.
3. **`neighbours.py` looks first.** What would break a plan does not even come in: an issue says why, and the next version is looked at anew.
4. **It is pushed to `main` as the App**, since a job's own token may not change a workflow, and [the canary](#the-canary) begins. When nothing turned red, `update.py --move` moves the tag, to exactly that commit, or to a later one where only the settings changed meanwhile.

`[updates] when = "when I say so"` stops before step 2 until somebody says so.

**The framework's own tag** moves by the same `--move`.

**The command has releases of its own**, asked for like any repository's: `standards release minor` here, or the button on the page of this repository in the dashboard. `[release]` in `tests/ci.toml` has the command that makes the file (`ci/update.py --pack`: `standards.tar.gz`, the same bytes for the same commit and version), with `install.sh` and the sums beside it. `install.sh` and `standards update` take the latest release (`releases/latest`), or one by its number, and compare it with its sums. *The pipeline goes on with every merge, because its repositories are tried before the tag moves; what lies on a person's computer changes when somebody says so, has a number to go back to, and notes that say what is new.* The first number is the one of the tag, 2, and a major of the command does not move what repositories call.

The command looks for a newer release once a day, only at a terminal and beside what was asked for (`setup.hint`), and says so in one line afterwards. *It does not update itself: there is no program that runs all the time, and one that is replaced while it waits for CI would go on with half of each version.* A command from the agent kit has no `release.json` and is the kit's to update. The release `v2` keeps its file for commands installed before there were numbers: their `update` fetches it there, and is on the releases from then on.

**The settings are two files.** `defaults.toml` is the framework's and says every key; `standard.toml` is laid over it, table by table (`standard.py`). The command on a computer finds the owner's by what the repository it is run in calls, and fetches it from there for ten minutes at a time. A checkout of the framework itself calls nobody's, and goes by `my-standards` of its owner, where there is one. `toml.py`, and `tomlPut` in the dashboard, change one line of it and leave every other as it was written, comments too.

## Setting it up

`standards setup` (`setup.py`, `talk.py`; [for its users](docs/setup.md)) makes all of this from a terminal. *A web page would need a server before there is one, and a guide to follow is a guide to get wrong.* Python's standard library is all there is, so the command signs the App's word itself (`app.py`: RS256 is one modular power) and seals secrets itself (`seal.py`: X25519, XSalsa20 and Poly1305, held to the published vectors and to libsodium).

- **The App** comes from GitHub's manifest flow: a page on `127.0.0.1` posts what the App is to be, GitHub sends the browser back with a code that is good once, and the code becomes the App and its key. Its installation asks who the owner is as well (`request_oauth_on_install`), and that word makes the one thing an App cannot, a repository in a personal account. It is used once and not kept. An App's webhook can be pointed elsewhere later but not switched on, so until there is a dashboard its events go to an address of GitHub's own that wants none.
- **Nothing is cloned.** The copy is one commit over git's data API, from the files the command came with.
- **The first reconcile runs here**, for the repositories that were chosen, so that whoever sits there sees it happen.
- **It goes on where it was cut off** because each step looks first: the App by its installation, the repository by `framework.json`, the secrets by their names, each repository by what it calls.
- **A dashboard that is there takes the App from the terminal** (`dashboard/give.go`): the terminal asks with a secret word, the owner says yes on a page they are signed in to, and only who knows the word can then bring the App, once, within a quarter of an hour. An App of another account is refused.
- **What can be undone has a number.** A setting goes back by its difference, so what was changed later stays.

**One App for everything** may do much: branch rules, secrets, workflows. Each part asks for a token with only its own rights. The dashboard's (`less`, `github.go`) has neither `administration` nor `secrets`.

## The canary

Before `v2` moves, the repositories that call it run their own tests with the new version. Every repository, private ones too, that has something to run gets a branch `standards/run-canary-…` with a `ci.yml` that calls the commit, and GitHub runs there what a push to its `main` would run (`mode: canary`: no release, no issue, no history). *The repository's own run, rather than one here with its code: it has its own secrets, services and artifacts there, and no code of a repository meets this repository's token.*

**What it would have run** for each merge since a day is said by the workflow *Replay* (`canary.py --replay`), which starts nothing. A change of what a trial leaves out is judged by it: beside the failures real trials found, it shows whether one would have been missed.

**A run GitHub never starts** within 20 minutes is asked for twice more before it counts against the version. *On 31 December 2026 GitHub lost one push of a trial, and a version with nothing wrong was held back from every repository for hours.*

**One runs, one waits** (`canary.yml`, `concurrency: canary`). The job `canary` of this repository's CI starts a trial for each commit of `main` that passed, and once more at night. GitHub lets the one that runs finish, keeps one waiting, and puts a newer one in its place. When the waiting one begins it asks for the newest commit of `main` that passed here (`newest`), so it has every merge since `v2` in it. Its `channel` job moves the tag to exactly the commit it tried. *A trial that runs is never ended for a newer version, so however often something is merged, the tag moves as often as a trial takes. (A rule before this one ended it when it was not half through; on a busy day trials were thrown away for hours.) `main`'s own run does not wait for it, and so neither does the next merge's.* *At night too: what held a version back may have been mended where it was, and nothing was merged here since.*

**What it runs** is worked out from everything that changed between `v2` and the commit (`ci/affects.py`), and from what each suite really used:

- While a job runs, each function of standards that is called is told of once (`uses.py`, Python's `sys.monitoring`; it costs nothing that can be measured), also in another program of standards that it starts. The names go into [the record](#the-run-record) with the version of standards, for each job, and apart for the plan and the report. So whatever a suite uses is known by itself: its runner, its services, its cache, its way to split. No repository says anything, and neither does a list here.
- Two versions are compared function by function, without their words of explanation. A changed constant is a change of the functions that name it.
- A changed function that a suite runs each time is felt by the suites that run it. One that ran only now and then, or never (a second try after a failure), is also felt by whoever could have called it, up to the first function on the way that a suite runs each time.
- **Everything runs** when what changed is part of every job: what every suite uses, the workflow's jobs that run suites, `action.yml`, what a module does as it is loaded.
- **One suite of each repository runs**, its shortest, when what changed is what a run does once: the plan, the report, the rest of the workflow. *Any suite has a run go through both, and a second one shows nothing more. Beside it go the suites the new version plans in another way than the one before: every repository is planned by both.*
- **Nothing runs** for what no run can show: a function that ran in none and that nothing which ran leads to, and what is behind a command (`COMMANDS` and `STAGES` in `ci/standards.py`) no run was given: what people start, the jobs of a release, a machine somebody has. *A trial of everything would not run it either.* A new file is felt by whoever leads to it, and a program of its own (`ci/gateway.py`) by whoever names its file. What is put into virtual machines (`ci/machine/`) is felt by the suites that have some.
- A suite whose use no record shows runs. One that was not seen with the version `v2` names is also compared with the version it was last seen with. The records are those of the last 12 runs of each repository's `main` and of its trials.
- Where everything runs, a suite that is split runs **one part**, another one for each version. Where only some suites do, they run whole. *A change of the core shows in any part; a change of one runner may not. Two suites were 60% of all minutes.*

Every repository is planned each time, also one of which nothing runs; one that cannot be planned runs whole. What runs, what is left out, and why, is in the summary of the canary's run.

**How it runs.** The repository whose `main` takes longest begins first. Three run at a time, and each minute one more while no job of a trial waits for a machine. None is begun while a job of anybody else's waits for one, in any of the repositories, until the trial has waited an hour for them in all; from then on it goes on as if there were none. A trial's run and a night's have eight machines at most. *The machines are the account's, and nobody waits for a trial: one pull request of 14 minutes took three and a half hours behind trials and nights. But on a busy day there is always somebody: when each repository was given up to an hour again, two trials after each other ran into their limit with nothing found, and a version that was good stood still for a day.*

**What it finds.** What fails there and not on its `main` is run once more, only the suites it is in, and what fails again holds the tag back. *A test that fails now and then, or a script, which a job does not try again by itself, would otherwise keep every repository at the old version.* What fails on its `main` is what failed in the newest run that had the suite, on the commit that was tried or since, a night's run too. *A merge whose pull request proved everything has nothing left to run, so a suite can be red while every merge is green, and it would hold the tag for something the version it calls does just as well.* That is said in one issue here: what failed, every merge that was tried, and which of them it may be, by the same comparison for each merge alone. It closes when a version passes, and `main` stays green. *Nothing of this repository failed, and a red `main` that means something else is one nobody looks at.* A repository whose `main` was not green in any of its last 20 runs is not compared: one that is only being set up would keep a new version from all the others. That holds where GitHub starts no run there at all, too. Private repositories are not named in the log, the summary or the issue, which are public.

## Whose night it was

A trial leaves suites out, so one day it leaves out the wrong one. The nights are the net under that: they run everything, on the `v2` of that night. When one fails that would have passed with the version before, that is standards' own, and `ci/blame.py` finds it (`nights.yml`, a few times in the hours after the nights began).

**How it is told apart**, for each repository with an open night:

1. The last night that was green ran another version of standards. (GitHub keeps with each run which commit of a called workflow it used.) If it was the same version, or none was green, nothing is to be told apart.
2. What failed runs once more, on the commit where it failed, with the version of the green night. What fails there too is the repository's.
3. What passed runs once more with the version of the failed night. What passes this time only fails now and then. What fails again is standards'.

*Comparing two runs of the same commit is the one proof that needs no opinion: a rule that looked at which suites "should" be touched would be the same one that made the mistake.* What does more at night than on request (the secret scan, fuzzing) is left out, since a pass would say nothing. The runs are those of a trial: a branch for an hour, `standards/run-canary-…-night`, and nobody who waits for a machine waits for them.

**What it says.** One issue here has every such suite: the tests, the versions `v2` moved through since the green night with what each brought, and which of them left the suite out in its trial, or that no trial runs it at all. `canary.yml` writes the status `standards / v2` on each commit the tag moves to, so its way is known. In the repository's own night issue the suite is marked as standards' (`ours` in the line only programs read), and there it no longer counts as that repository's failure: [the dashboard](#the-dashboard) shows it so. It is looked at once for each night and version.

**How it ends.** The mended version passes its trial, the tag moves, and the reconciler has the night [checked again](#after-a-failed-night) with it. When that passes the night's issue closes, and at its next round so does the one here. Until then `v2` can go back as always, by moving the tag or on the dashboard.

## The agent kit

What a coding agent has to know to work in a repository of the standard comes from here, as an **agent kit**: [`agent-kit.toml`](agent-kit.toml) names the rules (`agents/RULES.md`), the skills (`agents/skills/`), the command (`agents/bin/standards`) and the hooks. A loader such as devbox fetches the repository, keeps it whole, adds the rules to the agent's instructions, offers the skills, puts the command on the `PATH` and registers the hooks. The format, and what a kit may not do (run code at install, set git config), is [`docs/agent-kit.md`](docs/agent-kit.md). `standards agents setup` (`agents.py`) does the same for a machine without a loader, with marked blocks it can find again. *The kit lives here rather than in each person's dotfiles because it describes this repository: a change to the pipeline changes the rules in the same pull request.*

A computer without a loader gets the command from [`install.sh`](install.sh): the latest release of the command, and a link to the same `agents/bin/standards`. The script is read from `main`, so it only depends on what a release is called and on where the command lies; and it replaces nothing it did not make, because on a devbox that link is the kit's.

- **The rules** are the loop: read, write the test, use what was built and photograph it, `standards check --cover`, a review by [fresh agents](#the-review), push, `standards wait`. The agent does all the checking; a person judges the design from the pictures and is asked only for decisions.
- **`write-tests`** says which tests a change needs, how to prove that a test works, and how to declare what it needs.
- **`standards-repository`** makes a repository and has standards take it in, and has any repository ship an iPhone app or a package: two parts that need nothing of each other. *A new repository does not join by itself: whoever makes one says so, because some are nobody's business.*
- **`repo-standards`** audits a repository and brings it to the standard. Its links are relative, so an agent reads the standard of the kit it loaded, and it names no account: owner and license holder come from `standard.toml`.
- **The hook** `agents/hooks/tests-stay-in-ci.py` runs before a shell command of Claude Code and Codex (`PreToolUse`) and of OpenCode (a plugin on `tool.execute.before`, since it has no hooks). It splits the command as a shell would (quotes, here-documents, redirections, `&&`, `bash -c`, wrappers such as `timeout`) and refuses one that runs a whole suite: `cargo test` without `--exact`, `go test` without `-run`, `pytest` without `::` or `-k`, a script a suite of the repository's `tests/ci.toml` runs. `OWNER_ASKED=1` in front lets a command through. Exit 2 refuses, with the form that runs one test. *Anything it cannot parse it lets through: it is a guard against a habit, not a sandbox.*

- **The start lines**: `standards hello` runs at the start of a session of Claude Code and Codex (`SessionStart`) and of OpenCode (the plugin, for `session.created`), and says what the repository tests, which of the dashboard's pages to link to instead of GitHub's, and how the branch's pull request stands. The dashboard's address is the configured one (`standard.toml`, `[dashboard]`), never written in the kit, and the line is there only when the dashboard answers within two seconds. *A link to a dashboard that is away leads nowhere; GitHub's always works.* Which pages have one is `page` in `dashboard/links.go`; `tests/test_agents.py` holds the two together. It says nothing outside a repository of the standard. `tests/agents/start.py` starts the three programs themselves, with a stand-in for their model, and looks at what the model was sent; it runs at night with their newest versions, because each may change how it is told.

`tests/test_agent_kit.py` keeps the kit honest: every link leads to a file and heading here, every key of `tests/ci.toml` it writes exists, and nothing in it names the owner.

## The dashboard

`dashboard/` (setting it up: [docs/dashboard.md](docs/dashboard.md)). One Go program with its interface inside, one data directory, one owner.

**It decides nothing.** GitHub holds the pull requests and runs, and standards' records (the `standards-record` artifact of each run) say what failed and whose it was. The dashboard reads both and presses GitHub's own buttons. Take it away and CI works the same, which is why agents never read it.

| File | What |
|---|---|
| `state.go` | The watcher: what is read of GitHub, and when ([How it stays current](#how-it-stays-current)). Holds all of it in memory and in `cache.json`, so a restart shows what was known |
| `events.go` | What a webhook said and what was done here, put into the state at once, and which of two answers is the newer |
| `queue.go` | What is to be read again: each thing once, by six readers |
| `github.go` | The GitHub client: App tokens, conditional requests (an unchanged answer costs no quota), artifacts, webhook signatures, the manifest that makes the App |
| `api.go`, `actions.go` | What the page asks for, and what it can do. Every action is written into `audit.jsonl` with who asked and how it ended |
| `proof.go` | What a token may do with the passcode beside it |
| `links.go` | Which of GitHub's addresses the dashboard has a page for: links in descriptions and comments, and `#7` in a title, lead there |
| `progress.go` | What the jobs of a run that goes on have done so far, steps and tests ([Live results](#live-results)): in memory, for the last 60 runs, and checked against GitHub's keys |
| `numbers.go` | Tests and metrics, worked out from the records. An index of every test's runs is kept in memory and follows the records, so a search over many thousands of tests is one pass over names, and a page of them is all that leaves |
| `notify.go` | What is told, and when: five kinds, each at once, collected or never, with quiet hours. What was said and what waits is on the disk, so a restart loses none and two copies on one directory (a new version while the old one still runs) say a thing once |
| `push.go` | Web Push ([below](#how-it-reaches-a-phone)): which devices ring, and each notification encrypted for each of them |
| `relay.go`, `apple.go` | How the servers of the owner's iPhone apps ring them while they are closed: the addresses they use, and Apple's push service behind them ([below](#how-it-reaches-an-iphone-app)) |
| `ringapps.go` | The dashboard's own iPhone app, which is reached that way, and the runs that stand on its lock screen |
| `reconciler.go` | Whether the reconciler works: told by its webhook, and looked at every now and then where none came |
| `names.go`, `hub.go` | What changed, by name, and one stream (`/api/v1/live`) for each open page or app. It carries names ("this pull request changed"), not data: whoever listens reads again what it shows. A run that goes on is looked at while somebody listens (`follow`): what a job wrote down, or a webhook that was lost, is said by no webhook |
| `describe.go`, `openapi.json` | Every route is made with the type it answers (`serve`), and the description of the API is read from those types; a test holds the committed file to it |
| `access.go`, `passkey.go`, `passkeys.go` | Who may come in ([below](#who-may-come-in)) |
| `agents.go`, `mcp.go`, `mcp_pages.go`, `mcp_deeds.go` | Connected agents: how one gets in, the protocol, what a link says, what can be done with it ([below](#connected-agents)) |
| `desk.go` | What the command has done from a checkout ([Onto an iPhone](#onto-an-iphone)) |
| `notices.go` | What is worth telling the owner, kept for other programs |
| `shelf.go` | The owner's iPhone apps, their files and the iPhones, and everything that fetches or brings one ([Onto an iPhone](#onto-an-iphone)) |
| `iphone.go` | What of them the page shows, what waits for the owner, what is pressed, and a pull request's pictures |
| `people.go`, `guests.go`, `sharing.go`, `get/` | Whom apps are shared with, their page, and the same in words for the command and for chats ([Sharing](#sharing-with-chosen-people)) |
| `store.go`, `auth.go` | Files in `DATA_DIR`, each written whole and moved into place; the passcode's hash (PBKDF2) and which site a request came from |
| `web/` | The interface: Preact, no router or chart library, 76 KB gzip and its typeface; what colours a change is apart, and fetched with the first change that is opened |
| `fakegithub/` | The invented GitHub of the tests |

**What the interface keeps to.**

- *One card.* Everything in a list is an `Entry`: on a wide screen what it is, how it stands and what can be done, each in the same column on every page; on a phone the same from the top, with a button as wide as the card. A pull request that cannot merge has its button too, greyed.
- *Nothing is off centre.* The typeface's own measures put capitals above the middle of their line, so `style.css` overrides them (`ascent-override`); a test measures every button, tab and lamp on every page, and where the font puts a letter in its line.
- *A change is coloured beside the page* (`web/src/colour/`). [highlight.js](https://highlightjs.org) runs in a worker, with each language's grammar a file of its own, fetched when a change has such a file. A piece of a patch is read when its lines come near the screen, what went and what came each as the file they were, and where it begins inside a comment, a docstring or a script, that is put before it. The page is given kinds and texts, never HTML, and six colours that can be read on the green and on the red. What takes too long, is not known, or cannot be fetched stays plain. *GitHub's API has the patch without colours; doing it in the program would need a library there.*
- *Dependabot's patch updates merge by themselves, and its minor ones* (`patches.go`), each where Settings says so, once their check passed. *Not with GitHub's auto-merge: a private repository on the Free plan has none, and no rule either that would make a merge wait.* A pull request is one when every commit in it is Dependabot's, signed by GitHub, and everything each updates may merge by itself; so a group counts too, one larger update in it holds all of it (a repository gives patches a group of their own), and one that somebody pushed to does not count. How far an update goes is what Dependabot writes below the commit (`semver-patch`). *For what is used only through something else (`dependency-type: indirect`) Dependabot writes no kind*, so the two versions in the commit's first line say it (in a group, those in each member's `Updates` line; never the sentence that holds an address, which the package itself may have chosen), and what they cannot say (a digest, a version before its release) waits. *A minor version below 1.0 waits with both switches on*: cargo and npm take it for one that breaks. The others, and one that fails, stay open like any other. Those that became ready while the dashboard was away, or before a switch was on, are merged at its next round. The owner is told of each that merged, as a kind of its own that is collected unless he says otherwise.
- *A link to something that is here leads here* (`links.go`): a pull request, a run (a job is on its run's page, unless the run was started again) or a repository, in a description, a comment, a review or standards' report. The program does it and not the page, for only it knows what it has: a run that is too old, an issue, a commit, one comment or a line of a log stays GitHub's. The address is the whole one, `ADDRESS` and the path, so an app gets the same and can open its own screen for it. Such a link opens in the same tab, the others in a new one. *What is on GitHub is never changed: agents read it there, and it would tell everybody the dashboard's address.*
- *Large things cost what is seen of them.* A change is asked for when its tab opens, and only the lines near the screen are on the page (`diff.tsx`); a test opens one of 100,000 lines. Lists come a page at a time.
- *A description is GitHub's own HTML* (asked for as such, so links, images and task lists are as on GitHub), cleaned once more in the browser; its images are signed by GitHub for minutes, so that answer is used again for two at most.
- *Nothing is ever blank.* Where something would be and is not, the page says what that means and what makes it come (`Empty` in `ui.tsx`): a run that waits for the one before it, that was dropped for a newer one, a chart with no runs in its time. A test empties every answer of the server and looks for boxes and headings with nothing in them.
- *What is pressed answers at once.* A button says that it is at work from the press on (`Act`, `Press`), what it reads has its shape meanwhile, and a list that is asked something else shows that it is looking (`Asking`).
- *A page from before a deployment says so.* The program puts its version into the page and says it first on every stream; a page that hears another one offers to load again (`useNewer`), which fetches the new files first and then changes to them (`renew` in `worker.ts`). It never does so by itself: somebody may be writing.
- *A phone's pages move as an app's do* (`router.tsx`, `motion.ts`). Into a run or a pull request the page slides in from the right, back it slides away, and between the places of the bar it changes softly, with the browser's view transitions; a question is a sheet that rises from below and can be pulled down. The browser keeps each page's place, its filters and tabs are in its address, and *back* goes where the page was opened from. An animation of the style sheet is written out with its name: a shorthand without one is `none` to the minifier. WebKit does not always paint the bar's new picture before a transition ends, so the old one stays under it, and the bar says where one goes before the page moves. With less motion wanted, nothing moves at all.
- *Nothing moves by itself.* A state is a still dot and a word, a chosen row has a darker ground and no stripe, and what changed fades in once. What does move is moved by `transform` and `opacity` alone, which costs a phone nothing; the drawing of a running run is painted eight times a second, not sixty. *A pulsing lamp said no more than the word beside it, and kept every open page painting.*
- *What is as it should be is a sentence; only what is not is a list.* A machine, the Mac and a repository say in one line how they stand. A box is for things one can open or press.
- *What is read has a shape meanwhile* (`loading.tsx`). Every page waits in its own layout, made of the page's own classes, so what comes stands where its place was held (a test compares the two); a train goes over it and its light across. The train and the light are all that moves, two elements that are painted once; the shapes stand still but for the metrics page's charts, and it melts into what arrives (the next point). Nothing inside a drawing moves while a page waits: *it runs while the browser is busiest, and a part that moves in a drawing has the whole drawing painted again for every frame* (a test looks at every animation that runs). It is there with the page, also while that slides in. All of it moves by `transform` and `opacity`, and stands still for who asks for less motion. The first reading of GitHub takes minutes, so it has a screen of its own that says which repository it is at: the server tells of each one it has read (`first` in the answer to `home`), and of no later round.
- *No moment is empty, and nothing beside a part moves when that part changes* (`melts` in `motion.ts`). A part that gives its place to another (a shape to what was read, a tab to the next) is taken out of the page into a layer of its own, where it goes in a quarter of a second while the next is drawn under it. It is the part itself and no copy, since a long diff has tens of thousands of elements; what moves in it goes on from where it was. What comes is animated by the script and by no rule of the style sheet: *a rule that is switched off lets the element's own animation begin again, and a text would dim a second after it had come.* A tab that is shorter than the last keeps the room for where one has scrolled to, until one scrolls up (`stays`). The first lines of a diff wait for their colours, for 0.4 s at most. A part that may not be there at all is not announced, and comes softly (`Late`). `smooth.spec.ts` looks at every frame, in Chromium and WebKit: something is always to be seen, a title comes once and stays, and what is over the tabs does not move by a pixel.
- *A switch turns once, at the press, into the colour it will have.* That the server is being told shows after half a second, and a button's words change only where the answer takes longer than 0.2 s, then for 0.45 s at least (`useSaid`): most answers are there sooner, and a word nobody can read is a flicker. What a switch or a tick brings with it makes its room in one movement (`Room`).
- *What moves is moved by the graphics card alone* wherever that looks the same: the line under the tabs is one pixel drawn out, the light of a changed row is painted once and fades, a counting number is fenced in (`contain`). The bars of a run that goes on move only while that is more than half a pixel a second: *for a longer run it was a layout for every frame, as long as somebody looked, for what nobody sees.*
- *What was asked for once keeps its place when it is asked for anew.* A list, and the metrics, keep what they have until the answer to the next question is there. The metrics' table and cards then stay the same elements: only the drawings in them change, the old one going while the new one draws itself (`charts.tsx`, `About`), numbers count from what they were, and what gets higher or lower goes there in one movement (`useGlides`). What is off the screen waits for its reader again, so that ten charts are not drawn at once. What stands beside a page's title is placed by the width of the screen and never by words that change. *Taken down for each change, the page would show the shape for waiting for a moment, half as high, and then everything from the start, the title with it.*
- *Charts draw themselves once*, when they come on the screen, and not at all for who asks for less motion: lamps light along their line, runs fall into place, bars grow, lines are drawn. The marks there are hundreds of are played on one canvas over the drawing (`cast.ts`), which reads their places and colours from the drawing and goes when they have arrived: *as animations of the drawing's own parts, 640 runs kept a slow computer busy for longer than they moved.* A chart is drawn when the reader comes near it. A day or week with nothing is bridged by a faint line, never drawn as zero. The time shown is the shortest of 7 days, 30 days and 12 weeks that has a good part of the runs, by the day where it is short, and a chart begins where its measure does: *twelve weeks for everything pressed a repository's first busy week into the last centimetre.* The few runs that took far longer than the rest stand on the top edge as open rings, and the card says so. The same numbers are there as a table.
- *The passcode is digits*, tapped on a keypad, so signing in takes one thumb, and the last one sends it: there is no button for that anywhere. The page knows how many there are from `GET session`. *A stranger may know that too: with a wait after five wrong ones, the length is no help.*
- *What cannot be undone asks*, in a sheet with a red button that has the action's own verb, and *Stay*. A merge, a release and "Merge anyway" keep the checks they have beside it.

#### Other programs

The page and an app have the same API, `/api/v1`, and it may be open to the internet while everything else has a sign-in in front of it. So:

- *Everything is under `/api/v1`, signing in too*, and each route says who may: anyone, the owner's browser or a token, or the browser alone (`door` in `describe.go`). *Nothing the API needs may lie anywhere else, or it would not be there where only `/api` is open.* A test asks every route as a stranger and with a token.
- *A token is made by the owner and typed into the app*, beside the address: two things an app asks for, and nothing of what stands in front of the dashboard. What a token may not do is a 403 and not a 401, which an app takes for its token's end.
- *What a token may not do alone, it may with the passcode in that very request* (`proof.go`; `proof` in `about`): who comes in, the iPhones, the Mac's settings. *A token may lie in a script, and an iPhone app has to do all that the page does; a session that a passcode opens would be a second thing to steal.* The door takes the proof out of the body before the route reads it. It looks at the token first, again when the body is there and the try has its turn, and after it: *a request that is held open, or waits, would else outlive its token.* Tries are looked at one after another, under one lock for the page's and the apps', in which the passcode there is is read: *many at once would all have been checked before the first was counted.* What only makes sense in a browser stays `browser_only`. `proof_test.go` has both lists, and a new route behind the door `pages` fails it until it is in one. An agent is refused before any of it.
- *The description cannot be wrong*: a handler's type is what `openapi.json` says it answers. Lists of words are open in it, because they grow.
- *Notices are kept whatever the rules in Settings say* (`notices.go`): an app that rings by itself has rules of its own. They are added to a file, line by line, because two containers share the directory during a deployment.
- *An answer nothing changed in is the same to the byte*, so its `ETag` holds; times that only say "now" are to the minute.
- *A merge can name the commit that was shown.* Between a push on a phone and the thumb on it there may be another commit.

#### Connected agents

The dashboard is an MCP server at `/mcp` ([docs/connector.md](docs/connector.md)), so that a chat app opens the owner's links and acts on them. It is a client of the API like the others:

- **Every tool goes through the API itself** (`itself`, `puts` in `mcp.go`), as requests inside the program, with the agent as whoever asks. *So a rule holds for the page, an app and an agent, or for none of them, and the log says which agent it was.*
- **Six tools, whatever there is to do.** A tool for each action would be sixty, all read by the model in every conversation. `standards_open` says what can be done with that very link now, and `deeds` (`mcp_deeds.go`) is the one table of it: a name, on which links, whether it lasts, and which request it is. `agents_test.go` holds each against the API.
- **What lasts has a tool of its own**, because chat apps ask before a tool, not before what it is given. The owner's switches are looked at again when it is used: an app that did not notice cannot get past them.
- **What only a browser may do, no agent may** (the door `pages`), with a passcode either, and what GitHub's and other services' keys are for is in no list.
- **Getting in is OAuth 2.1 with PKCE**, as claude.ai does it: a program registers itself or names a document that describes it, the owner says yes on a page of the dashboard that names the program and where the answer goes, and the program gets a word that is good for an hour and one that brings the next. Of both only the hash is kept (`agents.json`). A code that comes twice ends what it gave, and so does an old word after its two minutes' grace. Within them it brings the same next one again, however often an answer was lost. Anybody may register, so when there are too many, the oldest that was never let in goes, after ten minutes at the earliest: its owner may be reading the page that asks. *A program can call itself anything, so the page shows the address the answer goes to, which it cannot make up.* An API token opens `/mcp` too, for programs that have no page to open.
- **A wait is 50 seconds at the most** (`standards_wait`) and says what it waits for: *a chat app gives a tool a minute or less, and a silent one looks broken.*
- **The rules, skills and documents** an agent reads come from the owner's standards at the commit the repositories call, so a chat without a checkout works by the same ones.

#### Who may come in

`access.json` (`access.go`) has the browsers that are signed in, the tokens and the passkeys, each secret only as its hash, and how often somebody guessed. *It is a file of its own because it is written all day long (when a device was last seen), and `settings.json` has the App's key in it.*

- **Wrong passcodes** count together, whoever sends them, on the disk: five are free, then 30 seconds, doubling to an hour. *The page's API is open to the internet, so an address says nothing, and a count for each would be none.* So a stranger can hold the passcode up for an hour, but never a passkey, a device that is signed in or a token. What cannot be read is a 503 and never a 401, which an app takes for the end of its token. Of two changes of the passcode at once the second is held to what the first one made.
- **From before**: sessions of `settings.json` are taken over as they come, with nobody signed out. A code that is no passcode of 6 to 12 digits lets its owner in once more (`Choose`), and the page then asks for one; as long as nobody knows the length, the keypad sends after a short pause or with Enter, and has letters.
- **`RESET_PASSCODE`** is obeyed once and remembered while it stays set, because a container restarts with the same environment.
- **Passkeys** (`passkey.go`) are WebAuthn with the standard library: the challenge is used once and within five minutes, the origin and the address are compared, the owner has to have been verified, and the counter may not go back. The CBOR reader takes only what authenticators write, and is fuzzed.
- **The lock of a device** (`web/src/lock.ts`) is the page's own and no protection of the server: it has to open with no signal, so the browser keeps a salt and what 600,000 rounds of PBKDF2 make of the passcode. One changed elsewhere is asked of the server.
- **Who was signed out hears it at once**: its stream ends, and the page asks who it is.

#### How it stays current

What is on a page has four sources, each a net under the one before:

1. **What was pressed here.** Once GitHub has accepted an action, the state is changed as the action changes it (`after`, `afterRun`), the button's request is answered, and every open page is told. GitHub is read again behind that. A merge alone reads its pull request first, because the App may pass the ruleset and so GitHub's own refusal is not enough; the other actions go by what is known, and GitHub refuses what is no longer so. A button says what it is doing until then ("Merging…"), never that it is done.
2. **What a webhook carries.** GitHub sends the thing that changed, so it goes into the state as it is (`take`), without a request. Only what no webhook has is asked for: whether a pull request can merge now, and a run's record. A run that failed is not shown as failed until its record is read, which says whether it was the change's failure or standards' own. The jobs of a run that ended more than five minutes ago are asked for once (`jobsOnce`): nothing changes in them, and GitHub takes six seconds for a run that was started again twenty times.
3. **A look**: two questions for each repository (its runs, its open pull requests), then the pull requests that changed or are not settled. Every 7 seconds while a page is open and no webhook arrived for ten minutes, every 20 with webhooks, every minute with nobody there. *GitHub answers "not changed" at no cost to the hourly limit, so this costs next to nothing;* below half of the limit it looks once a minute, and below a fifth every five minutes, so that what is pressed still goes through.
4. **A full round** every five minutes, four repositories at a time: also their files, releases and issues, and what became of the last webhooks.

**The merged and closed pull requests are kept too** (`Watcher.past`), only with what a list shows: all of a repository's once, and from then on as far back as something changed, with every full round and whenever an open one is gone. *GitHub lists them by their last change, so one that somebody wrote under months later would come first; ours are in the order they ended in.*

*With one reader for all four an event would wait behind a full round, which takes a minute or two.* So nothing waits for another: six readers take from the queue, what is read in the background has at most 12 requests under way, and what a page or a button asks is not among those.

**The newer answer wins.** An answer that was asked for before something changed is late: it is dropped, and the thing is read once more (`late`). Webhooks come out of order, so a pull request goes by its `updated_at`, a check by its number, and a run by its attempt; an attempt that has ended does not go on. GitHub's own copies are behind for some seconds after a change, so for 15 seconds a pull request that was merged here is not open again, and for a minute a run that was asked to go again is not at its old attempt.

**Whether it can merge** GitHub works out only when asked, anew after each push to the base, and says `unknown` meanwhile. The page says "GitHub is checking", and it is asked again after 1, 2, 4… seconds, six times.

**The page** reads again at the first event, and takes what comes while it reads together afterwards. It reads everything again when it is looked at after a while, and connects anew when it heard nothing for 45 seconds (the server says something every 20), because a phone that slept does not notice that its connection is dead. While a run goes on its page also asks every ten seconds.

**A run that was started again** is timed from its last attempt, and its line shows only what that attempt ran. GitHub lists the jobs that had passed once more, with their old times and a new `created_at`, which is after they ended: by that they are told apart, and named in a sentence below the line.

**When webhooks do not arrive** the dashboard knows from GitHub, which keeps what each was answered (`GET /app/hook/deliveries`). Home and Settings then say why: a sign-in in front of `/hooks`, another secret, an address that cannot be reached, an event the App does not hear of.

**A run held up by standards is not red.** Its record says `pending`; the pull request then reads "Held up by standards", and "Merge anyway" merges it through the App's bypass of the ruleset, which reaches pull requests only and never a push. The dashboard refuses it when any job of the change itself failed.

The switch is `PUT /api/v1/settings/merge-anyway` (`anyway.go`; [the ruleset](#the-reconciler) says what becomes of it). The dashboard keeps for which App it was last said, and says it again once it has another. It does not compare it with the variable all the time, or two dashboards would never agree. One whose App the rules let through already, from before there was a switch, finds it on.

**One suite on a branch** is `ci.yml` started with `suite`, as `standards run --on ci` does, on the default branch or one with an open pull request. Such a run (`mode: one`) says nothing of the others, so it is in no metric and changes no repository's state. The runs of a version that is tried (`standards/run-canary-…`) are not shown at all.

**What the standard asks of a repository** is on its page from the variable `STANDARD_CHECKLIST`, which the reconciler writes when what it found changes.

**One release at a time.** *Release* starts `ci.yml` with `mode: release`. GitHub takes any number of those and makes them one after the other, so a second press would release the same commits again under the next number. The dashboard therefore reads the repository's runs first and refuses (409, and a grey button) while one makes a release: a run that was asked for, a tag's, or, where every merge is a release (`when = "merge"`), `main`'s. Until GitHub shows the run, its own note that one was asked for counts, for two minutes at most.

**The App outlives the data directory.** Its key does not, and GitHub shows a key once. `POST /api/v1/github` takes the App's number and a new key: the App must be one that may write contents, issues and pull requests, since its webhook is then pointed at this dashboard with a new secret (`PATCH /app/hook/config`), which must not happen to the webhook Worker's App. `GITHUB_APP_ID` and `GITHUB_APP_KEY` do the same at the start of a dashboard that has no App.

**Quarantine by hand** is the repository variable `STANDARDS_QUARANTINE` (`{"add": [...], "release": [...], "at": {"suite::test": "when it was let out"}}`), which the dashboard writes and every run reads next to the history (`ci/standards_ci/history.py`). The page shows it at once, and goes by the runs' records again from the first run that began after it. A test a repository marks `never-quarantine` decides whatever the variable says.

**A sign-in is told** (`enter` in `access.go`). Whoever signs in with a browser that was not in already, by the passcode or a passkey, is told to every device that rings, as `needs`, so it comes at once unless the owner has it otherwise: `system` would collect it for 15 minutes. It goes out after the browser was kept, in the background: no push service holds up the answer, and one that cannot be told lets the owner in all the same. The first browser of all is not told, since there is nobody to tell. It is known by the browser's ID; what is in its cookie is in no notice. *It needs no doing, so the number on the app's icon stays.*

**A notification looks like what it says** (`notify.go`). The title begins with a sign, ✅, ⚠️ or ❌, by the notice's `mood`; good news makes no sound where the system lets one choose, and a red `main` rings. The text names the first tests that failed. Several in one look like the worst of them and have a line each. A run whose lost job passed on another machine is green, though GitHub calls it failed (`onlyLost`). `main` that is green again and a release that is out are told too, since they end what an earlier one began: each notice says what it is about (`thing`), and a later one about the same thing takes the earlier one's place on the phone.

#### Opening, and what goes wrong

- **The icon is made from two drawings** (`web/icon/icon-day.svg` and `icon-night.svg`, by `node icon/make.mjs` in `dashboard/web`), as [Apps for one person](docs/one-person-apps.md#the-icon) has it. The files are in `web/public/icons/`, and are the only ones of the interface, with the manifests, whose name does not change with their content: they are answered with `private, no-cache`. *Without `no-cache` Cloudflare keeps a picture for two hours, without `private` it tells the browser to for four, and a new service worker would have put the old one into its new cache.* The film draws the night drawing itself, part by part, so a change to the drawing is one to `opening.ts`.
- **The app opens with a film of its own** (`web/src/opening.ts`), 2.7 seconds drawn on a canvas from the time alone, so any moment can be drawn by itself. Only when it is started: from the Home Screen, or at its first page in a new tab. Less motion has none, and a tap or a key ends it. The page is made behind it and waits for nothing. Whether it plays is decided by `public/first.js`, before the app is there: the first frame is the film's own ground, and never the page's. No finger zooms the interface, and a phone on its side is asked to be turned (`tests/upright.spec.ts`).
- **Chrome** (161, as Playwright 1.66 has it) forgets a notification when `getNotifications()` is asked in the moment one is being shown: it is on the screen and not in the list (12 of 160). Nobody loses one by it; a test asks only after the worker's `showNotification()` is done. A view transition keeps the old page until it has its picture, so on a phone what is pressed right after a link still goes to the page before.
- **What an iPhone does by itself** (iOS 27.2, from the Home Screen, in the Simulator): it gives an app its height a moment after the app began, so a `resize` is no reason to end anything; it blurs the 35 pixels below its clock, so a page begins 36 under it; the veil there has the colour of the body's ground, unless something with a colour is fixed at the top of the screen: then it has that one's, and keeps it when that has gone, also from light to dark. So nothing that dims the page is fixed, and the body's ground is dimmed with it (`style.css`, `body::after`). It takes a tap for a look, and presses nothing, where something on the page moves between the finger's coming down and the click: what goes away at the first tap goes once that is over (`demo/sign.tsx`). Safari draws nothing of a fixed layer under its bar. The Simulator gives no address for notifications (*User denied push permission*, after a yes): only a real iPhone does.
- **A page that breaks takes only itself with it** (`Whole` in `main.tsx`): the bar goes on, and *Try again* reads everything anew, since what was read may be what broke it. It and the wrong address have a picture (`pictures.tsx`), which is fetched when one of them shows.

#### How it reaches a phone

`push.go` is Web Push with the standard library: the browser gives an address at its maker's push service and a key, each notification is encrypted for that one device (RFC 8291, held to the RFC's own example) and signed with the dashboard's key (RFC 8292), which is made once and kept in `push.json`.

- **Only the push services of Apple, Google, Mozilla and Microsoft are called.** *The address comes from a page, and a program that calls whatever it is given can be sent anywhere inside its own network.* (`jmt17.google.com` is what a Chrome before its release is given.)
- **A device rings for as long as it is signed in**: its address lies with its sign-in in `access.json` and goes with it. The API says which devices ring and never where.
- **An address the service no longer knows** (404, 410) is forgotten, and Settings says so on that device. Anything else is tried four times; the service keeps a notification for 12 hours for a phone that is off.
- **Nothing is asked of the server to show one or to open its page** (`web/sw/worker.ts`): what stands in front of the dashboard may want a new sign-in by then.
- **The number on the icon** is how many things need the owner, sent with each notification and set right when the app is open.

#### How it reaches an iPhone app

iOS gives Web Push to no native app, and Apple takes a push only from whoever has the key of the app's maker. An app here is signed by its owner and installed from the dashboard, and its server may be anybody's. *With the key in each server, every one of them would have to be set up, and somebody the app is shared with would need the owner's key.* So the key is in the dashboard alone, and the dashboard is **the relay** (`relay.go`): it gives each installed app an address, `/hooks/apps/push/<32 random bytes>`, which is a Web Push endpoint like a browser's.

- **The app asks for its address as it asks for updates**, with the key that was signed into it (`/hooks/apps/u/<app>/push`). It gets one only where standards knows the iPhone (`which`), the app is that iPhone's (`shares`), and the bundle id is one that was signed. All of that is looked at again with every push, so an address ends with the sharing.
- **The app gives it to its server** beside two keys that it made, and the server seals and signs as for a browser (RFC 8291, 8292). *So a server that has Web Push needs almost nothing new, and neither the relay nor Apple can read what is said.* Around the sealed bytes stand the app's name and "Something new", for the case that the app's notification service cannot open them.
- **Only one server can use an address**: the one whose public key the app named. The signature has to be for this dashboard, and for a day at the most.
- **2,800 sealed bytes** are taken, and not a browser's 4,096: they stand as base64 in the 4,096 that Apple takes for everything.
- **Nothing is queued and nothing is written down.** A push is handed to Apple while its sender waits, twice at the most, 16 at once; then the sender hears how it went, and has its own way to try again. The log has the app, the kind and Apple's reason. `relay.json` has each address as its hash. What does not arrive whole takes none of the 16. **Every answer of the relay has the header `X-Push-Relay`**, by which a server knows it from that of a proxy while the dashboard starts anew: only the relay's own `410` says that an address is no more, and only its own `502` is final.
- **What an address can do has an end**: 30 in a minute and 600 in an hour, 24 addresses for an app on an iPhone, 2,000 in all. One goes when Apple does not know the iPhone any more, 60 days after the app was opened last, and an activity's with its end.
- **Live Activities go unsealed**, because iOS draws them without asking the app. The relay looks at their event and hands them on.

**The key** comes from `standards setup iphone`, which may be answered with nothing. It lies among Apple's other keys, and the signing, which alone can read it there, brings it (`bring_push_key`; `/hooks/apps/ci/push-key`), when its ID is another than the dashboard says it has. *So nobody signs in to a server for it, and an ID in a variable shows without the key whether there is something to do.* The dashboard keeps it in `apple-key.json`. `APPLE_PUSH_KEY`, `APPLE_PUSH_KEY_ID` and `APPLE_TEAM_ID` in its environment come before it. Without a key no app gets an address, and everything else is as it was.

`apple.go` is the sender: HTTP/2 alone, one connection for all; a provider token (ES256) that is used for 40 minutes, since Apple takes none older than an hour and wants no new one within 20; always the production address, for previews too.

**The dashboard has an app itself** (`ringapps.go`), and is to it what any server is. It is told what a browser is told, at the same moment and by the same rules in Settings; several collected ones become one of the kinds it wants.

- **An app is its API token.** What it registered lies in `app-phones.json` and goes with the token; it also counts only while the token is there. *A file of its own, because the program before this one writes `access.json` without what it does not know.* A token keeps 4 iPhones and 16 activities, and the dashboard 200 in all.
- **Its relay may be somebody else's dashboard**, whose address a token's holder gives. So it has to look like one, its name may lead to no address of this machine or a link, and to one at home only within the dashboard's own family of names; that is looked at as it is connected to (`dials`). No redirect is followed, and 15 seconds are for all of it. Its own relay it asks inside the program. Each address has four requests at once of 32 and gives up its place while it waits to be tried again, so one that hangs takes nothing from another. What did not arrive on a lock screen is owed: the end of a run until it is told, a start for ten minutes.
- **Each address has a worker of its own**, 32 at once: one that hangs holds up no other, and no browser.
- **A run on the lock screen** (a Live Activity) is looked at every 5 seconds, and only where an app registered for it. What differs is sent, what is only further on every 15 seconds at the most, because iOS gives an app a share of pushes; then the end, which says how it went. By itself the dashboard starts one only for a release: one for each run would be dozens a day. What began before its first look is no news.

`relay_test.go` goes the whole way: an app on an iPhone that standards signed for, a server of somebody's, and an Apple of the tests' own (`apple_test.go`: real HTTP/2, which checks the signature and accepts, refuses, stumbles or says nothing), whose push the phone's keys open.

#### With no signal

The interface is kept in the browser by its service worker (`web/sw/worker.ts`), and what it showed last by the page (`web/src/kept.ts`).

- **The worker has one version at a time**, whole: every file by name, put together before it counts. A newer one waits until the owner presses *Reload* or no page is open any more. *A page that got half of its files from the next version would break in ways nobody can repeat.* It never answers for `/api`, `/hooks` or `/health`.
- **What was shown is kept for two weeks and goes with the sign-in**: it is about the owner's server. Logs, changes and pictures are not kept.
- **Without the server the page is gray, says how old it is, and sends nothing** (`useOff`): a merge or a release an hour late is a mistake. Signing out is the exception: the device forgets at once, and the server is told when it can be (`owes`).
- **"No signal" and "your server isn't answering" are two things** (`missed` in `api.ts`): the second is said after two seconds, because a deployment is over by then.
- **An open page also reads everything again every 30 seconds**, in case something was never told; out of sight it lets its stream go after as long.

**What the page says by itself** is one box above the bar (`tell` in `ui.tsx`): one at a time, 4 seconds, 6 with *Undo*, and one that waits for somebody steps aside for one that does not. What can be undone does not ask first. What changed elsewhere glows in its place (`useGlow`), and a list that somebody reads further down does not move: a message says how many are new (`useSteady`).

**Nothing changes without a name** (`names.go`). A gateway or an app reads again only what the stream names, so a change nobody named would stay unseen. The names of what is known of GitHub therefore do not hang on the many places that change it: after each change, and once a second, `show` compares the state with what was last told of it, and what differs is named. What is read from GitHub only when somebody asks (a conversation, a run's jobs) is named by the webhook that says so. A test plays a client that reads only what is named through everything that can happen, and compares it after each step with what a new client gets (`stream_test.go`): *what is new in the API belongs in it.*

- *A webhook can be ahead of GitHub's own answers.* A job is therefore answered as the later of the two has it, and the names of the rest are told once more after two seconds.
- *Nothing goes on for ever.* A run that goes on here and is not among GitHub's last ones any more is asked for by itself, and leaves the list where GitHub has none such. GitHub also announces a run by its workflow's name before it has its own, so a machine or a try of the canary can be taken for CI at first: it leaves the list as soon as it says what it is.
- *Names wait 50 ms for others* (`hub.go`) and go out together, each once; more than 256 are `all`. Whoever does not take them holds nobody back.
- *Who may listen is looked at when it changes*, not at the next beat: the stream of a stopped token or a device that was signed out ends at once.
- *What stands between.* Cloudflare compresses, and so holds back, a stream that does not say `no-transform`, and ends one that is silent for 100 seconds; a beat comes every 20.

**The demo** (`web/src/demo`, `/demo`) is the same interface with another server behind it, which is a program in the browser. `world.ts` takes the place of `fetch` and of the event stream (`wire` in `api.ts`) and answers from `story.json`: what this program answers over the invented GitHub of its tests, recorded by a Go test that also fails when an answer has other fields by now (`demo_test.go`). Times are moved to the present, what is pressed changes that world, and runs go by in a quarter of a minute. `journeys.ts` holds the journeys: stories from one end to the other, as somebody would live them, which together show every state the interface has. *Whoever adds a state puts it where it would come in a story: the owner looks at the design there and nowhere else.*

- **A journey is one world**, and what was done in it stays done. A step says in one short sentence what there is to see, and what comes next as parts (`play.ts`: tap, type, choose, scroll to, or something that happens elsewhere, such as an answer that comes or a notification, which is drawn as an iPhone would show it). A finger one can see does them, through the page's own buttons and links.
- **It plays by itself** (`player.ts`), and what goes on by itself is watched to its end: a run, a signature.
- **Its clock is its own** (`clock.ts`), and stands in for the browser's timers, frames and time. Held, everything on the page stands still where it is, in the middle of a movement too. Rushed, what has to be waited for is over at once.
- **A jump really goes there**: the world is made anew and the steps before are done at once, unseen, under a card with the part's name. It takes a quarter of a second to a few, and going back is the same from the beginning.
- **Every page is the live one, and what the demo has of its own is one dot** (`sign.tsx`, `demo.css`). No style and no component of the app asks whether it is the demo: `BASE` says only where the addresses are, under which name things are kept, and how the tab is called. The sign, the list and the bar lie over the page and fold into the same dot in its margin, which is 16px on a phone, so the dot is 12px there and 20px on a computer. In an app from the Home Screen the page begins under the clock, which is taken off so that the dot stays where it is on the screen. `demo-floats.spec.ts` holds this: each element of each page is where it is without anything of the demo's, nothing is under the dot, and whoever has it dark sees no light frame.
- **The bar lies over the page, which makes no room for it** (`bar.tsx`), and over an open question too: nothing outside an open `<dialog>` can be pressed, so its layer goes into the dialog for as long as that is open. Its line is one drawing that bends into the ring (`line.ts`), cut by how long each step was measured to take (`lengths.mjs`, `lengths.json`), so that it fills like a video's.
- **The tests hold the journeys to the interface.** `journeys.spec.ts` plays each to its end, on a desktop and a phone, and meanwhile looks for every sentence it finds in the interface's source, every word beside a lamp, every notification and every movement of the style sheets. What nobody shows fails, unless it is in the short list of what the demo cannot have, with the reason. **On the way to a part** the page's clock is rushed and the hand's is not: it waits for a page as long as that takes. A message that goes by itself has gone when the next step is done, so nothing lies there from a part that nobody saw. `journeys.missed` names every step whose button was not there; the test that jumps everywhere wants it empty.
- **It can be open while the dashboard is not.** The program serves the interface under `/` and once more under `/demo/`, assets and manifest included, so a sign-in in front has one path to let through. Nothing under `/demo` asks this server for anything, and there is no API there.
- **It is a mode of one tab** (`mode.ts`): until that is closed or left, every page opened in it is the demo's twin. The server knows nothing of it.

**Checking one that runs.** `qa.py` comes in with a token, as an app does, and checks what a person would otherwise have to: every route against its description, what a stranger gets, the event stream, the numbers against GitHub's, and with `--press` the buttons, on a pull request it makes and removes. The browser tests run it against the program under test.

`look.py` shows the interface of a checkout over the data of one that runs: a server on this computer hands out what was built and passes on what is read, with the token. Whatever would change something is refused there. `web/look.mjs` walks it.

**Its files go out packed** (`smaller` in `api.go`), once made and then kept. *Cloudflare does it on the way; at home nothing did, and a phone fetched 267 KB in place of 91.*

**Security.** The first visit needs a key from the container's log. A browser that is signed in has a random word in an `HttpOnly`, `SameSite` cookie, and a request that changes something must come from the dashboard's own page. Webhooks count only with GitHub's signature. The App's key stays in `DATA_DIR`. The image is the program alone, without a shell, as a user without rights.

### The app for iPhone

`ios/` is the dashboard as an app of its own, built, tested, signed and installed by standards like any other. It calls the dashboard whose address and token its owner typed, and nothing else; its contract is [docs/iphone-app.md](docs/iphone-app.md).

| Folder | What |
|---|---|
| `Core/` | The answers' types (`Model`), what can be read (`Ask`) and pressed (`Deed`), one answer that stays current (`Page`), and `Dashboard`, which holds the live line. No screen; tested on Linux. `ios/Core/README.md` is its guide |
| `App/Frame` | The window: places and the way back (`Desk`), pressing with its question, its passcode and what is said afterwards (`Deeds`), sheets, island, lock, first screen |
| `App/Screens` | The pages |
| `App/Motion`, `App/Opening` | The railway in 3D (Metal), the lever, sounds and haptics. `ios/App/Motion/README.md` is their guide |
| `App/Demo` | The steps: every screen on an invented dashboard, whose server is that of Core's tests, word for word |
| `Widgets`, `Notifications`, `Share`, `Shared` | What is seen and done while it is closed |

- **Nothing is done on the phone first.** A merge, a release and a stop are GitHub's or a machine's, so they are waited for, and with no signal they cannot be pressed: one that was sent an hour later would be another than the one that was meant. What gets no answer is said so, and never sent twice.
- **The dashboard's passcode is typed for one request and kept nowhere.** While that request is on its way its sheet cannot be closed: it would say that nothing was done.
- **The app's own lock is the phone's.** It reaches no server. While there is one, widgets, notifications and Siri do and tell nothing but what iOS shows by itself: they say that the app has to be opened first.
- **A page never asks by itself how things are.** It holds a `Page`, which is read again when the live line names it, and only while somebody looks.

### The gate without a machine

The job `required` takes seconds, but it is a job: while all of the account's machines are busy it waits for one like any test, and a pull request that is green waits with it. The dashboard hears every job end, so it says the same without a machine (`gate.go`). *GitHub's small runners were no way out: they count among the same twenty.*

- **What it says** is a check of its App on the pull request's commit, `standards / required`. It is green as soon as nothing but the job `required` is left and every other job passed. Where any of them did not, or `collect` or `again` has work, it says what the job says, once that has run: only the job reads the records. The job still runs, for the report, the comment and the history. After a change of App (`standards setup dashboard`) the new one says it again on every open pull request: *the rules ask for its word alone, and one that was green before would wait for ever.*
- **The run has passed by then.** Its last job can wait an hour for a machine, and GitHub calls the whole run queued for that long. The dashboard shows such a run as *Passed* with "only its report is to come", leaves it out of *Running now*, and offers no *Cancel run* (`Run.Adding`). This holds for `main` too, where nothing is asked for. A run whose first job has begun is never said to be "not started yet", however many of its jobs wait.
- **When**: at the event that ends a job, and every 15 seconds for what no event told.
- **Only where the App may.** Writing checks is a permission the first Apps were made without. Settings says what to allow; until then everything is as it was.
- **The branch rule follows** ([the ruleset](#the-reconciler)), and goes back to the job's check when the dashboard is gone.

### What it starts and ends by itself

- **A run that could not finish is started again** (`goesAgain`): nothing of it failed, and a machine, a Mac or an outside service was missing for longer than the run itself waits. Five minutes after it ended GitHub is asked to run what is missing, and again after each attempt, for a day at most and only while somebody waits for it: its pull request is open, or it is the newest of its branch. *GitHub gives up on a job that waited a day, or sooner for a Mac on a busy day, and somebody had to come and press the button.* What had passed is not run again.
- **The run of a closed pull request** (`tie`, `closed`). GitHub names a run's pull request only while that is open, so the dashboard keeps the number, or finds it by the commit or the branch among those that ended, and says what became of it. A run whose pull request was closed without being merged is cancelled: nobody waits for what it says. *One that was merged goes on: its record says what the merge skipped.*
- **A run that was replaced and does not go** (`replaced`). A push cancels the run before it, but a job that waits for a machine can take minutes to be cancelled, and the new run waits for it. After 15 seconds the old one is ended for good.

## Security model

- **Pull requests come from collaborators only** (the reconciler's setting), and their jobs have read-only tokens. Only `required` may write a comment or an issue, and only `publish` a release; neither runs the repository's code.
- **Secrets.** A test job sees two secrets, the list of private words and the dashboard's address, and neither opens anything. `CARGO_REGISTRY_TOKEN` reaches the `publish` job alone, best through an environment that has to be approved.
- **Pinned.** Every third-party action is pinned by commit. The Python has no dependencies.
- **Releases** have checksums and build provenance attestations.
- **The owner's App** is the most powerful credential involved: administration of every repository. Its key lies in the secrets of the standards repository, in the dashboard's data and on the computer that set it up. Each part asks GitHub for a token with [only its own rights](#setting-it-up), for an hour. A run of a repository's never sees the key.
- **A connected agent** may do what the owner's two switches let it, never what needs a browser. It reads what others wrote, and could be talked into something there: so what lasts can be switched off, asks in the chat app, and a merge is refused by the same rules as the page's.
- **A link to shared apps** opens the apps of one person on one iPhone and nothing else of the dashboard. Its page has its own policy: nothing from elsewhere, no inline script, not in a frame, not in a search engine.
- **The way into `main`** is a pull request and CI, for a stolen session too. With "Merge anyway" on, whoever holds the dashboard's session or its App's key can merge a pull request that has not passed; the dashboard itself refuses one in which something of the change failed. Whoever has a token can turn it on, as the page can. Where the rules ask for [the dashboard's check](#the-gate-without-a-machine), whoever holds the App's key can write that check too, so the key is worth as much as "Merge anyway" there. A session cannot: nothing in the interface or the API writes one.

## Testing and CI

| Test file | Covers |
|---|---|
| `tests/test_plan.py` | the configuration and every mistake in it, what is found in repositories of each kind, splitting, selection, tiers, systems, backends, the record's schema, the command line |
| `tests/test_runner.py` | every adapter against its real tool, in small repositories made for the purpose; the providers; the built-in checks; coverage; budgets against real commits; images in real containers (in CI) |
| `tests/test_scenario.py`, `tests/machines/` | scenarios with stand-ins, and on real machines of every system |
| `tests/test_gateway.py` | the gateway between a client and upstreams that fail |
| `tests/test_agents.py` | `wait`, `why`, the review, its parts and what the dashboard reads of it, and the pictures against a stand-in for GitHub; `agents setup`; `tidy` |
| `tests/agents/start.py` | Claude Code, Codex and OpenCode, started for real at night: each is told the start lines, once |
| `tests/test_night.py` | after a failed night: every rule of what proves a fix and of what is checked when, with a repository of a few files and GitHub as a table; the dashboard's side is in `dashboard/night_test.go` |
| `tests/test_machine.py` | a machine's own side, from its first word to its last, with the smallest host there can be; the command and the dashboard with it are in `dashboard/line_test.go` |
| `tests/test_release.py` | versions, stamping, files, the order of publishing and going on after a stop, against stand-ins for GitHub and crates.io |
| `tests/test_agent_kit.py`, `tests/test_agent_hook.py` | the kit against this repository; the hook as Claude Code runs it |
| `tests/test_reconcile.py` | every step against a fake GitHub that records writes: only differing settings sent, compliant repositories untouched, ruleset creation with replaced rulesets and classic protection removed, an existing matching ruleset kept, "Merge anyway" on, off, for another App, for an App that is not installed and where nothing can be read, whose check the rule asks for, the readiness gate (waits for other CI; immediate without CI), the private-on-Free case, the stub PR opened and closed, the audit issue listing and closing |
| `tests/test_canary.py`, `tests/test_affects.py` | their own tests under a new version: what is new, what failed before, that a private one is not named, how trials follow each other on a busy day; which suites a change can matter to, and how it is known what they use |
| `tests/test_blame.py` | a failed night that is standards' and one that is not: what is run again with which version, what the issues say |
| `tests/test_live.py` | how each test program says that a test ended, and that a dashboard which is away changes nothing |
| `tests/test_supply.py` | what the supply keeps, a machine started from last night's or prepared anew |
| `tests/test_neighbours.py` | what of a new version would turn other repositories red, and what was red before |
| `tests/test_install.py` | `install.sh` as a pipe into `sh` runs it: a first install, an update, what is somebody else's or changed stays, an old Python, a download cut short |
| `tests/test_setup.py`, `tests/fakes/github/account.py` | `standards setup` from the first question to the last in an account made up for it: cut off at each step, a name that is taken, one repository out and in again, all of it gone; the settings with questions and each taken back; the sealed box against published vectors |
| `tests/test_update.py` | how a copy takes a version, holds one back and moves its tag, with real git |
| `tests/test_install.py` | `install.sh` from a release made for it, again to update, with a wrong checksum, without Python |
| `dashboard/keeper_test.go`, `standard_test.go` | what an event and the clock start, and what they do not; the settings as switches; the App from a terminal |
| `dashboard/dashboard_test.go`, `dashboard/web/tests/` | the dashboard against an invented GitHub with twelve weeks of runs; a client that reads only what the stream names; its interface and every journey of the demo on a desktop and a phone; `qa.py` against it |

This repository's CI is the pipeline **from the commit under test** (`uses: ./.github/workflows/standards.yml`), so a change to it is exercised by itself before it merges. What only other repositories can show is looked for by `ci/neighbours.py` and [the canary](#the-canary) before the tag moves, and the tag can be moved back. It is moved with the App, or `STANDARDS_TOKEN`: *with the job's own token GitHub refuses a commit whose workflow files differ from main's by then, and a version that had passed after six hours stayed where it was, because something had been merged meanwhile.*

## Limits

- A failure in a `run` command has no name but the command's.
- `standards wait` reads GitHub's API; an outage of GitHub's shows as exit code 3.
- The history starts empty after a week without a run.
- Rust reports no uncovered lines yet: instrumented builds would double the build time of every pull request.
- Without a dashboard, the reconciler, and the nights it then starts, depend on GitHub's cron, which runs late or not at all. A delivery GitHub could not make is not repeated; the next sweep catches it.
- Not Windows.

## Glossary

- **Suite**: a set of tests with one runner and one set of needs.
- **Adapter**: the part that knows one test runner.
- **Provider**: the part that prepares one kind of thing tests need.
- **Tier**: how soon a suite's answer is expected, by what it needs.
- **Gate**: the job `required`; its check, `ci / required`, is what rulesets ask for, or the dashboard's, `standards / required`, which says the same sooner.
- **Flaky**: failed, then passed when it ran again alone.
- **Check of a night**: a run of only what failed in it, on newer code.
- **Quarantined**: runs and is reported, but does not decide.
- **Record**: what a run leaves for machines to read.
- **Agent kit**: rules, skills, commands and hooks that a loader gives to coding agents.
- **Reconciler**: the program that converges repositories to `standard.toml`.
