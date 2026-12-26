"""The pictures of the screens a change touches, on its pull request (ARCHITECTURE.md § The pictures).

    .qa/pictures/<screen>/<phone|computer>-<day|night>-<chromium|webkit>.png

An agent takes them, looks at them and leaves them there; `standards wait` puts them in one comment. GitHub takes
no picture through its API, so they lie on a branch of their own, `standards/pictures-<number>`, which shares
nothing with the code and which the reconciler removes when the pull request has long ended."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

from . import changes, github

MARK = "<!-- standards:pictures -->"
FOLDER, NONE, POSTED = ".qa/pictures", "none.txt", ".posted.json"
BRANCH = "standards/pictures-"
MOST, LARGEST = 80, 5_000_000  # pictures, and bytes of one
PICTURE = re.compile(r"\.(png|jpe?g|webp|gif)$", re.I)
SCREEN = re.compile(r"\.(tsx|jsx|svelte|vue|swift|css|scss|less|html|xib|storyboard)$", re.I)
APART = re.compile(r"(^|/)(tests?|docs|fixtures|reference)/|\.(test|spec)\.[jt]sx$")
VIEW = re.compile(r"^(?P<screen>.*?)[/_-]?(?P<device>phone|computer)-(?P<light>day|night)-(?P<browser>chromium|webkit)$")
SEEN = [(d, li) for d in ("phone", "computer") for li in ("day", "night")]
BROWSERS = ("chromium", "webkit")


class Trouble(Exception):
    pass


def _posted(root: Path) -> dict:
    try:
        d = json.loads((root / FOLDER / POSTED).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _branch(root: Path) -> str:
    return changes.git(root, "branch", "--show-current").strip()


def found(root: Path) -> dict[str, str]:
    """The pictures of this branch's change, by name, with git's hash of each. Those that were put on another
    branch's pull request and did not change since are left out."""
    here = root / FOLDER
    names = sorted(str(p.relative_to(here)) for p in here.rglob("*") if p.is_file() and PICTURE.search(p.name)) if here.is_dir() else []
    if not names:
        return {}
    hashes = changes.git(root, "hash-object", *(str(here / n) for n in names)).split()
    had = _posted(root)
    old = had.get("files", {}) if had.get("branch") != _branch(root) else {}
    return {n: h for n, h in zip(names, hashes, strict=True) if old.get(n) != h}


def screens(root: Path, base: str, head: str) -> list[str]:
    """The files of the change that make a screen."""
    return [f for f in changes.git(root, "diff", "--name-only", "--diff-filter=d", base, head).splitlines() if SCREEN.search(f) and not APART.search(f)]


def none(root: Path) -> str:
    """Why this change needs no pictures, where the agent wrote it down."""
    try:
        return (root / FOLDER / NONE).read_text().strip()
    except OSError:
        return ""


def due(root: Path, base: str | None, head: str) -> str | None:
    """Why pictures are still to be taken, or None."""
    touched = screens(root, base, head) if base else []
    if not touched or found(root) or none(root):
        return None
    more = f" and {len(touched) - 1} more" if len(touched) > 1 else ""
    return (f"it changes screens ({touched[0]}{more}) and has no pictures. Take them, look at them, and leave them as "
            f"{FOLDER}/<screen>/<phone|computer>-<day|night>-<chromium|webkit>.png, or write in {FOLDER}/{NONE} why nobody can see this change")


def put(root: Path, repo: str, number: int, files: dict[str, str]) -> str:
    """The commit the pictures are at, on the pull request's own branch for them."""
    if len(files) > MOST:
        raise Trouble(f"{len(files)} pictures are more than anybody looks at: leave the {MOST} that show the change")
    for n in files:
        if (root / FOLDER / n).stat().st_size > LARGEST:
            raise Trouble(f"{n} is larger than {LARGEST // 1_000_000} MB")
    had = _posted(root)
    if had.get("branch") == _branch(root) and had.get("files") == files and had.get("number") == number:
        return had["commit"]

    def git(*args: str, **env: str) -> str:
        done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, env={**os.environ, **env})
        if done.returncode:
            raise Trouble(f"git {args[0]}: {done.stderr.strip()[-300:]}")
        return done.stdout.strip()

    with tempfile.TemporaryDirectory() as d:
        index = {"GIT_INDEX_FILE": str(Path(d) / "index")}
        for n in files:
            blob = git("hash-object", "-w", str(root / FOLDER / n))
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{n}", **index)
        tree = git("write-tree", **index)
    who = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "standards"), ("EMAIL", "standards@example.com"))}
    commit = git("commit-tree", tree, "-m", f"The pictures of pull request {number}", **who)
    git("push", "--quiet", "--no-verify", "--force", "origin", f"{commit}:refs/heads/{BRANCH}{number}")
    (root / FOLDER / POSTED).write_text(json.dumps({"branch": _branch(root), "number": number, "commit": commit, "files": files}))
    return commit


def _shown(repo: str, commit: str, name: str, width: int) -> str:
    at = f"https://github.com/{repo}/blob/{commit}/{quote(name)}?raw=true"
    alt = re.sub(r"[^\w .-]+", " ", name.rpartition(".")[0]).strip()
    return f'<img src="{at}" width="{width}" alt="{alt}">'  # (GitHub makes each a link to itself)


def comment(repo: str, commit: str, files: dict[str, str], head: str) -> str:
    """One table for each screen: phone and computer, by day and by night, a row for each browser."""
    by: dict[str, dict] = {}
    rest: dict[str, list[str]] = {}
    for name in files:
        m = VIEW.match(name.rpartition(".")[0])
        if m:
            by.setdefault(m["screen"] or "screen", {})[(m["device"], m["light"], m["browser"])] = name
        else:
            rest.setdefault(name.rpartition("/")[0] or "Others", []).append(name)
    out = [MARK, "### What it looks like", "", f"_Taken at `{head[:7]}`. Each opens in its own size._", ""]
    for screen, views in by.items():
        have = [s for s in SEEN if any((*s, b) in views for b in BROWSERS)]
        out += [f"#### {screen}", "", "<table>", "<tr><th></th>" + "".join(f"<th>{d}, {li}</th>" for d, li in have) + "</tr>"]
        for b in BROWSERS:
            row = [views.get((*s, b)) for s in have]
            if any(row):
                out.append(f"<tr><td>{b}</td>" + "".join(f"<td>{_shown(repo, commit, n, 120 if s[0] == 'phone' else 250) if n else ''}</td>" for s, n in zip(have, row, strict=True)) + "</tr>")
        out.append("</table>")
        lacks = [f"{d} {li} {b}" for d, li in SEEN for b in BROWSERS if (d, li, b) not in views]
        out += ["", *([f"<sub>Not taken: {', '.join(lacks)}.</sub>", ""] if lacks else [])]
    for folder, names in rest.items():
        out += [f"#### {folder}", ""] + [f"{Path(n).stem}<br>{_shown(repo, commit, n, 320)}\n" for n in names]
    return "\n".join(out).rstrip() + "\n"


def post(root: Path, repo: str, number: int, head: str) -> None:
    """Put them on the pull request. Nothing where there are none and no word about it."""
    files, why = found(root), none(root)
    if files:
        github.upsert_comment(repo, number, MARK, comment(repo, put(root, repo, number, files), files, head))
    elif why:
        github.upsert_comment(repo, number, MARK, f"{MARK}\n### What it looks like\n\nNo pictures: {why}\n")


# ---- Those of an iPhone app, which its suite takes --------------------------------------------------

NEAR, FEW = 16, 0.0002  # a colour this close is the same, and so is a picture in which fewer pixels differ


def bitmap(path: Path) -> tuple[int, int, bytes]:
    """Width, height and the pixels of a BMP, each row as long as the others."""
    d = path.read_bytes()
    at, width, height, bits = int.from_bytes(d[10:14], "little"), int.from_bytes(d[18:22], "little"), abs(int.from_bytes(d[22:26], "little", signed=True)), int.from_bytes(d[28:30], "little")
    return width * bits // 8, height, d[at:]


def differs(a: Path, b: Path) -> float:
    """The share of two pictures that is not the same; 1 when their sizes differ."""
    (row, high, one), (row2, high2, two) = bitmap(a), bitmap(b)
    if (row, high) != (row2, high2):
        return 1
    line, off = (row + 3) // 4 * 4, 0
    for y in range(high):
        p, q = one[y * line:y * line + row], two[y * line:y * line + row]
        if p != q:
            off += len({x // 3 for x, (i, j) in enumerate(zip(p, q, strict=True)) if abs(i - j) > NEAR})
    return off * 3 / max(1, row * high)


def compared(root: Path, now: Path, before: Path, to_bitmap) -> dict:
    """What became of each picture since main's last ones: `pictures.json` beside them, and the old one of each that
    changed in `before/`."""
    from . import iphone
    out: dict = {"steps": [], "compared": before.is_dir(), "gone": []}
    names = {}
    for s in iphone.steps(root)[0]:
        one = {"id": s["id"], "name": s["name"]}
        for light in ("day", "night"):
            name = f"{s['id']}-{light}.png"
            names[name] = True
            new, old = now / name, before / name
            if not new.is_file():
                continue
            one[light] = "new" if before.is_dir() else "same"
            if old.is_file():
                a, b = now / "a.bmp", now / "b.bmp"
                same = new.read_bytes() == old.read_bytes() or to_bitmap(new, a) and to_bitmap(old, b) and differs(a, b) <= FEW
                one[light] = "same" if same else "changed"
                for f in (a, b):
                    f.unlink(missing_ok=True)
                if not same:
                    (now / "before").mkdir(exist_ok=True)
                    (now / "before" / name).write_bytes(old.read_bytes())
        out["steps"].append(one)
    out["gone"] = sorted(p.name for p in before.glob("*.png") if p.name not in names) if before.is_dir() else []
    (now / "pictures.json").write_text(json.dumps(out))
    return out
