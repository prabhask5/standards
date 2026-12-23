#!/usr/bin/env python3
"""`standards`, version 2: the one program for CI and local runs (docs/v2/spec.md § 4).

Phase 0 has the commands that need no runner:

    standards.py check-config [--root DIR]     # tests/ci.toml v2 and the suites found; exit 1 on a mistake
    standards.py plan --mode pr|main|nightly|release [--root DIR] [--tests FILE] [--history FILE]
                      [--standard standard.toml] [--untrusted]
    standards.py record FILE                   # validate a run record; print its outcome

`--standard` is the file whose `[ci.backends]` says where jobs run (GitHub-hosted runners or the
owner's server); `--untrusted` is a fork's or a stranger's pull request, kept on GitHub-hosted runners.
`--tests` is JSON {suite: [test, …]}; `--history` is JSON {"suite::test": {"durations": […], …}}.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from standards_v2 import backends  # noqa: E402
from standards_v2 import config  # noqa: E402
from standards_v2 import discover  # noqa: E402
from standards_v2 import optimize  # noqa: E402
from standards_v2 import plan as planner  # noqa: E402
from standards_v2 import record  # noqa: E402


def _history(path: str | None) -> dict[str, optimize.TestHistory]:
    if not path:
        return {}
    raw = json.loads(Path(path).read_text())
    return {k: optimize.TestHistory(**v) for k, v in raw.items()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="standards")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check-config")
    c.add_argument("--root", default=".")
    p = sub.add_parser("plan")
    p.add_argument("--root", default=".")
    p.add_argument("--mode", required=True, choices=planner.MODES)
    p.add_argument("--tests")
    p.add_argument("--history")
    p.add_argument("--standard")
    p.add_argument("--untrusted", action="store_true")
    r = sub.add_parser("record")
    r.add_argument("file")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "check-config":
            root = Path(args.root)
            suites = discover.suites(root, config.load(root))
            for s in suites.values():
                origin = "declared" if s.declared else "found"
                print(f"{s.name:<16} {s.runner or s.scenario or s.run or '-':<16} tier {planner.tier(s)}  {origin}")
            return 0
        if args.cmd == "plan":
            tests = json.loads(Path(args.tests).read_text()) if args.tests else None
            settings = tomllib.loads(Path(args.standard).read_text()).get("ci", {}).get("backends") if args.standard else None
            out = planner.plan(Path(args.root), args.mode, tests, _history(args.history), settings, not args.untrusted)
            print(json.dumps(out, indent=2))
            return 0
        rec = json.loads(Path(args.file).read_text())
        problems = record.validate(rec)
        for problem in problems:
            print(problem, file=sys.stderr)
        if problems:
            return 1
        print(record.outcome(rec))
        return 0
    except backends.BackendError as e:
        for problem in str(e).splitlines():
            print(f"::error file=standard.toml::{problem}", file=sys.stderr)
        return 1
    except config.ConfigError as e:
        for problem in e.problems:
            print(f"::error file=tests/ci.toml::{problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
