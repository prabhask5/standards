"""Releases: which version is next, what its files are, and that nothing goes out half done."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
import standards  # noqa: E402
from standards_ci import config, release  # noqa: E402

DOCKER = os.environ.get("CI") and shutil.which("docker") and shutil.which("skopeo") and subprocess.run(["docker", "info"], capture_output=True).returncode == 0

TMP = tempfile.TemporaryDirectory(prefix="standards-tests-")
tempfile.tempdir = TMP.name  # what these tests make goes when they end


class Repo(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "alex")
        self.git("config", "user.email", "alex@example.com")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def commit(self, tag=None, **files):
        for name, text in files.items():
            p = self.root / name.replace("__", "/").replace("_toml", ".toml").replace("_md", ".md").replace("_rs", ".rs").replace("_go", ".go")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")
        if tag:
            self.git("tag", tag)

    def next(self, mode="main", kind=None, ref="refs/heads/main", when="merge"):
        got = release.wanted(self.root, {"when": when, "binaries": ["x"]}, mode, kind, ref)
        return got.get("tag"), got.get("last")


class TheVersion(Repo):
    def test_a_merge_releases_the_next_minor_when_something_ships(self):
        self.commit(Cargo_toml='[workspace.package]\nversion = "1.0.0"\n', src__a_rs="1")
        self.assertEqual(self.next(), (None, None), "the first release is asked for")
        self.commit(tag="v1.0.0")
        self.assertEqual(self.next(), (None, None), "nothing changed")
        self.commit(tests__a_rs="t", docs__a_md="d", README_md="r", scripts__gen="s")
        self.assertEqual(self.next(), (None, None), "tests and documents ship nothing")
        self.commit(src__a_rs="2")
        self.assertEqual(self.next(), ("v1.1.0", "1.0.0"))
        self.commit(tag="v1.9.0", src__a_rs="3")
        self.commit(tag="v1.10.0", src__a_rs="4")
        self.commit(src__a_rs="5")
        self.assertEqual(self.next(), ("v1.11.0", "1.10.0"), "numbers, not text")
        self.commit(tag="v1.10.1")
        self.commit(src__a_rs="6")
        self.assertEqual(self.next(), ("v1.11.0", "1.10.1"))
        self.assertEqual(self.next(when="asked"), (None, None))
        self.assertEqual(self.next(mode="pr"), (None, None))
        self.assertEqual(self.next(mode="nightly"), (None, None))

    def test_the_manifest_says_which_major(self):
        self.commit(tag="v2.37.0", Cargo_toml='[workspace.package]\nversion = "1.0.0"\n', src__a_rs="1")  # numbers from before the count began again
        self.commit(tag="v1.2.0")
        self.commit(src__a_rs="2")
        self.assertEqual(self.next(), ("v1.3.0", "1.2.0"))
        self.commit(Cargo_toml='[workspace.package]\nversion = "2.40.0"\n')
        self.assertEqual(self.next(), ("v2.40.0", "1.2.0"), "a manifest that was raised is the next version, after the last release there was")

    def test_a_major_from_the_button_is_counted_on_from(self):
        self.commit(tag="v1.4.0", Cargo_toml='[workspace.package]\nversion = "1.0.0"\n', src__a_rs="1")
        self.assertEqual(self.next("release", "major"), ("v2.0.0", "1.4.0"))
        self.commit(tag="v2.0.0", src__a_rs="2")
        self.commit(src__a_rs="3")
        self.assertEqual(self.next(), ("v2.1.0", "2.0.0"), "though the manifest still says 1.0.0")
        self.assertEqual(self.next("release", "patch"), ("v2.0.1", "2.0.0"))

    def test_a_number_that_is_taken_is_never_given_again(self):
        self.commit(tag="v2.0.0", Cargo_toml='[workspace.package]\nversion = "1.0.0"\n', src__a_rs="1")
        self.commit(tag="v2.1.0")
        self.commit(tag="v1.2.0")
        self.commit(src__a_rs="2")
        self.assertEqual(self.next("release", "major"), ("v2.2.0", "1.2.0"), "2.0.0 and 2.1.0 were counted once before")
        self.commit(Cargo_toml='[workspace.package]\nversion = "2.0.0"\n')
        self.assertEqual(self.next(), ("v2.2.0", "1.2.0"))
        self.commit(tag="v2.2.0")
        self.commit(src__a_rs="3")
        self.assertEqual(self.next(), ("v2.3.0", "2.2.0"))

    def test_two_releases_at_once_have_two_numbers(self):
        self.commit(tag="v1.4.0", src__a_rs="1")
        self.commit(src__a_rs="2")

        def tag(mode, kind, busy):
            return release.wanted(self.root, {"when": "merge", "binaries": ["x"]}, mode, kind, "", busy)["tag"]
        self.assertEqual(tag("main", None, ["patch"]), "v1.5.0")
        self.assertEqual(tag("main", None, ["minor"]), "v1.6.0")
        self.assertEqual(tag("release", "patch", ["minor"]), "v1.5.1")
        run = lambda i, title="", event="push": {"id": i, "display_title": title, "event": event}
        asked = run(20, "Release (patch)", "workflow_dispatch")
        nobody, everybody = (lambda i: False), (lambda i: True)
        self.assertEqual(release.under_way([asked, run(10, "A merge")], 20, "merge", nobody), ["minor"], "the older one is first")
        self.assertEqual(release.under_way([asked, run(10, "A merge")], 10, "merge", nobody), [], "and does not wait for the newer")
        self.assertEqual(release.under_way([asked, run(10, "A merge")], 10, "merge", everybody), ["patch"], "unless that has its number already")
        self.assertEqual(release.under_way([asked, run(10, "A merge")], 20, "asked", nobody), [], "where a merge releases nothing")
        self.assertEqual(release.under_way([run(9, "One suite, unit", "workflow_dispatch")], 20, "merge", nobody), [])

    def test_what_is_asked_for(self):
        self.commit(tag="v1.4.2", src__a_rs="1")
        for kind, tag in (("patch", "v1.4.3"), ("minor", "v1.5.0"), ("major", "v2.0.0"), ("pre", "v1.5.0-rc.1")):
            self.assertEqual(self.next("release", kind, when="asked")[0], tag)
        self.git("tag", "v1.5.0-rc.1")
        self.assertEqual(self.next("release", "pre")[0], "v1.5.0-rc.2")
        self.assertEqual(self.next("release", "minor"), ("v1.5.0", "1.4.2"), "a pre-release is not a release")
        with self.assertRaises(release.Refused):
            self.next("release", "enormous")
        self.assertEqual(self.next("release", None), (None, None))

    def test_a_tag_that_was_pushed(self):
        self.commit(tag="v1.4.0", src__a_rs="1")
        self.commit(tag="v1.5.0")
        self.assertEqual(self.next("release", ref="refs/tags/v1.5.0"), ("v1.5.0", "1.4.0"))
        self.assertEqual(self.next("release", ref="refs/tags/crates-v1.5.0"), (None, None))
        self.assertTrue(release.wanted(self.root, {"when": "asked"}, "release", None, "refs/tags/v1.6.0-rc.1")["pre"])

    def test_a_repository_that_releases_nothing(self):
        self.commit(tag="v1.0.0")
        self.assertEqual(release.wanted(self.root, {}, "release", "minor"), {})


@unittest.skipUnless(shutil.which("cargo") and shutil.which("rustc"), "needs Cargo")
class TheFiles(Repo):
    def setUp(self):
        super().setUp()
        self.commit(tag="v1.0.0", **{
            "Cargo_toml": '[workspace]\nresolver = "3"\nmembers = ["crates/core", "crates/tool"]\n[workspace.package]\nversion = "1.0.0"\n[workspace.dependencies]\ncore-lib = { path = "crates/core", version = "1.0.0" }\n',
            "crates__core__Cargo_toml": '[package]\nname = "core-lib"\nversion = "1.0.0"\nedition = "2021"\nlicense = "MIT"\ndescription = "x"\n[lib]\npath = "lib.rs"\n',
            "crates__core__lib_rs": "pub fn a() {}\n",
            "crates__tool__Cargo_toml": '[package]\nname = "tool-cli"\nversion.workspace = true\nedition = "2021"\n[[bin]]\nname = "tool"\npath = "main.rs"\n[dependencies]\ncore-lib.workspace = true\n',
            "crates__tool__main_rs": 'fn main() { core_lib::a(); println!("{}", env!("CARGO_PKG_VERSION")); }\n',
            "README_md": "read me\n", "LICENSE": "MIT\n", "install_sh": "x"})
        (self.root / "install.sh").write_text("#!/bin/sh\nVERSION=''\necho $VERSION\n")
        subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=self.root, check=True, capture_output=True)
        (self.root / ".gitignore").write_text("target\n")
        self.commit()
        self.out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.out)

    def made(self, *_):
        """A stand-in for the compile, which needs a musl toolchain: a program that says the stamped version."""
        subprocess.run(["cargo", "build", "--locked", "--offline", "--quiet"], cwd=self.root, check=True)
        return {"tool": self.root / "target/debug/tool"}

    def build(self, conf, version="1.1.0"):
        with mock.patch.object(release, "compile_", self.made):
            release.build(self.root, conf, version, "amd64", self.out)
        return {p.name: p for p in release.collect(self.root, conf, f"v{version}", self.out)}

    def test_files_named_as_before_with_the_installer_that_knows_them(self):
        files = self.build({"binaries": ["tool"], "installer": "install.sh",
                            "files": {"tool-linux-{arch}": "tool", "tool-vm-{arch}.tar.gz": "tool", "tool-vm-{arch}.tar.gz.sha256": "tool"}})
        self.assertEqual(sorted(files), ["SHA256SUMS", "install.sh", "tool-linux-amd64", "tool-vm-amd64.tar.gz", "tool-vm-amd64.tar.gz.sha256"])
        self.assertEqual(subprocess.run([files["tool-linux-amd64"]], capture_output=True, text=True).stdout, "1.1.0\n", "the program knows its release")
        with tarfile.open(files["tool-vm-amd64.tar.gz"]) as t:
            self.assertEqual([(m.name, m.mode & 0o777, m.uname) for m in t], [("tool", 0o755, "root")])
        self.assertIn("VERSION='v1.1.0'", files["install.sh"].read_text())
        self.assertEqual(subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=self.out, capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run(["sha256sum", "-c", "tool-vm-amd64.tar.gz.sha256"], cwd=self.out, capture_output=True).returncode, 0)

    def test_a_program_that_is_not_compiled_is_made_by_a_command(self):
        self.commit(a="1")
        out = self.root / "out"
        cfg = {"run": 'echo "$VERSION" > "$OUT/tool.txt"', "version": "2.0.0", "when": "asked"}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([p.name for p in release.build(self.root, cfg, "2.0.0", "amd64", out)], ["tool.txt"])
            self.assertEqual(release.build(self.root, cfg, "2.0.0", "arm64", self.root / "arm"), [], "it is of no architecture, and made once")
            self.assertEqual((out / "tool.txt").read_text(), "2.0.0\n")
            with self.assertRaisesRegex(release.Refused, "made no file"):
                release.build(self.root, {"run": "true"}, "2.0.0", "amd64", self.root / "none")
        # Its first number is what tests/ci.toml says, and the next ones count on from the tags.
        self.assertEqual(release.wanted(self.root, cfg, "release", "minor")["tag"], "v2.0.0")
        self.commit(tag="v2.0.0")
        self.commit(tag="v2")  # (the tag repositories call is no release)
        for kind, tag in (("patch", "v2.0.1"), ("minor", "v2.1.0"), ("major", "v3.0.0"), ("pre", "v2.1.0-rc.1")):
            self.assertEqual(release.wanted(self.root, cfg, "release", kind)["tag"], tag)
        problems = []
        config._release({"run": 1, "version": "two"}, problems, self.root)
        self.assertEqual(len(problems), 2)

    def test_an_archive_when_no_name_is_given(self):
        files = self.build({"binaries": ["tool"], "include": ["README.md", "LICENSE"]})
        name = "tool-1.1.0-x86_64-unknown-linux-musl"
        self.assertEqual(sorted(files), ["SHA256SUMS", f"{name}.tar.gz"])
        with tarfile.open(files[f"{name}.tar.gz"]) as t:
            self.assertEqual(t.getnames(), [f"{name}/tool", f"{name}/README.md", f"{name}/LICENSE"])

    def test_the_version_is_stamped_where_cargo_reads_it(self):
        release.stamp(self.root, "1.7.0", {"core-lib": "1.5.0"})
        self.assertIn('version = "1.7.0"', (self.root / "Cargo.toml").read_text())
        self.assertIn('core-lib = { path = "crates/core", version = "1.5.0" }', (self.root / "Cargo.toml").read_text())
        self.assertIn('version = "1.5.0"', (self.root / "crates/core/Cargo.toml").read_text())
        subprocess.run(["cargo", "metadata", "--locked", "--offline", "--format-version", "1"], cwd=self.root, check=True, capture_output=True)

    def test_a_machine_that_has_built_nothing_stamps_a_repository_with_dependencies(self):
        with (self.root / "crates/tool/Cargo.toml").open("a") as f:
            f.write('itoa = "1"\n')
        subprocess.run(["cargo", "generate-lockfile", "--quiet"], cwd=self.root, check=True)
        before = [x for x in (self.root / "Cargo.lock").read_text().split("[[package]]") if "itoa" in x and "checksum" in x]
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        if (config := Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo") / "config.toml").is_file():
            shutil.copy(config, home)
        with mock.patch.dict(os.environ, {"CARGO_HOME": str(home)}):
            release.stamp(self.root, "1.7.0")
        lock = (self.root / "Cargo.lock").read_text()
        self.assertIn('name = "tool-cli"\nversion = "1.7.0"', lock)
        self.assertIn(before[0], lock, "no dependency moved")

    def test_a_crate_is_published_when_it_changed_or_one_it_needs_did(self):
        conf = {"crates": ["core-lib", "tool-cli"]}
        have = {"core-lib": ["1.0.0"], "tool-cli": ["1.0.0"]}
        with mock.patch.object(release, "published", lambda c, _=None: have[c]):
            self.assertEqual(release.crates(self.root, conf, "1.1.0"), ([], {"core-lib": "1.0.0", "tool-cli": "1.0.0"}))
            self.commit(crates__tool__main_rs="fn main() {}\n")
            self.assertEqual(release.crates(self.root, conf, "1.1.0"), (["tool-cli"], {"core-lib": "1.0.0", "tool-cli": "1.1.0"}))
            self.commit(crates__core__lib_rs="pub fn a() {}\npub fn b() {}\n")
            self.assertEqual(release.crates(self.root, conf, "1.1.0")[0], ["core-lib", "tool-cli"])
            have["core-lib"].append("1.1.0")  # it stopped after the first: it goes on with the second
            self.assertEqual(release.crates(self.root, conf, "1.1.0"), (["tool-cli"], {"core-lib": "1.1.0", "tool-cli": "1.1.0"}))

    def test_a_crate_that_needs_what_this_change_adds_to_another_can_be_published(self):
        # With the version of the manifests cargo builds it against what crates.io has of the other.
        self.commit(crates__core__lib_rs="pub fn a() {}\npub fn new_here() {}\n", crates__tool__main_rs="fn main() { core_lib::new_here() }\n")
        before = (self.root / "Cargo.lock").read_text() if (self.root / "Cargo.lock").exists() else ""
        release.rehearse(self.root, {"crates": ["core-lib", "tool-cli"]})
        self.assertEqual((self.root / "Cargo.lock").read_text(), before, "the checkout stays as it is")
        built = lambda: len(list((self.root / "target/crates").glob("debug/*/*core[-_]lib-*")))
        once = built()
        # The next change is built anew, though the last rehearsal's builds are still there, and they do not pile up.
        self.commit(crates__core__lib_rs="pub fn a() {}\npub fn newer_still() {}\n", crates__tool__main_rs="fn main() { core_lib::newer_still() }\n")
        release.rehearse(self.root, {"crates": ["core-lib", "tool-cli"]})
        self.assertEqual(built(), once)
        self.commit(crates__tool__main_rs="fn main() { core_lib::nowhere() }\n")
        with self.assertRaises(release.Refused):
            release.rehearse(self.root, {"crates": ["core-lib", "tool-cli"]})

    def test_a_release_that_cannot_publish_its_crates_stops_before_it_begins(self):
        conf = {"crates": ["core-lib"]}
        with mock.patch.object(release, "published", return_value=["1.0.0"]), mock.patch.dict(os.environ, {"CARGO_REGISTRY_TOKEN": ""}):
            release.can_publish(self.root, conf, "1.1.0")  # nothing of it changed: it needs no token
            self.commit(crates__core__lib_rs="pub fn a() {}\npub fn b() {}\n")
            with self.assertRaisesRegex(release.Refused, "core-lib cannot be published.*Nothing was released"):
                release.can_publish(self.root, conf, "1.1.0")
            release.can_publish(self.root, conf, "1.1.0-rc.1")
            release.can_publish(self.root, {}, "1.1.0")
        with mock.patch.object(release, "published", side_effect=AssertionError("it asked")), mock.patch.dict(os.environ, {"CARGO_REGISTRY_TOKEN": "FAKE"}):
            release.can_publish(self.root, conf, "1.1.0")

    def test_no_crate_goes_out_for_a_pre_release(self):
        with mock.patch.object(release, "_run", side_effect=AssertionError("it published")):
            self.assertIn("pre-release", release.publish_crates(self.root, {"crates": ["core-lib"]}, "1.1.0-rc.1"))


class Mac(unittest.TestCase):
    def test_a_go_program_is_built_for_a_mac_too_and_once(self):
        root = Path(tempfile.mkdtemp())
        (root / "cmd/qa").mkdir(parents=True)
        (root / "go.mod").write_text("module example.com/x\n\ngo 1.21\n")
        (root / "cmd/qa/main.go").write_text('package main\n\nvar version = "dev"\n\nfunc main() { println(version) }\n')
        conf = {"binaries": ["qa"], "mac": ["qa"], "files": {"qa-linux-{arch}": "qa"}}
        self.assertEqual([p.name for p in release.build(root, conf, "1.2.3", "amd64", root / "a", stamped=False)], ["qa-linux-amd64", "qa-darwin-arm64"])
        self.assertEqual([p.name for p in release.build(root, conf, "1.2.3", "arm64", root / "b", stamped=False)], ["qa-linux-arm64"])
        made = (root / "a/qa-darwin-arm64").read_bytes()
        self.assertEqual(made[:8], bytes.fromhex("cffaedfe0c000001"), "a Mach-O program for ARM")
        self.assertIn(b"1.2.3", made)
        said = config.parse('version = 2\n[release]\nbinaries = ["qa"]\nmac = ["qa"]\n', root).release
        self.assertEqual(said["mac"], ["qa"])
        for bad, why in (('mac = ["other"]', "not in release.binaries"), ('mac = ["tool"]', "not a Go program")):
            with self.assertRaisesRegex(config.ConfigError, why):
                config.parse(f'version = 2\n[release]\nbinaries = ["qa", "tool"]\n{bad}\n', root)


class Asking(Repo):
    def test_it_is_asked_for_over_rest_alone(self):
        """A session on claude.ai has no GraphQL, which `gh workflow run` wants."""
        (self.root / "tests").mkdir(exist_ok=True)
        (self.root / "tests/ci.toml").write_text('version = 2\n[release]\nbinaries = ["lantern"]\n')
        with mock.patch.object(standards.github, "here", return_value="alex/lantern"), mock.patch.object(standards.github, "get", return_value={"default_branch": "trunk"}), \
                mock.patch.object(standards.github, "call") as call, mock.patch.object(release, "_gh") as gh, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(standards.main(["--root", str(self.root), "release", "minor"]), 0)
        call.assert_called_once_with("POST", "repos/alex/lantern/actions/workflows/ci.yml/dispatches", {"ref": "trunk", "inputs": {"mode": "release", "release": "minor"}})
        gh.assert_not_called()


class Publishing(unittest.TestCase):
    ABOUT = {"version": "1.1.0", "tag": "v1.1.0", "last": "1.0.0", "pre": False, "commit": "abc"}

    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.out)
        for n in ("tool-1.1.0-x86.tar.gz", "SHA256SUMS"):
            (self.out / n).write_text(n)
        self.files = sorted(self.out.iterdir())
        self.calls, self.assets, self.state = [], ["tool-1.0.0-x86.tar.gz", "SHA256SUMS"], None
        patch = mock.patch.object(release, "_gh", self.gh)
        patch.start()
        self.addCleanup(patch.stop)

    def gh(self, *args, ok=True):
        self.calls.append(args)
        if args[:2] == ("release", "view"):
            if "assets" in args:
                return json.dumps({"assets": [{"name": a} for a in self.assets]})
            return "" if self.state is None else json.dumps({"isDraft": self.state})
        if args[:2] == ("release", "download"):
            for f in self.files:
                shutil.copy(f, args[-1])
        return ""

    def test_the_newer_commit_is_the_latest_whichever_ends_last(self):
        old = self.gh
        with mock.patch.object(release, "_gh", side_effect=lambda *a, ok=True: '{"tagName": "v1.2.0"}' if "tagName" in a else "ahead" if a[0] == "api" else old(*a, ok=ok)):
            release.publish("alex/tool", self.ABOUT, self.files)
        self.assertIn("--latest=false", self.did("edit")[0])

    def draft(self, before=None, now=None):
        """With the tests/ci.toml of the last release, and today's."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "tests").mkdir()
        (root / "tests/ci.toml").write_text(before if before is not None else "version = 2\n")
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=alex", "-c", "user.email=alex@example.com", "commit", "-qm", "x"], ["tag", "v1.0.0"]):
            subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
        release.draft(root, tomllib.loads(now or before or "").get("release", {}), "alex/tool", self.ABOUT, self.files)

    def did(self, word):
        return [c for c in self.calls if c[1] == word]

    def test_a_draft_first_and_public_last(self):
        self.draft()
        self.assertIn("--draft", self.did("create")[0])
        self.assertEqual(self.did("edit"), [])
        release.publish("alex/tool", self.ABOUT, self.files)
        self.assertIn("--latest", self.did("edit")[0])

    def test_a_file_the_last_release_had_is_never_left_out(self):
        self.assets.append("tool-1.0.0-arm.tar.gz")
        with self.assertRaisesRegex(release.Refused, "tool-1.0.0-arm.tar.gz"):
            self.draft()
        self.assertEqual(self.did("create"), [])

    FILES = 'version = 2\n[release]\nbinaries = ["tool", "extra"]\n[release.files]\n"tool-{version}-x86.tar.gz" = "tool"\n'

    def test_a_file_that_was_taken_out_of_ci_toml_is_gone_on_purpose_and_the_notes_say_so(self):
        self.assets += ["extra-linux-amd64", "extra-linux-arm64"]
        self.draft(self.FILES + '"extra-linux-{arch}" = "extra"\n', self.FILES)
        made = self.did("create")[0]
        self.assertIn("--generate-notes", made)
        said = made[made.index("--notes") + 1]
        self.assertIn("since v1.0.0: `extra-linux-amd64`, `extra-linux-arm64`.", said)
        self.assertNotIn("tool-1.0.0", said)

    def test_a_file_that_is_still_declared_and_was_not_built_is_refused(self):
        self.assets += ["extra-linux-amd64", "old-linux-amd64"]
        both = self.FILES + '"extra-linux-{arch}" = "extra"\n'
        with self.assertRaisesRegex(release.Refused, "look for them: extra-linux-amd64$"):  # and the other is not blamed
            self.draft(both + '"old-linux-{arch}" = "tool"\n', both)
        with self.assertRaisesRegex(release.Refused, "old-linux-amd64$"):  # nobody ever declared it
            self.draft(both, self.FILES)
        self.assertEqual(self.did("create"), [])

    def test_a_file_that_was_renamed_is_the_old_name_gone(self):
        self.assets.append("extra-linux-amd64")
        (self.out / "more-linux-amd64").write_text("x")
        self.files = sorted(self.out.iterdir())
        self.draft(self.FILES + '"extra-linux-{arch}" = "extra"\n', self.FILES + '"more-linux-{arch}" = "extra"\n')
        self.assertIn("`extra-linux-amd64`.", " ".join(self.did("create")[0]))
        self.assertNotIn("more-linux", " ".join(self.did("create")[0]))

    def test_what_each_word_of_release_declares(self):
        every = {"binaries": ["tool"], "mac": ["tool"], "packages": ["deb"], "installer": "scripts/install.sh"}
        for name, without in (("tool-1.0.0-x86_64-unknown-linux-musl.tar.gz", "binaries"), ("tool-darwin-arm64", "mac"), ("tool_1.0.0-1_amd64.deb", "packages"), ("install.sh", "installer")):
            self.assertTrue(release.declared(every, "1.0.0", name), name)
            self.assertFalse(release.declared({k: v for k, v in every.items() if k != without}, "1.0.0", name), name)
        self.assertFalse(release.declared(every, "1.0.0", "tool-1.0.0-1.x86_64.rpm"))

    def test_where_the_last_ci_toml_cannot_be_read_nothing_is_let_go(self):
        self.assets.append("extra-linux-amd64")
        with self.assertRaisesRegex(release.Refused, "extra-linux-amd64"):
            self.draft("not toml", self.FILES)

    def test_a_release_that_stopped_goes_on_and_one_that_is_out_is_left(self):
        self.state = True
        self.draft()
        self.assertEqual([c[1] for c in self.calls][-3:], ["delete", "create", "upload"], "of this commit, whatever the draft was of")
        self.state = False
        with self.assertRaisesRegex(release.Refused, "released already"):
            self.draft()

    def test_what_a_stranger_downloads_is_what_was_built(self):
        with mock.patch.object(release, "digest", side_effect=lambda p: str(p)):
            with self.assertRaisesRegex(release.Refused, "not what was built"):
                release.publish("alex/tool", self.ABOUT, self.files)


class Images(unittest.TestCase):
    ABOUT = {"version": "1.1.0", "tag": "v1.1.0", "last": "1.0.0", "pre": False, "commit": "abc"}
    RELEASE = {"images": {"tool-web": "web"}}

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "web").mkdir()
        (self.root / "web/image.toml").write_text('context = ".."\ntarget = "slim"\n')
        (self.root / "web/Dockerfile").write_text("FROM scratch AS slim\nARG VERSION\nLABEL said=$VERSION\nCOPY note /note\n")
        (self.root / "note").write_text("hello")
        self.ran = []

    def run_with(self, does=lambda command: None):
        def run(root, command, **env):
            self.ran.append((root, command))
            does(command)
        return mock.patch.multiple(release, _run=run, PAUSE=0)

    def archive(self, arch, images=1):
        """What buildx writes: one image in OCI's layout."""
        out = self.root / "images"
        out.mkdir(exist_ok=True)
        blob = json.dumps({"for": arch}).encode()
        sha = hashlib.sha256(blob).hexdigest()
        index = {"schemaVersion": 2, "manifests": [{"mediaType": "application/vnd.oci.image.manifest.v1+json", "digest": f"sha256:{sha}", "size": len(blob), "annotations": {"a": "b"}}] * images}
        with tarfile.open(out / f"tool-web-{arch}.tar", "w") as tar:
            for name, data in ((f"blobs/sha256/{sha}", blob), ("index.json", json.dumps(index).encode())):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        return out

    def test_each_image_is_built_for_each_architecture_on_its_own_kind_of_machine(self):
        self.assertEqual(release.image_jobs(self.RELEASE), [{"image": "tool-web", "arch": "amd64", "runs_on": "ubuntu-24.04"}, {"image": "tool-web", "arch": "arm64", "runs_on": "ubuntu-24.04-arm"}])
        self.assertEqual(release.image_jobs({"when": "asked"}), [])

    def test_it_is_built_as_it_is_tested_and_told_its_version(self):
        with self.run_with(), mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "alex/tool"}):
            made = release.build_image(self.root, self.RELEASE, self.ABOUT, "tool-web", "arm64", self.root / "out")
        folder, command = self.ran[0]
        said = " ".join(command)
        self.assertEqual((folder, command[-1], made.name), (self.root / "web", "..", "tool-web-arm64.tar"))
        for part in ("--platform linux/arm64", "--build-arg VERSION=1.1.0", "--target slim", "image.version=1.1.0", "image.revision=abc", "image.source=https://github.com/alex/tool", f"type=oci,dest={made}"):
            self.assertIn(part, said)
        self.assertNotIn("push", said)

    def test_what_the_network_did_is_tried_again_and_what_stays_broken_is_said(self):
        fails = [1, 1]
        with self.run_with(lambda command: (_ for _ in ()).throw(release.Refused("no")) if fails and fails.pop() else None):
            release.build_image(self.root, self.RELEASE, self.ABOUT, "tool-web", "amd64", self.root / "out")
        self.assertEqual(len(self.ran), 3)
        with self.run_with(lambda command: (_ for _ in ()).throw(release.Refused("no"))), self.assertRaises(release.Refused):
            release.build_image(self.root, self.RELEASE, self.ABOUT, "tool-web", "amd64", self.root / "out")

    def test_both_architectures_are_one_image_under_its_version_and_not_yet_the_latest(self):
        self.archive("amd64")
        out, seen = self.archive("arm64"), {}

        def look(command):
            layout = Path(command[-2].removeprefix("oci:"))
            top = json.loads((layout / "index.json").read_text())["manifests"][0]
            whole = (layout / "blobs/sha256" / top["digest"].removeprefix("sha256:")).read_bytes()
            self.assertEqual(top["digest"], f"sha256:{hashlib.sha256(whole).hexdigest()}")
            seen["digest"], seen["of"] = top["digest"], json.loads(whole)["manifests"]
            for one in seen["of"]:
                self.assertEqual((layout / "blobs/sha256" / one["digest"].removeprefix("sha256:")).stat().st_size, one["size"])
        with self.run_with(look):
            got = release.push_images(self.root, self.RELEASE, self.ABOUT, "Alex", out)
        self.assertEqual(got, {"ghcr.io/alex/tool-web": seen["digest"]})
        self.assertEqual([m["platform"]["architecture"] for m in seen["of"]], ["amd64", "arm64"])
        self.assertEqual([c[-1] for _, c in self.ran], ["docker://ghcr.io/alex/tool-web:1.1.0"])
        self.ran.clear()
        with self.run_with():
            release.latest_images(self.root, self.RELEASE, self.ABOUT, "Alex")
        self.assertEqual([c[-2:] for _, c in self.ran], [["docker://ghcr.io/alex/tool-web:1.1.0", "docker://ghcr.io/alex/tool-web:latest"]])

    def test_an_image_that_is_not_whole_is_never_pushed(self):
        out = self.archive("amd64")
        with self.run_with(), self.assertRaisesRegex(release.Refused, "tool-web-arm64.tar"):
            release.push_images(self.root, self.RELEASE, self.ABOUT, "alex", out)
        self.archive("arm64", images=2)
        with self.run_with(), self.assertRaisesRegex(release.Refused, "holds 2 images"):
            release.push_images(self.root, self.RELEASE, self.ABOUT, "alex", out)
        self.assertEqual(self.ran, [])

    def steps(self, latest=True, **broken):
        """The two steps of the workflow, and what each did, in order."""
        did = []
        (self.root / "tests").mkdir()
        (self.root / "tests/ci.toml").write_text('version = 2\n[release]\nimages = { "tool-web" = "web" }\n')
        (self.root / "dist").mkdir()

        def does(name, value=None):
            def do(*a):
                did.append(name)
                if name in broken:
                    raise release.Refused(name)
                return value
            return do
        fakes = {"can_publish": does("can publish"), "draft": does("draft"), "push_images": does("images", {"ghcr.io/alex/tool-web": "sha256:12"}), "publish_crates": does("crates", ""),
                 "publish": does("public", latest), "latest_images": does("latest")}
        with mock.patch.multiple(release, **fakes), mock.patch.object(standards.github, "upsert_issue"), contextlib.redirect_stdout(io.StringIO()):
            for what in ("images", "publish"):
                if standards.main(["--root", str(self.root), "release", what, "--about", json.dumps(self.ABOUT), "--repo", "alex/tool", "--out", str(self.root / "dist"), "--images", "images", "--sums", str(self.root / "sums")]):
                    break
        return did

    def test_the_images_are_there_before_the_release_is_public_and_latest_after(self):
        did = self.steps()
        self.assertEqual(did[:3], ["can publish", "draft", "images"])
        self.assertLess(did.index("images"), did.index("public"))
        self.assertEqual(did[-1], "latest")
        self.assertEqual((self.root / "sums").read_text(), "12  ghcr.io/alex/tool-web\n")

    def test_a_pre_release_or_an_older_one_does_not_become_the_latest(self):
        self.assertNotIn("latest", self.steps(latest=False))

    def test_images_that_cannot_be_pushed_stop_the_release(self):
        self.assertNotIn("public", self.steps(images=True))

    @unittest.skipUnless(DOCKER, "needs Docker, which CI has")
    def test_with_docker_and_skopeo_themselves(self):
        subprocess.run(["docker", "buildx", "create", "--name", "of-the-test", "--use", "--bootstrap"], check=True, capture_output=True)
        self.addCleanup(subprocess.run, ["docker", "buildx", "rm", "of-the-test"], capture_output=True)
        for arch in release.RUNNERS:
            release.build_image(self.root, self.RELEASE, self.ABOUT, "tool-web", arch, self.root / "out")
        digest = release.join({a: self.root / f"out/tool-web-{a}.tar" for a in release.RUNNERS}, self.root / "image")
        subprocess.run(["skopeo", "copy", "--all", "--preserve-digests", f"oci:{self.root}/image", f"dir:{self.root}/there"], check=True, capture_output=True)
        self.assertEqual(f"sha256:{hashlib.sha256((self.root / 'there/manifest.json').read_bytes()).hexdigest()}", digest)
        for arch in release.RUNNERS:
            said = json.loads(subprocess.run(["skopeo", "inspect", "--override-arch", arch, f"oci:{self.root}/image"], check=True, capture_output=True, text=True).stdout)
            self.assertEqual((said["Architecture"], said["Labels"]["said"]), (arch, "1.1.0"))


class Configuration(unittest.TestCase):
    def test_what_a_repository_says(self):
        got = config.parse('version = 2\n[release]\nwhen = "merge"\nbinaries = ["a"]\nfiles = { "a-{arch}" = "a" }\n[suite.install]\nrun = "tests/install.sh"\nneeds = "release"\n')
        self.assertEqual(got.release["files"], {"a-{arch}": "a"})
        with self.assertRaisesRegex(config.ConfigError, "images: must be a table"):
            config.parse('version = 2\n[release]\nimages = ["x"]\n')
        with self.assertRaisesRegex(config.ConfigError, "not a name an image can have"):
            config.parse('version = 2\n[release]\nimages = { "Tool:1" = "." }\n')
        with self.assertRaisesRegex(config.ConfigError, "no web/Dockerfile"):
            config.parse('version = 2\n[release]\nimages = { "tool" = "web" }\n', Path(tempfile.mkdtemp()))
        with self.assertRaisesRegex(config.ConfigError, "pictures"):
            config.parse('version = 2\n[release]\npictures = ["x"]\n')
        with self.assertRaisesRegex(config.ConfigError, "names no build"):
            config.parse('version = 2\n[suite.install]\nrun = "tests/install.sh"\nneeds = "release"\n')


if __name__ == "__main__":
    unittest.main()
