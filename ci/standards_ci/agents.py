"""`standards agents setup`: puts what agents are told about standards where they read it, once
(ARCHITECTURE.md § The agent kit). In a dotfiles repository that devbox reads it is one line of `[kits]`; anywhere
else it is a marked import of the rules, links to the skills and the command, and the kit's hooks.
A second run changes nothing, and `standards agents check` says what is missing."""

from __future__ import annotations

import json
import os
import re
import shutil
import tomllib
import urllib.request
from pathlib import Path

from . import standard

KIT = Path(__file__).resolve().parents[2]
START, END = "<!-- standards: start -->", "<!-- standards: end -->"


def owner() -> str:
    return standard.here().get("owner", "")


def dashboard() -> str:
    """Where this standard's dashboard is, or nothing."""
    return (os.environ.get("STANDARDS_DASHBOARD") or standard.here().get("dashboard", {}).get("address", "")).rstrip("/")


def links(timeout: float = 2) -> str:
    """What an agent is told of the dashboard's pages: which of them stand for which of GitHub's
    (dashboard/links.go, `page`). Nothing where there is no dashboard, or none that answers now: a link to it
    would lead nowhere."""
    at = dashboard()
    if not at:
        return ""
    try:
        # Open to anybody, also where a sign-in stands in front of the pages.
        with urllib.request.urlopen(urllib.request.Request(f"{at}/api/v1/instance", headers={"User-Agent": "standards"}), timeout=timeout):
            pass
    except (OSError, ValueError):
        return ""
    who = owner()
    return (f"The dashboard is at {at}. When you give the person you work for a link to one of these pages of GitHub, give the dashboard's instead: "
            f"github.com/{who}/REPO/pull/N is {at}/pulls/{who}/REPO/N; "
            f"github.com/{who}/REPO/actions/runs/ID, and a job of it, is {at}/runs/{who}/REPO/ID; "
            f"github.com/{who}/REPO is {at}/repos/{who}/REPO. "
            "Every other page stays GitHub's, and so does every link you write on GitHub or in a commit. To read them yourself, use `gh` and `standards`.")


def manifest() -> dict:
    return tomllib.loads((KIT / "agent-kit.toml").read_text())


def dotfiles(folder: Path) -> list[str]:
    """Adds the kit to a devbox dotfiles repository's devbox.toml. The changes made, in words."""
    path = folder / "devbox.toml"
    text = path.read_text()
    kits = tomllib.loads(text).get("kits", {})
    if any(re.search(r"[:/]standards(@|$)", v if isinstance(v, str) else str(v)) for v in kits.values()):
        return []
    line = f'standards = "github:{owner()}/standards"\n'
    if re.search(r"^\[kits\]\s*$", text, re.M):
        text = re.sub(r"^(\[kits\]\s*\n)", lambda m: m.group(1) + line, text, count=1, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n\n# How standards CI works, for every agent: its rules, skills, hooks and command.\n[kits]\n" + line
    tomllib.loads(text)
    path.write_text(text)
    return [f"{path}: [kits] standards"]


def _block(path: Path, body: str) -> bool:
    """The marked block of a file is this body. Everything around it stays."""
    text = path.read_text() if path.is_file() else ""
    block = f"{START}\n{body}\n{END}"
    new = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, text, flags=re.S) if START in text else (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"
    if new == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new)
    return True


def _link(at: Path, to: Path) -> bool:
    if at.is_symlink() and at.resolve() == to.resolve():
        return False
    if at.exists() and not at.is_symlink():
        return False  # the user's own
    at.parent.mkdir(parents=True, exist_ok=True)
    at.unlink(missing_ok=True)
    at.symlink_to(to)
    return True


def _hooks(path: Path, hooks: list[dict]) -> bool:
    """The kit's hooks in Claude Code's settings, beside the user's own; the kit's old ones are replaced."""
    try:
        data = json.loads(path.read_text()) if path.is_file() else {}
    except ValueError as e:
        raise SystemExit(f"{path} is not valid JSON ({e}): fix it first, nothing was changed there") from None
    before = json.loads(json.dumps(data))
    mine = str(KIT / "agents")
    events = data.setdefault("hooks", {})
    for event in list(events):
        events[event] = [e for e in events[event] if not any(mine in h.get("command", "") for h in e.get("hooks", []))]
        if not events[event]:
            del events[event]
    for h in hooks:
        entry = {"hooks": [{"type": "command", "command": h["command"].replace("{kit}", str(KIT)), **({"timeout": h["timeout"]} if "timeout" in h else {})}]}
        events.setdefault(h["event"], []).append({**({"matcher": h["matcher"]} if "matcher" in h else {}), **entry})
    if data == before:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return True


PLUGIN = """// standards: written by `standards agents setup`, and again by each run of it.
// OpenCode has plugins and no hooks: this runs the agent kit's before a tool and at the start of a session, as
// other agents do. What one says at the start is part of what the model is told in that session, the same each time.
import { execFile, spawnSync } from "node:child_process";

const HOOKS = %s;
const said = new Map();

const start = (directory) =>
  Promise.all(
    HOOKS.filter((h) => h.event === "session.created").map(
      ({ command, timeout }) =>
        new Promise((done) => {
          execFile("bash", ["-c", command], { cwd: directory, timeout: (timeout ?? 60) * 1000 }, (wrong, out) => done(wrong ? "" : out.trim()));
        }),
    ),
  ).then((all) => all.filter(Boolean).join("\\n\\n"));

export const Standards = async ({ directory }) => ({
  "experimental.chat.system.transform": async (input, output) => {
    const session = input.sessionID;
    if (!session) return; // OpenCode asks a model for more than a session's answers, its title for one
    if (!said.has(session)) said.set(session, start(directory));
    const lines = await said.get(session);
    if (lines) output.system.push(lines);
  },
  "tool.execute.before": async (input, output) => {
    for (const { event, matcher, command, timeout } of HOOKS) {
      if (event !== "tool.execute.before" || (matcher && matcher !== input.tool)) continue;
      const call = { tool_name: input.tool, tool_input: output.args, cwd: output.args?.workdir ?? directory };
      const said = spawnSync("bash", ["-c", command], { input: JSON.stringify(call), encoding: "utf8", timeout: (timeout ?? 60) * 1000 });
      if (said.status === 2) throw new Error(said.stderr || "refused by " + command);
    }
  },
});
"""


def _plugin(path: Path, hooks: list[dict]) -> bool:
    text = PLUGIN % json.dumps([{"event": h["event"], "matcher": h.get("matcher", ""), "command": h["command"].replace("{kit}", str(KIT)), "timeout": h.get("timeout")} for h in hooks], indent=2)
    if path.is_file() and path.read_text() == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return True


def setup(home: Path) -> list[str]:
    """The kit for the agents of a computer without devbox. The changes made, in words."""
    kit, done = manifest(), []
    rules = KIT / kit["instructions"]
    if _block(home / ".claude/CLAUDE.md", f"@{rules}"):
        done.append("~/.claude/CLAUDE.md: the rules")
    for name in (".codex/AGENTS.md", ".config/opencode/AGENTS.md"):
        # These have no imports: the text itself, put right again by each run.
        if (home / name).parent.is_dir() and _block(home / name, rules.read_text().rstrip("\n")):
            done.append(f"~/{name}: the rules")
    for skill in sorted((KIT / kit["skills"]).iterdir()):
        if (skill / "SKILL.md").is_file():
            for folder in (".claude/skills", ".agents/skills"):
                if _link(home / folder / skill.name, skill):
                    done.append(f"~/{folder}/{skill.name}")
    if _hooks(home / ".claude/settings.json", [h for h in kit["hooks"] if h["agent"] == "claude"]):
        done.append("~/.claude/settings.json: the hooks")
    if (home / ".codex").is_dir() and _hooks(home / ".codex/hooks.json", [h for h in kit["hooks"] if h["agent"] == "codex"]):
        done.append("~/.codex/hooks.json: the hooks. Codex runs a new one only once it is trusted: open /hooks in Codex")
    if (home / ".config/opencode").is_dir() and _plugin(home / ".config/opencode/plugins/standards.js", [h for h in kit["hooks"] if h["agent"] == "opencode"]):
        done.append("~/.config/opencode/plugins/standards.js: the hooks")
    for command in sorted((KIT / kit["commands"]).iterdir()):
        if _link(home / ".local/bin" / command.name, command):
            done.append(f"~/.local/bin/{command.name}")
    return done


def remove(home: Path) -> list[str]:
    """Takes the kit away again: what it added, and nothing of anybody's own."""
    done = []
    for name in (".claude/CLAUDE.md", ".codex/AGENTS.md", ".config/opencode/AGENTS.md"):
        path = home / name
        text = path.read_text() if path.is_file() else ""
        if START in text:
            left = re.sub(r"\n*" + re.escape(START) + r".*?" + re.escape(END) + r"\n?", "\n", text, flags=re.S).strip("\n")
            path.write_text(left + "\n") if left else path.unlink()
            done.append(f"~/{name}: the rules")
    for folder in (".claude/skills", ".agents/skills"):
        for link in sorted((home / folder).iterdir()) if (home / folder).is_dir() else []:
            if link.is_symlink() and str(link.resolve()).startswith(str(KIT / manifest()["skills"])):
                link.unlink()
                done.append(f"~/{folder}/{link.name}")
    for name in (".claude/settings.json", ".codex/hooks.json"):
        if (home / name).is_file() and _hooks(home / name, []):
            done.append(f"~/{name}: the hooks")
    plugin = home / ".config/opencode/plugins/standards.js"
    if plugin.is_file():
        plugin.unlink()
        done.append("~/.config/opencode/plugins/standards.js: the hooks")
    return done


def missing(home: Path) -> list[str]:
    """What an agent on this computer would not find."""
    out = []
    for name, folder in (("Claude Code", ".claude/CLAUDE.md"), ("Codex", ".codex/AGENTS.md")):
        path = home / folder
        if path.parent.is_dir() and not _says(path):
            out.append(f"{name} is not told the rules (~/{folder})")
    if not (home / ".claude/skills/write-tests").exists():
        out.append("the skills are not in ~/.claude/skills")
    if not shutil.which("standards"):
        out.append("`standards` is not on the PATH")
    return out


def _says(path: Path, depth: int = 0) -> bool:
    """Whether a file, or one it imports, holds the kit's rules."""
    try:
        text = path.read_text()
    except OSError:
        return False
    if "Working in a repository that follows the standard" in text:
        return True
    return depth < 4 and any(_says(Path(m).expanduser() if m.startswith(("~", "/")) else path.parent / m, depth + 1) for m in re.findall(r"^@(\S+)", text, re.M))
