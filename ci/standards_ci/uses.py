"""Which of standards' own functions a job ran (ARCHITECTURE.md § The canary).

It is written down with the job's record, so that a later change of standards can be tried on the suites that get to it,
and on no other. Nothing is kept by hand.

Each function is told of once, the first time it runs, which costs nothing that can be measured. Another program of
standards that a job starts writes what it ran into a folder it is given."""

from __future__ import annotations

import atexit
import json
import os
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]  # ci/
FOLDER = "STANDARDS_USES"
TOOL = 4  # one of Python's numbers for a tool that watches; the others are a debugger's, a profiler's and coverage's
_seen: set[str] = set()
_files: dict[str, str] = {}  # what a file is called here, or nothing where it is not standards'
_on = False


def _called(code) -> str:
    """`standards_ci/job.py:run`, `standards_ci/live.py:Live.line`: what a function inside another is in, is that one."""
    file = _files.get(code.co_filename)
    if file is None:
        p = Path(code.co_filename).resolve()
        file = _files[code.co_filename] = str(p.relative_to(HERE)) if p.is_relative_to(HERE) else ""
    name = code.co_qualname.split(".<")[0]
    return f"{file}:{name}" if file and not name.startswith("<") else ""


def _note(code, _at: int = 0):
    name = _called(code)
    if name:
        _seen.add(name)
    return sys.monitoring.DISABLE


def _profile(frame, event, _arg) -> None:
    if event == "call":
        name = _called(frame.f_code)
        if name:
            _seen.add(name)


def watch() -> None:
    """From here on what runs is known, in every thread."""
    global _on
    if _on:
        return
    if hasattr(sys, "monitoring"):  # Python 3.12
        if sys.monitoring.get_tool(TOOL):
            return
        sys.monitoring.use_tool_id(TOOL, "standards")
        sys.monitoring.register_callback(TOOL, sys.monitoring.events.PY_START, _note)
        sys.monitoring.set_events(TOOL, sys.monitoring.events.PY_START)
    else:
        sys.setprofile(_profile)
        threading.setprofile(_profile)
    _on = True
    if os.environ.get(FOLDER):
        atexit.register(_leave, os.environ[FOLDER])


def _leave(folder: str) -> None:
    try:
        (Path(folder) / f"{uuid.uuid4().hex}.json").write_text(json.dumps(sorted(_seen)))
    except OSError:
        pass  # whoever wanted to know is gone


def version() -> str:
    """The commit of standards that this is, or nothing where it is no checkout."""
    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def so_far() -> set[str]:
    return set(_seen)


def _anew(known: set[str]) -> set[str]:
    """From here on everything is told of again, as if only `known` had run. Gives back what was known until now."""
    was = set(_seen)
    _seen.clear()
    _seen.update(known)
    if _on and hasattr(sys, "monitoring"):
        sys.monitoring.restart_events()
    return was


class Job:
    """What ran while one job did, in this program and in those of standards it started."""

    def __enter__(self) -> "Job":
        self.before = _anew(set())
        self.folder = tempfile.TemporaryDirectory(prefix="standards-uses-")
        self.was = os.environ.get(FOLDER)
        os.environ[FOLDER] = self.folder.name
        self.names: set[str] = set()
        return self

    def __exit__(self, *_exc) -> None:
        self.names = set(_seen)
        for p in Path(self.folder.name).glob("*.json"):
            try:
                self.names |= set(json.loads(p.read_text()))
            except (OSError, ValueError):
                pass
        _anew(self.before)
        os.environ.pop(FOLDER, None)
        if self.was is not None:
            os.environ[FOLDER] = self.was
        self.folder.cleanup()


# ---- in a run's record: each name once, and each job a list of numbers ----------------------------------


def fold(record: dict) -> dict:
    names = sorted({n for j in record["jobs"] for n in j.get("uses", ())} | set(record.get("uses", ())))
    if not names:
        return record
    at = {n: i for i, n in enumerate(names)}
    return {**record, "functions": names, "uses": sorted(at[n] for n in record.get("uses", ())),
            "jobs": [{**j, "uses": sorted(at[n] for n in j["uses"])} if j.get("uses") else j for j in record["jobs"]]}


def unfold(record: dict) -> dict:
    names = record.get("functions")
    if not names:
        return record
    return {**{k: v for k, v in record.items() if k != "functions"}, "uses": [names[i] for i in record.get("uses", ())],
            "jobs": [{**j, "uses": [names[i] for i in j["uses"]]} if j.get("uses") else j for j in record["jobs"]]}
