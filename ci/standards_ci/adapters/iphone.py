"""The suites of an iPhone app (ARCHITECTURE.md § iPhone apps). The project is made once for each runner, and so is
each of its two builds: one as it is released, for an iPhone, and one for the tests, for the simulator."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

from .. import apple, config, iphone, looks, shell
from ..providers import Failed
from . import Context, Outcome, Test, junit

ERROR = re.compile(r"^(?P<file>[^\s:][^:\n]*\.swift):(?P<line>\d+)(?::\d+)?: (?:error|warning): (?P<said>.+)$", re.M)
APIS = {"location": r"\bCLLocationManager\b|\bCLLocationUpdate\b", "microphone": r"\bAVAudioRecorder\b|\.inputNode\b|\brequestRecordPermission\b|\bAVCaptureDevice\.default\(for: \.audio",
        "camera": r"\bAVCaptureDevice\.default\(.*\.video|\bDataScannerViewController\b|sourceType = \.camera", "photos": r"\bPHPhotoLibrary\b|\bPHAsset\b", "face-id": r"\bLAContext\b",
        "speech": r"\bSFSpeechRecognizer\b|\bSpeechAnalyzer\b", "calendar": r"\bEKEventStore\b", "contacts": r"\bCNContactStore\b", "health": r"\bHKHealthStore\b", "home": r"\bHMHomeManager\b",
        "motion": r"\bCMMotion\w+\b|\bCMPedometer\b", "bluetooth": r"\bCBCentralManager\b", "nfc": r"\bNFC\w+Session\b"}
_made: dict[str, tuple] = {}


class Theirs(Exception):
    """The app does not build: (the output, what builds it)."""


def work(ctx: Context) -> Path:
    return Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / f"standards-iphone-{iphone.uid(str(ctx.root))[:8].lower()}"


def preview() -> bool:
    return os.environ.get("GITHUB_EVENT_NAME") == "pull_request"


def app(ctx: Context) -> tuple[iphone.App, Path]:
    """The app, and the folder its project was made in for this runner."""
    key = str(ctx.root)
    if key not in _made:
        found, at = config.load(ctx.root).iphone, work(ctx) / "made"
        iphone.write(found, at, preview=preview())
        _made[key] = (found, at)
    return _made[key]


def prepare(ctx: Context, bench) -> None:
    """What standards brings (providers.provide)."""
    if ctx.suite.runner in ("iphone-lint", "iphone-core"):
        bench.step("Swift", lambda: swift(ctx))
        if ctx.suite.runner == "iphone-core" and app(ctx)[0].packages:
            bench.step("Swift packages", lambda: _must(ctx, ["swift", "package", "--package-path", str(app(ctx)[1] / "Kit"), "resolve"]))
        return
    bench.step("Xcode", lambda: apple.xcode(ctx), tries=1)
    if app(ctx)[0].packages:
        bench.step("Swift packages", lambda: _must(ctx, [*xcodebuild(ctx, "release"), "-resolvePackageDependencies"]))
    if ctx.suite.runner != "iphone-build":
        bench.step("an iPhone", lambda: apple.simulator(ctx))


def swift(ctx: Context) -> None:
    if not ctx.shell("swift --version", limit=120).ok:
        raise Failed("Swift is not here")


def _must(ctx: Context, command: list[str], limit: float = 900) -> None:
    done = ctx.shell(command, limit=limit)
    if not done.ok:
        raise Failed(shell.tail(done.output, 30, 3000))


# ---- Without a Mac --------------------------------------------------------------------------------


def lint(ctx: Context, only: list[str] | None = None) -> Outcome:
    tests = []
    done = ctx.shell(["swift", "format", "lint", "--strict", "--recursive", "--parallel", "ios"], cwd=ctx.root, limit=600)
    tests.append(_check("swift format", done.output if not done.ok else "", done.seconds, "swift format --in-place --recursive ios"))
    found = config.load(ctx.root).iphone
    asked = []
    for f in sorted((ctx.root / "ios").rglob("*.swift")):
        for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
            asked += [f"{f.relative_to(ctx.root)}:{n}: error: iOS ends an app that asks for this without saying why: give [iphone.asks] {what} in tests/ci.toml a sentence"
                      for what, use in APIS.items() if what not in found.asks and re.search(use, line.partition("//")[0])]
    tests.append(_check("what iOS asks the owner has a reason", "\n".join(asked)))
    open_ = []
    for f in sorted(f for p in ("App", "Shared", *iphone.PARTS) for f in (ctx.root / "ios" / p).rglob("*.swift")):
        mine = f.is_relative_to(ctx.root / "ios/App/Demo")
        lines = iphone.shown_to_all(f.read_text(errors="replace"), re.compile("." if mine else r"\bStandards\s*\.\s*(demo|steps|leaveDemo)\b"))
        open_ += [f"{f.relative_to(ctx.root)}:{n}: error: this would be in the app people install: put it in `#if STEPS`" for n in lines[:1]]
    open_ += [f"{f.relative_to(ctx.root)} cannot be looked for in the app that is built: a picture of the steps is a file of its own, not in an asset catalog"
              for f in sorted((ctx.root / "ios/App/Demo").rglob("*.xcassets"))]
    tests.append(_check("the steps are in no app people install", "\n".join(open_)))
    places = ("App", "Core", "Shared", *iphone.PARTS, "Tests/Core", "Tests/App", "Tests/Screens")
    lost = [str(f.relative_to(ctx.root)) for f in sorted((ctx.root / "ios").rglob("*.swift")) if not any(f.is_relative_to(ctx.root / "ios" / p) for p in places)]
    tests.append(_check("every file is in a part of the app", "\n".join(f"{f}:1: error: nothing builds this file: ios/ has {', '.join(places)}" for f in lost)))
    return Outcome(tests)


def _check(name: str, wrong: str, seconds: float = 0, command: str | None = None) -> Test:
    if not wrong:
        return Test(name, name, seconds)
    m = ERROR.search(shell.clean(wrong))
    return Test(name, name, seconds, "failed", m and m["file"], int(m["line"]) if m else None, m["said"] if m else shell.tail(wrong, 3, 300), shell.tail(wrong, 60, 6000), command)


def core(ctx: Context, only: list[str] | None = None) -> Outcome:
    """`Core/` and its tests as a Swift package, on Linux in seconds."""
    found, at = app(ctx)
    kit = ["--package-path", str(at / "Kit"), "--scratch-path", str(work(ctx) / "core")]
    done = ctx.shell(["swift", "build", "--build-tests", *kit], limit=ctx.limit)
    if not done.ok:
        return Outcome(broken=_errors(iphone.ours(found, at, done.output)), broken_command="standards run iphone-core")
    if not (at / "Kit/Tests").is_dir():
        return Outcome([Test("builds", "Core builds without a screen", done.seconds)])
    report = ctx.out / "core.xml"
    for old in ctx.out.glob("core*.xml"):
        old.unlink()
    some = [x for t in only or [] for x in ("--filter", "^" + re.escape(t.split("(")[0]) + r"\b")]
    ran = ctx.shell(["swift", "test", "--skip-build", *kit, "--xunit-output", str(report), *some], limit=ctx.limit)
    tests = []
    for file in sorted(ctx.out.glob("core*.xml")):
        for _, el, verdict, message, detail in junit.cases(file):
            id_ = f"{el.get('classname', '')}/{el.get('name', '')}"
            said = iphone.ours(found, at, "\n".join(x for x in (message, detail) if x))
            m = re.search(rf"^.*(?:Test|Issue)? ?.*{re.escape(el.get('name', '').split('(')[0])}.* recorded an issue at (\S+?):(\d+)(?::\d+)?: (.+)$", ran.output, re.M) if verdict == "failed" else None
            file_ = next((str(f.relative_to(ctx.root)) for f in (ctx.root / "ios/Tests/Core").rglob(m[1])), None) if m else None
            tests.append(Test(id_, id_.replace("CoreTests.", "").replace("/", " › "), float(el.get("time") or 0), verdict, file_, int(m[2]) if m else None, (m[3] if m else said) or None,
                              shell.tail(iphone.ours(found, at, ran.output), 40, 4000) if verdict == "failed" else None, f"standards run iphone-core '{id_}'"))
    if not ran.ok and not any(t.verdict == "failed" for t in tests):  # it crashed, or ran out of time
        tests.append(Test("core", "Core's tests end", ran.seconds, "timed-out" if ran.timed_out else "failed", output=shell.tail(ran.output, 60, 6000), message="the tests stopped before they were done"))
    return Outcome(tests)


# ---- On a Mac -------------------------------------------------------------------------------------


def xcodebuild(ctx: Context, kind: str) -> list[str]:
    found, at = app(ctx)
    signing = ["CODE_SIGNING_ALLOWED=NO"] if kind == "release" else ["CODE_SIGN_IDENTITY=-", "CODE_SIGNING_REQUIRED=NO", "AD_HOC_CODE_SIGNING_ALLOWED=YES"]
    return ["xcodebuild", "-project", str(at / "App.xcodeproj"), "-scheme", "App", "-configuration", "Release" if kind == "release" else "Debug",
            "-destination", "generic/platform=iOS" if kind == "release" else f"platform=iOS Simulator,id={ctx.env.get('SIMULATOR_UDID', '')}",
            "-derivedDataPath", str(work(ctx) / kind), "-clonedSourcePackagesDirPath", str(work(ctx) / "packages"), "-skipPackagePluginValidation", "-skipMacroValidation",
            "-IDEBuildingContinueBuildingAfterErrors=YES",  # every mistake at once
            "COMPILER_INDEX_STORE_ENABLE=NO", *signing]


def built(ctx: Context, kind: str) -> tuple[Path, float]:
    """The app, built the one way or the other, once for each runner."""
    found, at = app(ctx)
    out = work(ctx) / kind / "Build/Products" / ("Release-iphoneos" if kind == "release" else "Debug-iphonesimulator") / "App.app"
    said = _said(ctx, kind)
    if said:
        if said["wrong"]:
            raise Theirs(said["wrong"])
        return out, said["seconds"]
    done = ctx.shell([*xcodebuild(ctx, kind), "build" if kind == "release" else "build-for-testing"], limit=ctx.limit)
    text = iphone.ours(found, at, shell.clean(done.output))
    wrong = "" if done.ok else _errors(text)
    if not done.ok and not re.search(r"\berror: ", text):
        raise Failed(shell.tail(text, 30, 3000))
    (work(ctx) / f"{kind}.json").write_text(json.dumps({"of": iphone.digest(found), "wrong": wrong, "seconds": done.seconds}))
    if wrong:
        raise Theirs(wrong)
    return out, done.seconds


def _said(ctx: Context, kind: str) -> dict | None:
    """What became of a build on this runner, of the app as it is now."""
    try:
        said = json.loads((work(ctx) / f"{kind}.json").read_text())
    except (OSError, ValueError):
        return None
    return said if said["of"] == iphone.digest(app(ctx)[0]) else None


def _errors(text: str) -> str:
    """The errors of a build, before the thousand lines of what went well."""
    lines, kept = shell.clean(text).splitlines(), []
    at = r"^\S[^:\n]*:\d+:\d+: (fatal )?error: "  # (where there are some with a place, the others only repeat them)
    said = at if any(re.search(at, x) for x in lines) else r"(^|\s)(fatal )?error: "
    for n, line in enumerate(lines):
        if re.search(said, line) and line not in kept:
            kept += [line, *[x for x in lines[n + 1:n + 4] if not re.search(r"(error|warning|note): ", x)]]
    return "\n".join(kept[:80]) or shell.tail(text, 60, 6000)


def _app_builds(run):
    """What cannot run because the app does not build is said once, by the suite that builds it."""
    def of(ctx: Context, only: list[str] | None = None) -> Outcome:
        try:
            return run(ctx, only)
        except Theirs as e:
            if ctx.suite.runner != "iphone-build" and (_said(ctx, "release") or {}).get("wrong"):
                return Outcome([Test("builds", "not tried: the app does not build", 0, "skipped")])
            return Outcome(broken=str(e), broken_command="standards run iphone-build --on ci")
    return of


@_app_builds
def build(ctx: Context, only: list[str] | None = None) -> Outcome:
    found, _ = app(ctx)
    out, seconds = built(ctx, "release")
    parts = [p.stem for p in (out / "PlugIns").glob("*.appex")]
    missing = sorted(set(found.parts) - set(parts))
    hand_over(ctx, found, out)
    return Outcome([Test("release", "builds as it is released", seconds),
                    _check("its widgets, share and notifications are in it", "".join(f"{m} was not built into the app\n" for m in missing)),
                    *([] if preview() else [_check("nothing of its demo is in it", left(ctx, out))])])


def left(ctx: Context, out: Path) -> str:
    """The files of the demo that are in an app people install, where they are not to be."""
    there = {f.name for f in out.rglob("*")}  # (Xcode puts what is in a folder beside everything else)
    return "".join(f"{f.relative_to(ctx.root)} is in the app that is released\n" for f in iphone.of_the_steps(ctx.root) if f.name in there)


def hand_over(ctx: Context, found: iphone.App, out: Path) -> None:
    """The app as it was built, for whoever signs it: kept with the run, with its icon for the page."""
    to = ctx.out / "app"
    shutil.rmtree(to, ignore_errors=True)
    to.mkdir()
    (out / iphone.ABOUT).write_text(json.dumps(iphone.about(found)))
    _must(ctx, ["ditto", "-c", "-k", "--keepParent", "--norsrc", str(out), str(to / "app.zip")], 300)
    icon, tools = ctx.root / found.icon, sorted(Path(ctx.env.get("DEVELOPER_DIR", "/Applications/Xcode.app/Contents/Developer")).parent.rglob("Icon Composer.app/Contents/Executables/ictool"))
    if tools:
        ctx.shell([str(tools[0]), str(icon), "--export-image", "--output-file", str(to / "icon.png"), "--platform", "iOS", "--rendition", "Default", "--width", "180", "--height", "180", "--scale", "1"], limit=120)
    (to / "about.json").write_text(json.dumps({"app": found.id, "name": found.name}))


def _awake(ctx: Context) -> None:
    """A simulated iPhone that was turned on for the first time is at work for minutes, and the first app it opens
    takes one: Apple's own, so that no test waits for it."""
    mark = work(ctx) / "awake"
    if mark.exists():
        return
    for _ in range(6):
        done = ctx.shell(["xcrun", "simctl", "launch", "--terminate-running-process", ctx.env["SIMULATOR_UDID"], "com.apple.Preferences"], limit=120)
        if done.ok and done.seconds < 8:
            break
    ctx.shell(["xcrun", "simctl", "terminate", ctx.env["SIMULATOR_UDID"], "com.apple.Preferences"], limit=60)
    mark.write_text("")


def _tested(ctx: Context, target: str, only: list[str] | None, name: str) -> tuple[Path, shell.Done]:
    """Run a bundle of tests on the iPhone; Apple's result of it."""
    built(ctx, "debug")
    _awake(ctx)
    result = ctx.out / f"{name}.xcresult"
    shutil.rmtree(result, ignore_errors=True)
    # (Swift Testing's names end with their brackets and XCTest's do not; what is not there is passed over)
    some = [f"-only-testing:{target}/{t.removesuffix('()')}{end}" for t in only for end in ("", "()")] if only else [f"-only-testing:{target}"]
    done = ctx.shell([*xcodebuild(ctx, "debug"), "test-without-building", *some, "-resultBundlePath", str(result), "-test-timeouts-enabled", "YES", "-default-test-execution-time-allowance", "120",
                      "-parallel-testing-enabled", "NO",  # one iPhone, not copies of it
                      "-collect-test-diagnostics", "never"],  # ten minutes of the iPhone's own logs for each run with a failure
                     limit=ctx.limit, env={"TEST_RUNNER_STEP": iphone.steps(ctx.root)[0][0]["id"]})
    return result, done


def results(told: dict, root: Path) -> list[Test]:
    """The tests of `xcresulttool get test-results tests`."""
    out = []

    def walk(node: dict, around: list[str]) -> None:
        kind = node.get("nodeType")
        if kind == "Test Case":
            id_ = node.get("nodeIdentifier") or node["name"]
            said = [c for c in node.get("children", []) if c.get("nodeType") == "Failure Message"] or [g for c in node.get("children", []) for g in c.get("children", []) if g.get("nodeType") == "Failure Message"]
            words = said[0]["name"] if said else None
            m = re.match(r"(\w[\w+.-]*\.swift):(\d+): (.*)", words or "", re.S)
            file = next((str(f.relative_to(root)) for f in (root / "ios").rglob(m[1])), None) if m else None
            verdict = {"Passed": "passed", "Failed": "failed", "Skipped": "skipped", "Expected Failure": "passed"}.get(node.get("result", ""), "failed")
            out.append(Test(id_, " › ".join(dict.fromkeys([*around, node["name"]])), float(node.get("durationInSeconds") or 0), verdict, file, int(m[2]) if m else None,
                            m[3] if m else words, "\n".join(s["name"] for s in said) or None))
            return
        for c in node.get("children", []):
            walk(c, [*around, node["name"]] if kind == "Test Suite" else around)

    for n in told.get("testNodes", []):
        walk(n, [])
    return out


def _suite(target: str):
    @_app_builds
    def run(ctx: Context, only: list[str] | None = None) -> Outcome:
        result, done = _tested(ctx, target, only, target)
        told = ctx.shell(["xcrun", "xcresulttool", "get", "test-results", "tests", "--path", str(result)], limit=300, keep=50_000_000)
        try:
            tests = results(json.loads(told.output[told.output.index("{"):]), ctx.root)
        except ValueError:
            tests = []
        if not tests or not done.ok and not any(t.verdict == "failed" for t in tests):
            raise Failed(f"the tests did not run on the simulated iPhone\n{shell.tail(done.output, 30, 3000)}")
        if done.ok:
            shutil.rmtree(result, ignore_errors=True)
        for t in tests:
            t.command = f"standards run {ctx.suite.name} '{t.id}' --on ci"
        return Outcome(tests)
    return run


unit, ui = _suite("AppTests"), _suite("ScreenTests")


@_app_builds
def look(ctx: Context, only: list[str] | None = None) -> Outcome:
    """A picture of every step of the demo, by day and by night, as the iPhone shows it."""
    found, _ = app(ctx)
    out, _ = built(ctx, "debug")
    _awake(ctx)
    phone, sim = ctx.env["SIMULATOR_UDID"], ["xcrun", "simctl"]
    _must(ctx, [*sim, "install", phone, str(out)], 300)
    ctx.shell([*sim, "status_bar", phone, "override", "--time", "9:41", "--dataNetwork", "wifi", "--wifiBars", "3", "--cellularMode", "active", "--cellularBars", "4", "--batteryState", "charged", "--batteryLevel", "100"], limit=60)
    folder = ctx.out / "traces/pictures"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    tests = {}
    for light, called in (("day", "light"), ("night", "dark")):
        _must(ctx, [*sim, "ui", phone, "appearance", called], 60)
        for s in iphone.steps(ctx.root)[0]:
            if only is not None and s["id"] not in only:
                continue
            t = tests.setdefault(s["id"], Test(s["id"], s["name"], command=f"standards run iphone-look {s['id']} --on ci"))
            wrong, seconds = _picture(ctx, found.bundle(), s["id"], folder / f"{s['id']}-{light}.png")
            t.seconds += seconds
            if wrong:
                t.verdict, t.message = "failed", f"by {light}: {wrong}"
    ctx.shell([*sim, "ui", phone, "appearance", "light"], limit=60)
    ctx.shell([*sim, "terminate", phone, found.bundle()], limit=60)
    if only is None:
        looks.compared(ctx.root, folder, Path(os.environ.get("RUNNER_TEMP", "/nowhere")) / "before", lambda a, b: ctx.shell(["sips", "-s", "format", "bmp", str(a), "--out", str(b)], limit=60).ok)
    return Outcome(list(tests.values()))


def opened(ctx: Context, step: str = "", still: bool = False, picture: Path | None = None) -> str:
    """Builds the app as it is now and leaves it open on the simulated iPhone, for whoever wants to use it
    (`standards iphone open`). Which iPhone that is."""
    known = [s["id"] for s in iphone.steps(ctx.root)[0]]
    if step and step not in known:
        raise Theirs(f"{step} is no step of its demo: {', '.join(known)}")
    apple.xcode(ctx)
    phone = apple.simulator(ctx)
    if app(ctx)[0].packages:
        _must(ctx, [*xcodebuild(ctx, "debug"), "-resolvePackageDependencies"])
    out, _ = built(ctx, "debug")
    _awake(ctx)
    sim = ["xcrun", "simctl"]
    _must(ctx, [*sim, "install", phone["udid"], str(out)], 300)
    _must(ctx, [*sim, "launch", "--terminate-running-process", phone["udid"], app(ctx)[0].bundle(), *(["-demo", step] if step else []), *(["-still"] if still else [])], 120)
    # A Mac that has just come is busy, and the first question to its iPhone runs out of time: whoever taps next
    # should not be the one to find out.
    if ctx.shell("command -v axe", limit=20).ok:
        for _ in range(8):
            if ctx.shell(["axe", "describe-ui", "--udid", phone["udid"]], limit=90).ok:
                break
            time.sleep(3)
    if picture:
        picture.parent.mkdir(parents=True, exist_ok=True)
        _must(ctx, ["bash", "-c", 'sleep 2; xcrun simctl io "$0" screenshot --type=png "$1" 2>&1', phone["udid"], str(picture)], 60)
    return f"{phone['name']}, iOS {phone['ios']}, {phone['udid']}"


def _picture(ctx: Context, bundle: str, step: str, to: Path) -> tuple[str, float]:
    """The app at one step, once nothing moves any more; what is wrong with it, and how long it took."""
    phone, sim = ctx.env["SIMULATOR_UDID"], ["xcrun", "simctl"]
    raw = ctx.out / "screen.png"
    begun = ctx.shell([*sim, "launch", "--terminate-running-process", phone, bundle, "-demo", step, "-still"], limit=90)
    if not begun.ok:
        raise Failed(f"the simulated iPhone did not open the app\n{shell.tail(begun.output)}")
    pid, seconds, before = begun.output.rpartition(":")[2].strip(), begun.seconds, b""
    for _ in range(14):
        shot = ctx.shell(["bash", "-c", f"sleep 0.5; xcrun simctl io {phone} screenshot --type=png '{raw}' 2>&1"], limit=60)
        seconds += shot.seconds
        if not shot.ok:
            raise Failed(f"no picture of the simulated iPhone\n{shell.tail(shot.output)}")
        now = raw.read_bytes()
        if now == before:
            break
        before = now
    _must(ctx, ["sips", "--resampleWidth", "603", str(raw), "--out", str(to)], 60)
    if pid.isdigit() and not ctx.shell(["kill", "-0", pid], limit=20).ok:
        log = ctx.shell(f"ls -t ~/Library/Logs/DiagnosticReports/App-*.ips 2>/dev/null | head -1 | xargs -I{{}} grep -m1 -A3 '\"asi\"\\|\"exception\"' {{}}", limit=20)
        return "the app ended by itself " + shell.tail(log.output, 4, 400), seconds
    return "", seconds


@_app_builds
def budgets(ctx: Context, only: list[str] | None = None) -> Outcome:
    """How large it is, how long it takes to open, and whether it keeps up while it scrolls."""
    found, most = app(ctx)[0], iphone.standard()["iphone"]["budgets"]
    release = work(ctx) / "release/Build/Products/Release-iphoneos/App.app"
    tests = []
    if not release.is_dir():
        release, _ = built(ctx, "release")
    size = sum(f.stat().st_size for f in release.rglob("*") if f.is_file()) / 1e6
    tests.append(_budget("size", "its size", size, most["size_mb"], "MB"))
    out, _ = built(ctx, "debug")
    _awake(ctx)
    phone, sim = ctx.env["SIMULATOR_UDID"], ["xcrun", "simctl"]
    _must(ctx, [*sim, "install", phone, str(out)], 300)
    ctx.shell(f"rm -f {_measured(ctx, found)}", limit=60)
    for n in range(1, 6):  # by itself: what moves a finger for a test makes it open twice as slowly
        _must(ctx, [*sim, "launch", "--terminate-running-process", phone, found.bundle(), "-demo", iphone.steps(ctx.root)[0][0]["id"], "-measure"], 120)
        for _ in range(60):
            opened = _wrote_down(ctx, found)["open"]
            if len(opened) >= n:
                break
            time.sleep(0.5)
    _, done = _tested(ctx, "Budgets", None, "Budgets")
    said = measured({**_wrote_down(ctx, found), "open": opened})
    if "open" not in said:
        raise Failed(f"nothing was measured on the simulated iPhone\n{shell.tail(done.output, 30, 3000)}")
    tests.append(_budget("open", "the time to its first screen", said["open"] * 1000, most["open_ms"], "ms"))
    if "hitches" in said:
        tests.append(_budget("scroll", "what it holds up while it scrolls", said["hitches"], most["hitch_ms_per_s"], "ms in each second"))
    return Outcome(tests)


def _budget(id_: str, name: str, is_: float, most: float, unit: str) -> Test:
    number = f"{is_:.0f}" if is_ >= 10 else f"{is_:.1f}"
    t = Test(id_, f"{name}: {number} {unit}, at most {most}")
    if is_ > most:
        t.verdict, t.message = "failed", f"{name} is {number} {unit}; at most {most} are allowed"
    return t


def _measured(ctx: Context, found: iphone.App) -> str:
    """Where the app writes that down, for a shell."""
    return f'"$(xcrun simctl get_app_container {ctx.env["SIMULATOR_UDID"]} {found.bundle()} data)/Library/Caches/standards.measured.json"'


def _wrote_down(ctx: Context, found: iphone.App) -> dict:
    try:
        return json.loads(ctx.shell(f"cat {_measured(ctx, found)}", limit=60).output)
    except ValueError:  # nothing yet
        return {"open": [], "scrolled": 0, "late": 0}


def measured(told: dict) -> dict[str, float]:
    """The middle of the times it was opened, in seconds, and the milliseconds its frames were late in each second it
    scrolled: of what the app wrote down itself (iphone/Standards/Measure.swift)."""
    out, times = {}, sorted(told["open"])
    if times:
        out["open"] = times[len(times) // 2]
    if told["scrolled"] >= 0.5:  # what fits on the screen does not scroll
        out["hitches"] = told["late"] / told["scrolled"] * 1000
    return out


SUITES = {"iphone-lint": lint, "iphone-core": core, "iphone-build": build, "iphone-unit": unit, "iphone-ui": ui, "iphone-look": look, "iphone-budgets": budgets}
