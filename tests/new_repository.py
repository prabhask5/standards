#!/usr/bin/env python3
"""Makes two repositories, waits until standards has set them up with nobody's help, uses them, and deletes them:
a private one that is empty and a public one with code already in it (.github/workflows/new-repository.yml).

GitHub, the webhook, the reconciler and the pipeline are the real ones. It deletes only what it made: names it chose
in this run, which nothing had before."""

from __future__ import annotations

import base64
import os
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import github  # noqa: E402

STD = tomllib.loads((ROOT / "standard.toml").read_text())
PATIENCE = 15 * 60
CODE = {"README.md": "# Counting\n\nCounts things.\n", "count.py": "def count(xs):\n    return len(xs)\n",
        "tests/test_count.py": "import sys\nimport unittest\nfrom pathlib import Path\n\nsys.path.insert(0, str(Path(__file__).resolve().parent.parent))\nimport count  # noqa: E402\n\n\nclass Counts(unittest.TestCase):\n    def test_nothing_is_none(self):\n        self.assertEqual(count.count([]), 0)\n"}


class Wrong(Exception):
    pass


def there(path: str, **query):
    """What GitHub has at a path, or None."""
    try:
        return github.get(path, **query)
    except github.Error as e:
        if e.status in (404, 409):
            return None
        raise


def until(what: str, look, patience: float = PATIENCE):
    began = time.monotonic()
    while True:
        got = look()
        if got:
            print(f"  ✓ {what}, after {time.monotonic() - began:.0f} s", flush=True)
            return got
        if time.monotonic() - began > patience:
            raise Wrong(f"{what}: not in {patience / 60:.0f} minutes")
        time.sleep(5)


def put(name: str, path: str, text: str, branch: str = "main") -> None:
    github.call("PUT", f"repos/{name}/contents/{path}", {"message": f"Add {path}", "content": base64.b64encode(text.encode()).decode(), "branch": branch})


def passed(name: str, sha: str, check: str) -> bool:
    for run in github.get(f"repos/{name}/actions/runs", head_sha=sha)["workflow_runs"]:
        if run["conclusion"] == "startup_failure":
            raise Wrong(f"GitHub could not start the run: {run['html_url']}")
        for j in github.get(f"repos/{name}/actions/runs/{run['id']}/jobs", per_page=100)["jobs"]:
            if j["name"] == check and j["status"] == "completed":
                if j["conclusion"] != "success":
                    raise Wrong(f"{check} ended as {j['conclusion']}: {j['html_url']}")
                return True
    return False


def try_one(name: str, private: bool, code: dict[str, str]) -> None:
    print(f"{'A private' if private else 'A public'} repository, {'with code in it' if code else 'empty'}", flush=True)
    for path, text in code.items():
        put(name, path, text)
    files = STD["files"].values()

    def modes():
        tree = there(f"repos/{name}/git/trees/main", recursive=1) or {"tree": []}
        have = {t["path"]: t["mode"] for t in tree["tree"]}
        return have if all(f in have for f in files) else None
    have = until("its default branch has the standard's files", modes)
    if have[".githooks/pre-push"] != "100755" or not all(p in have for p in [*code, "LICENSE"]):
        raise Wrong(f"it has {have}")
    if github.get(f"repos/{name}/pulls", state="all"):
        raise Wrong("there is a pull request to merge by hand")

    def settings():
        now = github.get(f"repos/{name}")
        return all(now.get(k) == v for k, v in STD["settings"].items() if not (private and k in ("allow_auto_merge", "pull_request_creation_policy")))
    until("its settings are the standard's", settings)
    issue = until("what only it can say is in an issue", lambda: next((i for i in github.get(f"repos/{name}/issues") if i["title"] == "Repository standards"), None))
    if ("README.md" in issue["body"]) == bool(code) or "A description" not in issue["body"] or "LICENSE" in issue["body"]:
        raise Wrong(f"the issue says {issue['body']}")
    head = github.get(f"repos/{name}/git/ref/heads/main")["object"]["sha"]
    until("its first run passed", lambda: passed(name, head, "ci / required"))
    if private:
        return
    until("its default branch is protected", lambda: any(r["name"] == STD["ruleset"]["name"] for r in github.get(f"repos/{name}/rulesets")))
    try:
        put(name, "more.txt", "more\n")
        raise Wrong("somebody can still push to its default branch")
    except github.Error as e:
        print(f"  ✓ a push to its default branch is refused ({e.status})", flush=True)
    github.call("POST", f"repos/{name}/git/refs", {"ref": "refs/heads/more", "sha": head})
    put(name, "more.txt", "more\n", "more")
    pull = github.call("POST", f"repos/{name}/pulls", {"title": "More", "head": "more", "base": "main", "body": ""})
    until("a pull request passes", lambda: passed(name, pull["head"]["sha"], "ci / required"))
    github.call("PUT", f"repos/{name}/pulls/{pull['number']}/merge", {"merge_method": "squash"})
    print("  ✓ and can be merged", flush=True)


def main() -> int:
    github.TRIES = 2
    run, bad = os.environ.get("GITHUB_RUN_ID", str(int(time.time()))), 0
    for private, code in ((True, {}), (False, CODE)):
        short = f"standards-try-{run}-{'private' if private else 'public'}"
        name = f"{STD['owner']}/{short}"
        if there(f"repos/{name}"):
            raise SystemExit(f"{short} is there already: it is not mine")
        github.call("POST", "user/repos", {"name": short, "private": private, "auto_init": False})
        try:
            try_one(name, private, code)
        except (Wrong, github.Error) as e:
            bad += 1
            print(f"  ✗ {e}", flush=True)
        finally:
            github.call("DELETE", f"repos/{name}")
            until("it is gone again", lambda name=name: there(f"repos/{name}") is None, 60)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
