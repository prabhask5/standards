# The agent kit format

An **agent kit** is a git repository with an `agent-kit.toml` at its root. It gives coding agents the instructions, skills and hooks that go with something shared, such as this standard. A loader (devbox, for example) fetches the kit, keeps it whole in one directory, and points the agent at the files there. This page is the format, version 1. The standard's own kit is [`agent-kit.toml`](../agent-kit.toml).

## `agent-kit.toml`

```toml
version = 1
instructions = "agents/RULES.md"
skills = "agents/skills"
commands = "agents/bin"
hooks = [
  { agent = "claude", event = "PreToolUse", matcher = "Bash", command = "python3 {kit}/agents/hooks/tests-stay-in-ci.py", timeout = 10 },
]
```

| Key | Required | Meaning |
|---|---|---|
| `version` | yes | The integer `1`. A loader refuses a kit whose version it does not know |
| `instructions` | no | A Markdown file. The loader adds it to the agent's instructions for every repository (for Claude Code, the user-level instructions, beside the user's own) |
| `skills` | no | A folder. Each folder in it that holds a `SKILL.md` is one skill, named by its folder, which must equal the `name` in its front matter. The loader makes each available to the agent as a skill |
| `commands` | no | A folder of programs. The loader links each executable file in it into a folder on the agent's `PATH`, under its own name, and leaves a program of the user's with that name alone |
| `hooks` | no | A list of hooks, each a table with the keys below |

Each hook:

| Key | Required | Meaning |
|---|---|---|
| `agent` | yes | The agent it is for: `claude` (Claude Code), `codex` or `opencode`. A loader skips hooks for an agent it does not set up |
| `event` | yes | The agent's hook event, as the agent names it (`PreToolUse`, `PostToolUse`, …) |
| `matcher` | no | The agent's matcher for that event (for `PreToolUse`, the tool name, such as `Bash`). Without it, every call |
| `command` | yes | The command the agent runs, with `{kit}` replaced first |
| `timeout` | no | Seconds before the agent gives up on the command. Without it, the agent's default |

Claude Code and Codex have hooks of one shape: the loader adds each to `~/.claude/settings.json` or `~/.codex/hooks.json`. Both add what a `SessionStart` hook prints to what the model is told. Codex runs a new hook only once it is trusted: the loader sees to that, or tells the user to do it in `/hooks`.

OpenCode has plugins and no hooks, so the loader writes a plugin that does the same for two events:

- `tool.execute.before`: it runs `command` before a tool named `matcher`, gives it what the others do on standard input (`{"tool_name", "tool_input", "cwd"}`), and refuses the call, with what it wrote to standard error, when it ends with 2.
- `session.created`: it runs `command` once for each session, in the session's folder, and adds what it printed to what the model is told in that session (`experimental.chat.system.transform`, which OpenCode calls before each request: the lines have to be the same each time, or the provider's cache of the conversation is lost). A request without a session, for a title, gets nothing. A command that fails adds nothing.

The plugin `standards agents setup` writes ([`PLUGIN` in `ci/standards_ci/agents.py`](../ci/standards_ci/agents.py)) does both, and a loader may take it as it is.

**Paths.** `instructions`, `skills`, `commands` and every path a file of the kit names are relative to the kit's root, and stay inside it: no absolute paths, no `..` out of the kit, no symbolic links that lead out. Files link to each other with relative links (the skill here links to `../../../README.md`), so the loader keeps the kit's tree as it is and never copies single files away from it.

**`{kit}`** stands for the absolute path of the kit's directory once installed. It is replaced in `command`, and nowhere else. A path with spaces is the loader's to quote; a kit does not.

**Changes.** Adding an optional key keeps version 1, and a loader ignores keys it does not know (it may warn). Changing what a key means, or adding one a loader must understand, makes version 2.

## What a kit may not do

A kit is data that an agent reads, plus commands the agent runs at its hook events. Loading one changes nothing else:

- **No code at install.** A loader runs nothing from the kit while fetching or installing it: no install script, no build, no package manager. A hook's command runs only when the agent fires its event, and a program of `commands` only when somebody calls it.
- **No git configuration.** A kit sets no git config, global or per repository (`core.hooksPath`, user, credentials, aliases), and installs no git hooks. The standard's pre-push hook reaches a repository through the reconciler and is enabled by its user, not through a kit.
- **No settings beyond its own.** A loader adds the kit's instructions, skills, commands and hooks beside the user's own and takes away only what it added; it never replaces or removes the user's.
- **No secrets.** A kit holds none and asks for none.
