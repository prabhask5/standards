"""CMake projects: CTest by its JUnit report, libFuzzer targets, and what clang's tools say.

A suite is built with a preset of CMakePresets.json (`preset`, or the first test preset the file
shows), and `tests` names CTest labels. Without presets the project is built in build/standards."""

from __future__ import annotations

import json
import re
import shlex
import time
from pathlib import Path

from .. import shell
from . import Context, Outcome, Test, junit

SOURCES = "'*.cpp' '*.cc' '*.cxx' '*.c' '*.hpp' '*.hh' '*.h'"
OTHERS = re.compile(r"(^|/)(generated|vendor|third_party|reference|external)/")
FAILED = re.compile(r"^(?P<file>[^\s:]+\.\w+):(?P<line>\d+): (?:Failure|error|FAILED)", re.M)  # GoogleTest, Catch2, compilers


def presets(ctx: Context) -> dict:
    try:
        return json.loads((ctx.dir / "CMakePresets.json").read_text())
    except (OSError, ValueError):
        return {}


def folder(ctx: Context, preset: str | None) -> str:
    """Where a preset builds."""
    known = {p["name"]: p for p in presets(ctx).get("configurePresets", [])}
    at = known.get(preset or "")
    while at and "binaryDir" not in at:
        above = at.get("inherits")
        at = known.get(above if isinstance(above, str) else (above or [""])[0])
    return at["binaryDir"].replace("${sourceDir}/", "").replace("${presetName}", preset or "") if at else "build/standards"


def chosen(ctx: Context) -> str | None:
    if ctx.suite.preset:
        return ctx.suite.preset
    return next((p["name"] for p in presets(ctx).get("testPresets", []) if not p.get("hidden")), None)


def configure(preset: str | None) -> str:
    return f"cmake --preset {preset} >/dev/null" if preset else "cmake -S . -B build/standards -DCMAKE_EXPORT_COMPILE_COMMANDS=ON >/dev/null"


def compile_(preset: str | None) -> str:
    return f"{configure(preset)} && cmake --build {f'--preset {preset}' if preset else 'build/standards'} --parallel $(nproc)"


def ctest(ctx: Context, only: list[str] | None = None) -> Outcome:
    preset, report = chosen(ctx), ctx.out / "ctest.xml"
    if only is None:
        built = ctx.shell(compile_(preset))
        if not built.ok:
            return Outcome(broken=shell.tail(built.output, 80, 8000), broken_command=ctx.where() + compile_(preset))
    report.unlink(missing_ok=True)
    base = f"ctest --preset {preset}" if preset else "ctest --test-dir build/standards --output-on-failure"
    some = f" -R {shlex.quote('^(' + '|'.join(re.escape(x) for x in only) + ')$')}" if only else "".join(f" -L {shlex.quote(x)}" for x in ctx.suite.tests)
    done = ctx.shell(f"{base}{some} --output-junit {report}")
    try:
        found = list(junit.cases(report))
    except (OSError, junit.ET.ParseError):
        return Outcome(broken=shell.tail(done.output, 80, 8000), broken_command=ctx.where() + base + some)
    out = Outcome()
    for _, case, verdict, message, detail in found:
        name = case.get("name", "")
        said = junit.text(case, "system-out")
        t = Test(id=name, name=name, seconds=float(case.get("time") or 0), verdict="skipped" if case.get("status") in ("notrun", "disabled") and verdict != "failed" else verdict,
                 command=f"{ctx.where()}{base} -R {shlex.quote('^' + re.escape(name) + '$')}")
        if verdict == "failed":
            at = FAILED.search(said)
            if at:
                t.file, t.line = ctx.rel(at["file"]), int(at["line"])
                t.message = "\n".join(x.strip() for x in said[at.end():].strip().splitlines()[:4])
            t.message = (t.message or message or "failed")[:600]
            t.output = shell.tail(said or detail or "", 60, 6000)
            if re.search(r"timeout", message or "", re.I):
                t.verdict = "timed-out"
        out.tests.append(t)
    if not out.tests and not done.ok:
        out.broken, out.broken_command = shell.tail(done.output, 80, 8000), ctx.where() + base + some
    return out


# ---- fuzzing --------------------------------------------------------------------------------------

FUZZ_S = 240          # for all targets of a suite together, on a pull request and on main
FUZZ_WHOLE_S = 2400   # and at night


def fuzz(ctx: Context, only: list[str] | None = None) -> Outcome:
    """Every libFuzzer target of the preset, each for its share of the time. The corpus of `fuzz_<name>` is
    a folder `<name>` below tests/fuzz/corpus. What a target finds is the input that breaks it."""
    preset = ctx.suite.preset or "fuzz"
    built = ctx.shell(compile_(preset))
    if not built.ok:
        return Outcome(broken=shell.tail(built.output, 80, 8000), broken_command=ctx.where() + compile_(preset))
    targets = sorted(p for p in (ctx.dir / folder(ctx, preset)).rglob("fuzz_*") if p.is_file() and not p.suffix and p.stat().st_mode & 0o111)
    out = Outcome()
    seconds = max(10, (FUZZ_WHOLE_S if ctx.whole else FUZZ_S) // max(1, len(targets)))
    for binary in targets:
        name = binary.name.removeprefix("fuzz_")
        if only is not None and name not in only:
            continue
        found, kept = ctx.out / "found" / name, ctx.out / "traces" / "fuzz" / name
        for d in (found, kept):
            d.mkdir(parents=True, exist_ok=True)
        corpus = f"tests/fuzz/corpus/{name}"
        words = f" {corpus}" if (ctx.dir / corpus).is_dir() else ""
        at = binary.relative_to(ctx.dir)
        started = time.monotonic()
        done = ctx.shell(f"{at} -max_total_time={seconds} -timeout=10 -print_final_stats=1 -artifact_prefix={kept}/ {found}{words}", limit=seconds + 300)
        t = Test(id=name, name=f"{name}, for {seconds} s", seconds=time.monotonic() - started, command=f"{ctx.where()}{at} -max_total_time={seconds}{words}")
        if not done.ok:
            crash = next(iter(sorted(kept.iterdir())), None)
            t.verdict = "failed"
            text = shell.clean(done.output)
            t.message = next((x.strip() for x in text.splitlines() if re.search(r"ERROR: |runtime error:|Assertion", x)), "it ended with an error")[:400]
            if crash:
                t.message += f"\nThe input is {crash.name} in this job's artifact" + (f": {crash.read_bytes()[:200]!r}" if crash.stat().st_size <= 200 else "")
            t.output = shell.tail(text, 60, 6000)
        out.tests.append(t)
    if not targets:
        out.broken, out.broken_command = f"the preset {preset} builds no program named fuzz_<name>", compile_(preset)
    return out


# ---- lint -----------------------------------------------------------------------------------------


def lint(ctx: Context) -> list:
    from .checks import Check
    out = []
    mine = r"grep -zvE '(^|/)(generated|vendor|third_party|reference|external)/' | xargs -0 -r"
    if (ctx.dir / ".clang-format").is_file():
        out.append(Check("clang-format", f"git ls-files -z {SOURCES} | {mine} clang-format --dry-run --Werror"))
    if any((ctx.dir / n).is_file() for n in (".cmake-format.yaml", ".cmake-format.json", ".cmake-format.py")):
        out.append(Check("cmake-format", f"git ls-files -z 'CMakeLists.txt' '*/CMakeLists.txt' | {mine} cmake-format --check"))
    if (ctx.dir / ".clang-tidy").is_file():
        # On a pull request the files it changed; every one of them at night only, which takes an hour.
        if ctx.whole:
            some = f"$(git ls-files '*.cpp' '*.cc' | grep -vE '{OTHERS.pattern}')"
        else:
            some = " ".join(shlex.quote(f) for f in sorted(ctx.files or ctx.related or []) if Path(f).suffix in (".cpp", ".cc", ".cxx") and not OTHERS.search(f) and (ctx.root / f).is_file())
        if some:
            preset = chosen(ctx)
            known = f"python3 -c 'import json,sys; have={{e[\"file\"] for e in json.load(open(\"{folder(ctx, preset)}/compile_commands.json\"))}}; import os; print(\"\\n\".join(f for f in sys.argv[1:] if os.path.abspath(f) in have))' {some}"
            out.append(Check("clang-tidy", f"{configure(preset)} && files=$({known}) && if [ -n \"$files\" ]; then run-clang-tidy -quiet -p {folder(ctx, preset)} $files; fi"))
    return out
