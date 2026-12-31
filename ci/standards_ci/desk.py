"""What the command has the dashboard do (`standards join`, `standards iphone try` …). The dashboard decides and does it,
by the same rules as its buttons. That whoever asks may is shown as for a machine: a name pushed to the repository, which
only somebody who may write there can leave (hired.py). With an API token in STANDARDS_TOKEN nothing is pushed."""

from __future__ import annotations

import json
import os
import subprocess
import tomllib
from pathlib import Path

from . import github, hired, remote, standard


def told() -> str:
    return os.environ.get("STANDARDS_TOKEN", "").strip()


def dashboard(repo: str) -> str:
    """A repository that is new calls nobody's standards yet: its owner's are asked where the dashboard is."""
    try:
        return hired.dashboard()
    except hired.Refused:
        said = standard.fetched(f"{repo.split('/')[0]}/{standard.NAME}")
        if at := tomllib.loads(said).get("dashboard", {}).get("address", ""):
            return at.rstrip("/")
        raise


def does(root: Path, what: str, **with_) -> dict:
    """Asks for one thing; the dashboard's answer. Refused where it says no."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True).stdout.strip()
    if not top:
        raise hired.Refused("this is no git checkout")
    one = hired.One(Path(top), "desk")
    repo = github.here(one.root)
    at = dashboard(repo)
    with_ = {k: v for k, v in with_.items() if v not in (None, "", 0, [])}
    if token := told():
        return hired.ask("POST", f"{at}/hooks/machines/{'0' * 24}/do", token, json.dumps({"repository": repo, "do": what, "with": with_}).encode())
    _, id_, session = hired._shows(one, repo)
    try:
        return hired.ask("POST", f"{at}/hooks/machines/{id_}/do", data=json.dumps({"repository": repo, "session": session, "do": what, "with": with_}).encode())
    except (hired.Refused, hired.Lost):  # (after a yes the dashboard takes the name away)
        hired.unshows(one, id_, session)
        raise


def guarded(work) -> int:
    try:
        said = work()
    except (hired.Refused, hired.Lost, remote.Refused, github.Error) as e:
        hired.say(f"standards: {e}")
        return 3
    print(said.get("says", "Done."))
    return 0


def join(root: Path, name: str) -> int:
    """This repository is held to the standard from now on. A name is only there to be sure which one is meant."""
    def work() -> dict:
        repo = github.here(root)
        if name and name.split("/")[-1].lower() != repo.split("/")[-1].lower():
            raise hired.Refused(f"this checkout is {repo}, not {name}: run it in a checkout of {name}")
        hired.say(f"Asking {dashboard(repo)} to take {repo} in")
        return does(root, "join")
    return guarded(work)
