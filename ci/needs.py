#!/usr/bin/env python3
"""Before anything else in a stage's job: did every stage it needs pass?

Reads the stage from $STAGE_JSON and the results of earlier levels, as run_stage.py does. When a
stage it needs failed or did not run, it writes this stage's result as skipped ("Not run: build
failed.") and `run=false` to $GITHUB_OUTPUT, and the stage action skips its downloads, toolchains
and commands: no red job for an artifact that was never made, and no minutes spent setting up for
nothing. Otherwise `run=true`. It exits 0 either way: the gate reads the result and names the cause.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_stage  # noqa: E402


def main() -> int:
    stage = json.loads(os.environ["STAGE_JSON"])
    blocked = run_stage.skip_if_blocked(stage, run_stage.base_result(stage))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write(f"run={'false' if blocked else 'true'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
