"""The agent kit changes with the standard: agent-kit.toml is valid by docs/agent-kit.md, and every file,
template, heading, tests/ci.toml key and check that the rules and the skill mention exists here."""

import re
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = tomllib.loads((ROOT / "agent-kit.toml").read_text())
TEXTS = sorted((ROOT / "agents").rglob("*.md"))

sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import config  # noqa: E402
from standards_ci import standard as settings  # noqa: E402


def slug(heading):
    """GitHub's anchor for a Markdown heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def anchors(path):
    return {slug(line.lstrip("#")) for line in path.read_text().splitlines() if line.startswith("#")}


def links(path):
    """The relative links of a Markdown file: (target, anchor)."""
    for target in re.findall(r"\]\(([^)\s]+)\)", path.read_text()):
        if not re.match(r"[a-z]+:", target):
            file, _, anchor = target.partition("#")
            yield file, anchor


class Kit(unittest.TestCase):
    def test_the_manifest_follows_the_format(self):
        self.assertEqual(KIT["version"], 1)
        self.assertLessEqual(set(KIT), {"version", "instructions", "skills", "commands", "hooks"})
        self.assertTrue((ROOT / KIT["instructions"]).is_file())
        skills = [d for d in (ROOT / KIT["skills"]).iterdir() if (d / "SKILL.md").is_file()]
        self.assertTrue(skills)
        for skill in skills:
            front = (skill / "SKILL.md").read_text().split("---")[1]
            self.assertIn(f"\nname: {skill.name}\n", front, msg=f"{skill.name}: name in front matter")
        for command in (ROOT / KIT["commands"]).iterdir():
            self.assertTrue(command.stat().st_mode & 0o111, msg=f"{command.name} is executable")
        for hook in KIT["hooks"]:
            self.assertLessEqual(set(hook), {"agent", "event", "matcher", "command", "timeout"})
            self.assertIn(hook["agent"], ("claude", "codex", "opencode"))
            for path in re.findall(r"\{kit\}/(\S+)", hook["command"]):
                self.assertTrue((ROOT / path).is_file(), msg=path)

    def test_the_format_document_names_every_key_the_kit_uses(self):
        doc = (ROOT / "docs/agent-kit.md").read_text()
        for key in [*KIT, *(key for hook in KIT["hooks"] for key in hook), "{kit}"]:
            self.assertIn(f"`{key}`", doc)

    def test_every_link_in_the_rules_and_skills_leads_to_a_file_here(self):
        for text in TEXTS:
            for file, anchor in links(text):
                target = (text.parent / file).resolve() if file else text
                with self.subTest(text=str(text.relative_to(ROOT)), link=f"{file}#{anchor}"):
                    self.assertTrue(target.is_relative_to(ROOT), "the link leaves the kit")
                    self.assertTrue(target.exists(), "no such file")
                    if anchor:
                        self.assertIn(anchor, anchors(target), "no such heading")

    def test_the_tests_ci_toml_keys_they_mention_exist(self):
        keys = config.SUITE_KEYS | config.TOP_KEYS | config.RELEASE_KEYS | config.HYGIENE_KEYS | config.BUILD_KEYS
        tables = {"suite", "build", "release", "release.files", "hygiene", "generated", "iphone"}
        for text in TEXTS:
            body = text.read_text()
            for section in set(re.findall(r"`\[\[?([a-z.]+)(?:\.<?[a-z]+>?)?\]\]?`", body)):
                with self.subTest(text=text.name, section=section):
                    self.assertIn(section, tables | {"profile.dev"})
            for key in set(re.findall(r"`([a-z][a-z-]*) = [^`]+`", body)):
                with self.subTest(text=text.name, key=key):
                    self.assertIn(key, keys | {"channel", "debug", "max-threads", "threads-required"})

    def test_the_check_they_name_is_the_gate(self):
        pipeline = (ROOT / ".github/workflows/standards.yml").read_text()
        standard = tomllib.loads((ROOT / "defaults.toml").read_text())
        for text in TEXTS:
            if "ci / required" in text.read_text():
                self.assertEqual(standard["ruleset"]["required_check"], "ci / required")
                self.assertRegex(pipeline, r"(?m)^  required:")

    def test_the_kit_names_no_owner(self):
        owner = settings.FRAMEWORK.split("/")[0]
        for path in [ROOT / "agent-kit.toml", *(p for p in (ROOT / "agents").rglob("*") if p.suffix in (".md", ".py", ".sh", ".toml"))]:
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertNotIn(owner, path.read_text())


if __name__ == "__main__":
    unittest.main()
