#!/usr/bin/env python3
"""Claude Code's PreToolUse hook for Bash: refuses a command that runs a test suite or a CI stage.

Part of the standard's agent kit. The rule is "Tests run in CI" in agents/RULES.md; instructions alone did
not hold it. One test selected by its name is let through, and so is a command the person the agent
works for asked for in the session, which starts with OWNER_ASKED=1. It reads the command as a shell
would, so a suite named in a commit message or a file that is being written is no matter. The stages
it refuses come from the repository it runs in: every script a stage of its tests/ci.toml runs (and
`ci.sh`, the usual name for one, wherever it is). Whatever it cannot read it lets through: it is a
guard against a habit, not a sandbox. Exit 2 refuses, and Claude reads the reason from stderr.
"""

import json
import os
import re
import sys
from pathlib import Path

REASON = """Not run: this is a test suite or a CI stage, and the pull request runs those ("Tests run in CI" in the \
standard's agents/RULES.md, which wins over this repository's own files).
Run `standards check` instead: it picks the tests your change can affect. Then push, and `standards wait`.
To reproduce a failure CI reported, or to check a test you just wrote, run that one test by its name:
  cargo test -p <crate> --test <file> <name> -- --exact
  go test ./<package> -run '^TestName$'
  pnpm vitest run <file> -t "<name>"    pnpm playwright test <file> -g "<name>"
  pytest <file>::<test>                 python3 -m unittest <module>.<Class>.<test>
Do not look for another way to run the suite.
"""

KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "time"}
# Commands that run another one, and their options that take a value.
WRAPPERS = {
    "env": {"-u", "-C", "-S"}, "sudo": {"-u", "-g"}, "timeout": {"-s", "-k"}, "nice": {"-n"}, "nohup": set(),
    "command": set(), "exec": set(), "xvfb-run": {"-s", "-n"}, "stdbuf": set(), "npx": {"-p", "--package"},
    "bunx": set(), "uvx": {"--from", "--with"},
}
MANAGERS = {"pnpm", "npm", "yarn", "bun"}
MANAGER_VALUES = {"-C", "--dir", "--filter", "-F", "--prefix", "-w", "--workspace", "--cwd"}
NAME_FILTERS = ("-t", "--testNamePattern", "--test-name-pattern", "-g", "--grep")
HARMLESS = {"--help", "-h", "--version", "--list", "--no-run", "--collect-only", "--co"}
STAGES = {"ci.sh"}   # scripts/ci.sh <stage>: the usual name, refused wherever it is
STAGE_PATHS = set()  # the scripts the stages of the repository's tests/ci.toml run


def is_script(word):
    """A script of the repository's own: `x.sh`, or a relative path outside installed tools."""
    if word.endswith(".sh"):
        return True
    return "/" in word and not word.startswith(("/", "~", "$")) and not any(
        part in ("node_modules", ".venv", "venv", "target", ".bin") for part in word.split("/"))


def stage_scripts(cwd):
    """The scripts the stages of the repository's tests/ci.toml run, as the stages write them.

    A script that is also a [quick] command is left out: the pre-push hook runs those anyway."""
    try:
        import tomllib
    except ImportError:
        return set()
    here = Path(cwd).resolve()
    for folder in (here, *here.parents):
        config = folder / "tests" / "ci.toml"
        if config.is_file():
            break
        if (folder / ".git").exists():
            return set()
    else:
        return set()
    try:
        cfg = tomllib.loads(config.read_text())
    except (OSError, ValueError):
        return set()

    def scripts(run):
        found = set()
        for command in [run] if isinstance(run, str) else run if isinstance(run, list) else []:
            for words in commands(command) if isinstance(command, str) else []:
                while words and (words[0] in KEYWORDS or re.match(r"\w+=", words[0])):
                    words = words[1:]
                if words and words[0] in ("bash", "sh") and len(words) > 1 and not words[1].startswith("-"):
                    words = words[1:]
                if words and is_script(words[0]):
                    found.add(words[0].removeprefix("./"))
        return found

    quick = scripts((cfg.get("quick") or {}).get("run", []))
    staged = set()
    for stage in cfg.get("stage", []):
        if isinstance(stage, dict):
            staged |= scripts(stage.get("run", []))
    return staged - quick


def commands(text):
    """The simple commands of a shell text, each as its words."""
    # What a here-document holds is data.
    text = re.sub(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?^\s*\2\s*$", r"\3", text, flags=re.S | re.M)
    found, words, word, quote, i = [], [], None, None, 0

    def end_word():
        nonlocal word
        if word is not None:
            words.append(word)
        word = None

    def end_command():
        nonlocal words
        end_word()
        if words:
            found.append(words)
        words = []

    while i < len(text):
        c = text[i]
        after = text[i + 1] if i + 1 < len(text) else ""
        if quote:
            if c == quote:
                quote = None
            elif c == "\\" and quote == '"' and after:
                word += after
                i += 1
            else:
                word += c
        elif c in "'\"":
            quote, word = c, word or ""
        elif c == "\\":
            if after != "\n":
                word = (word or "") + after
            i += 1
        elif c == "#" and word is None:
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        elif c == "&" and (after == ">" or (word or "").endswith(">")):
            word = (word or "") + c
        elif c in ";|&()`\n":
            end_command()
        elif c.isspace():
            end_word()
        else:
            word = (word or "") + c
        i += 1
    end_command()
    return found


def positional(args, values=frozenset()):
    """The arguments that are not options; `values` are the options that take the next argument."""
    out, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg in values:
            skip = True
        elif not arg.startswith("-"):
            out.append(arg)
    return out


def has(args, *names):
    return any(arg == name or arg.startswith(name + "=") for arg in args for name in names)


def is_test_name(dotted):
    parts = dotted.split(".")
    return len(parts) >= 2 and parts[-1].startswith("test") and parts[-2][:1].isupper()


def by_name(args):
    return has(args, *NAME_FILTERS) and not has(args, "--watch", "--repeat-each", "watch")


def without_redirections(words):
    """The words without redirections (`2>&1`, `> out.txt`, `&>log`), which are no arguments."""
    out, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif re.fullmatch(r"\d*(>>?|<|&>>?|>&|<&)(&?[\w.\-/~$]*)", word):
            skip = re.fullmatch(r"\d*(>>?|<|&>>?)", word) is not None   # the target is the next word
        else:
            out.append(word)
    return out


def is_suite(words):
    """Whether this command runs more than one test selected by its name."""
    words = without_redirections(words)
    while words and (words[0] in KEYWORDS or re.match(r"\w+=", words[0])):
        if words[0] == "OWNER_ASKED=1":
            return False
        words = words[1:]
    if not words:
        return False
    program, args = words[0].rsplit("/", 1)[-1], words[1:]
    harmless = any(arg in HARMLESS for arg in args)

    if program in WRAPPERS:
        while args and (args[0].startswith("-") or re.match(r"\w+=", args[0])):
            if args[0] == "OWNER_ASKED=1":
                return False
            args = args[2:] if args[0] in WRAPPERS[program] else args[1:]
        return is_suite(args[1:] if program == "timeout" else args)
    if program == "uv" and args[:1] == ["run"]:
        rest = args[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("--with", "--extra", "--group", "-p", "--python") else rest[1:]
        return is_suite(rest)
    if program in ("bash", "sh", "zsh", "dash"):
        for i, arg in enumerate(args):
            if re.fullmatch(r"-\w*c", arg):
                return any(is_suite(command) for command in commands(" ".join(args[i + 1:i + 2])))
            if re.fullmatch(r"-\w*n\w*", arg):
                return False   # only parsed
            if not arg.startswith("-"):
                return is_suite(args[i:])
        return False
    if harmless:
        return False
    if program in STAGES or is_stage_script(words[0]):
        return not by_name(args)
    if program == "standards" or program == "standards.py":  # `run <suite>` with no test named is the whole suite
        return args[:1] == ["run"] and len(positional(args[1:], {"--limit"})) < 2
    if program == "cargo":
        args = [arg for arg in args if not arg.startswith("+")]
        kind = (positional(args, {"--manifest-path", "--config", "-C"}) or [""])[0]
        if kind == "nextest":
            return "run" in args and not any("test(=" in arg for arg in args)
        return kind in ("test", "t") and "--exact" not in args
    if program == "go":
        return args[:1] == ["test"] and not has(args, "-run", "--run", "-test.run")
    if program in MANAGERS:
        while args and args[0].startswith("-"):
            args = args[2:] if args[0] in MANAGER_VALUES else args[1:]
        if args and args[0] in ("run", "run-script", "exec", "dlx", "x"):
            args = args[1:]
            while args and args[0].startswith("-"):
                args = args[2:] if args[0] in MANAGER_VALUES else args[1:]
        if args and re.fullmatch(r"(test|e2e)([:\-].*)?|t", args[0]):
            return not by_name(args[1:])
        return is_suite(args) if args and args[0] in ("vitest", "jest", "playwright", "turbo", "mocha") else False
    if program == "turbo":
        return any(re.fullmatch(r"(test|e2e)(:.*)?", arg) for arg in args)
    if program in ("vitest", "jest", "mocha"):
        return args[:1] not in (["list"], ["init"]) and not by_name(args)
    if program == "playwright":
        return args[:1] == ["test"] and not by_name(args)
    if program == "node":
        return "--test" in args and not by_name(args)
    if re.fullmatch(r"python[\d.]*", program):
        if args[:1] and re.fullmatch(r"-[A-Za-z]+", args[0]) and args[0] != "-m" and args[0] != "-c":
            args = args[1:]
        if args[:2] == ["-m", "unittest"]:
            names = positional(args[2:])
            return not has(args, "-k") and not (names and all(is_test_name(name) for name in names))
        if args[:2] == ["-m", "pytest"]:
            return is_suite(["pytest", *args[2:]])
        if args and re.fullmatch(r"test_\w+\.py", args[0].rsplit("/", 1)[-1]):
            return not any(is_test_name(arg) for arg in args[1:])
        return False
    if program in ("pytest", "py.test"):
        names = [arg for arg in args if "::" in arg]
        return not has(args, "-k") and not (names and all(n.split("::")[-1].startswith("test") for n in names))
    if program == "ctest":
        return not has(args, "-R", "--tests-regex", "-N", "--show-only")
    if program == "make":
        return "test" in args
    if "--" in args:   # a runner of another command: `<tool> [options] -- <command>`
        return is_suite(args[args.index("--") + 1:])
    return False


def is_stage_script(path):
    """Whether this path ends in a script a stage runs (from any folder); {matrix.x} stands for any name."""
    for script in STAGE_PATHS:
        pattern = re.sub(r"\\\{[^}]*\\\}", "[^/]+", re.escape(script))
        if re.search(f"(^|/){pattern}$", path):
            return True
    return False


def main():
    try:
        call = json.load(sys.stdin)
        command = call["tool_input"]["command"]
        try:
            STAGE_PATHS.update(stage_scripts(call.get("cwd") or os.getcwd()))
        except Exception:   # the stages are an addition; the rest of the hook works without them
            pass
        refused = any(is_suite(words) for words in commands(command))
    except Exception:   # never in the way of work it does not understand
        return 0
    if refused:
        sys.stderr.write(REASON)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
