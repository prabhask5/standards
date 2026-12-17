# Developing the standards

`CLAUDE.md` covers the rules; this page covers the commands.

## Prerequisites

Python 3.11 or newer (the scripts use only the standard library; the reconciler also needs `pynacl` to seal secrets) and [actionlint](https://github.com/rhysd/actionlint) for the workflows (`pip install actionlint-py`).

## Setup

```bash
git clone https://github.com/prabhask5/standards && cd standards
git config core.hooksPath .githooks   # the pre-push checks (skip if your global git config sets it)
pip install pynacl actionlint-py
```

## Tests

```bash
python3 -m unittest discover -s tests -v                 # plan, run_stage, report, reconcile
node --test tests/webhook.test.mjs tests/webhook-setup.test.mjs   # the webhook Worker and its setup (Node 20+)
actionlint .github/workflows/*.yml templates/ci.yml
python3 ci/plan.py --check --root ../some-repository     # a real repository's tests/ci.toml and sync check
echo '{"cwd": "../some-repository", "tool_input": {"command": "scripts/ci.sh"}}' | agents/hooks/tests-stay-in-ci.py; echo $?   # the agent hook: 2 refuses
```

Every test lives in `tests/`, and `tests/ci.toml` says which CI stage runs it.

## Trying a standard change

```bash
GITHUB_TOKEN=<a token like STANDARDS_TOKEN> python3 reconcile/reconcile.py               # what would change, everywhere
GITHUB_TOKEN=... python3 reconcile/reconcile.py --repo <name> --only ruleset            # one repository, one step
```

Without `--apply` nothing changes. Merged changes to `standard.toml`, `reconcile/` or `templates/` run the reconciler at once; it also runs every six hours (from the webhook's Cloudflare cron, with GitHub's cron as a fallback), and on demand from the Actions tab (one repository, or a dry run).

## CI

This repository's CI runs the pipeline from the commit under test (`.github/workflows/ci.yml`). Every other repository uses `@main`, so `ci / required` must pass before anything merges here.
