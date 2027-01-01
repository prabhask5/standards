"""iPhone apps: what is declared, what is made of it, and what the suites read (ARCHITECTURE.md § iPhone apps).
The suites themselves run on a Mac (tests/iphone/hello.py); what needs none is tried here with the real Swift."""

import dataclasses
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import config, discover, iphone, job, looks, plan, report, runner  # noqa: E402
from standards_ci.adapters import iphone as adapter  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent / "fakes"))
import somebodys  # noqa: E402

os.environ.pop("GITHUB_REPOSITORY", None)  # an app is called like its repository, which here is a folder


def setUpModule():
    for p in somebodys.settings():
        p.start()
        unittest.addModuleCleanup(p.stop)


def made(test: unittest.TestCase, with_=(), **kw) -> Path:
    at = Path(tempfile.mkdtemp()) / "notes"
    test.addCleanup(shutil.rmtree, at.parent, True)
    at.mkdir()
    iphone.new(at, kw.pop("name", "Notes"), with_=with_, **kw)
    return at


def edit(root: Path, more: str) -> None:
    (root / "tests/ci.toml").write_text((root / "tests/ci.toml").read_text() + more)


class Declared(unittest.TestCase):
    def problems(self, root):
        try:
            config.load(root)
        except config.ConfigError as e:
            return e.problems
        return []

    def test_a_new_app_is_a_whole_one(self):
        root = made(self, ["Widgets", "Share", "Notifications"])
        app = config.load(root).iphone
        self.assertEqual((app.name, app.id, app.parts), ("Notes", "notes", ["Widgets", "Share", "Notifications"]))
        self.assertEqual(app.bundle(), iphone.prefix() + ".notes")
        self.assertEqual(app.bundle("Widgets", preview=True), iphone.prefix() + ".notes.preview.widgets")

    def test_an_app_that_is_there_is_not_written_over(self):
        root = made(self)
        with self.assertRaises(FileExistsError):
            iphone.new(root, "Other")

    def test_every_mistake_is_named_at_once(self):
        root = made(self)
        edit(root, 'colour = "red"\nid = "Notes!"\nbackground = ["always"]\nrights = ["money"]\nopens = ["https"]\npasskeys = "https://x"\n'
                   '[iphone.asks]\nlocation = "why"\nsmell = "To smell the roses."\n[iphone.packages]\nGRDB = "https://github.com/groue/GRDB.swift"\n')
        said = "\n".join(self.problems(root))
        for word in ("iphone.colour: unknown key", "iphone.id: 'Notes!'", "'always' is not one of", "'money' is not one of", "'https' is not the beginning", "iphone.passkeys",
                     "iphone.asks.location: say in a sentence", "iphone.asks.smell: not one of", "one exact version"):
            self.assertIn(word, said)

    def test_a_first_frame_is_two_colours_or_refused(self):
        said = {'"#f4efe6"': "iphone.launch: must be a table", '{ day = "#f4efe6" }': "iphone.launch.night: a colour", '{ day = "#f4efe6", night = "#2b2516", dusk = "#000000" }': "iphone.launch.dusk: unknown key",
                '{ day = "#fff", night = "#2b2516" }': "iphone.launch.day: a colour", '{ day = "white", night = "#2b2516" }': "iphone.launch.day: a colour",
                '{ day = 16, night = "#2b2516" }': "iphone.launch.day: a colour", '{ day = "#f4efe6\\n", night = "#2b2516" }': "iphone.launch.day: a colour", "{}": "iphone.launch.day: a colour"}
        for value, wanted in said.items():
            root = made(self)
            edit(root, f"launch = {value}\n")
            self.assertIn(wanted, "\n".join(self.problems(root)), value)

    def test_the_files_an_app_cannot_be_without(self):
        root = made(self)
        shutil.rmtree(root / "ios/App/Icon.icon")
        (root / "ios/App/Demo/steps.json").write_text('[{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]')
        (root / "ios/App.xcodeproj").mkdir()
        said = "\n".join(self.problems(root))
        self.assertIn("not an icon of Icon Composer's", said)
        self.assertIn("'a' twice", said)
        self.assertIn("ios/App.xcodeproj is made by standards", said)

    def test_nothing_of_a_real_app_is_written_into_standards(self):
        """Any repository can have an app: none is named where an app is built, signed or kept."""
        names = [r"[\"'](?:com|io|net|org|dev)\.(?!apple\.|example\.)[a-z][a-z0-9-]+\.[A-Za-z]"]
        for f in [*(ROOT / "ci/standards_ci").rglob("iphone*.py"), ROOT / "ci/standards_ci/looks.py", *(ROOT / "iphone").rglob("*.swift"), *(ROOT / "templates/iphone").rglob("*.*")]:
            if f.is_file():
                for name in names:
                    self.assertIsNone(re.search("(?i)" + name, f.read_text()), str(f))


class Suites(unittest.TestCase):
    def test_the_folders_say_what_runs(self):
        root = made(self)
        names = [n for n in discover.suites(root, config.load(root)) if n.startswith("iphone")]
        self.assertEqual(names, ["iphone-lint", "iphone-core", "iphone-build", "iphone-unit", "iphone-ui", "iphone-look", "iphone-budgets"])
        shutil.rmtree(root / "ios/Core")
        shutil.rmtree(root / "ios/Tests/Screens")
        names = [n for n in discover.suites(root, config.load(root)) if n.startswith("iphone")]
        self.assertEqual(names, ["iphone-lint", "iphone-build", "iphone-unit", "iphone-look", "iphone-budgets"])

    def jobs(self, root, mode, changed):
        return [j["suite"] for j in plan.plan(root, mode, changed=changed)["jobs"]]

    def test_only_a_change_of_the_app_builds_it_and_that_runs_nothing_else(self):
        root = made(self)
        (root / "go.mod").write_text("module x\n")
        (root / "main.go").write_text("package main\nfunc main() {}\n")
        self.assertIn("iphone-build", self.jobs(root, "pr", ["ios/App/Home.swift"]))
        self.assertNotIn("go-unit", self.jobs(root, "pr", ["ios/App/Home.swift"]))
        self.assertFalse([n for n in self.jobs(root, "pr", ["main.go"]) if n.startswith("iphone")])
        self.assertIn("go-unit", self.jobs(root, "pr", ["main.go"]))
        # On main everything runs, but a Mac only for what the last version of the app does not have.
        on_main = self.jobs(root, "main", ["main.go"])
        self.assertIn("go-unit", on_main)
        self.assertIn("iphone-core", on_main)
        self.assertNotIn("iphone-build", on_main)
        self.assertIn("iphone-build", self.jobs(root, "main", None))
        self.assertIn("iphone-build", self.jobs(root, "nightly", None))

    def test_what_changed_since_the_last_version(self):
        root = made(self)
        git = lambda *a: subprocess.run(["git", "-c", "user.name=alex", "-c", "user.email=alex@example.com", *a], cwd=root, check=True, capture_output=True)
        git("init", "-q")
        git("add", "-A")
        git("commit", "-qm", "one")
        self.assertIsNone(iphone.changed(root))
        git("tag", "iphone-v1.0.0")
        edit(root, '\n[suite.other]\nrun = "true"\n')
        self.assertEqual(iphone.changed(root), [])  # a line of tests/ci.toml that is not the app's
        (root / "ios/App/Home.swift").write_text("import SwiftUI\n")
        self.assertEqual(iphone.changed(root), ["ios/App/Home.swift"])
        toml = (root / "tests/ci.toml").read_text()
        (root / "tests/ci.toml").write_text(toml.replace('name = "Notes"', 'name = "Others"'))
        self.assertIn("tests/ci.toml", iphone.changed(root))

    def test_a_mac_does_all_of_it_in_its_order_and_a_second_round_has_a_name_of_its_own(self):
        root = made(self)
        jobs = plan.plan(root, "main")["jobs"]
        mac = [m for m in runner.matrix(root, jobs) if m["id"] == "iphone"]
        self.assertEqual([m["jobs"] for m in mac], ["iphone-build iphone-unit iphone-ui iphone-look iphone-budgets"])
        self.assertEqual((mac[0]["runs_on"], mac[0]["minutes"]), (["xcode-27"], runner.MAC_MINUTES))
        self.assertEqual([m["id"] for m in runner.matrix(root, [j for j in jobs if j["suite"] == "iphone-ui"], second=True)], ["again-iphone"])

    def test_the_results_of_the_second_round_stand_beside_the_first(self):
        with tempfile.TemporaryDirectory() as d:
            for folder, id_, said in (("standards-job-again-iphone", "b", 2), ("standards-job-iphone", "a", 1), ("standards-job-iphone", "b", 1)):
                (Path(d) / folder).mkdir(exist_ok=True)
                (Path(d) / folder / f"{id_}.json").write_text(json.dumps({"id": id_, "tests": [], "steps": [], "round": said}))
            self.assertEqual({r["id"]: r["round"] for r in report.gather(Path(d))}, {"a": 1, "b": 2})


class Made(unittest.TestCase):
    def app(self, **kw):
        root = made(self, ["Widgets", "Share", "Notifications"])
        edit(root, 'passkeys = "notes"\nbackground = ["audio", "downloads"]\nopens = ["notes"]\nrights = ["nfc"]\n[iphone.asks]\nlocation = "Each note keeps its place."\n'
                   '[iphone.packages]\nGRDB = "https://github.com/groue/GRDB.swift 7.8.0"\n')
        return config.load(root).iphone

    def test_what_ios_reads(self):
        app = self.app()
        info = iphone.info(app)
        self.assertEqual(info["NSLocationWhenInUseUsageDescription"], "Each note keeps its place.")
        self.assertEqual(info["UIBackgroundModes"], ["remote-notification", "audio", "fetch", "processing"])
        self.assertEqual([t["CFBundleURLSchemes"] for t in info["CFBundleURLTypes"]], [["$(PRODUCT_BUNDLE_IDENTIFIER)"], ["notes"]])
        self.assertEqual(iphone.info(app, "Widgets")["NSExtension"], {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"})
        self.assertNotIn("UIBackgroundModes", iphone.info(app, "Widgets"))

    def test_the_parts_share_a_keychain_and_a_preview_has_its_own(self):
        app = self.app()
        own, preview = iphone.entitlements(app, team="T", domain="example.com"), iphone.entitlements(app, preview=True, team="T")
        self.assertEqual(own["keychain-access-groups"], iphone.entitlements(app, "Share", team="T")["keychain-access-groups"])
        self.assertNotEqual(own["keychain-access-groups"], preview["keychain-access-groups"])
        self.assertEqual(own["application-identifier"], f"T.{app.bundle()}")
        self.assertIn("webcredentials:notes.example.com", own["com.apple.developer.associated-domains"])
        self.assertNotIn("aps-environment", iphone.entitlements(app, "Share", team="T"))
        self.assertEqual(iphone.capabilities(app), ["ASSOCIATED_DOMAINS", "NFC_TAG_READING", "PUSH_NOTIFICATIONS"])

    def test_the_project_is_whole_and_the_same_each_time(self):
        app = self.app()
        with tempfile.TemporaryDirectory() as d:
            at = iphone.write(app, Path(d) / "made")
            first = (at / "project.pbxproj").read_bytes()
            self.assertEqual((iphone.write(app, Path(d) / "made") / "project.pbxproj").read_bytes(), first)
            self.assertEqual({w for w in ("<integer>", "<true/>", "<false/>") if w.encode() in first}, set())  # Xcode: "Could not open"
            objects = plistlib.loads(first)["objects"]
            lost = [(k, v) for k, o in objects.items() for v in self.names(o) if v not in objects]
            self.assertEqual(lost, [])
            targets = {o["name"]: o for o in objects.values() if o["isa"] == "PBXNativeTarget"}
            self.assertEqual(sorted(targets), ["App", "AppTests", "Budgets", "Notifications", "ScreenTests", "Share", "Widgets"])
            self.assertEqual(len(targets["App"]["dependencies"]), 3)
            self.assertIn('exact: "7.8.0"', (Path(d) / "made/Kit/Package.swift").read_text())
            for part in ("App", "Widgets", "Share", "Notifications"):
                self.assertTrue((Path(d) / f"made/{part}.plist").is_file())

    def settings(self, app, preview=False):
        """What each target is built with, for the tests and for whoever installs it."""
        with tempfile.TemporaryDirectory() as d:
            objects = plistlib.loads((iphone.write(app, Path(d) / "made", preview=preview) / "project.pbxproj").read_bytes())["objects"]
        out = {}
        for o in objects.values():
            if o["isa"] == "PBXNativeTarget":
                out[o["name"]] = {objects[c]["name"]: objects[c]["buildSettings"] for c in objects[o["buildConfigurationList"]]["buildConfigurations"]}
                out[o["name"]]["folders"] = [(g, objects[g]["path"]) for g in o.get("fileSystemSynchronizedGroups", [])]
        return out

    def test_the_steps_are_in_tests_and_previews_and_not_in_what_is_installed(self):
        app = self.app()
        (app.ios / "App/Demo/pictures/old").mkdir(parents=True)
        (app.ios / "App/Demo/pictures/old/fern.png").write_bytes(b"")
        for part, there in self.settings(app).items():  # one file of Shared is the same in all of them
            if part in ("App", "Widgets", "Share", "Notifications"):
                self.assertEqual([("STEPS" in there[c]["SWIFT_ACTIVE_COMPILATION_CONDITIONS"]) for c in ("Debug", "Release")], [True, False], part)
                self.assertIn("STEPS", self.settings(app, preview=True)[part]["Release"]["SWIFT_ACTIVE_COMPILATION_CONDITIONS"])
        built = self.settings(app)["App"]
        self.assertIn("STEPS", built["Debug"]["SWIFT_ACTIVE_COMPILATION_CONDITIONS"])
        self.assertNotIn("EXCLUDED_SOURCE_FILE_NAMES", built["Debug"])
        self.assertNotIn("STEPS", built["Release"]["SWIFT_ACTIVE_COMPILATION_CONDITIONS"])
        self.assertEqual(built["Release"]["EXCLUDED_SOURCE_FILE_NAMES"], ["*/App/Demo/pictures/old/fern.png", "*/App/Demo/steps.json"])
        tried = self.settings(app, preview=True)["App"]["Release"]
        self.assertIn("STEPS", tried["SWIFT_ACTIVE_COMPILATION_CONDITIONS"])
        self.assertNotIn("EXCLUDED_SOURCE_FILE_NAMES", tried)

    def test_a_file_of_the_demo_in_a_released_app_is_named(self):
        ctx = mock.Mock(root=self.app().root)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(adapter.left(ctx, Path(d)), "")
            (ctx.root / "ios/App/Demo/pictures").mkdir()
            for name in ("steps.json", "pictures/fern.png"):
                (ctx.root / "ios/App/Demo" / name).touch()
                (Path(d) / Path(name).name).write_text("[]")
                said = adapter._check("it", adapter.left(ctx, Path(d)))
                self.assertEqual((said.verdict, f"ios/App/Demo/{name}" in said.output), ("failed", True))

    def test_the_module_knows_the_steps_where_the_app_does(self):
        app = self.app()
        with tempfile.TemporaryDirectory() as d:
            for preview, wanted in ((False, '.define("STEPS", .when(configuration: .debug))'), (True, '.define("STEPS")')):
                iphone.write(app, Path(d) / "made", preview=preview)
                line = next(x for x in (Path(d) / "made/Kit/Package.swift").read_text().splitlines() if 'name: "Standards", dep' in x)
                self.assertIn(wanted + "]", line)

    def test_a_previews_icon_keeps_to_four_groups(self):
        """Xcode refuses a fifth, and the band is one: the layers are all there, from the front to the back."""
        def icon(groups: list) -> list:
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "icon.json").write_text(json.dumps({"fill": "automatic", "groups": groups}))
                iphone.banded(Path(d))
                return json.loads((Path(d) / "icon.json").read_text())["groups"]
        group = lambda name, **more: {"layers": [{"name": name}], "shadow": {"kind": name}, **more}
        names = lambda groups: [[x["name"] for x in g["layers"]] for g in groups]
        self.assertEqual(names(icon([group("a")])), [["standards-band"], ["a"]])
        self.assertEqual(names(icon([group(x) for x in "abc"])), [["standards-band"], ["a"], ["b"], ["c"]])
        self.assertEqual(names(icon([group(x) for x in "abcd"])), [["standards-band"], ["a"], ["b"], ["c", "d"]])
        self.assertEqual(icon([group(x) for x in "abcd"])[3]["shadow"], {"kind": "c"})
        self.assertEqual(names(icon([group("a"), group("b", hidden=True), group("c"), group("d")])), [["standards-band"], ["a"], ["c"], ["d"]])

    def test_the_first_frame_has_the_colours_the_repository_names(self):
        app = self.app()
        self.assertEqual(iphone.info(app)["UILaunchScreen"], {})
        before = self.settings(app)
        root = made(self, ["Widgets"])
        edit(root, 'launch = { day = "#F4efe6", night = "#2b2516" }\n')
        app = config.load(root).iphone
        self.assertNotIn("UILaunchScreen", iphone.info(app, "Widgets"))
        self.assertNotEqual(iphone.digest(app), iphone.digest(dataclasses.replace(app, launch={})))
        files = sorted(root.rglob("*"))
        for preview in (False, True):
            with tempfile.TemporaryDirectory() as d:
                at = Path(d) / "made"
                iphone.write(app, at, preview=preview)
                for name in ("App", "App-Debug"):
                    colour = plistlib.loads((at / f"{name}.plist").read_bytes())["UILaunchScreen"]["UIColorName"]
                    listed = json.loads((at / f"Launch/Launch.xcassets/{colour}.colorset/Contents.json").read_text())["colors"]
                self.assertTrue((at / "Launch/Launch.xcassets/Contents.json").is_file())
            self.assertEqual([c.get("appearances") for c in listed], [None, [{"appearance": "luminosity", "value": "dark"}]])
            self.assertEqual([[c["color"]["components"][x] for x in ("red", "green", "blue")] for c in listed], [["0xF4", "0xEF", "0xE6"], ["0x2B", "0x25", "0x16"]])
            built = self.settings(app, preview)
            self.assertEqual({t for t in built if "Launch" in [path for _, path in built[t]["folders"]]}, {"App"})
        self.assertEqual(sorted(root.rglob("*")), files)  # nothing of it in the repository
        self.assertNotIn("Launch", [path for _, path in before["App"]["folders"]])

    def test_which_lines_everybody_gets(self):
        text = """import SwiftUI  // Standards.demo
#if STEPS
  let a = Standards.demo
  #if os(iOS)
    let b = Standards.demo
  #endif
#else
  let c = Standards.demo
#endif
/* let d = Standards.demo
*/
#if !STEPS
  let e = Standards.demo
#elseif STEPS && DEBUG
  let f = Standards.demo
#endif
let g = Standards.steps
"""
        self.assertEqual(iphone.shown_to_all(text, re.compile(r"Standards\.(demo|steps)")), [8, 13, 17])

    def test_only_a_build_for_the_tests_may_ask_a_server_without_a_certificate(self):
        app = self.app()
        built = self.settings(app)
        self.assertEqual([built[t][c]["INFOPLIST_FILE"] for t in ("App", "Share") for c in ("Debug", "Release")], ["App-Debug.plist", "App.plist", "Share-Debug.plist", "Share.plist"])
        with tempfile.TemporaryDirectory() as d:
            iphone.write(app, Path(d) / "made")
            read = lambda name: plistlib.loads((Path(d) / "made" / name).read_bytes())
            for part in ("App", "Widgets", "Share", "Notifications"):
                self.assertEqual(read(f"{part}-Debug.plist").pop("NSAppTransportSecurity"), {"NSAllowsLocalNetworking": True})
                self.assertNotIn("NSAppTransportSecurity", read(f"{part}.plist"))
        self.assertIs(iphone.info(app)["CADisableMinimumFrameDurationOnPhone"], True)

    def test_what_the_app_and_its_parts_share_is_one_folder_of_each(self):
        app = self.app()
        self.assertEqual(len(self.settings(app)["Widgets"]["folders"]), 1)
        (app.ios / "Shared").mkdir()
        (app.ios / "Shared/Colours.swift").write_text("import SwiftUI\n")
        for preview in (False, True):
            built = self.settings(app, preview)
            shared = {built[t]["folders"][-1] for t in ("App", "Widgets", "Share", "Notifications")}
            self.assertEqual(len(shared), 1, shared)
            self.assertTrue(next(iter(shared))[1].endswith("ios/Shared"))
            self.assertEqual(len(built["AppTests"]["folders"]), 1)

    def names(self, o):
        """What looks like the name of another object."""
        for v in o.values():
            for x in v if isinstance(v, list) else v.values() if isinstance(v, dict) else [v]:
                if isinstance(x, str) and len(x) == 24 and set(x) <= set("0123456789ABCDEF"):
                    yield x


class Read(unittest.TestCase):
    """What Apple's tools say, as Xcode 27.2 writes it."""

    def test_the_tests_of_a_result(self):
        root = made(self)
        told = {"testNodes": [{"nodeType": "Test Plan", "name": "App", "children": [{"nodeType": "UI test bundle", "name": "ScreenTests", "children": [{"nodeType": "Test Suite", "name": "ScreensTests", "children": [
            {"nodeType": "Test Case", "name": "testOne()", "nodeIdentifier": "ScreensTests/testOne()", "result": "Passed", "durationInSeconds": 3.5},
            {"nodeType": "Test Case", "name": "testTwo()", "nodeIdentifier": "ScreensTests/testTwo()", "result": "Failed", "durationInSeconds": 1,
             "children": [{"nodeType": "Failure Message", "name": "ScreensTests.swift:14: XCTAssertTrue failed"}]}]}]}]}]}
        one, two = adapter.results(told, root)
        self.assertEqual((one.id, one.name, one.verdict, one.seconds), ("ScreensTests/testOne()", "ScreensTests › testOne()", "passed", 3.5))
        self.assertEqual((two.verdict, two.file, two.line, two.message), ("failed", "ios/Tests/Screens/ScreensTests.swift", 14, "XCTAssertTrue failed"))

    def test_what_was_measured(self):
        self.assertEqual(adapter.measured({"open": [2.0, 0.9, 0.7], "scrolled": 4.0, "late": 0.05}), {"open": 0.9, "hitches": 12.5})
        self.assertEqual(adapter.measured({"open": [0.9], "scrolled": 0.1, "late": 0.05}), {"open": 0.9}, "nothing scrolls there")
        self.assertEqual(adapter.measured({"open": [], "scrolled": 0, "late": 0}), {})

    def test_a_build_that_fails_is_said_from_its_errors(self):
        text = "CompileSwift normal\nios/App/Home.swift:9:5: error: cannot find 'x' in scope\n    x\n    ^\nios/App/Home.swift:9:5: error: cannot find 'x' in scope\n** BUILD FAILED **\n"
        said = adapter._errors(text)
        self.assertEqual(job.first_error(said), ("ios/App/Home.swift", 9, "error: cannot find 'x' in scope"))
        self.assertEqual(said.count("error:"), 1)


@unittest.skipUnless(shutil.which("swift"), "Swift is not here")
class OnLinux(unittest.TestCase):
    def run_(self, root, name):
        suite = discover.suites(root, config.load(root))[name]
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"RUNNER_TEMP": d}):
            adapter._made.clear()
            return job.run(root, {"id": name, "tier": 1}, suite, Path(d) / "out", install=False)

    def test_a_new_app_passes(self):
        root = made(self, ["Widgets", "Share", "Notifications"])
        (root / "ios/Shared").mkdir()
        (root / "ios/Shared/Colours.swift").write_text("import SwiftUI\n\nlet leaf = Color.green\n")
        (root / "ios/Core/Server.swift").write_text("import Wire\n\npublic func server(_ typed: String) throws -> Address { try Address(typed: typed) }\n")
        for name in ("iphone-lint", "iphone-core"):
            r = self.run_(root, name)
            self.assertEqual(job.state(r), "passed", r)
            self.assertGreater(len(r["tests"]), 1)

    def test_a_test_that_fails_says_where_and_code_that_does_not_compile_too(self):
        root = made(self)
        tests = root / "ios/Tests/Core/NotesTests.swift"
        tests.write_text(tests.read_text().replace('["two", "one"]', '["one", "two"]'))
        failed = [t for t in self.run_(root, "iphone-core")["tests"] if t["verdict"] == "failed"]
        self.assertEqual([(t["file"], t["line"]) for t in failed], [("ios/Tests/Core/NotesTests.swift", 12)])
        notes = root / "ios/Core/Notes.swift"
        notes.write_text(notes.read_text().replace("words.isEmpty", "word.isEmpty"))
        broken = self.run_(root, "iphone-core")["tests"][0]
        self.assertEqual(broken["file"], "ios/Core/Notes.swift")

    def test_the_lint_knows_what_ios_would_end_the_app_for(self):
        root = made(self)
        (root / "ios/App/Place.swift").write_text("import CoreLocation\n\nlet place = CLLocationManager()\n")
        (root / "ios/Other").mkdir()
        (root / "ios/Other/Lost.swift").write_text("let lost = 1\n")
        demo = root / "ios/App/Demo/Demo.swift"
        demo.write_text(demo.read_text() + "\nlet invented = 1\n")
        failed = {t["name"]: t for t in self.run_(root, "iphone-lint")["tests"] if t["verdict"] == "failed"}
        self.assertEqual(sorted(failed), ["every file is in a part of the app", "the steps are in no app people install", "what iOS asks the owner has a reason"])
        steps = failed["the steps are in no app people install"]
        self.assertEqual((steps["file"], steps["line"]), ("ios/App/Demo/Demo.swift", len(demo.read_text().splitlines())))
        self.assertEqual((failed["what iOS asks the owner has a reason"]["file"], failed["what iOS asks the owner has a reason"]["line"]), ("ios/App/Place.swift", 3))


def bmp(at: Path, colour, spots=0) -> Path:
    row = bytearray(bytes(colour) * 100)
    pixels = bytearray()
    for y in range(50):
        r = bytearray(row)
        for x in range(spots if y == 0 else 0):
            r[x * 3] ^= 0xFF
        pixels += r
    at.write_bytes(b"BM" + struct.pack("<IHHIIiiHHIIiiII", 54 + len(pixels), 0, 0, 54, 40, 100, 50, 1, 24, 0, len(pixels), 0, 0, 0, 0) + pixels)
    return at


class Looks(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_how_much_of_a_picture_differs(self):
        a, b, c, d = (bmp(self.d / n, colour, spots) for n, colour, spots in (("a", (9, 9, 9), 0), ("b", (12, 9, 9), 0), ("c", (9, 9, 9), 5), ("d", (200, 9, 9), 0)))
        self.assertEqual(looks.differs(a, b), 0)  # a shade nobody sees
        self.assertAlmostEqual(looks.differs(a, c), 5 / 5000)
        self.assertEqual(looks.differs(a, d), 1)

    def folder(self):
        """The four steps of a new app, of which one changed and one is new, in a picture (.png) that is a BMP."""
        root, now, before = made(self), self.d / "now", self.d / "before"
        now.mkdir()
        before.mkdir()
        for s in iphone.steps(root)[0]:
            for light in ("day", "night"):
                bmp(now / f"{s['id']}-{light}.png", (90, 9, 9) if s["id"] == "empty" and light == "night" else (9, 9, 9))
                if s["id"] != "newer":
                    bmp(before / f"{s['id']}-{light}.png", (9, 9, 9))
        bmp(before / "old-day.png", (9, 9, 9))
        looks.compared(root, now, before, lambda a, b: shutil.copyfile(a, b))
        return now

    def test_what_changed_is_new_or_gone(self):
        said = json.loads((self.folder() / "pictures.json").read_text())
        self.assertEqual({s["id"]: (s["day"], s["night"]) for s in said["steps"]}, {"notes": ("same", "same"), "empty": ("same", "changed"), "newer": ("new", "new"), "runs-out": ("same", "same"), "closed": ("same", "same")})
        self.assertEqual(said["gone"], ["old-day.png"])

    def test_a_pull_request_shows_before_and_after_and_main_keeps_its_own(self):
        now, server = self.folder(), self.d / "server"
        subprocess.run(["git", "init", "-q", "--bare", str(server / "alex/atlas")], check=True)
        said = []
        with mock.patch.dict(os.environ, {"GITHUB_SERVER_URL": str(server)}), mock.patch.object(looks.github, "upsert_comment", lambda *a: said.append(a)):
            looks.post("alex/atlas", now, 41, "c" * 40)
            files = lambda branch: subprocess.run(["git", "-C", str(server / "alex/atlas"), "ls-tree", "-r", "--name-only", branch], capture_output=True, text=True).stdout.split()
            self.assertEqual(files("standards/pictures-iphone-41"), ["before/empty-night.png", "empty-night.png", "newer-day.png", "newer-night.png", "pictures.json"])
            text = said[0][3]
            self.assertIn("5 steps of its demo at `ccccccc`: 1 changed, 1 new", text)
            self.assertIn("night, before", text)
            self.assertNotIn("day, before", text)
            self.assertIn("A newer version (new)", text)
            looks.post("alex/atlas", now, None, "c" * 40)
            self.assertEqual(len(files("standards/pictures-iphone")), 10)
            self.assertTrue(looks.before("alex/atlas", self.d / "again"))
            self.assertEqual(len(list((self.d / "again").iterdir())), 10)
            self.assertFalse(looks.before("alex/other", self.d / "again"))


if __name__ == "__main__":
    unittest.main()
