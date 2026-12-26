"""What a run says while it runs, to the dashboard and to nobody else (ARCHITECTURE.md § Live results).

A job sends each step that gets its machine ready as it begins and ends. Then it reads its test program's
output as it comes and sends the name and the verdict of each test that ends, a few at a time. It decides
nothing: the report of the program does, later. So a line that is not understood, a dashboard that is away or
one that nobody set up change nothing."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ADDRESS = "STANDARDS_DASHBOARD"  # a secret of the repository, so that no log names it
AUDIENCE = "standards-dashboard"
EVERY = 2.0       # seconds between two letters
PATIENCE = 4      # seconds the dashboard has to answer
GIVEN_UP = 3      # letters in a row that did not arrive

GOOD, BAD, LEFT = "passed", "failed", "skipped"
MARKS = {"✓": GOOD, "✔": GOOD, "ok": GOOD, "PASS": GOOD, "PASSED": GOOD, "FLAKY": GOOD, "✘": BAD, "✗": BAD, "✖": BAD, "×": BAD, "not ok": BAD,
         "FAIL": BAD, "FAILED": BAD, "ERROR": BAD, "TIMEOUT": BAD, "TMT": BAD, "SIGABRT": BAD, "SIGSEGV": BAD, "ABORT": BAD, "-": LEFT, "SKIPPED": LEFT, "skipped": LEFT}
TIME = {"ms": 0.001, "s": 1, "m": 60}
# How each program says that a test has ended: groups `mark`, `name`, and `n` with `unit` for its time.
LINES = {
    "nextest": re.compile(r"^\s+(?P<mark>PASS|FLAKY|FAIL|TIMEOUT|TMT|SIG\w+|ABORT) \[\s*(?:>\s*)?(?P<n>[\d.]+)(?P<unit>s)\](?: \(\s*\d+/\d+\))? \s*(?P<name>\S+ \S.*)$"),
    "playwright": re.compile(r"^\s+(?P<mark>✓|✘|-)\s+\d+ (?P<name>.+?)(?: \((?P<n>[\d.]+)(?P<unit>ms|s|m)\))?$"),
    "node-test": re.compile(r"^\s*(?P<mark>✔|✖) (?P<name>.+?) \((?P<n>[\d.]+)(?P<unit>ms|s)\)$"),
    "vitest": re.compile(r"^\s*(?P<mark>✓|×|❯) (?P<name>\S+\.\w+ .*?|.+?)\s+(?P<n>[\d.]+)(?P<unit>ms|s)$"),
    "jest": re.compile(r"^(?P<mark>PASS|FAIL) (?P<name>\S+)(?: \((?P<n>[\d.]+) (?P<unit>s|ms)\))?$"),
    "pytest": re.compile(r"^(?P<name>\S+::.+?) (?P<mark>PASSED|FAILED|ERROR|SKIPPED)\b"),
    "unittest": re.compile(r"^(?P<name>\w+ \([\w.]+\))(?:.*?) \.\.\. (?P<mark>ok|FAIL|ERROR|skipped)\b"),
    "ctest": re.compile(r"^\s*\d+/\d+ Test\s+#\d+: (?P<name>\S+) \.+\s*(?P<mark>Passed|\*\*\*\w+)\s+(?P<n>[\d.]+) (?P<unit>s)ec"),
}


def heard(runner: str, line: str) -> tuple[str, str, float] | None:
    """The test a line says has ended: (name, verdict, seconds)."""
    if runner == "go":
        if not line.startswith("{"):
            return None
        try:
            e = json.loads(line)
        except ValueError:
            return None
        verdict = {"pass": GOOD, "fail": BAD, "skip": LEFT}.get(e.get("Action"))
        return (f"{e.get('Package', '').rpartition('/')[2]}.{e['Test']}", verdict, e.get("Elapsed", 0)) if verdict and e.get("Test") else None
    m = LINES[runner].match(line.rstrip()) if runner in LINES else None
    if not m:
        return None
    mark, had = m["mark"], m.groupdict()
    verdict = MARKS.get(mark) or (GOOD if mark == "Passed" else BAD)
    return m["name"].strip(), verdict, float(had["n"]) * TIME[had["unit"]] if had.get("n") else 0


def _post(url: str, token: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "standards"})
    with urllib.request.urlopen(req, timeout=PATIENCE) as r:
        got = r.read()
    return json.loads(got) if got else {}


def begin(file: Path) -> None:
    """In the plan, which runs nothing of the repository's: shows the dashboard, with a word GitHub signs,
    which run this is, and keeps the word it gives back for the jobs."""
    address, ask, bearer = (os.environ.get(k, "") for k in (ADDRESS, "ACTIONS_ID_TOKEN_REQUEST_URL", "ACTIONS_ID_TOKEN_REQUEST_TOKEN"))
    if not (address and ask and bearer):
        return
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{ask}&audience={AUDIENCE}", headers={"Authorization": f"Bearer {bearer}"}), timeout=10) as r:
            signed = json.load(r)["value"]
        word = _post(f"{address.rstrip('/')}/hooks/run", signed, {})["token"]
        file.write_text(json.dumps({"token": word}))
        print("The dashboard follows this run.")
    except (OSError, ValueError, KeyError) as e:
        print(f"The dashboard does not follow this run ({type(e).__name__}).")


class Live:
    """One job's letters. `line` is given every line of its programs."""

    def __init__(self, address: str, token: str, about: dict, runner: str):
        self.url, self.token, self.about, self.runner = f"{address.rstrip('/')}/hooks/progress", token, about, runner
        self.waiting: list[tuple[str, str, float]] = []
        self.steps: list[tuple[str, float, bool, int]] = []
        self.doing = self.told = ""  # the step it is at, and the one that was said last
        self.lock, self.over, self.lost = threading.Lock(), threading.Event(), 0
        self.post = threading.Thread(target=self._send, daemon=True)
        self.post.start()

    def line(self, text: str) -> None:
        got = heard(self.runner, text)
        if got:
            self.test(*got)

    def test(self, name: str, verdict: str, seconds: float) -> None:
        with self.lock:
            self.waiting.append((name[:300], verdict, round(seconds, 2)))

    def does(self, step: str) -> None:
        with self.lock:
            self.doing = step[:200]

    def stepped(self, step) -> None:
        """A step has ended (providers.Step). What it printed is not sent: it is in the record."""
        with self.lock:
            self.steps.append((step.name[:200], round(step.seconds, 2), step.ok, step.attempts))
            self.doing = ""

    def _send(self) -> None:
        self._letter(False)  # it has started
        while not self.over.wait(EVERY) and self.lost < GIVEN_UP:
            self._letter(False)

    def _letter(self, ended: bool) -> None:
        with self.lock:
            some, self.waiting = self.waiting[:500], self.waiting[500:]
            steps, self.steps, doing = self.steps, [], self.doing
        if not some and not steps and doing == self.told and not ended and self.lost == 0 and getattr(self, "began", False):
            return
        self.began, self.told = True, doing
        try:
            _post(self.url, self.token, {**self.about, "doing": doing, "steps": steps, "tests": some, "ended": ended})
            self.lost = 0
        except (OSError, ValueError):
            self.lost += 1

    def close(self) -> None:
        self.over.set()
        self.post.join(timeout=PATIENCE + 1)
        if self.lost < GIVEN_UP:
            self._letter(True)


def follow(plan: Path | None, job: dict, runner: str) -> Live | None:
    """For a job of a run the dashboard follows; None everywhere else."""
    address = os.environ.get(ADDRESS)
    try:
        token = json.loads((plan.parent / "live.json").read_text())["token"] if address and plan else ""
    except (OSError, ValueError, KeyError):
        token = ""
    if not token:
        return None
    about = {"repository": os.environ.get("GITHUB_REPOSITORY", ""), "run_id": int(os.environ.get("GITHUB_RUN_ID") or 0), "job": job["id"], "suite": job.get("suite", job["id"])}
    return Live(address, token, about, runner)
