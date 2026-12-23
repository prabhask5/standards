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

Every test lives in `tests/`. `standards suites` lists them, and `standards check` runs what your change can affect, as CI does ([how to get the command](https://github.com/<owner>/standards#on-your-computer)).

```bash
<unit test command>
standards run <suite>       # <a suite that needs services: it starts them>
```

Before every push, `.githooks/pre-push` runs `standards check`. To skip it once, use `git push --no-verify`.

## CI

Pull requests run [standards](https://github.com/<owner>/standards). It finds the tests by itself; `tests/ci.toml` says what it cannot see. `standards wait` prints what failed, with the command that runs it alone. `ci / required` must pass before a pull request can merge.

## Releasing

<For repositories that ship: `standards release patch|minor|major`, or CI's "Run workflow" on GitHub. The version is worked out from the tags. Delete for repositories that don't release.>
