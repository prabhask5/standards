"""The review of a change by an agent that did not write it (ARCHITECTURE.md § The review).

    standards review        what to give the fresh agent: what to read, what to look for, what to write
    standards wait          posts what it wrote, after the push, as one comment and the status `standards/review`

The review is the file .qa/review.json, in a folder git ignores. No model runs in CI and no key is stored.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import changes, coverage, github, pictures

MARK = "<!-- standards:review -->"
STATUS = "standards/review"
FILE, LOG = ".qa/review.json", ".qa/log.json"
SMALL = 10  # lines of code: a change of no more is not worth a reviewer
STATES = ("fixed", "left", "open")

BRIEF = """You are reviewing a change you did not write. Do not change any file but {file}.

The change: `git diff {since}..{head}` in {root} ({files} files){again}
Read first: the repository's CLAUDE.md, and the parts of ARCHITECTURE.md or docs/spec that the change touches.

Look for, in this order:
1. Behaviour that is wrong: read each changed function with its callers. Try the inputs nobody mentioned: empty, missing, huge, twice, at the same time, in another time zone, after a failure halfway.
2. What the change breaks elsewhere: other callers, stored data, an interface somebody reads, the version before this one.
3. Tests: for each new behaviour, is there a test that fails without it? Take one away in your head (invert a condition, drop a line) and say whether a test would notice. `standards check --cover` lists the lines no test runs. A test that repeats the code, or asserts only that something was called, does not count.
4. Security and lost work: what comes from outside, what is deleted, what reaches a log.
5. The repository's own rules, and documentation the change made untrue.
6. The pictures in .qa/pictures, where a screen changed: open each. What is cut off, overlaps, cannot be read, or shows an error?
Not style, not names, not what a linter says, and nothing you did not check in the code: open the file and make sure before you write it down.

Then write {file}:
{{"commit": "{head}", "agent": "<what you are>", "summary": "<two sentences: what the change does, and whether you would merge it>",
 "findings": [{{"file": "src/x.go", "line": 12, "severity": "must|should|note", "text": "<what goes wrong, with the input that shows it>", "state": "open", "why": ""}}]}}
`must` is a bug, a lost safeguard or a missing test of the change's main behaviour. An empty list is a fine answer.
"""


def keep_out(root: Path, make: bool = False) -> None:
    """What agents leave in .qa never becomes part of a commit, also where the repository does not ignore it."""
    own = root / ".qa/.gitignore"
    if make:
        own.parent.mkdir(exist_ok=True)
    if own.parent.is_dir() and not own.exists():
        own.write_text("*\n")


def load(root: Path) -> dict | None:
    """The review, or None when there is none or it is not one."""
    try:
        d = json.loads((root / FILE).read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and re.fullmatch(r"[0-9a-f]{7,40}", str(d.get("commit", ""))) and isinstance(d.get("findings"), list) else None


def problems(d: dict) -> list[str]:
    out = [] if d.get("summary") else ["`summary` is empty"]
    for i, f in enumerate(d["findings"], 1):
        if not isinstance(f, dict) or not f.get("text"):
            out.append(f"finding {i} has no text")
        elif f.get("state") not in STATES:
            out.append(f"finding {i}: `state` is one of {', '.join(STATES)}")
        elif f["state"] == "left" and not f.get("why"):
            out.append(f"finding {i} was left without a `why`")
    return out


def code_lines(root: Path, since: str, to: str = "HEAD") -> int:
    """How many lines of code, tests included, differ: added and removed ones."""
    total = 0
    for row in changes.git(root, "diff", "--numstat", since, to).splitlines():
        added, removed, name = row.split("\t", 2)
        if added != "-" and coverage.CODE.search(name) or name.endswith((".sh", ".sql", ".toml", ".yml")) and added != "-":
            total += int(added) + int(removed)
    return total


def due(root: Path, base: str | None, head: str) -> str | None:
    """Why a review is still to be made, or None. What was fixed after a review is small, or reviewed again."""
    if not base or code_lines(root, base, head) <= SMALL:
        return None
    d = load(root)
    if not d:
        return "no fresh agent has reviewed this change"
    bad = problems(d)
    if bad:
        return f"{FILE} is not complete: {'; '.join(bad)}"
    if any(f["state"] == "open" for f in d["findings"]):
        return f"{sum(f['state'] == 'open' for f in d['findings'])} findings of the review are open: fix each, or set its state to `left` and say why"
    if not head.startswith(d["commit"]) and code_lines(root, d["commit"], head) > SMALL:
        return f"the review read {d['commit'][:7]}, and more than {SMALL} lines changed since"
    return None


def left(root: Path, base: str | None, head: str) -> list[str]:
    """What the change still lacks: its review, the pictures of its screens."""
    return [w for w in (due(root, base, head), pictures.due(root, base, head)) if w]


def brief(root: Path, base: str, head: str) -> str:
    """What the fresh agent is given."""
    d = load(root)
    since, again = base, "."
    if d and d["commit"][:7] != head[:7] and changes.git(root, "cat-file", "-t", d["commit"]).strip() == "commit":
        since = d["commit"]
        again = f", which is what changed since the last review. {FILE} has that review: keep its findings, see for yourself that each one marked fixed is, and add what is new."
    files = len([x for x in changes.git(root, "diff", "--name-only", since, head).splitlines() if x])
    return BRIEF.format(file=FILE, since=since[:12], head=head, root=root, files=files, again=again)


def comment(d: dict | None, tried: list, head: str, small: bool = False) -> str:
    if d is None:
        said = "Too small for a review by a second agent." if small else "**No fresh agent has reviewed this change.**"
        return f"{MARK}\n### Review\n\n{said}"
    out = [MARK, f"### Review by a fresh agent ({d.get('agent') or 'unnamed'})", "", d.get("summary", ""), ""]
    if not head.startswith(d["commit"]):
        out += [f"_It read `{d['commit'][:7]}`; what came after is small._", ""]
    order = {"open": 0, "left": 1, "fixed": 2}
    for f in sorted(d["findings"], key=lambda f: order.get(f.get("state"), 0)):
        at = f"`{f['file']}{':' + str(f['line']) if f.get('line') else ''}` " if f.get("file") else ""
        mark = {"fixed": "✅ fixed", "left": "➖ left", "open": "❗ open"}.get(f.get("state"), "❗ open")
        out.append(f"- {mark} · {f.get('severity', 'note')} · {at}{f.get('text', '')}" + (f" _{f['why']}_" if f.get("why") else ""))
    if not d["findings"]:
        out.append("It found nothing to change.")
    if tried:
        out += ["", "<details><summary>What was run and tried</summary>", ""]
        out += [f"- {t.get('what', '')}{': ' + t['result'] if t.get('result') else ''}" if isinstance(t, dict) else f"- {t}" for t in tried[:40]]
        out.append("</details>")
    out += ["", "<sub>An agent's word, not an approval.</sub>"]
    return "\n".join(out)


def post(root: Path, repo: str, base: str | None, head: str, out=print) -> list[str]:
    """Put the review and the pictures on the commit's pull request, and say what is still due."""
    pulls = [p for p in github.get(f"repos/{repo}/commits/{head}/pulls") if p["state"] == "open"]
    if not pulls:
        return []
    try:
        pictures.post(root, repo, pulls[0]["number"], head)
    except pictures.Trouble as e:
        out(f"The pictures are not on the pull request: {e}")
    try:
        tried = json.loads((root / LOG).read_text())
    except (OSError, ValueError):
        tried = []
    why, d = due(root, base, head), load(root)
    small = not d and not why
    github.upsert_comment(repo, pulls[0]["number"], MARK, comment(d, tried if isinstance(tried, list) else [], head, small))
    lacks = left(root, base, head)
    status = {
        "context": STATUS, "state": "pending" if lacks else "success",
        "description": (" and ".join(lacks) or ("a small change: no review needed" if small else f"reviewed by {d.get('agent') or 'a fresh agent'}"))[:139]}
    try:
        github.call("POST", f"repos/{repo}/statuses/{head}", status)
    except github.Error as e:
        if e.status != 403:  # a sign-in that may comment and not set a status: the comment says it
            raise
    return lacks
