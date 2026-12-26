"""The pictures of an iPhone app (ARCHITECTURE.md § iPhone apps): every step of its demo, by day and by night, beside
what main showed last. The suite that takes them runs the app, and so has no right to write anything; a job of its
own, which runs nothing of the repository's, keeps main's on a branch and puts what changed on the pull request."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import github, iphone, pictures

MARK = "<!-- standards:iphone -->"
MAINS = "standards/pictures-iphone"  # and with -<number>, a pull request's, which goes when that has ended
MOST = 60  # steps shown on a pull request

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


def _git(at: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=at, capture_output=True, text=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **_signed()})
    if done.returncode:
        raise pictures.Trouble(f"git {args[0]}: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


def _signed() -> dict[str, str]:
    """The run's token, for git alone and in no command line."""
    token = os.environ.get("GH_TOKEN", "")
    word = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{_server()}/.extraheader", "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {word}"} if token else {}


def _server() -> str:
    return os.environ.get("GITHUB_SERVER_URL", "https://github.com")


def before(repo: str, to: Path) -> bool:
    """Main's pictures, before anything of the repository runs."""
    shutil.rmtree(to, ignore_errors=True)
    with tempfile.TemporaryDirectory() as d:
        try:
            _git(Path(d), "clone", "--quiet", "--depth", "1", "--branch", MAINS, f"{_server()}/{repo}", "it")
        except pictures.Trouble:
            return False
        shutil.move(Path(d) / "it", to)
    shutil.rmtree(to / ".git")
    return True


def keep(repo: str, branch: str, files: dict[str, Path], what: str) -> str:
    """These files as the one commit of a branch that shares nothing with the code."""
    with tempfile.TemporaryDirectory() as d:
        at = Path(d)
        _git(at, "init", "--quiet", "-b", "pictures")
        for name, path in files.items():
            (at / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, at / name)
        _git(at, "add", "--all", "--force")
        _git(at, "-c", "user.name=standards", "-c", "user.email=standards@example.com", "commit", "--quiet", "-m", what)
        _git(at, "push", "--quiet", "--force", f"{_server()}/{repo}", f"HEAD:refs/heads/{branch}")
        return _git(at, "rev-parse", "HEAD")


def comment(repo: str, commit: str, said: dict, head: str) -> str:
    """What changed, before and after, by day and by night; then what is new, and what is not shown any more."""
    show = lambda name: pictures._shown(repo, commit, name, 170)
    changed = [s for s in said["steps"] if "changed" in (s.get("day"), s.get("night"))]
    new = [s for s in said["steps"] if s not in changed and "new" in (s.get("day"), s.get("night"))]
    out = [MARK, "### The iPhone app", "", f"_{len(said['steps'])} steps of its demo at `{head[:7]}`: {len(changed)} changed, {len(new)} new, {len(said['gone']) // 2} gone. Each opens in its own size._", ""]
    for s in changed[:MOST]:
        lights = [x for x in ("day", "night") if s.get(x) == "changed"]
        out += [f"#### {s['name']}", "", "<table>", "<tr>" + "".join(f"<th>{x}, before</th><th>{x}, now</th>" for x in lights) + "</tr>",
                "<tr>" + "".join(f"<td>{show('before/' + s['id'] + '-' + x + '.png')}</td><td>{show(s['id'] + '-' + x + '.png')}</td>" for x in lights) + "</tr>", "</table>", ""]
    for s in new[:max(0, MOST - len(changed))]:
        out += [f"#### {s['name']} (new)", "", "<table><tr>" + "".join(f"<td>{show(s['id'] + '-' + x + '.png')}</td>" for x in ("day", "night") if s.get(x)) + "</tr></table>", ""]
    if len(changed) + len(new) > MOST:
        out += [f"And {len(changed) + len(new) - MOST} more, on the run's page.", ""]
    if said["gone"]:
        out += ["Not in the demo any more: " + ", ".join(sorted({g.rpartition("-")[0] for g in said["gone"]})) + ".", ""]
    return "\n".join(out).rstrip() + "\n"


def post(repo: str, folder: Path, pull: int | None, head: str) -> str:
    """Main's pictures are kept; a pull request's are shown on it, where any differs. What was done, in a line."""
    said = json.loads((folder / "pictures.json").read_text())
    taken = {f"{s['id']}-{x}.png": s[x] for s in said["steps"] for x in ("day", "night") if s.get(x)}
    if not pull:
        keep(repo, MAINS, {n: folder / n for n in taken}, "The app as main has it")
        return f"{len(taken)} pictures kept."
    if not said["compared"]:  # an app that is new: all of it
        said = {**said, "steps": [{**s, **{x: "new" for x in ("day", "night") if s.get(x)}} for s in said["steps"]]}
        taken = {n: "new" for n in taken}
    other = {n: folder / n for n, state in taken.items() if state != "same"}
    differs_ = bool(other or said["gone"])
    other |= {f"before/{n}": folder / "before" / n for n, state in taken.items() if state == "changed"}
    (folder / "pictures.json").write_text(json.dumps({**said, "head": head}))
    commit = keep(repo, f"{MAINS}-{pull}", {**other, "pictures.json": folder / "pictures.json"}, f"The pictures of pull request {pull}")  # the dashboard reads it
    if differs_:
        github.upsert_comment(repo, pull, MARK, comment(repo, commit, said, head))
        return f"{len(other)} pictures on pull request {pull}."
    if any(c["body"].startswith(MARK) for c in github.every(f"repos/{repo}/issues/{pull}/comments")):
        github.upsert_comment(repo, pull, MARK, f"{MARK}\n### The iPhone app\n\nAll {len(said['steps'])} steps of its demo look as they do on main (`{head[:7]}`).\n")
    return "No screen changed."
