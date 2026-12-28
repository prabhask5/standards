"""The run record: what a run leaves in the results store (ARCHITECTURE.md § The run record).

One JSON object per run. The schema only grows: a field is added, never renamed or removed, and
`validate` accepts records of every earlier `version`. The standards dashboard and `standards why` read it.
"""

from __future__ import annotations

RECORD_VERSION = 1
VERDICTS = ("passed", "failed", "flaky", "quarantined", "skipped", "timed-out")
OWNERS = ("repository", "standards")
OUTCOMES = ("passed", "failed", "pending")

# field -> type, for the run, each job, each test and each provider step
RUN = {"version": int, "repository": str, "run_id": str, "commit": str, "ref": str, "mode": str,
       "started": str, "ended": str, "outcome": str, "jobs": list}
JOB = {"id": str, "suite": str, "tier": int, "runner_seconds": (int, float), "queue_seconds": (int, float),
       "tests": list, "steps": list}
TEST = {"name": str, "seconds": (int, float), "verdict": str, "attempts": int}
STEP = {"name": str, "owner": str, "seconds": (int, float), "ok": bool}
OPTIONAL_JOB = {"cache_hits": int, "cache_misses": int, "gateway_misses": list, "changed_lines": dict,
                "runner": str, "ended_seconds": (int, float), "images": list,
                "uses": list,  # which of standards' own functions it ran, as numbers of the run's `functions` (uses.py)
                "standards": str,  # and which version of it
                "reused": str, "took": (int, float)}  # the run of the pull request it was taken over from, and what it took there
OPTIONAL_TEST = {"file": str, "line": int, "message": str, "output": str, "command": str}
OPTIONAL_STEP = {"attempts": int, "error": str}


def _check(obj, schema: dict, optional: dict, where: str, problems: list[str]) -> None:
    if not isinstance(obj, dict):
        problems.append(f"{where}: must be an object")
        return
    for key, typ in schema.items():
        if key not in obj:
            problems.append(f"{where}.{key}: missing")
        elif not isinstance(obj[key], typ) or isinstance(obj[key], bool) and typ is not bool:
            problems.append(f"{where}.{key}: wrong type")
    for key, typ in optional.items():
        if key in obj and not isinstance(obj[key], typ):
            problems.append(f"{where}.{key}: wrong type")


def validate(record: dict) -> list[str]:
    """Every problem with a record; an empty list for a good one. Unknown fields are allowed."""
    problems: list[str] = []
    _check(record, RUN, {}, "run", problems)
    if problems:
        return problems
    if not 1 <= record["version"] <= RECORD_VERSION:
        problems.append(f"run.version: {record['version']} is not a known version")
    if record["outcome"] not in OUTCOMES:
        problems.append(f"run.outcome: {record['outcome']!r} not one of {', '.join(OUTCOMES)}")
    for i, job in enumerate(record["jobs"]):
        w = f"jobs[{i}]"
        _check(job, JOB, OPTIONAL_JOB, w, problems)
        if not isinstance(job, dict):
            continue
        for j, test in enumerate(job.get("tests", [])):
            _check(test, TEST, OPTIONAL_TEST, f"{w}.tests[{j}]", problems)
            if isinstance(test, dict) and test.get("verdict") not in VERDICTS:
                problems.append(f"{w}.tests[{j}].verdict: {test.get('verdict')!r} not one of {', '.join(VERDICTS)}")
        for j, step in enumerate(job.get("steps", [])):
            _check(step, STEP, OPTIONAL_STEP, f"{w}.steps[{j}]", problems)
            if isinstance(step, dict) and step.get("owner") not in OWNERS:
                problems.append(f"{w}.steps[{j}].owner: {step.get('owner')!r} not one of {', '.join(OWNERS)}")
    return problems


def outcome(record: dict) -> str:
    """The gate's answer (spec § 7.1): failed only for the repository's own failures; a failed
    standards step with no failure of the repository's is pending (re-run), never failed."""
    repo_failed = standards_failed = False
    for job in record["jobs"]:
        for t in job["tests"]:
            if t["verdict"] in ("failed", "timed-out"):
                repo_failed = True
        for s in job["steps"]:
            if not s["ok"]:
                if s["owner"] == "repository":
                    repo_failed = True
                else:
                    standards_failed = True
    if repo_failed:
        return "failed"
    return "pending" if standards_failed else "passed"
