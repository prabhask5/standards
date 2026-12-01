#!/usr/bin/env python3
"""Run one stage of a pipeline: its commands, a retry when they fail, and a result to report.

Reads the stage (one entry of the plan, see plan.py) from $STAGE_JSON and writes
$RUNNER_TEMP/ci-results/<id>.json (outside the checkout), which the `required` job turns into the summary and the notification.

A stage that fails and then passes on its retry is *flaky*: it does not fail the build, but it
is reported as flaky everywhere (annotation, job summary, notification), with the first
attempt's errors, so it gets fixed instead of hidden.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

# Outside the checkout, so a formatter or linter run by a stage never sees these files.
RESULTS = Path(os.environ.get("CI_RESULTS_DIR") or Path(os.environ.get("RUNNER_TEMP", ".")) / "ci-results")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z\s+")
# Lines that usually say what went wrong, across the toolchains these repositories use.
ERROR_LINE = re.compile(
    r"(^error(\[E\d+\])?:|\berror:|^Error:|\bERROR\b|^FAIL\b|\bFAILED\b|--- FAIL:|panicked at|"
    r"AssertionError|assert(ion)? failed|Traceback \(most recent|^\s*[✗✘×]\s|"
    r"npm ERR!|ERR_[A-Z_]+|::error|Expected:|Received:|thread '.*' panicked|"
    r"\d+ (failed|failing)\b|exit (code|status) [1-9])",
    re.IGNORECASE,
)
NOISE = re.compile(r"(0 failed|0 failing|warning:|--no-error|error_on_|ignoring error)", re.IGNORECASE)
MAX_ERRORS = 12
MAX_LINE = 300


def clean(line: str) -> str:
    return TIMESTAMP.sub("", ANSI.sub("", line)).rstrip()


def error_lines(log: list[str]) -> list[str]:
    """The lines worth showing someone who did not open the log: error-looking lines first,
    otherwise the end of the output."""
    seen, out = set(), []
    for raw in log:
        line = clean(raw)
        if line and ERROR_LINE.search(line) and not NOISE.search(line):
            key = line.strip()
            if key not in seen:
                seen.add(key)
                out.append(line.strip()[:MAX_LINE])
        if len(out) >= MAX_ERRORS:
            break
    if not out:
        out = [clean(l).strip()[:MAX_LINE] for l in log[-15:] if clean(l).strip()]
    return out


FLAKY_COUNT = re.compile(r"^\s*(\d+) flaky\b", re.IGNORECASE)          # Playwright, Vitest
FLAKY_LINE = re.compile(r"^\s*(FLAKY|\[flaky\]|.*\bflaky\b.*›)", re.IGNORECASE)  # nextest, Playwright list


def reported_flaky(log: list[str]) -> list[str]:
    """Tests a passing run says needed their own retry (the test runner retried them itself)."""
    lines = [clean(l) for l in log]
    out: list[str] = []
    for i, line in enumerate(lines):
        if FLAKY_COUNT.match(line):
            # Playwright lists the flaky tests on the lines after "N flaky".
            for nxt in lines[i + 1:i + 1 + 10]:
                if not nxt.strip() or re.match(r"^\s*\d+ (passed|skipped|failed)", nxt):
                    break
                out.append(nxt.strip()[:MAX_LINE])
            if not out:
                out.append(line.strip())
        elif FLAKY_LINE.match(line) and "0 flaky" not in line:
            out.append(line.strip()[:MAX_LINE])
    return list(dict.fromkeys(out))[:MAX_ERRORS]


def escape_annotation(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def run(cmd: str, env: dict, cwd: str, log: list[str]) -> int:
    """Run one command in bash, streaming its output to the job log and keeping it."""
    print(f"\033[36m$ {cmd}\033[0m", flush=True)
    proc = subprocess.Popen(
        ["bash", "-eo", "pipefail", "-c", cmd], cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        log.append(line)
        if len(log) > 20000:  # keep memory bounded on very chatty stages
            del log[:5000]
    sys.stdout.flush()
    return proc.wait()


def attempt(commands: list[str], env: dict, cwd: str) -> tuple[bool, str, list[str]]:
    log: list[str] = []
    for cmd in commands:
        code = run(cmd, env, cwd, log)
        if code != 0:
            log.append(f"(command exited with status {code})\n")
            return False, cmd, log
    return True, "", log


def write(result: dict) -> None:
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{result['id']}.json").write_text(json.dumps(result, indent=2))


def summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as fh:
            fh.write(text)


def main() -> int:
    stage = json.loads(os.environ["STAGE_JSON"])
    sid, label = stage["id"], stage["label"]
    started = time.time()
    base = {"id": sid, "label": label, "stage": stage["name"], "attempts": 0, "errors": [],
            "failed_command": "", "first_errors": [], "duration": 0}
    # Written first, so a job killed by its timeout still leaves a truthful result behind.
    write({**base, "status": "failed",
           "errors": [f"The job stopped before the stage finished (timeout of {stage['timeout']} min, or cancelled)."]})

    # A stage whose prerequisite failed does not run: the report names the real cause.
    done = {}
    for f in RESULTS.glob("*.json"):
        try:
            r = json.loads(f.read_text())
            done.setdefault(r["stage"], []).append(r["status"])
        except (ValueError, KeyError):
            pass
    blocked = [n for n in stage["needs"] if n in done and any(s in ("failed", "skipped") for s in done[n])]
    if blocked:
        write({**base, "status": "skipped", "errors": [f"Not run: {', '.join(blocked)} failed."]})
        print(f"::notice title={label} skipped::{', '.join(blocked)} failed")
        return 1

    env = dict(os.environ)
    env.pop("STAGE_JSON", None)
    all_secrets = json.loads(env.pop("SECRETS_JSON", "{}") or "{}")
    for name in stage["secrets"]:
        if all_secrets.get(name):
            env[name] = all_secrets[name]
    env.update(stage["env"])
    env["CI_STAGE"] = stage["name"]
    cwd = stage.get("working-directory") or "."

    for cmd in stage["before"]:
        log: list[str] = []
        if run(cmd, env, cwd, log) != 0:
            errs = error_lines(log)
            write({**base, "status": "failed", "attempts": 0, "failed_command": cmd, "errors": errs,
                   "duration": round(time.time() - started)})
            print(f"::error title={label}: setup failed::{escape_annotation(cmd + chr(10) + chr(10).join(errs))}")
            return 1

    tries = 1 + int(stage.get("retry", 1))
    first: tuple[str, list[str]] | None = None
    for n in range(1, tries + 1):
        if n > 1:
            print(f"::group::Retry {n - 1} of {stage['name']} (attempt {n} of {tries})", flush=True)
        ok, failed_cmd, log = attempt(stage["run"], env, cwd)
        if n > 1:
            print("::endgroup::", flush=True)
        if ok:
            inner = reported_flaky(log)
            status = "passed" if first is None and not inner else "flaky"
            result = {**base, "status": status, "attempts": n, "duration": round(time.time() - started)}
            if inner and not first:
                result.update(first_errors=inner, failed_command="(the test runner retried these itself)")
                print(f"::warning title=Flaky: {label}::{escape_annotation(chr(10).join(inner))}")
                summary(f"### ⚠️ {label}: flaky tests passed on the runner's own retry\n\n```\n"
                        + "\n".join(inner) + "\n```\n")
            if first:
                result.update(failed_command=first[0], first_errors=first[1])
                msg = f"Failed on attempt 1 and passed on attempt {n}.\n$ {first[0]}\n" + "\n".join(first[1][:6])
                print(f"::warning title=Flaky: {label}::{escape_annotation(msg)}")
                summary(f"### ⚠️ {label} is flaky\n\nFailed on attempt 1, passed on attempt {n}.\n\n"
                        f"```\n$ {first[0]}\n" + "\n".join(first[1]) + "\n```\n")
            write(result)
            return 0
        errs = error_lines(log)
        if first is None:
            first = (failed_cmd, errs)
        for diag in stage["on-failure"]:
            print(f"::group::Diagnostics: {diag}", flush=True)
            run(diag, env, cwd, [])
            print("::endgroup::", flush=True)

    assert first is not None
    write({**base, "status": "failed", "attempts": tries, "failed_command": failed_cmd, "errors": errs,
           "first_errors": first[1], "duration": round(time.time() - started)})
    print(f"::error title={label} failed::{escape_annotation('$ ' + failed_cmd + chr(10) + chr(10).join(errs))}")
    summary(f"### ❌ {label} failed ({tries} attempt{'s' if tries > 1 else ''})\n\n```\n$ {failed_cmd}\n"
            + "\n".join(errs) + "\n```\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
