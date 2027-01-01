# `tests/ci.toml`

What standards cannot see for itself in a repository. Most repositories need a few lines and many need no file at all: tests, linters and checks are [found](#what-is-found). Write a suite only to say what it needs.

A mistake in the file fails the run's `plan` job and `standards check`, with every mistake named at once.

```toml
version = 2

[suite.integration]                    # tests that need a database
tests = ["tests/*_it.rs"]
services = ["postgres:17"]

[suite.budgets]                        # speed and size
run = "tests/perf/run.sh"
budgets = "budgets.toml"

[release]
binaries = ["mytool"]
packages = ["deb", "rpm"]
```

## What is found

`standards suites` lists what was found in a repository, with these names (a project in a folder has the folder behind the name, `js-unit-extension`):

| There is | Suites |
|---|---|
| `Cargo.toml` | `rust-lint` (rustfmt, clippy with warnings as errors, the oldest Rust that `rust-version` promises, unused dependencies), `rust-deny` (`cargo deny` with your `deny.toml`, or known vulnerabilities), `rust-unit` (nextest, and the documentation's examples) |
| `go.mod` | `go-lint` (gofmt, vet, a tidy `go.mod`, golangci-lint when it is configured, dead code in programs), `go-unit` (with the race detector), `go-vuln` |
| `package.json` | `js-lint` (its own `format:check`, `lint`, `typecheck`, `check`, `knip` and `build` scripts), `js-unit` (Vitest, Jest or `node --test`), `e2e` (Playwright) |
| `pyproject.toml`, or `tests/test_*.py` | `python-lint` (ruff), `python-unit` (pytest or unittest) |
| `CMakeLists.txt` | `cmake-lint` (clang-format, clang-tidy, cmake-format, where they are configured), `cmake-unit` (CTest) |
| `Dockerfile` | `image`: [builds, starts and answers](#images) |
| `[iphone]` and `ios/` | `iphone-lint`, `iphone-core`, `iphone-build`, `iphone-unit`, `iphone-ui`, `iphone-look`, `iphone-budgets`: [an iPhone app](iphone.md) |
| anything | `hygiene`, `secrets` (gitleaks), `sync` (every test file is run by a suite) |

Toolchain versions come from the repository's own files: `rust-toolchain.toml`, `go.mod`, `.node-version`, `.nvmrc` or `package.json`, `packageManager`.

## `[suite.<name>]`

A suite with the name of a found one adds to it: `[suite.rust-unit] services = ["postgres"]`. Any other name is a suite of its own; its runner is worked out from its keys, or said with `runner`.

| Key | What it says |
|---|---|
| `tests` | Which tests: files or patterns the runner takes. Words that start with `-` go to the runner (`"--run-ignored=only"` for nextest, `"-tags=container"` for Go) |
| `services` | What runs beside the tests: [services](#services) |
| `machines` | The file of a [scenario](#scenarios): an end-to-end test on virtual machines. (`true` for a program of yours that makes virtual machines itself, which then are yours to keep working) |
| `devices` | `"mac"` (runs on a Mac), `"android"` (the emulator's hardware acceleration), `"browser:chromium"`, `"browser:firefox"`, `"browser:webkit"` |
| `needs` | `"build:<name>"` for a [`[build]`](#buildname), `"release"` for the files a [release](#release) of this commit would have, in `dist/` |
| `nightly` | When it runs: [below](#when-a-suite-runs) |
| `run` | A command of the repository, for what no runner covers. It passes or fails as a whole |
| `budgets` | A file of limits for what `run` measures: [budgets](#budgets) |
| `runner` | The runner, where the files don't tell: `nextest`, `go`, `go-fuzz`, `vitest`, `jest`, `node-test`, `playwright`, `pytest`, `unittest`, `ctest`, `fuzz` (libFuzzer), `cargo-deny`, `image` |
| `dir` | The project's folder, from the repository's root |
| `projects` | The Playwright or Vitest projects to run, all of them by default |
| `script` | The `package.json` script whose words the runner uses |
| `preset` | The CMake preset the suite is built with (`"asan"`) |
| `container` | `false` for a suite that runs beside the repository's [container](#container) instead of in it |
| `never-quarantine` | Tests that keep blocking however often they flake |

What a suite leaves in the folder `$STANDARDS_KEEP` is kept with the run for 30 days.

**What is not a key**: setup, `before`, timeouts, retries, shards, matrices, caches, paths, runner labels. standards decides those ([ARCHITECTURE.md](../ARCHITECTURE.md#the-plan)). A `run` that installs, downloads, needs root or starts containers is refused, and so is a script in `scripts/`: what a test needs is declared.

### When a suite runs

| `nightly` | Pull request | `main` | Night, release |
|---|---|---|---|
| (not there) | when the change can affect it | ✓ | ✓ |
| `true` | | ✓ | ✓ |
| `"only"` | | | ✓ |
| `{ systems = ["debian", "fedora"] }` | the first system | the first system | every system |
| `{ systems = […], first = "main" }` | | the first system | every system |
| `{ systems = […], first = "night" }` | | | every system |

A suite that needs a Mac (`devices = ["mac"]`) is not in a release, whatever it says here: GitHub may have none for hours.

The owner of a copy of standards can have pull requests run what `main` would, so that nothing fails only after the merge: `before-merge = true` under `[ci]` in `standard.toml`. Then `true` and `first = "main"` no longer keep a suite off a pull request whose change can affect it, and `"only"` and `first = "night"` still do. This copy has it on.

With `systems`, `{system}` in `run` is replaced by each: `run = "tests/e2e/run.sh {system}"`.

### Services

`services` is a list of:

- **A name**: `"postgres"`, `"mysql"`, `"redis"`, `"mongo"`, with a version if it matters (`"postgres:16"`). It gets a free port, and its address is in the environment of the tests: `DATABASE_URL`, `REDIS_URL`, `MONGODB_URL`.
- **A compose file**: `"tests/services.yml"`. It is up and healthy before the tests start. Publish a port as `"${DB_PORT:-5432}:5432"` and it gets a free one; the tests read `DB_PORT`.
- **A program**, for what a compose file cannot describe: it answers to `up`, `env` (prints `export NAME=value` for the tests) and `down`.

Services that don't start are tried again and are never the repository's failure. Their logs are kept when a test fails.

### Budgets

`run` prints a line for each thing it measured, `name value [unit]`. The file says what each may be:

```toml
start_ms = 200              # at most
[[budget]]
name = "requests_per_second"
min = 5000
```

A number over its budget fails only when the commit the change starts from does better **on the same machine**: both are measured again, and the best of each counts. Where that commit has the same program, it does not fail. A shared runner is never what fails. A night and a release compare with the last night that was green, so that a day's merges are measured together.

## `[build.<name>]`

Something a suite needs built or fetched first, named in its `needs`.

| Key | What it says |
|---|---|
| `script` | The command that builds it. That it compiles is the repository's to keep |
| `fetch` | A command that downloads something. It is tried again, and never the repository's failure |
| `files` | What must be there afterwards |

## Scenarios

An end-to-end test on whole systems is a file of steps. standards makes the machines, each as its distribution's installer leaves it (firewall and SELinux on where they are on), carries files, waits, reboots, keeps logs and takes everything away again. What fails around the steps is standards' failure; what a step does is yours.

```toml
[suite.restore]
machines = "tests/e2e/restore.toml"
needs = "release"
nightly = { systems = ["ubuntu", "fedora", "ubuntu-to-fedora"], first = "main" }
```

```toml
# tests/e2e/restore.toml
install = "mytool"                 # a program of [release], in /usr/local/bin of every machine
files = ["lib.sh", "fakes/*.py"]   # from beside this file, in /root of every machine

[[step]]
on = "old"                         # a machine is made when the first step names it
run = "make-server.sh --with-data" # a script beside this file, or any command

[[step]]
on = "new"
copy = "/srv/backup"               # a file or folder, from one machine to the same place in another
from = "old"

[[step]]
on = "old"
remove = true

[[step]]
on = "new"
run = "restore.sh"

[[step]]
on = "new"
reboot = true                      # and comes back

[[step]]
on = "new"
until = "mytool status --ok"       # asked again until it succeeds
within = 300                       # seconds; 180 without it
only = ["ubuntu", "debian"]        # left out on other systems
```

Each step is a test of its own in the report, and the first one that fails ends the run: the ones after it stand on it. It is then run once more from the start, on new machines. A `name` says a step better than its command does.

The systems are `ubuntu`, `debian`, `fedora`, `rocky`, `arch` and `opensuse`, `ubuntu` when nothing is said. `ubuntu-to-fedora` gives the first machine one and the ones after it the other.

A script runs as root in `/root`. It may source `/root/standards.sh`, which has `native` (install packages, whatever the system), `thrice` (try something outside again), `firewall_here`, `selinux_here` and `versions`; `$SYSTEMS` names the machines' systems and `$OUTSIDE` is a page beyond the machine, to test a way out with without needing the internet.

`standards run restore --on ci --system fedora` runs one from your checkout.

## Images

Every `Dockerfile` at the root, in a folder that is a project, or beside an `image.toml` is built as it ships and started with nothing but its defaults. It must come up, and turn healthy if it has a `HEALTHCHECK`. `tests/image.toml` (or `image.toml` beside the Dockerfile) says what else it must do:

```toml
health = "/health"           # wait until this answers, before anything is asked
max-mb = 120                 # the image's size
platforms = ["arm64"]        # also built and tested on this, outside pull requests

[config]                     # what the image itself says
user = "65532:65532"
healthcheck = "/health"

[[check]]
name = "health answers ok and is never cached"
path = "/health"
body = "ok"
headers = { Cache-Control = "no-store" }

[[check]]
name = "it does not run as root"
exec = "id -u"               # in the running container
not-matches = "^0$"

[[check]]
name = "it says its version"
run = "--version"            # in a container of its own, with these words after the entrypoint
matches = "^mytool \\d"
```

| Key | What it says |
|---|---|
| `health` | A path to wait for; without it, the `HEALTHCHECK`, or that it still runs after a few seconds |
| `port` | The port it serves on, when it is not the one in `HEALTHCHECK` or `EXPOSE` |
| `within` | Seconds it may take to come up (60) |
| `env` | Environment to start it with |
| `start` | `false` for an image that is not a server |
| `context` | The build context, from the Dockerfile's folder |
| `target`, `targets` | Build stages to test |
| `max-mb`, `platforms`, `[config]` | As above; `config` knows `user`, `volumes` and `healthcheck` |

A `[[check]]` has a `name`, one of `path`, `exec` and `run`, and what must be true of the answer: `status` (200), `body`, `says`, `not-says`, `matches`, `not-matches`, `json`, `headers`, `header-matches`. `env` starts another container for it, `restart = true` asks after a restart. A `path` can take `send` (request headers) and `follow` (an expression: the first link of the page that matches is asked instead); a `run` can take `exit`, `entrypoint`, `network`, `workdir`.

## `container`

`container = "deploy/toolchain.ref"`: the image, or the file that names it, in which a C or C++ repository builds and tests. Everything else runs beside it.

## `[generated]`

`run = "pnpm tokens"` (or a list; `dir` for its folder): generators whose output is committed. The suite `generated` runs them and fails when anything changes.

## `[hygiene]`

Every repository is checked for leftovers of tools, files over 2 MB, merge conflicts, work marked as left to do, skipped tests without a reason, unpinned Actions, links and headings that lead nowhere, sections of a guide the code cites that are not there (`ARCHITECTURE.md § Name`, in the file itself or in one of `docs/architecture/`), invalid workflows and shell scripts.

| Key | What it says |
|---|---|
| `forbid` | What no line may hold: an expression, or `{ match, why, in, not-in, unless }` |
| `allow` | Paths that are left out of these checks |
| `not-tests` | Files that look like tests and are not |

One line is let through with `hygiene: allow (<the reason>)` on it. The secret `PERSONAL_DENYLIST` (one word a line: names, hosts, addresses) forbids words that are never repeated in a log.

## `[release]`

Asked for with `standards release <patch|minor|major|pre>`, the dashboard, or *Run workflow*; or made by every merge. How a release goes: [README](../README.md#releases).

| Key | What it says |
|---|---|
| `when` | `"asked"` (default), or `"merge"`: each merge that changes what ships is the next minor |
| `binaries` | Programs, static, for amd64 and arm64: a folder of `cmd/` (Go) or a Cargo binary |
| `mac` | Those of the `binaries` that are to be there for a Mac too (ARM), as `<name>-darwin-arm64`. Go programs only: those can be built without a Mac |
| `packages` | `"deb"`, `"rpm"`, from the metadata in `Cargo.toml` |
| `run` | For a program that is not compiled: a command that puts its files into the folder `$OUT`, told its `$VERSION` |
| `version` | The lowest version the next release may have, where no `Cargo.toml` or `package.json` says one: the first release has it, and raising it starts a major |
| `crates` | Crates for crates.io, each only when it changed |
| `installer` | The install script to ship |
| `without` | Suites a release does not wait for, by name. They still run every night. For what proves nothing about what ships |
| `files` | Names of the files, where installers already look for them: `{ "tool-linux-{arch}" = "tool" }`. Default: `<name>-<version>-<target>.tar.gz` |
| `include` | What goes into the archives beside the program. Default: `README.md`, `LICENSE` |
| `images` | Container images, for amd64 and arm64, on GitHub's registry: `{ "tool-web" = "web" }` is `ghcr.io/<owner>/tool-web:<version>`, from `web/Dockerfile` and built as [`image.toml`](#images) says. A Dockerfile with `ARG VERSION` is told its version. They are there when the release is public, and `latest` is the latest release's. GitHub makes a new package private: make it public once, in its settings |

## `[iphone]`

The iPhone app in `ios/`: its `name`, and what it needs of Apple (`id`, `icon`, `asks`, `background`, `passkeys`, `rights`, `opens`, `packages`), and the colour of its first frame (`launch`, with `day` and `night`). `standards iphone new` writes a first one; [docs/iphone.md](iphone.md) has every key.
