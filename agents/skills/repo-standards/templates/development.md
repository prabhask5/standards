# Developing <project>

How to work on <project> locally. `CLAUDE.md` covers the architecture and the rules; this page covers the commands.

## Prerequisites

| Tool | Version | Why |
|---|---|---|
| <e.g. Node> | <from .node-version> | <the web app> |
| Docker | 24+ | the services in `dev/` |

## Setup

```bash
git clone https://github.com/<owner>/<project> && cd <project>
git config core.hooksPath .githooks     # the pre-push checks (skip if your global git config sets it)
<install command>
```

## Local infrastructure (`dev/`)

<What dev/ starts (databases, a fake API, …), how to start and stop it, the ports it uses, and where its credentials come from. Delete this section if dev/ doesn't exist.>

```bash
docker compose -f dev/compose.yml up -d
docker compose -f dev/compose.yml down -v   # stop and wipe
```

## Running it

```bash
<run command>
```

<Where to open it, sample configuration, environment variables that matter in development.>

## Tests

Every test lives in `tests/`, and `tests/ci.toml` says which CI stage runs it. A new test file must match a stage's `covers`, or CI fails. That way no test can sit unrun.

```bash
<unit test command>
<other suites, and what they need running>
```

Before every push, `.githooks/pre-push` runs the quick checks from `tests/ci.toml` (`[quick]`): <list>. To skip it once, use `git push --no-verify`.

## CI

Pull requests run the shared pipeline from [<owner>/standards](https://github.com/<owner>/standards). Each stage of `tests/ci.toml` shows as its own check. A failed stage is retried once, and one that passes on the retry is marked flaky. `ci / required` must pass before a pull request can merge.

## Releasing

<For repositories that ship: bump the version in <file>, merge, then `git tag vX.Y.Z && git push origin vX.Y.Z`. The pipeline builds, publishes the GitHub release (and the image on GHCR), and notifies. Delete for repositories that don't release.>
