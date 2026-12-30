#!/usr/bin/env python3
"""How a standards repository of somebody's own gets a new version of the framework, and how the tag its repositories
call moves (ARCHITECTURE.md § A copy of the framework).

    update.py [--now]      takes the framework's newest version into this repository and has it tried; where only the
                           settings changed, the tag comes along at once
    update.py --move SHA   the trial of SHA broke nothing: the tag `v2` goes there

The framework's own repository moves its tag with the second as well, and gives out what the installer fetches:

    update.py --pack OUT --commit SHA [--version 2.1.0]   standards.tar.gz and SHA256SUMS, the command and all it needs"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blame  # noqa: E402
from standards_ci import github, own, standard  # noqa: E402

TAG = "v2"
HELD = "<!-- standards:held -->"
MINE = {own.SETTINGS, "README.md"}  # nothing in these is tried: they are the owner's words
ROOT = Path.cwd()


def git(*args: str, ok: bool = False) -> str:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if done.returncode and not ok:
        raise SystemExit(f"git {args[0]}: {done.stderr.strip()[-500:]}")
    return done.stdout.strip() if not done.returncode else ""


def push(what: str) -> None:
    """To this repository, as the App: the job's own token may not change a workflow."""
    import base64
    secret = base64.b64encode(f"x-access-token:{github.token()}".encode()).decode()
    git("-c", f"http.{github.WEB}/.extraheader=AUTHORIZATION: basic {secret}", "push", "-q", f"{github.WEB}/{os.environ['GITHUB_REPOSITORY']}", what)


def newest(framework: str) -> tuple[str, str]:
    """The version every repository of the framework's own calls: its commit and its day."""
    sha = github.get(f"repos/{framework}/git/ref/tags/{TAG}")["object"]["sha"]
    return sha, github.get(f"repos/{framework}/commits/{sha}")["commit"]["committer"]["date"][:10].replace("-", ".")


def take(framework: str, sha: str, version: str, here: str) -> None:
    """The framework's files at that commit, written over the ones that are here by that version itself."""
    with tempfile.TemporaryDirectory() as d:
        with urllib.request.urlopen(urllib.request.Request(f"{github.API}/repos/{framework}/tarball/{sha}", headers={"User-Agent": "standards", "Authorization": f"Bearer {github.token()}"}), timeout=120) as r:
            tarfile.open(fileobj=io.BytesIO(r.read())).extractall(d, filter="data")
        new = next(Path(d).iterdir())
        subprocess.run([sys.executable, "-B", str(new / "ci/standards_ci/own.py"), "--into", str(ROOT), "--name", here, "--framework", framework, "--commit", sha, "--version", version], check=True)


def along(here: str) -> None:
    """The tag goes to main where nothing between the two is the framework's: a setting then counts at once."""
    head, now = git("rev-parse", "HEAD"), git("rev-parse", "-q", "--verify", f"refs/tags/{TAG}^{{commit}}", ok=True)
    if not now or now == head:
        return
    if subprocess.run(["git", "merge-base", "--is-ancestor", now, head], cwd=ROOT).returncode or set(git("diff", "--name-only", now, head).splitlines()) - MINE:
        return
    point(here, head)


def point(here: str, sha: str) -> None:
    ref = f"repos/{here}/git/refs"
    try:
        github.call("PATCH", f"{ref}/tags/{TAG}", {"sha": sha, "force": True})
    except github.Error as e:
        if e.status not in (404, 422):
            raise
        github.call("POST", ref, {"ref": f"refs/tags/{TAG}", "sha": sha})
    print(f"{TAG} is at {sha[:12]}.")


def starts(workflow: str, here: str, **inputs) -> None:
    github.call("POST", f"repos/{here}/actions/workflows/{workflow}/dispatches", {"ref": "main", "inputs": inputs})


def tried_already(here: str, head: str) -> bool:
    """Whether a trial of it goes on or came to an end: what holds a version back waits for the next one. A trial that
    was cut off is begun again."""
    since = github.get(f"repos/{here}/commits/{head}")["commit"]["committer"]["date"]
    return any(r["created_at"] >= since and r["conclusion"] in (None, "success", "failure") for r in github.get(f"repos/{here}/actions/workflows/canary.yml/runs", per_page=10)["workflow_runs"])


def update(here: str, now: bool) -> int:
    about = json.loads((ROOT / own.ABOUT).read_text())
    along(here)
    sha, version = newest(about["from"])
    if sha == about["commit"]:
        print(f"This is the newest version, {about['version']}.")
        head = git("rev-parse", "HEAD")
        if head != git("rev-parse", "-q", "--verify", f"refs/tags/{TAG}^{{commit}}", ok=True) and not tried_already(here, head):
            starts("canary.yml", here, sha=head)
        return 0
    if standard.read(ROOT / own.SETTINGS)["updates"]["when"] != "by itself" and not now:
        print(f"Version {version} waits for a word of yours: in the dashboard, or `standards update`.")
        return 0
    held = github.marked(here, HELD)
    if held and sha in held["body"] and not now:
        print(f"Version {version} is held back: #{held['number']} says why.")
        return 0
    with tempfile.TemporaryDirectory() as was:
        subprocess.run(f"git archive {TAG} | tar -x -C {was}", shell=True, cwd=ROOT, check=False)
        take(about["from"], sha, version, here)
        git("config", "user.name", "standards")
        git("config", "user.email", "standards@users.noreply.github.com")
        git("add", "--all")
        if not git("status", "--porcelain"):
            return 0
        git("commit", "-q", "-m", f"standards {version}\n\n{github.WEB}/{about['from']}/commit/{sha}")
        tried = subprocess.run([sys.executable, "ci/neighbours.py", was], cwd=ROOT, env={**os.environ, "GH_TOKEN": github.token()}, capture_output=True, text=True)
    print(tried.stdout)
    if tried.returncode:  # it does not even come in
        github.upsert_issue(here, HELD, f"Version {version} of standards is held back", f"{HELD}\nYour repositories stay on the version they call: this one, {sha}, would turn something red that nobody changed. The next version is tried again by itself.\n\n```\n{tried.stdout.strip()[-6000:]}\n```\n")
        print(f"::warning title={TAG} stays where it is::Version {version} would turn something red in your repositories.")
        return 0
    if held:
        github.upsert_issue(here, HELD, "", None)
    push("HEAD:refs/heads/main")
    print(f"Version {version} is in. Now it is tried.")
    starts("canary.yml", here, sha=git("rev-parse", "HEAD"))
    return 0


def move(here: str, sha: str) -> int:
    """It moves to exactly the commit that was tried, and only forward."""
    try:
        now = github.get(f"repos/{here}/git/ref/tags/{TAG}")["object"]["sha"]
    except github.Error as e:
        if e.status != 404:
            raise
        now = ""
    if now:
        ahead = github.get(f"repos/{here}/compare/{now}...{sha}")["status"]
        if ahead != "ahead":
            print(f"{TAG} is at {now}, which is not behind this commit ({ahead}): left there")
            return 0
    since = github.get(f"repos/{here}/compare/{sha}...main")
    if since["status"] == "ahead" and {f["filename"] for f in since.get("files", [])} <= MINE:
        sha = since["commits"][-1]["sha"]  # the owner's settings changed meanwhile, and nothing else
    point(here, sha)
    os.environ["GH_TOKEN"], os.environ["STANDARDS_APP_KEY"] = os.environ.get("STARTS") or os.environ.get("GH_TOKEN", ""), ""
    github.call("POST", f"repos/{here}/statuses/{sha}", {"state": "success", "context": blame.MOVED, "description": "Every repository called this version"})
    # The files every repository has come from the tag, and a night that failed may have failed for what is mended here.
    starts("reconcile.yml", here)
    return 0


def pack(out: Path, sha: str, version: str = "") -> None:
    """The command with everything it needs, the same bytes for the same commit. What is no release is called by its day."""
    day = version or git("log", "-1", "--format=%cs", sha).replace("-", ".")
    when = int(git("log", "-1", "--format=%ct", sha))
    out.mkdir(parents=True, exist_ok=True)
    with (out / "standards.tar.gz").open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as z, tarfile.open(fileobj=z, mode="w") as t:
        def add(name: str, data: bytes, mode: int) -> None:
            i = tarfile.TarInfo(f"standards/{name}")
            i.size, i.mode, i.mtime = len(data), mode, when
            t.addfile(i, io.BytesIO(data))
        for line in git("ls-tree", "-r", sha, "--", *own.FOLDERS, *own.FILES, "install.sh", "dashboard/compose.yml").splitlines():
            about, _, name = line.partition("\t")
            add(name, subprocess.run(["git", "cat-file", "blob", about.split()[2]], cwd=ROOT, capture_output=True, check=True).stdout, int(about.split()[0][-3:], 8))
        add("release.json", (json.dumps({"commit": sha, "version": day}) + "\n").encode(), 0o644)
    (out / "SHA256SUMS").write_text(f"{hashlib.sha256((out / 'standards.tar.gz').read_bytes()).hexdigest()}  standards.tar.gz\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--now", action="store_true")
    ap.add_argument("--move", metavar="SHA")
    ap.add_argument("--pack", metavar="OUT")
    ap.add_argument("--commit", default="HEAD")
    ap.add_argument("--version", default="")
    args = ap.parse_args()
    if args.pack:
        pack(Path(args.pack), git("rev-parse", args.commit), args.version)
        return 0
    here = os.environ["GITHUB_REPOSITORY"]
    return move(here, args.move) if args.move else update(here, args.now)


if __name__ == "__main__":
    sys.exit(main())
