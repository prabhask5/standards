"""The standard's settings: what the framework says (`defaults.toml`), and over it what its owner says (`standard.toml`
of their own standards repository). A command on somebody's computer finds that file by what the repository it is run in
calls, or by what `standards setup` wrote down."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
FRAMEWORK = "prabhask5/standards"  # where the framework comes from, in every copy of it
NAME = "my-standards"
CALLS = re.compile(r"uses: ([\w.-]+/[\w.-]+)/\.github/workflows/standards\.yml@")
RAW = os.environ.get("STANDARDS_RAW", "https://raw.githubusercontent.com")
FRESH = 600  # seconds a fetched copy is good for


def over(base: dict, own: dict) -> dict:
    """`own` laid over `base`: a table over a table, anything else in its place."""
    out = dict(base)
    for k, v in own.items():
        out[k] = over(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def read(path: Path) -> dict:
    """The settings in a standards repository: its owner's over the framework's."""
    base = path.parent / "defaults.toml"
    own = tomllib.loads(path.read_text()) if path.is_file() else {}
    return over(tomllib.loads(base.read_text()), own) if base.is_file() else own


def word(repo: dict) -> str:
    """What a repository is called in the settings, which everybody can read: a private one by its number."""
    return f"id:{repo['id']}" if repo["private"] else repo["name"]


def holds(std: dict, repo: dict) -> bool:
    """Whether its owner holds this repository to the standard."""
    named = lambda of: repo["name"] in of or f"id:{repo['id']}" in of  # noqa: E731
    some = std.get("repositories", "all")
    return (some == "all" or named(some)) and not named(std.get("leave_out", []))


def folder() -> Path:
    return Path(os.environ.get("STANDARDS_CONFIG") or Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "standards")


def known() -> dict:
    """What `standards setup` wrote down on this computer."""
    try:
        return json.loads((folder() / "setup.json").read_text())
    except (OSError, ValueError):
        return {}


def app() -> dict | None:
    """The owner's App, where this computer has its key."""
    said = known().get("app")
    try:
        return {**said, "key": (folder() / "app.pem").read_text()} if said else None
    except OSError:
        return None


def repository(root: Path | str = ".") -> str:
    """Whose standards apply here (owner/name): what the repository calls, what this computer was set up with, or where
    this copy of the framework lies; nothing where nobody has said."""
    mine = _kits()
    if os.environ.get("GITHUB_ACTIONS") and mine:
        return mine  # (a run speaks for the standards that runs it, whatever the repository's file says by now)
    for at in (Path(root).resolve(), *Path(root).resolve().parents):
        if (at / ".git").exists():
            try:
                if m := CALLS.search((at / ".github/workflows/ci.yml").read_text()):
                    return m[1]
            except OSError:
                pass
            break
    if said := known().get("repository"):
        return said
    return mine or _beside(root)


def _beside(root: Path | str) -> str:
    """In a checkout of the framework itself, which calls nobody's standards: those of whoever owns it, where they have some."""
    if os.environ.get("GITHUB_ACTIONS"):
        return ""  # (its own runs go by the framework's settings alone)
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=root, capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""
    m = re.search(r"[:/]([^/:]+/[^/]+?)(\.git)?/?$", url)
    if not m or m[1] != FRAMEWORK:
        return ""
    theirs = f"{FRAMEWORK.split('/')[0]}/{NAME}"
    return theirs if fetched(theirs) else ""


def _kits() -> str:
    """Whose standards this copy of the framework is, where somebody's settings lie in it."""
    try:
        return m[1] if (KIT / "standard.toml").is_file() and (m := CALLS.search((KIT / "templates/ci.yml").read_text())) else ""
    except OSError:
        return ""


def fetched(repo: str, name: str = "standard.toml") -> str:
    """A file of a public standards repository, kept for a while; an old one where GitHub does not answer."""
    at = folder() / "fetched" / repo / name
    if at.is_file() and time.time() - at.stat().st_mtime < FRESH:
        return at.read_text()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{RAW}/{repo}/HEAD/{name}", headers={"User-Agent": "standards"}), timeout=10) as r:
            text = r.read().decode()
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return at.read_text() if at.is_file() else ""
        text = ""
    except (OSError, ValueError):
        return at.read_text() if at.is_file() else ""
    try:
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text)
    except OSError:
        pass  # a computer that keeps nothing asks each time
    return text


def here(root: Path | str = ".") -> dict:
    """The settings that apply where the command is run."""
    repo = repository(root)
    if not repo or repo == _kits():
        return read(KIT / "standard.toml")
    try:
        own = tomllib.loads(fetched(repo))
    except tomllib.TOMLDecodeError:
        own = {}
    base = tomllib.loads((KIT / "defaults.toml").read_text())
    return over(over(base, {"owner": repo.split("/")[0]}), own)
