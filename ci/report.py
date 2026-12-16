#!/usr/bin/env python3
"""The `required` gate: merge every stage's result, write the run summary, notify, set the verdict.

Reads $PLAN_JSON (from plan.py), $RUNNER_TEMP/ci-results/*.json (from run_stage.py) and $JOBS_JSON (the
results GitHub gives the level jobs, to catch jobs that never ran a stage). Exits 1 unless
every planned stage passed (flaky counts as passed) and the sync check was clean.

When $CANCELLED is true (the pipeline's `cancelled` job ran: a newer push to the pull request
replaced the run, or someone cancelled it) the verdict is "cancelled": no notification (after a
newer push, that run reports), and still exit 1, so nothing merges on a run that did not finish.

Notifications go to ntfy when the NTFY_URL secret is set (a topic URL such as
https://ntfy.sh/my-topic; NTFY_TOKEN for a protected topic).
"""

from __future__ import annotations

import base64
import email.utils
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ICON = {"passed": "✅", "flaky": "⚠️", "failed": "❌", "skipped": "⏭️", "missing": "❌", "cancelled": "⏹️",
        "not run": "⏹️"}

CANCELLED_NOTE = ("This run was cancelled: a newer push to the pull request replaced it, or someone cancelled it "
                  "by hand. Nothing was notified (after a newer push, that run reports), and `ci / required` "
                  "does not pass on this run.")


def load_results(plan: dict) -> list[dict]:
    found = {}
    results_dir = Path(os.environ.get("CI_RESULTS_DIR") or Path(os.environ.get("RUNNER_TEMP", ".")) / "ci-results")
    for f in results_dir.glob("*.json"):
        try:
            r = json.loads(f.read_text())
            found[r["id"]] = r
        except (ValueError, KeyError):
            continue
    out = []
    scope = plan.get("level_stages") if os.environ.get("SCOPE") == "levels" else plan.get("stages")
    for sid in scope or []:
        out.append(found.get(sid) or {"id": sid, "label": sid, "stage": sid, "status": "missing",
                                      "errors": ["The job did not start or did not report (see its log)."]})
    return out


def as_cancelled(results: list[dict]) -> list[dict]:
    """The results of a cancelled run: a stage the cancel stopped, or that never started, is
    `not run`, not failed. What finished keeps its result, a real failure included."""
    out = []
    for r in results:
        if r["status"] == "missing" or (r["status"] == "failed" and r.get("unfinished")):
            why = "Stopped when the run was cancelled." if r.get("unfinished") else "Not run: the run was cancelled."
            r = {**r, "status": "not run", "errors": [why]}
        out.append(r)
    return out


def context() -> dict:
    env = os.environ
    repo = env.get("GITHUB_REPOSITORY", "")
    event = env.get("GITHUB_EVENT_NAME", "")
    ref = env.get("GITHUB_REF_NAME", "")
    pr = env.get("PR_NUMBER", "")
    url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo}/actions/runs/{env.get('GITHUB_RUN_ID', '')}"
    where = f"#{pr}" if pr else ref
    return {"repo": repo, "name": repo.split("/")[-1], "event": event, "where": where, "url": url,
            "pr_url": env.get("PR_URL", ""),
            "title": env.get("PR_TITLE") or env.get("HEAD_COMMIT_MESSAGE", "").split("\n")[0]}


def verdict(plan: dict, results: list[dict], extra: dict) -> tuple[str, list[dict], list[dict]]:
    failed = [r for r in results if r["status"] in ("failed", "missing", "skipped")]
    flaky = [r for r in results if r["status"] == "flaky"]
    for name, status in extra.items():
        if status not in ("success", "skipped", ""):
            failed.append({"label": name, "stage": name, "status": "failed",
                           "errors": [f"The {name} job ended with '{status}' (see its log)."]})
    # A release whose gate passed must have been published; a skipped publish is a failure.
    if plan.get("release") and extra.get("required") == "success" and extra.get("publish") == "skipped":
        failed.append({"label": "publish", "stage": "publish", "status": "failed",
                       "errors": ["The release passed its stages but the publish job did not run: nothing was released."]})
    if plan.get("sync"):
        failed.insert(0, {"label": "ci-sync", "stage": "ci-sync", "status": "failed",
                          "errors": [f"{s['file']}: {s['message']}" for s in plan["sync"]]})
    return ("failed" if failed else "flaky" if flaky else "passed"), failed, flaky


def by_outage(failed: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    """Failures an outside service caused (run_stage.py's `outage`), grouped by it, and the rest:
    eight jobs that Docker Hub turned away are one line, not eight."""
    groups: dict[str, list[dict]] = {}
    rest = []
    for r in failed:
        if r.get("outage"):
            groups.setdefault(r["outage"], []).append(r)
        else:
            rest.append(r)
    return groups, rest


def all_failed_tests(failed: list[dict]) -> list[tuple[str, dict]]:
    """Every test that failed, in every stage that failed: (stage, test)."""
    return [(r["label"], t) for r in failed for t in r.get("failed_tests") or []]


def annotate_failures(failed: list[dict]) -> None:
    """One annotation on the gate naming every failure of the run: `gh run view` shows it first,
    so an agent waiting on CI sees all of them at once, not the first one it opens."""
    groups, rest = by_outage(failed)
    tests = all_failed_tests(rest)
    lines = [f"{t['name']} ({stage})\n  $ {t['repro']}" for stage, t in tests[:40]]
    if len(tests) > 40:
        lines.append(f"… and {len(tests) - 40} more (the run summary has them all)")
    lines += [f"{r['label']}: $ {r.get('failed_command', '')}\n  {(r.get('errors') or [''])[0]}"
              for r in rest if not r.get("failed_tests")]
    lines += [f"{cause}: {', '.join(r['label'] for r in rs)}" for cause, rs in groups.items()]
    if not lines:
        return
    what = f"{len(tests)} test{'s' * (len(tests) != 1)} failed" if tests else "stages failed"
    print(f"::error title=CI: {what} in {len(failed)} stage{'s' * (len(failed) != 1)}::"
          + "\n".join(lines).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A"))


def jobs(n: int) -> str:
    return f"{n} job{'s' * (n != 1)}"


def write_summary(plan: dict, results: list[dict], state: str, failed: list[dict], flaky: list[dict]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = [f"## {ICON[state]} {plan.get('mode', 'ci')}: {state}\n"]
    if state == "cancelled":
        lines.append(CANCELLED_NOTE + "\n")
    lines += ["| | Stage | Attempts | Time |", "|---|---|---|---|"]
    for r in results:
        lines.append(f"| {ICON.get(r['status'], '?')} | {r['label']} | {r.get('attempts', 0)} | {r.get('duration', 0)}s |")
    if plan.get("sync"):
        lines.append("| ❌ | ci-sync (tests/ vs tests/ci.toml) | | |")
    groups, rest = by_outage(failed)
    for cause, rs in groups.items():
        lines += [f"\n### 🌐 {cause} ({jobs(len(rs))})",
                  "Not the code: each was tried again after a wait and still failed. Re-run the failed jobs once it is back.\n"]
        lines += [f"- {r['label']}" + (f": `{r['errors'][0]}`" if r.get("errors") else "") for r in rs]
    tests = all_failed_tests(rest)
    if tests:
        lines += [f"\n### ❌ {len(tests)} failed test{'s' * (len(tests) != 1)}",
                  "Each with the command that runs it alone.\n", "| Stage | Test | Run it alone |", "|---|---|---|"]
        lines += [f"| {stage} | {t['name']} | `{t['repro']}` |" for stage, t in tests[:100]]
    for r in rest:
        lines += [f"\n### ❌ {r['label']}", "```"]
        for cmd in r.get("failed_commands") or ([r["failed_command"]] if r.get("failed_command") else []):
            lines.append(f"$ {cmd}")
        lines += r.get("errors", [])[:12 if not r.get("failed_tests") else 48] + ["```"]
    survived = [r for r in results if r.get("outages") and r.get("status") in ("passed", "flaky")]
    if survived:
        lines.append("\n### 🌐 Passed after an outage")
        lines += [f"- {r['label']}: {'; '.join(dict.fromkeys(r['outages']))}" for r in survived]
    for r in flaky:
        how = "retried by the test runner" if r.get("attempts") == 1 else f"passed on attempt {r.get('attempts')}"
        lines += [f"\n### ⚠️ {r['label']} (flaky: {how})", "```"]
        lines += ([f"$ {r['failed_command']}"] if r.get("failed_command") else []) + r.get("first_errors", [])[:8] + ["```"]
    with open(path, "a") as fh:
        fh.write("\n".join(lines) + "\n")


def short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def message(plan: dict, ctx: dict, state: str, failed: list[dict], flaky: list[dict], results: list[dict]) -> tuple[str, str, str, str]:
    """A notification that reads well as plain text on a phone: ntfy draws the tag's emoji before
    the title, so the title carries no icon of its own, and nothing relies on Markdown."""
    mode = plan.get("mode", "ci")
    what = {"ci": "CI", "nightly": "Nightly", "deploy": "Deploy",
            "release": f"Release {(plan.get('release') or {}).get('tag', '')}".strip()}[mode]
    groups, rest = by_outage(failed)
    if state == "failed":
        names = list(groups) + [r["label"] for r in rest]
        head = f"{what} failed: {names[0]}" + (f" +{len(names) - 1}" if len(names) > 1 else "")
    elif state == "flaky":
        head = f"{what} passed, {len(flaky)} flaky"
    else:
        head = f"{what} published" if mode == "release" else f"{what} passed"
    title = f"{ctx['name']} · {ctx['where']} · {head}"

    lines = [short(ctx["title"], 90)] if ctx["title"] else []
    for cause, rs in groups.items():
        lines.append(f"✗ {cause} ({jobs(len(rs))}), not the code:")
        lines.append(f"   {short(', '.join(r['label'] for r in rs), 110)}")
    for r in rest[:3]:
        cmd = r.get("failed_command", "")
        tests = r.get("failed_tests") or []
        if tests:
            names = ", ".join(t["name"] for t in tests[:3]) + (f" +{len(tests) - 3}" if len(tests) > 3 else "")
            lines.append(f"✗ {r['label']}: {len(tests)} test{'s' * (len(tests) != 1)} failed")
            lines.append(f"   {short(names, 110)}")
            continue
        lines.append(f"✗ {r['label']}" + (f"  ›  {short(cmd, 60)}" if cmd else ""))
        for err in (r.get("errors") or [])[:2]:
            lines.append(f"   {short(err, 110)}")
    if len(rest) > 3:
        lines.append(f"✗ and {len(rest) - 3} more")
    for r in flaky[:3]:
        lines.append(f"⚠ {r['label']} passed on retry")
        first = (r.get("first_errors") or [""])[0]
        if first:
            lines.append(f"   {short(first, 110)}")
    ok = [r["label"] for r in results if r.get("status") == "passed"]
    if ok:
        shown = " · ".join(ok[:6]) + (f" · +{len(ok) - 6}" if len(ok) > 6 else "")
        lines.append(f"✓ {shown}")
    tags = {"passed": "white_check_mark", "flaky": "warning", "failed": "x"}[state]
    priority = {"passed": "2", "flaky": "3", "failed": "4"}[state]
    return title, "\n".join(lines), tags, priority


def notify(title: str, body: str, tags: str, priority: str, click: str, pr_url: str = "") -> None:
    url = os.environ.get("NTFY_URL", "").strip()
    if not url:
        print("No NTFY_URL secret: no notification sent.")
        return
    # HTTP headers are Latin-1; ntfy decodes RFC 2047 encoded words for anything else.
    if not title.isascii():
        title = "=?UTF-8?B?" + base64.b64encode(title.encode()).decode() + "?="
    actions = f"view, View run, {click}, clear=true"
    if pr_url:
        actions += f"; view, Open PR, {pr_url}, clear=true"
    headers = {"Title": title, "Tags": tags, "Priority": priority, "Click": click, "Actions": actions}
    if os.environ.get("NTFY_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['NTFY_TOKEN']}"
    req = urllib.request.Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    # ntfy.sh answers 429 when a topic gets many messages at once (seen in moi, devbox and
    # distributed-stock-exchange), and a runner's network can drop: try again, as ntfy says.
    last = None
    for attempt in range(1, NOTIFY_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                print(f"Notified ntfy ({resp.status}{f', attempt {attempt}' if attempt > 1 else ''}).")
                return
        except urllib.error.HTTPError as e:
            last = e
            if e.code != 429 and e.code < 500:
                break  # a refusal (a wrong token, a bad topic) does not change by asking again
            wait = retry_after(e.headers.get("Retry-After"), attempt)
        except Exception as e:  # the network, a timeout
            last = e
            wait = retry_after(None, attempt)
        if attempt < NOTIFY_ATTEMPTS:
            print(f"Notification not sent ({last}); trying again in {wait:.0f} s.")
            SLEEP(wait)
    # a notification must never fail the build
    print(f"::warning title=Notification not sent::{last}")


NOTIFY_ATTEMPTS = 4
SLEEP = time.sleep


def retry_after(header: str | None, attempt: int) -> float:
    """Seconds to wait: the server's Retry-After (seconds or an HTTP date) when it gives one, at most a
    minute, else 5, 15, 30."""
    if header:
        try:
            return min(60.0, max(0.0, float(header)))
        except ValueError:
            try:
                when = email.utils.parsedate_to_datetime(header)
                return min(60.0, max(0.0, when.timestamp() - time.time()))
            except (TypeError, ValueError):
                pass
    return (5.0, 15.0, 30.0)[min(attempt, 3) - 1]


def main() -> int:
    plan = json.loads(os.environ.get("PLAN_JSON") or "{}")
    extra = json.loads(os.environ.get("EXTRA_JSON") or "{}")
    if plan.get("skip") and not plan.get("stages"):
        print(f"Nothing ran: {plan['skip']}.")
        return 0
    results = load_results(plan)
    if os.environ.get("CANCELLED") == "true":
        results = as_cancelled(results)
        # The other jobs' conclusions are the cancel's, not failures: only what really failed is shown.
        _, failed, flaky = verdict(plan, results, {})
        failed = [r for r in failed if r["status"] == "failed"]
        write_summary(plan, results, "cancelled", failed, flaky)
        print(CANCELLED_NOTE.replace("`", ""))
        return 1
    state, failed, flaky = verdict(plan, results, extra)
    write_summary(plan, results, state, failed, flaky)
    annotate_failures([r for r in failed if r.get("status") == "failed"])
    ctx = context()
    title, body, tags, priority = message(plan, ctx, state, failed, flaky, results)
    print(title)
    print(body)
    policy = os.environ.get("NOTIFY", "all")
    if policy == "all" or (policy == "problems" and state != "passed") or (policy == "failures" and state == "failed"):
        notify(title, body, tags, priority, ctx["url"], ctx["pr_url"])
    return 1 if state == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
