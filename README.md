# prabhask5/standards

How every repository of [prabhask5](https://github.com/prabhask5) is built, tested, released and protected, in one place:

- **One pipeline** ([`pipeline.yml`](.github/workflows/pipeline.yml)) for CI on pull requests, nightly runs, releases and deployments. A repository calls it from a 40-line stub and describes its stages in `tests/ci.toml`; without that file the stages come from its manifests.
- **One standard** ([`standard.toml`](standard.toml)) for repository settings: pull requests only, squash-merged, only by collaborators, never merged unless `ci / required` passed. [`reconcile`](.github/workflows/reconcile.yml) applies it hourly to every repository, new ones included.
- **Default community files** (`SECURITY.md`, `CONTRIBUTING.md`, the pull request template), which GitHub shows in any repository that has none of its own.

The `repo-standards` skill (in the owner's dotfiles) writes the files a repository needs to meet the standard. The checklist issue the reconciler opens says which ones are missing.

## What a repository gets

| | Where it shows on GitHub |
|---|---|
| Every stage as its own check on the pull request, plus `ci / required`, the one the ruleset requires | the pull request's checks |
| A failed stage is retried once. Passing on the retry makes it **flaky**: it does not fail the build, but it is reported, with the first attempt's errors | annotations, job summary, notification |
| A test runner's own retries (Playwright's `N flaky`, nextest's `FLAKY`) are reported the same way | same |
| `tests/` and `tests/ci.toml` are kept in step: a test no stage runs, a test outside `tests/`, or a `covers` glob that matches nothing fails `ci / required` | annotations on the files |
| A tag matching a `[[release]]` builds, attests and publishes the GitHub release, and pushes container images to GHCR | Releases, Packages |
| Stages with an `environment` deploy after CI passes on `main` | Deployments |
| A push notification for every run: ✅ passed, ⚠️ passed with flaky tests, ❌ failed with the stage, command and first error line; tapping opens the run | ntfy on the phone |

## `tests/ci.toml`

```toml
version = 1

[defaults]                 # merged into every stage
setup = ["node", "pnpm"]
before = ["pnpm install --frozen-lockfile"]

[quick]                    # the pre-push hook (.githooks/pre-push): seconds, not minutes
run = ["pnpm format:check", "pnpm lint", "pnpm typecheck"]

[[stage]]
name = "static"
retry = 0                  # a lint failure is not flaky
run = ["pnpm format:check", "pnpm lint", "pnpm typecheck"]

[[stage]]
name = "unit"
run = "pnpm test"
covers = ["tests/unit/**"] # the tests this stage runs; the sync check holds the two together

[[stage]]
name = "build"
run = ["pnpm build", "tar -czf build.tgz dist"]
upload = { name = "build", path = "build.tgz" }

[[stage]]
name = "e2e"
needs = ["build"]
download = ["build"]
matrix-from = { file = "tests/playwright.config.ts", after = "projects:", key = "project" }
run = "pnpm test:e2e --project={matrix.project}"
upload = { name = "e2e-{matrix.project}", path = "tests/test-results", when = "always" }
covers = ["tests/e2e/**/*.spec.ts"]
```

**Stage keys** (all optional except `name` and `run`):

| Key | Meaning |
|---|---|
| `run` | a command or a list, run in order with `bash -eo pipefail`; the first failure fails the attempt |
| `before` | commands run once before `run` (installs, starting services); not retried |
| `on-failure` | diagnostics run after a failed attempt (logs of a stack, …) |
| `retry` | `1` (default), `0` or `2` extra attempts |
| `covers` | globs of the test files this stage runs (`**` crosses directories, `{a,b}` alternates) |
| `needs` | stages that must pass first; a stage whose need failed is reported as not run, naming the cause |
| `on` | when it runs: `pr`, `main` (default both), `nightly`, `release`, `deploy` |
| `paths` | for a stage not on `pr`: also run it on a pull request that changes these paths |
| `setup` | toolchains: `go` (`go.mod`), `rust` (`rust-toolchain.toml` or stable), `node` (`.node-version`, `.nvmrc`, or `package.json`), `pnpm` (`packageManager`), `python`, `zig`, `buildx`, `docker` |
| `tools` | binaries through `taiki-e/install-action`, e.g. `["cargo-deny@0.22.1"]` |
| `apt` | Ubuntu packages |
| `env` | environment variables |
| `secrets` | names of repository secrets the commands may see; no others reach them |
| `runs-on`, `timeout` | runner label (default `ubuntu-24.04`) and minutes (default 20) |
| `matrix` | `{ key = [values] }` or `{ include = [{…}, …] }`; one job per entry, `{matrix.key}` is replaced in every string and `MATRIX_KEY` is set |
| `matrix-from` | `{ file, regex, after, key }`: matrix values read from a file (default regex: `name: "…"`) |
| `upload` | up to 3 `{ name, path, when = "success" \| "failure" \| "always", retention = 7 }` |
| `download` | up to 3 artifact names made by earlier stages |
| `environment`, `url` | for `deploy` stages and release `after` stages: the GitHub environment (and its URL) |
| `working-directory` | where commands run |

Stages are grouped into levels by `needs` (at most 5 deep); stages of one level run in parallel. Every stage's commands should also run locally the same way, so many repositories keep a `scripts/ci.sh <stage>` and call that.

**`[sync]`**: `test-files` (globs of what counts as a test; default `*.test.*`, `*.spec.*`, `*_test.go`, `test_*.py`, `*.bats`, `tests/*.rs`), `ignore`, and `allow-outside` (tests allowed outside `tests/`, such as Go tests next to their package).

**`[[release]]`**: one per kind of tag.

```toml
[[release]]
tag = "v*"                      # fnmatch on the tag name
version-from = "Cargo.toml"     # the tag must equal this version (Cargo.toml, package.json, or a command)
stages = ["static", "build"]    # stages to run first (they need no `on = ["release"]`)
artifacts = ["dist-amd64", "dist-arm64"]   # their uploads that hold the release files
assets = ["*.tar.gz", "*.deb"]  # files attached to the release (SHA256SUMS is added)
images = [{ name = "my-app", dockerfile = "Dockerfile", context = ".", platforms = "linux/amd64,linux/arm64" }]
after = ["crates-io"]           # stages after the release is published
latest = true                   # a tag with a suffix (v1.0.0-rc.1) is always a pre-release, never latest
attest = true
notes = "generate"
```

## Using it in a repository

1. `.github/workflows/ci.yml` is [`templates/ci.yml`](templates/ci.yml). The reconciler opens a pull request with it when it is missing or out of date.
2. `tests/ci.toml` as above (optional at first).
3. `.githooks/pre-push` is [`templates/pre-push`](templates/pre-push). It runs `[quick]` before every push. Enable it per clone with `git config core.hooksPath .githooks`, or once for every repository in your global git config.

## Setup (once)

1. Create a fine-grained personal access token. Set *Resource owner* to prabhask5 and *Repository access* to **All repositories**, with read and write on Administration, Contents, Pull requests, Workflows, Secrets, Variables and Issues. Store it as this repository's secret **`STANDARDS_TOKEN`**. It expires, so the reconciler failing hourly is the reminder to renew it.
2. Add **`NTFY_URL`** (a topic URL, e.g. `https://ntfy.sh/<a long random topic>`) and, for a protected topic, **`NTFY_TOKEN`**. The reconciler copies both into every repository.

## Changing it

`python3 -m unittest discover -s tests` runs the tests; `python3 ci/plan.py --check` in any repository checks its `tests/ci.toml` and the sync check. Run `python3 reconcile/reconcile.py` (no `--apply`) to see what a standard change would do to every repository before merging it. Every repository uses the pipeline at `@main`, so a merged change reaches all of them on their next run. That is why `main` here only changes through green pull requests, and why anything that would break an existing `tests/ci.toml` or the stub must stay backward compatible (add keys, never rename them).

## License

MIT, © Prabhas Kurapati.
