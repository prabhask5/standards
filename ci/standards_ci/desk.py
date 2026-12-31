"""What the command has the dashboard do (`standards join`, `standards iphone try` …). The dashboard decides and does it,
by the same rules as its buttons. That whoever asks may is shown as for a machine: a name pushed to the repository, which
only somebody who may write there can leave (hired.py). With an API token in STANDARDS_TOKEN nothing is pushed:
it goes to the dashboard this computer was told of, never to one that a checkout names."""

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
        if at := _address(standard.fetched(f"{repo.split('/')[0]}/{standard.NAME}")):
            return at
        raise


def _address(settings: str) -> str:
    try:
        return tomllib.loads(settings).get("dashboard", {}).get("address", "").rstrip("/")
    except tomllib.TOMLDecodeError:
        return ""


def ours() -> str:
    """Where a token may go. A checkout can be anybody's, and names its own standards: only what whoever uses this
    computer said counts, in STANDARDS_DASHBOARD or with `standards setup`, or whose copy of the framework this is."""
    if at := os.environ.get("STANDARDS_DASHBOARD", "").strip().rstrip("/"):
        return at
    said = standard.known().get("repository")
    mine = standard.fetched(said) if said else (standard.KIT / "standard.toml").read_text() if (standard.KIT / "standard.toml").is_file() else ""
    if at := _address(mine):
        return at
    raise hired.Refused("STANDARDS_TOKEN is not sent to an address that only this checkout names: say where your dashboard is, in STANDARDS_DASHBOARD")


def does(root: Path, what: str, **with_) -> dict:
    """Asks for one thing; the dashboard's answer. Refused where it says no."""
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True).stdout.strip()
    if not top:
        raise hired.Refused("this is no git checkout")
    one = hired.One(Path(top), "desk")
    repo = github.here(one.root)
    token = told()
    at = ours() if token else dashboard(repo)
    with_ = {k: v for k, v in with_.items() if v not in (None, "", 0, [])}
    if token:
        return hired.ask("POST", f"{at}/hooks/machines/{'0' * 24}/do", token, json.dumps({"repository": repo, "do": what, "with": with_}).encode(), carried=False)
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
        hired.say(f"Asking {ours() if told() else dashboard(repo)} to take {repo} in")
        return does(root, "join")
    return guarded(work)
