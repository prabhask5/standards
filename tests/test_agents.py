"""What agents use besides the checks: the review, the setup of the kit, and keeping build output small."""

import contextlib
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
from standards_ci import agents, changes, github, hired, pictures, review, standard, tidy, wait  # noqa: E402

spec = importlib.util.spec_from_file_location("standards_cli", ROOT / "ci/standards.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def command(*args):
    """(exit code, what it printed) of `standards …`."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cli.main([str(a) for a in args])
    return code, out.getvalue()


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=dev", "-c", "user.email=dev@example.com", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


class Folder(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.root = Path(self.d.name).resolve()


class Checkout(Folder):
    """A repository with one commit, and what changes after it."""

    def setUp(self):
        super().setUp()
        git(self.root, "init", "-q", "-b", "main")
        (self.root / ".gitignore").write_text(".qa/\n")
        (self.root / "a.py").write_text("x = 1\n")
        self.base = self.commit()

    def commit(self, lines=0, name="b.py"):
        if lines:
            (self.root / name).write_text("".join(f"y{i} = {i}\n" for i in range(lines)))
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "c", "--allow-empty")
        return git(self.root, "rev-parse", "HEAD")


class Review(Checkout):
    def write(self, commit, *findings, **more):
        (self.root / ".qa").mkdir(exist_ok=True)
        (self.root / review.FILE).write_text(json.dumps({"commit": commit, "agent": "claude", "summary": "Fine.", "tried": ["ran it"], "looked": 1, "findings": list(findings), **more}))

    def part(self, part, commit, *findings, **more):
        (self.root / ".qa").mkdir(exist_ok=True)
        (self.root / review.file_of(part)).write_text(json.dumps({"commit": commit, "agent": f"the one for {part}", "summary": f"{part}.", "findings": list(findings), **more}))

    def due(self, head):
        return review.due(self.root, self.base, head)

    def test_a_small_change_and_prose_need_none(self):
        self.assertIsNone(self.due(self.commit(10)))
        self.assertIsNone(self.due(self.commit(500, "notes.md")))
        self.assertIsNone(self.due(self.commit(500, "Cargo.lock")))
        self.assertIsNotNone(self.due(self.commit(11, "style.css")), "a design is somebody's to look at")

    def test_what_nobody_should_meet_is_not_the_agents_to_leave(self):
        head = self.commit(40)
        self.write(head, {"text": "loses a row", "severity": "Must", "state": "left", "why": "rare"})
        self.assertIn("marked `must` was left", self.due(head))
        self.write(head, {"text": "loses a row", "severity": "bad", "state": "fixed"})
        self.assertIn("finding 1: `severity` is one of", self.due(head))
        self.write(head, {"text": "loses a row", "severity": "must", "state": "left", "why": "rare"})
        self.assertIn("marked `must` was left", self.due(head))
        said = review.record(self.root, self.base, head, False)
        self.assertEqual((said["is"], said["findings"][0]["state"], said["findings"][0]["why"]), ("open", "open", "rare"))
        self.write(head, {"text": "loses a row", "severity": "should", "state": "left", "why": "rare"})
        self.assertIsNone(self.due(head))

    def test_each_part_is_somebodys_and_the_design_only_where_a_screen_changed(self):
        head = self.commit(150)
        self.part("code", head)
        self.assertIn("its use", self.due(head))
        self.part("use", head)
        self.assertIn("what was tried", self.due(head))
        self.part("use", head, tried=[], untried="nothing here can be run")
        self.assertIsNone(self.due(head))
        self.assertEqual(review.record(self.root, self.base, head, False)["agents"], 2)
        head = self.commit(30, "a.css")
        self.assertIn("its design", self.due(head))
        self.part("design", head, {"text": "cut off", "how": "home, on a phone", "state": "fixed"}, looked=8)
        said = review.record(self.root, self.base, head, False)
        self.assertEqual(said["did"], "read the code, looked at 8 pictures")
        self.assertEqual(self.due(head), f"the review read {said['read'][:7]}, and more than 10 lines changed since", "the others did not see the last commit")

    def test_what_a_merge_brings_in_was_reviewed_where_it_was_made(self):
        git(self.root, "switch", "-qc", "change")
        head = self.commit(40)
        self.write(head)
        git(self.root, "switch", "-q", "main")
        main = self.commit(90, "theirs.py")
        git(self.root, "update-ref", "refs/remotes/origin/main", main)
        git(self.root, "switch", "-q", "change")
        git(self.root, "merge", "-q", "--no-edit", "main")
        merged = git(self.root, "rev-parse", "HEAD")
        self.assertIsNone(review.due(self.root, main, merged))
        self.assertIn("lines changed since", review.due(self.root, main, self.commit(30, "more.py")))

    def test_a_large_change_has_an_agent_for_each_part(self):
        git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        self.commit(40)
        self.assertIn("Start one fresh agent", command("--root", self.root, "review")[1])
        self.commit(150)
        code, said = command("--root", self.root, "review")
        self.assertIn("Start two fresh agents at once", said)
        self.commit(30, "a.css")
        said = command("--root", self.root, "review")[1]
        self.assertIn("standards review design", said)
        self.part("code", git(self.root, "rev-parse", "HEAD"), {"text": "a", "state": "fixed"})
        self.part("use", git(self.root, "rev-parse", "HEAD"), {"text": "a", "state": "fixed"}, {"text": "b", "state": "?"}, tried=["it"])
        self.part("design", git(self.root, "rev-parse", "HEAD"), looked=3)
        self.assertIn("finding 2 of use", command("--root", self.root, "review", "--check")[1])
        self.part("use", git(self.root, "rev-parse", "HEAD"), tried=["it"])
        self.assertIn("nothing is due", command("--root", self.root, "review")[1])
        for part in review.PARTS:
            given = command("--root", self.root, "review", part)[1]
            self.assertIn(review.file_of(part), given)
            self.assertIn((review.BRIEFS / f"{part}.md").read_text().splitlines()[0], given)

    def test_what_the_dashboard_reads_ends_where_it_ends(self):
        head = self.commit(40)
        self.write(head, {"text": "a --> b ---- <!-- c", "state": "open", "how": "x\u2028y"}, *({"text": "-" * 500, "how": ">" * 500, "state": "open"} for _ in range(80)))
        text = review.comment(review.load(self.root), [], head, False, review.record(self.root, self.base, head, False))
        self.assertLess(len(text), 65_000)
        line = text.splitlines()[1]
        self.assertTrue(line.startswith(review.SAID) and line.endswith(" -->"))
        inside = line.removeprefix(review.SAID).removesuffix(" -->")
        self.assertNotIn("--", inside)
        said = json.loads(inside)
        self.assertEqual((said["head"], said["findings"][0]["text"]), (head, "a --> b ---- <!-- c"))
        self.assertGreater(said["more"], 0)

    def test_the_dashboard_counts_the_same_lines(self):
        there = (Path(__file__).parents[1] / "dashboard/review.go").read_text()
        for pattern in (review.CODE.pattern, review.MADE.pattern, review.SAID, review.MARK):
            self.assertIn(pattern, there)

    def test_a_change_is_held_until_its_review_is_done_and_dealt_with(self):
        head = self.commit(40)
        self.assertIn("no fresh agent", self.due(head))
        self.write(head, {"text": "wrong", "state": "open"})
        self.assertIn("1 finding of the review is open", self.due(head))
        self.write(head, {"text": "wrong", "state": "left"})
        self.assertIn("without a `why`", self.due(head))
        self.write(head, {"text": "wrong", "state": "left", "why": "it is not"}, {"text": "b", "state": "fixed"})
        self.assertIsNone(self.due(head))

    def test_a_small_fix_keeps_the_review_and_a_large_one_asks_for_the_rest(self):
        head = self.commit(40)
        self.write(head)
        self.assertIsNone(self.due(self.commit(43)))
        later = self.commit(90)
        self.assertIn("more than 10 lines changed since", self.due(later))
        self.assertIn(f"git diff {head[:12]}..{later}", review.brief(self.root, self.base, later))

    def test_what_is_posted(self):
        head = self.commit(40)
        self.write(head, {"text": "loses the last row", "file": "b.py", "line": 3, "severity": "must", "state": "fixed", "how": "with one row"})
        sent = []
        with mock.patch.object(review.github, "get", return_value=[{"number": 7, "state": "open"}]), \
                mock.patch.object(review.github, "every", return_value=[]), \
                mock.patch.object(review.github, "upsert_comment", side_effect=lambda *a, **_: sent.append(a)), \
                mock.patch.object(review.github, "call", side_effect=lambda *a, **_: sent.append(a)):
            self.assertEqual(review.post(self.root, "o/r", self.base, head), [])
        self.assertEqual(sent[0][:3], ("o/r", 7, review.MARK))
        self.assertIn("✅ fixed · must · `b.py:3` loses the last row with one row", sent[0][3])
        self.assertEqual((sent[1][1], sent[1][2]["context"], sent[1][2]["state"]), (f"repos/o/r/statuses/{head}", "standards/review", "success"))

    def test_wait_does_not_post_another_commits_review(self):
        self.commit(40)
        with mock.patch.object(review, "post", side_effect=AssertionError("posted")):
            self.assertEqual(wait.reviewed(self.root, "o/r", self.base, print), [])

    def test_the_command_says_what_to_give_the_reviewer_and_whether_one_is_due(self):
        git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        self.assertEqual(command("--root", self.root, "review"), (0, "Too small a change for a review: nothing to do.\n"))
        head = self.commit(40)
        code, said = command("--root", self.root, "review", "--check")
        self.assertEqual((code, said), (wait.REVIEW, "Still due: no fresh agent has reviewed this change.\n"))
        self.assertIn(f'"commit": "{head}"', command("--root", self.root, "review")[1])
        self.write(head)
        self.assertEqual(command("--root", self.root, "review", "--check"), (0, "Nothing is due.\n"))


    def test_a_review_of_the_change_before_is_none_of_this_one(self):
        before = self.commit(150)
        for part in review.PARTS:
            self.part(part, before, {"text": "of the change before", "state": "open"}, tried=["it"], looked=3)
        base, head = before, self.commit(160, "c.py")
        self.assertIn("no fresh agent has reviewed this change", review.due(self.root, base, head))
        self.part("code", head)
        self.part("use", head, tried=["it"])
        self.assertIsNone(review.due(self.root, base, head))
        self.assertEqual(review.record(self.root, base, head, False)["findings"], [])

    def test_after_a_squash_merge_the_next_small_change_has_none(self):
        git(self.root, "switch", "-qc", "one")
        self.write(self.commit(60), {"text": "old", "severity": "must", "state": "left", "why": "w"})
        git(self.root, "switch", "-q", "main")
        git(self.root, "merge", "-q", "--squash", "one")
        base = self.commit()
        git(self.root, "switch", "-qc", "two")
        head = self.commit(5, "c.py")
        self.assertIsNone(review.due(self.root, base, head))
        self.assertIsNone(review.load(self.root, base, head))

    def test_a_branch_used_again_after_its_squash_merge_has_none(self):
        git(self.root, "switch", "-qc", "f")
        old = self.commit(60)
        self.write(old, {"text": "old", "state": "open"})
        git(self.root, "switch", "-qc", "stacked")
        self.commit(3, "s.py")
        git(self.root, "switch", "-q", "f")
        self.commit(63)
        git(self.root, "switch", "-q", "main")
        self.commit(20, "theirs.py")
        git(self.root, "merge", "-q", "--squash", "f")
        base = self.commit()
        for what, how in {"reset": ["checkout", "-qB", "f", "main"], "merged into": ["merge", "-q", "-X", "ours", "--no-edit", "main"], "stacked": ["rebase", "-q", "--onto", "main", "f"]}.items():
            with self.subTest(what):
                if what == "stacked":
                    git(self.root, "switch", "-q", "stacked")
                    git(self.root, "rebase", "-q", "--onto", "main", old)
                else:
                    git(self.root, "switch", "-q", "--detach", "f") if what == "merged into" else None
                    git(self.root, *how) if what == "reset" else None
                    if what == "merged into":
                        git(self.root, "reset", "-q", "--hard", old)
                        git(self.root, *how)
                self.assertIsNone(review.load(self.root, base, self.commit(1, f"{what[:3]}.py")))

    def test_the_rounds_before_the_last_go_with_it(self):
        git(self.root, "switch", "-qc", "f")
        self.write(self.commit(80), {"text": "of the first round", "state": "open"})
        head = self.commit(210)
        self.part("code", head)
        self.part("use", head, tried=["it"])
        git(self.root, "switch", "-q", "main")
        git(self.root, "merge", "-q", "--squash", "f")
        base = self.commit()
        git(self.root, "checkout", "-qB", "f", "main")
        git(self.root, "config", "diff.noprefix", "true")
        time.sleep(1.1)  # (git tells the newer of two by the second)
        head = self.commit(12, "a b.py")
        self.assertIsNone(review.load(self.root, base, head))
        self.assertNotIn("keep its findings", review.brief(self.root, base, head) + review.brief(self.root, base, head, "code"))
        self.assertEqual(changes.lines(self.root, base), {"a b.py": set(range(1, 13))})
        self.part("code", head)
        self.assertEqual(review.load(self.root, base, head)["findings"], [])

    def test_a_branch_taken_in_that_was_merged_takes_nothing_of_this_one(self):
        git(self.root, "switch", "-qc", "other")
        other = self.commit(60, "other.py")
        git(self.root, "switch", "-q", "main")
        git(self.root, "switch", "-qc", "mine")
        self.part("code", self.commit(40), {"text": "mine", "severity": "must", "state": "open"})
        time.sleep(1.1)
        git(self.root, "switch", "-q", "other")
        self.part("design", other)
        git(self.root, "switch", "-q", "mine")
        git(self.root, "merge", "-q", "--no-edit", "other")
        git(self.root, "switch", "-q", "main")
        git(self.root, "merge", "-q", "--squash", "other")
        base = self.commit()
        git(self.root, "switch", "-q", "mine")
        found = review.load(self.root, base, git(self.root, "rev-parse", "HEAD"))
        self.assertEqual([f["text"] for f in found["findings"]], ["mine"])

    def test_a_conflict_that_keeps_both_sides_is_no_change(self):
        lines = [f"x{i} = {i}\n" for i in range(80)]
        def write(who, more=""):
            (self.root / "c.py").write_text("".join(x + (f"{who} = {i}\n" if who and i % 16 == 0 else "") for i, x in enumerate(lines)) + more)
            return self.commit()
        base = write("")
        git(self.root, "switch", "-qc", "change")
        self.commit(40)
        self.write(write("mine"))
        git(self.root, "switch", "-q", "main")
        main = write("theirs")
        git(self.root, "update-ref", "refs/remotes/origin/main", main)
        git(self.root, "switch", "-q", "change")
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "merge", "-q", "main"], cwd=self.root, capture_output=True)
        text = (self.root / "c.py").read_text()
        self.assertIn("<<<<<<<", text)
        (self.root / "c.py").write_text("".join(x for x in text.splitlines(True) if x[:7] not in ("<<<<<<<", "=======", ">>>>>>>")))
        since = json.loads((self.root / review.FILE).read_text())["commit"]
        self.assertEqual(review.later(self.root, since, self.commit(), main), 0)
        self.assertNotEqual(base, main)

    def test_a_small_change_is_not_taken_for_another_small_one(self):
        git(self.root, "switch", "-qc", "f")
        self.write(self.commit(8), {"text": "mine", "state": "open"})
        git(self.root, "switch", "-q", "main")
        (self.root / "b.py").write_text("z = 1\n")
        base = self.commit()
        git(self.root, "switch", "-q", "f")
        self.assertIsNotNone(review.load(self.root, base, git(self.root, "rev-parse", "HEAD")))

    def test_another_branchs_review_is_not_this_ones(self):
        git(self.root, "switch", "-qc", "one")
        self.write(self.commit(60), {"text": "old", "state": "open"})
        git(self.root, "switch", "-q", "main")
        git(self.root, "switch", "-qc", "two")
        self.assertIsNone(review.load(self.root, self.base, self.commit(5, "c.py")))

    def test_the_same_commit_again_keeps_what_was_found(self):
        head = self.commit(150)
        self.part("code", head, {"text": "wrong", "severity": "must", "state": "open"})
        self.assertIn("a review of this very commit: keep its findings", review.brief(self.root, self.base, head, "code"))
        self.assertNotIn("keep its findings", review.brief(self.root, self.base, head, "use"))

    def test_a_merge_that_throws_away_a_side_is_a_change(self):
        git(self.root, "switch", "-qc", "change")
        self.write(self.commit(40))
        git(self.root, "switch", "-q", "main")
        main = self.commit(200, "theirs.py")  # (so unlike the other that git takes neither for the other, renamed)
        git(self.root, "update-ref", "refs/remotes/origin/main", main)
        git(self.root, "switch", "-q", "change")
        git(self.root, "merge", "-q", "-s", "ours", "--no-edit", "main")
        self.assertIn("lines changed since", review.due(self.root, main, git(self.root, "rev-parse", "HEAD")))

    def test_a_file_named_in_another_language_counts(self):
        self.assertIsNotNone(self.due(self.commit(40, "ü.py")))

    def test_a_finding_that_is_no_text_is_said(self):
        head = self.commit(40)
        self.write(head, {"text": ["x"], "state": "open"})
        self.assertIn("finding 1 has no text", self.due(head))

    def test_a_rebase_or_an_amend_keeps_the_review(self):
        git(self.root, "switch", "-qc", "change")
        self.write(self.commit(60), {"text": "loses a row", "severity": "must", "state": "open"})
        git(self.root, "switch", "-q", "main")
        main = self.commit(90, "theirs.py")
        git(self.root, "switch", "-q", "change")
        git(self.root, "rebase", "-q", "main")
        head = git(self.root, "rev-parse", "HEAD")
        self.assertIn("1 finding of the review is open", review.due(self.root, main, head))
        self.assertIn(f"git diff {main[:12]}..{head}", review.brief(self.root, main, head))
        self.assertIn("keep its findings", review.brief(self.root, main, head))
        old = json.loads((self.root / review.FILE).read_text())["commit"]
        self.write(old, {"text": "loses a row", "severity": "must", "state": "fixed"})
        self.assertIsNone(review.due(self.root, main, head), "line for line the same change")
        (self.root / "b.py").write_text("".join(f"y{i} = {i}\n" for i in range(80)))
        git(self.root, "commit", "-qa", "--amend", "--no-edit")
        self.assertIn("more than 10 lines changed since", review.due(self.root, main, git(self.root, "rev-parse", "HEAD")))

    def test_a_change_that_shrinks_is_reviewed_by_one(self):
        head = self.commit(150)
        self.part("code", head, {"text": "wrong", "state": "fixed"})
        self.part("use", head, tried=["it"])
        head = self.commit(60)
        self.write(head)
        self.assertIsNone(self.due(head))
        self.assertEqual([f["text"] for f in review.load(self.root, self.base, head)["findings"]], ["wrong"])
        self.write(head, {"text": "wrong", "state": "fixed"})
        self.assertEqual(len(review.load(self.root, self.base, head)["findings"]), 1, "the same finding, kept by the next agent, is one")

    def test_a_commit_nobody_has_was_read_by_nobody(self):
        head = self.commit(40)
        self.write("a" * 40)
        self.assertIn("no fresh agent", self.due(head))

    def test_a_screen_nobody_can_photograph(self):
        head = self.commit(30, "a.css")
        self.write(head, looked=0)
        self.assertIn("pictures were looked at", self.due(head))
        self.write(head, looked=0, untried="it shows only while a phone rings")
        self.assertIsNone(self.due(head))

    def test_what_was_found_stays_when_the_change_grows(self):
        git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        self.write(self.commit(40), {"text": "wrong", "state": "open"})
        head = self.commit(150)
        command("--root", self.root, "review")
        self.part("code", head)
        self.part("use", head, tried=["it"])
        self.assertIn("1 finding of the review is open", self.due(head))

    def test_a_finding_of_a_small_change_is_dealt_with_too(self):
        head = self.commit(5)
        self.write(head, {"text": "wrong", "state": "open"})
        self.assertIn("1 finding of the review is open", self.due(head))
        self.write(head, {"text": "wrong", "state": "fixed"})
        self.assertIsNone(self.due(head))

    def posts(self, head, *there):
        """What `standards wait` makes of a pull request with these comments."""
        sent = []
        with mock.patch.object(github, "get", return_value=[{"number": 7, "state": "open"}]), mock.patch.object(github, "every", return_value=list(there)), \
                mock.patch.object(github, "call", side_effect=lambda *a, **_: sent.append(a)):
            due = review.post(self.root, "o/r", self.base, head)
        return due, [a for a in sent if "comments" in a[1]]

    def test_a_checkout_without_the_review_leaves_the_one_that_is_there(self):
        head = self.commit(40)
        self.write(head, {"text": "loses a row", "state": "fixed"})
        _, sent = self.posts(head)
        there = {"id": 1, "body": sent[0][2]["body"], "author_association": "OWNER"}
        (self.root / review.FILE).unlink()
        self.assertEqual(self.posts(head, there), ([], []), "nothing is written for the same commit")
        self.assertIn("ran it", there["body"])
        stranger = {**there, "author_association": "NONE"}
        self.assertIn("no fresh agent", self.posts(head, stranger)[0][0])
        due, sent = self.posts(self.commit(42), there)
        self.assertEqual(due, [], "a small fix")
        self.assertIn("loses a row", sent[0][2]["body"])
        self.assertIn("ran it", sent[0][2]["body"], "what can be read there stays whole")
        gone = {**there, "body": there["body"].replace(head, "9" * 40)}
        self.assertIn("does not have that commit any more", self.posts(self.commit(43), gone)[0][0])
        due, sent = self.posts(self.commit(120), there)
        self.assertIn("more than 10 lines changed since", due[0])
        self.assertIn("loses a row", sent[0][2]["body"])

    def test_an_older_review_here_does_not_take_a_newer_ones_place(self):
        old = self.commit(40)
        self.write(old)
        before = (self.root / review.FILE).read_text()
        head = self.commit(90)
        self.write(head, {"text": "loses a row", "state": "fixed"})
        there = {"id": 1, "body": self.posts(head)[1][0][2]["body"], "author_association": "OWNER"}
        (self.root / review.FILE).write_text(before)
        self.assertEqual(self.posts(head, there), ([], []))
        self.write(head, {"text": "found since", "state": "open"})
        due, sent = self.posts(head, there)
        self.assertIn("is open", due[0])
        self.assertIn("found since", sent[0][2]["body"])

    def test_an_open_finding_on_the_pull_request_holds_a_small_change_too(self):
        head = self.commit(5)
        self.write(head, {"text": "wrong", "state": "wontfix"})
        self.assertIn("`state` is one of", self.due(head))
        self.write(head, {"text": "wrong", "state": "open"})
        there = {"id": 1, "body": self.posts(head)[1][0][2]["body"], "author_association": "OWNER"}
        (self.root / review.FILE).unlink()
        self.assertIn("is open", self.posts(head, there)[0][0])

    def test_a_status_github_refuses_is_no_reason_to_say_it_was_not_posted(self):
        head = self.commit(40)
        self.write(head)
        def call(method, path, *_):
            if "statuses" in path:
                raise github.Error(404, "no")
        with mock.patch.object(github, "get", return_value=[{"number": 7, "state": "open"}]), mock.patch.object(github, "every", return_value=[]), mock.patch.object(github, "call", side_effect=call):
            self.assertEqual(review.post(self.root, "o/r", self.base, head), [])

    def test_the_comment_is_the_newest_of_somebody_who_may_write(self):
        head = self.commit(40)
        self.write(head)
        of = lambda n, by, kind="User": {"id": n, "body": review.MARK, "author_association": by, "user": {"type": kind}}  # noqa: E731
        self.assertTrue(self.posts(head, of(1, "OWNER"), of(2, "OWNER"), of(3, "NONE"), of(4, "NONE", "Bot"))[1][0][1].endswith("/2"))
        self.assertEqual(self.posts(head, of(3, "NONE"))[1][0][0], "POST")


class Pictures(Checkout):
    """What an agent photographed, on the pull request, with a real repository and a real remote."""

    PNG = b"\x89PNG\r\n\x1a\n"

    def setUp(self):
        super().setUp()
        self.remote = self.root / "remote.git"
        git(self.root, "init", "-q", "--bare", str(self.remote))
        git(self.root, "remote", "add", "origin", str(self.remote))
        (self.root / ".gitignore").write_text(".qa/\nremote.git\n")
        self.base = self.commit()
        git(self.root, "switch", "-qc", "change")

    def screen(self, name="web/app.tsx"):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text("export const a = 1;\n")
        return self.commit()

    def take(self, *names, more=b""):
        for n in names:
            at = self.root / pictures.FOLDER / n
            at.parent.mkdir(parents=True, exist_ok=True)
            at.write_bytes(self.PNG + n.encode() + more)

    def post(self, head, number=7):
        """The comment that `standards wait` leaves, or None."""
        sent = []
        with mock.patch.object(github, "upsert_comment", side_effect=lambda *a, **_: sent.append(a)):
            pictures.post(self.root, "o/r", number, head)
        return sent[0][3] if sent else None

    def test_a_change_of_a_screen_is_held_until_there_are_pictures(self):
        self.assertIsNone(pictures.due(self.root, self.base, self.screen("tests/page.tsx")))
        head = self.screen()
        self.assertIn("it changes screens (web/app.tsx) and has no pictures", pictures.due(self.root, self.base, head))
        self.assertEqual(command("--root", self.root, "review", "--check")[0], 0, "the base is not known here")
        git(self.root, "update-ref", "refs/remotes/origin/main", self.base)
        self.assertEqual(command("--root", self.root, "review", "--check")[0], wait.REVIEW)
        self.take("home/phone-day-webkit.png")
        self.assertIsNone(pictures.due(self.root, self.base, head))

    def test_a_reason_stands_in_for_pictures(self):
        head = self.screen()
        self.take("none.txt")
        (self.root / pictures.FOLDER / "none.txt").write_text("Only a type changed.\n")
        self.assertIsNone(pictures.due(self.root, self.base, head))
        self.assertIn("No pictures: Only a type changed.", self.post(head))

    def test_a_picture_of_a_finding_is_none_of_the_change(self):
        with mock.patch.object(pictures, "MOST", 1):
            self.take("home/phone-day-webkit.png", "findings/b.png")
            self.assertIn("phone-day-webkit", self.post(self.commit()))
        (self.root / pictures.FOLDER / "home/phone-day-webkit.png").unlink()
        head = self.screen()
        self.take("findings/a.png")
        self.assertIn("no pictures", pictures.due(self.root, self.base, head))
        self.assertIsNone(self.post(head))
        self.take("none.txt")
        (self.root / pictures.FOLDER / "none.txt").write_text("Only a type changed.\n")
        self.assertIn("No pictures: Only a type changed.", self.post(head))
        self.assertIsNone(pictures.due(self.root, self.base, head))
        (self.root / review.FILE).write_text(json.dumps({"commit": head, "summary": "Fine.", "findings": [{"text": "cut off", "state": "open", "picture": ".qa/pictures/findings/a.png"}]}))
        self.assertEqual(review.record(self.root, self.base, head, False, "c" * 40)["findings"][0]["picture"], "c" * 40 + "/findings/a.png")

    def test_they_lie_on_a_branch_that_shares_nothing_with_the_code(self):
        head = self.screen()
        self.take("home/phone-day-chromium.png", "home/computer-night-webkit.png", "a list (long)/before.jpg")
        said = self.post(head)
        at = git(self.remote, "rev-parse", "refs/heads/standards/pictures-7")
        self.assertEqual(git(self.remote, "rev-list", "--count", at), "1")
        self.assertEqual(git(self.remote, "ls-tree", "-r", "--name-only", at).splitlines(), ["a list (long)/before.jpg", "home/computer-night-webkit.png", "home/phone-day-chromium.png"])
        self.assertIn("<tr><th></th><th>phone, day</th><th>computer, night</th></tr>", said)
        self.assertIn(f'<img src="https://github.com/o/r/blob/{at}/home/phone-day-chromium.png?raw=true" width="120" alt="home phone-day-chromium">', said)
        self.assertIn(f"/{at}/a%20list%20%28long%29/before.jpg?raw=true", said)
        self.assertIn("Not taken: phone day webkit, phone night chromium,", said)
        self.assertEqual(git(self.root, "status", "--porcelain"), "", "the checkout is as it was")
        self.assertEqual(self.post(head), said, "the same pictures again change nothing")
        self.take("home/phone-day-chromium.png", more=b"new")
        self.assertNotIn(at, self.post(head))

    def test_another_changes_pictures_are_not_this_ones(self):
        head = self.screen()
        self.take("home/phone-day-chromium.png", "home/phone-night-chromium.png")
        self.post(head)
        git(self.root, "switch", "-qc", "another")
        head = self.screen("web/b.tsx")
        self.assertIn("no pictures", pictures.due(self.root, self.base, head))
        self.assertIsNone(self.post(head, 8))
        self.take("home/phone-day-chromium.png", more=b"new")
        self.assertNotIn("phone-night", self.post(head, 8))

    def test_what_cannot_be_put_there_is_said_and_the_rest_goes_on(self):
        head = self.screen()
        self.take("home/phone-day-chromium.png")
        git(self.root, "remote", "set-url", "origin", str(self.root / "gone.git"))
        said = []
        with mock.patch.object(github, "get", return_value=[{"number": 7, "state": "open"}]), mock.patch.object(github, "every", return_value=[]), mock.patch.object(github, "call"):
            review.post(self.root, "o/r", self.base, head, said.append)
        self.assertIn("The pictures are not on the pull request: git push", said[0])
        self.take("home/phone-day-chromium.png", more=b"0" * pictures.LARGEST)
        with self.assertRaisesRegex(pictures.Trouble, "larger than 5 MB"):
            pictures.post(self.root, "o/r", 7, head)

    def test_what_agents_leave_never_gets_into_a_commit(self):
        (self.root / ".gitignore").write_text("remote.git\n")
        self.take("home/phone-day-chromium.png")
        review.keep_out(self.root)
        self.assertNotIn(".qa", git(self.root, "status", "--porcelain"))


class Follow(Folder):
    """`standards wait`, against a GitHub that answers from a table."""

    RUN = {"id": 9, "path": ".github/workflows/ci.yml", "event": "pull_request", "status": "completed", "conclusion": "success", "html_url": "https://example.com/9"}

    def follow(self, due=(), run=None, checks=(), notes=(), artifacts=None, gate=None):
        def get(path, **_):
            if path.endswith("/check-runs"):
                return {"check_runs": [{"id": n, "conclusion": c} for n, c in enumerate(gate or [])]}
            if path.endswith("/artifacts"):
                return {"artifacts": artifacts or []}
            return {"workflow_runs": [{**self.RUN, **(run or {})}]} if path.endswith("/runs") else {**self.RUN, **(run or {})}

        def every(path, key=None, **_):
            return list(notes) if path.endswith("/annotations") else list(checks) if key == "check_runs" else artifacts or []

        said = []
        with mock.patch.object(github, "here", return_value="o/r"), mock.patch.object(github, "get", side_effect=get), \
                mock.patch.object(github, "every", side_effect=every), mock.patch.object(wait, "reviewed", return_value=due):
            return wait.follow(self.root, "a" * 40, out=said.append), "\n".join(said)

    def test_green_and_green_without_a_review(self):
        self.assertEqual(self.follow()[0], wait.GREEN)
        code, said = self.follow(due=["no fresh agent has reviewed this change"])
        self.assertEqual(code, wait.REVIEW)
        self.assertIn("`standards review` says how to have it reviewed", said)

    def test_the_dashboards_word_is_enough_while_the_last_job_waits_for_a_machine(self):
        waits = {"status": "in_progress", "conclusion": None}
        with mock.patch.object(wait.time, "sleep", side_effect=InterruptedError):  # it would go on waiting
            self.assertEqual(self.follow(run=waits, gate=["failure", "success"])[0], wait.GREEN)
            for gate in ([], ["success", "failure"], [None]):
                with self.assertRaises(InterruptedError):
                    self.follow(run=waits, gate=gate)
            with self.assertRaises(InterruptedError):
                self.follow(run={**waits, "event": "push"}, gate=["success"])

    def test_a_failure_is_said_with_the_command_that_runs_it(self):
        check = {"id": 1, "status": "completed", "conclusion": "failure", "name": "ci / unit", "app": {"slug": "github-actions"}}
        note = {"annotation_level": "failure", "path": "tests/a.py", "start_line": 3, "title": "a.b", "message": "1 != 2\npython3 -m unittest a.b"}
        code, said = self.follow(run={"conclusion": "failure"}, checks=[check], notes=[note], artifacts=[{"name": "standards-plan", "id": 5, "expired": False}])
        # version 2's plan is there and no job left a record: nothing of the change failed
        self.assertEqual(code, wait.STANDARDS)
        code, said = self.follow(run={"conclusion": "failure"}, checks=[check], notes=[note])
        self.assertEqual(code, wait.RED)
        self.assertIn("tests/a.py:3", said)

    def test_a_failure_that_may_be_the_machines_waits_for_a_new_one(self):
        t = {"name": "p99", "id": "p99", "verdict": "failed", "message": "too slow"}
        first = {"id": "b", "suite": "b", "tests": [t], "steps": [], "doubt": ["p99"]}
        second = {"id": "b", "suite": "b", "steps": [], "only": ["p99"], "tests": [{**t, "verdict": "passed"}]}
        kept = [{"name": "standards-plan", "id": 5, "expired": False}]
        for found, ends, code in (([second, first], "success", wait.GREEN), ([first, {**second, "tests": [t]}], "failure", wait.RED), ([first], "failure", wait.RED)):
            with mock.patch.object(wait, "records", return_value=found):
                got, said = self.follow(run={"conclusion": ends}, artifacts=kept)
            self.assertEqual(got, code, said)
            self.assertIn("may be the machine's", said)
            self.assertEqual(said.count("✗ 1. p99"), int(code == wait.RED), said)

    def test_a_cancelled_run_is_nobodys_failure(self):
        self.assertEqual(self.follow(run={"conclusion": "cancelled"})[0], wait.STANDARDS)


class Records(unittest.TestCase):
    def test_what_many_jobs_left_is_read_at_once_and_said(self):
        whole, now, said, seen = threading.Barrier(8, timeout=10), [], [], {3}

        def artifact(_repo, ident):
            whole.wait()  # (one after the other never gets past this)
            return {"record.json": json.dumps({"id": ident, "tests": [], "steps": []}).encode(), "log.txt": b"x", "plan.json": b"{}"}

        every = [{"id": n, "name": f"standards-job-{n}", "expired": n == 9} for n in range(1, 11)] + [{"id": 11, "name": "pictures", "expired": False}]
        with mock.patch.object(github, "every", lambda *_a: every), mock.patch.object(github, "artifact", artifact):
            now = wait.records("alex/atlas", 7, seen, said.append)
        self.assertEqual([r["id"] for r in now], [1, 2, 4, 5, 6, 7, 8, 10])
        self.assertEqual((seen, said), ({1, 2, 3, 4, 5, 6, 7, 8, 10}, ["Reading what 8 jobs left at GitHub …"]))


class OnCi(Folder):
    """`standards run SUITE --on ci`, with a real repository and a GitHub that only listens."""

    def setUp(self):
        super().setUp()
        self.origin = self.root / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        self.here = self.root / "here"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.here)], check=True, capture_output=True)
        (self.here / "tests").mkdir()
        (self.here / "tests/ci.toml").write_text('version = 2\n[suite.whole]\nrun = "tests/whole.py {system}"\nnightly = { systems = ["ubuntu", "fedora"] }\n')
        (self.here / "a.txt").write_text("committed\n")
        git(self.here, "add", "-A")
        git(self.here, "commit", "-qm", "c")
        (self.here / "a.txt").write_text("changed\n")
        (self.here / "new.txt").write_text("new\n")
        self.asked = []

    def run_there(self, *args, refuse=None):
        def call(method, path, body=None, raw=False):
            self.asked.append((method, path, body))
            if refuse and method == "POST":
                raise github.Error(refuse, "Unexpected inputs provided")
            return {}
        self.followed = []
        with mock.patch.object(github, "here", return_value="o/r"), mock.patch.object(github, "call", side_effect=call), \
                mock.patch.object(wait, "runs", return_value=[{"id": 1}]), \
                mock.patch.object(wait, "follow", side_effect=lambda root, sha, out: self.followed.append(sha) or 1):
            return command("--root", self.here, "run", *args, "--on", "ci")[0]

    def test_what_is_in_the_checkout_runs_there_and_nothing_here_changes(self):
        before = git(self.here, "status", "--porcelain"), git(self.here, "rev-parse", "HEAD")
        self.assertEqual(self.run_there("whole", "one test", "--system", "fedora"), 1)
        self.assertEqual((git(self.here, "status", "--porcelain"), git(self.here, "rev-parse", "HEAD")), before)
        (_, path, body), (method, gone, _) = self.asked
        self.assertEqual(path, "repos/o/r/actions/workflows/ci.yml/dispatches")
        self.assertEqual(body["inputs"], {"suite": "whole@fedora", "tests": "one test"})
        self.assertEqual((method, gone), ("DELETE", f"repos/o/r/git/refs/heads/{body['ref']}"))
        self.assertEqual(git(self.origin, "show", f"{body['ref']}:a.txt"), "changed")
        self.assertEqual(git(self.origin, "show", f"{body['ref']}:new.txt"), "new")
        self.assertEqual(self.followed, [git(self.origin, "rev-parse", body["ref"])])

    def test_a_mistake_is_said_before_anything_is_pushed(self):
        for args in (("nothing",), ("whole", "--system", "arch")):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self.run_there(*args), 2)
        self.assertEqual((self.asked, git(self.origin, "branch")), ([], ""))

    def test_a_workflow_that_knows_no_suites_is_said_and_the_branch_goes(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(self.run_there("whole", refuse=422), 2)
        self.assertIn("take the standard's newest one", said.getvalue())
        self.assertEqual(self.asked[-1][0], "DELETE")


class Setup(Folder):
    def test_the_command_picks_the_dotfiles_it_stands_in(self):
        (self.root / "devbox.toml").write_text("version = 1\n")
        code, said = command("--root", self.root, "agents", "setup")
        self.assertEqual(code, 0)
        self.assertIn("[kits] standards", said)
        self.assertEqual(command("--root", self.root, "agents", "setup")[1], "Already there: nothing changed.\n")
        home = self.root / "home"
        home.mkdir()
        self.assertEqual(command("agents", "check", "--home", home)[0], 1)

    def test_the_greeting_is_silent_outside_the_standard(self):
        with mock.patch.object(agents, "links", return_value="The dashboard is there."):
            self.assertEqual(command("--root", self.root, "hello"), (0, ""))
            said = command("--root", ROOT, "hello")[1]
        self.assertIn("Suites: hygiene", said)
        self.assertIn("\nThe dashboard is there.\n", said)

    def dashboard(self, status):
        """The address of one that answers its open path like this."""
        class Answer(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(status if self.path == "/api/v1/instance" else 404)
                self.end_headers()

            def log_message(self, *_a):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{server.server_port}"

    def test_agents_link_to_the_dashboard_wherever_it_is(self):
        at, who = self.dashboard(200), agents.owner()
        with mock.patch.dict(os.environ, {"STANDARDS_DASHBOARD": at + "/"}):
            said = agents.links()
        for github_, ours in ((f"{who}/REPO/pull/N", f"pulls/{who}/REPO/N"), (f"{who}/REPO/actions/runs/ID", f"runs/{who}/REPO/ID"), (f"{who}/REPO", f"repos/{who}/REPO")):
            self.assertIn(f"github.com/{github_}", said)
            self.assertIn(f" is {at}/{ours}", said)
            self.assertIn(f'return "/{ours.split("/")[0]}/" + repo', (ROOT / "dashboard/links.go").read_text())

    def test_the_address_is_the_standards_own(self):
        kit = self.root / "kit"
        (kit / "templates").mkdir(parents=True)
        (kit / "templates/ci.yml").write_text("    uses: alex/my-standards/.github/workflows/standards.yml@v2\n")
        with mock.patch.dict(os.environ, {"STANDARDS_CONFIG": str(self.root / "none")}), mock.patch.object(standard, "KIT", kit), contextlib.chdir(self.root):
            os.environ.pop("STANDARDS_DASHBOARD", None)
            for text, at in (('[dashboard]\naddress = "https://checks.example.org/"\n', "https://checks.example.org"), ('[dashboard]\naddress = ""\n', ""), ("", "")):
                (kit / "standard.toml").write_text(text)
                self.assertEqual(agents.dashboard(), at)
                if at:
                    self.assertEqual(hired.dashboard(), at)
                else:
                    self.assertRaises(hired.Refused, hired.dashboard)
            self.assertEqual(agents.links(), "")  # none is set up: nothing is asked

    def test_a_checkout_of_the_framework_goes_by_its_owners_standards(self):
        root = self.root / "framework"
        root.mkdir()
        git = lambda *a: subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)
        git("init", "-q")
        own = f"{standard.FRAMEWORK.split('/')[0]}/{standard.NAME}"
        with mock.patch.dict(os.environ, {"STANDARDS_CONFIG": str(self.root / "none")}), mock.patch.object(standard, "KIT", self.root / "kit"), mock.patch.object(standard, "fetched", return_value="[dashboard]") as asks:
            os.environ.pop("GITHUB_ACTIONS", None)
            git("remote", "add", "origin", "https://github.com/alex/atlas")
            self.assertEqual(standard.repository(root), "")
            asks.assert_not_called()
            git("remote", "set-url", "origin", f"git@github.com:{standard.FRAMEWORK}.git")
            self.assertEqual(standard.repository(root), own)
            asks.return_value = ""  # (they have none)
            self.assertEqual(standard.repository(root), "")
            asks.return_value = "[dashboard]"
            with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
                self.assertEqual(standard.repository(root), "")

    def test_a_dashboard_that_does_not_answer_is_not_linked_to(self):
        gone = socket.socket()
        gone.bind(("127.0.0.1", 0))  # (it takes no connection)
        self.addCleanup(gone.close)
        for at in (self.dashboard(404), self.dashboard(502), f"http://127.0.0.1:{gone.getsockname()[1]}", "no address"):
            with self.subTest(at), mock.patch.dict(os.environ, {"STANDARDS_DASHBOARD": at}):
                self.assertEqual(agents.links(), "")

    def test_a_computer_gets_the_kit_once_and_keeps_its_own(self):
        (self.root / ".claude").mkdir()
        (self.root / ".codex").mkdir()
        (self.root / ".claude/CLAUDE.md").write_text("Mine.\n")
        mine = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}]}, "theme": "dark"}
        (self.root / ".claude/settings.json").write_text(json.dumps(mine))
        self.assertTrue(agents.setup(self.root))
        self.assertEqual(agents.setup(self.root), [])
        text = (self.root / ".claude/CLAUDE.md").read_text()
        self.assertTrue(text.startswith("Mine.\n") and f"@{ROOT / 'agents/RULES.md'}" in text)
        self.assertIn("standards check", (self.root / ".codex/AGENTS.md").read_text())
        settings = json.loads((self.root / ".claude/settings.json").read_text())
        self.assertEqual(settings["theme"], "dark")
        commands = [h["command"] for e in settings["hooks"]["PreToolUse"] for h in e["hooks"]]
        self.assertEqual(commands[0], "mine")
        self.assertTrue(all("{kit}" not in c for c in commands) and len(commands) > 1)
        self.assertTrue((self.root / ".claude/skills/write-tests/SKILL.md").is_file())
        done = subprocess.run([str(self.root / ".local/bin/standards"), "suites"], cwd=ROOT, capture_output=True, text=True)
        self.assertIn("python-unit", done.stdout)
        with mock.patch.dict(os.environ, {"PATH": f"{self.root / '.local/bin'}:{os.environ['PATH']}"}):
            self.assertEqual(agents.missing(self.root), [])

    def test_every_agent_is_kept_from_whole_suites(self):
        for folder in (".codex", ".config/opencode"):
            (self.root / folder).mkdir(parents=True)
        self.assertTrue(any("/hooks in Codex" in x for x in agents.setup(self.root)))
        self.assertEqual(agents.setup(self.root), [])
        hooks = json.loads((self.root / ".codex/hooks.json").read_text())["hooks"]
        self.assertTrue(hooks["SessionStart"][0]["hooks"][0]["command"].endswith("/agents/bin/standards hello"))
        hook = hooks["PreToolUse"][0]
        self.assertEqual(hook["matcher"], "Bash")
        asked = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "cargo test"}, "cwd": str(self.root)})
        done = subprocess.run(["bash", "-c", hook["hooks"][0]["command"]], input=asked, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("standards check", done.stderr)
        # OpenCode's plugin, called as OpenCode calls it
        plugin = self.root / ".config/opencode/plugins/standards.js"
        script = f"""
            const { "{" } Standards { "}" } = await import({json.dumps(plugin.as_uri())});
            const before = (await Standards({ "{" } directory: {json.dumps(str(self.root))} { "}" }))["tool.execute.before"];
            const said = async (tool, args) => before({ "{" } tool { "}" }, { "{" } args { "}" }).then(() => "runs", (e) => e.message);
            console.log(JSON.stringify([await said("bash", { "{" } command: "go test ./..." { "}" }), await said("bash", { "{" } command: "ls" { "}" }), await said("read", { "{" } filePath: "go test ./..." { "}" })]));"""
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        refused, *let = json.loads(out.stdout)
        # … and at the start of a session, whose lines stay the same however often its model is asked.
        script = f"""
            const { "{" } Standards { "}" } = await import({json.dumps(plugin.as_uri())});
            const told = (await Standards({ "{" } directory: {json.dumps(str(ROOT))} { "}" }))["experimental.chat.system.transform"];
            const system = async (input) => { "{" } const out = { "{" } system: ["first"] { "}" }; await told(input, out); return out.system; { "}" };
            console.log(JSON.stringify([await system({ "{" } sessionID: "a" { "}" }), await system({ "{" } sessionID: "a" { "}" }), await system({ "{" } { "}" })]));"""
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        one, two, title = json.loads(out.stdout)
        self.assertIn("standards wait", one[1])
        self.assertEqual((one, title), (two, ["first"]))
        self.assertIn("this is a whole test suite", refused)
        self.assertEqual(let, ["runs", "runs"])

    def test_a_dotfiles_repository_gets_one_line(self):
        for before in ("version = 1\n", 'version = 1\n\n[kits]\nother = "github:a/b"\n'):
            with self.subTest(before=before):
                (self.root / "devbox.toml").write_text(before)
                self.assertTrue(agents.dotfiles(self.root))
                self.assertIn('/standards"', (self.root / "devbox.toml").read_text())
                self.assertEqual(agents.dotfiles(self.root), [])


class Tidy(Folder):
    def target(self, repo, **ages):
        """A Cargo target/ with files of these ages in days."""
        t = self.root / repo / "target"
        (t / "debug/deps").mkdir(parents=True)
        (t / "debug/.fingerprint").mkdir()
        (t / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55")
        for name, days in ages.items():
            p = t / "debug/deps" / name.replace("__", "-").replace("_rlib", ".rlib")
            p.write_bytes(b"x" * 5000)
            self.age(p, days)
        return t

    def age(self, path, days):
        when = time.time() - days * 86400
        os.utime(path, (when, when))

    def names(self, t):
        return sorted(p.name for p in (t / "debug/deps").iterdir())

    def test_an_older_version_goes_and_two_in_use_stay(self):
        new, old, a, b = "a" * 16, "b" * 16, "c" * 16, "d" * 16
        t = self.target("x", **{f"libmoi__{new}_rlib": 1, f"libmoi__{old}_rlib": 9, f"libsyn__{a}_rlib": 20, f"libsyn__{b}_rlib": 20.5})
        for p in (t, t / "debug/deps", t / "debug/.fingerprint"):
            self.age(p, 1)
        tidy.tidy(self.root, dry=True)
        self.assertEqual(len(self.names(t)), 4)
        self.assertEqual([w for _, w, _ in tidy.tidy(self.root)], ["left by older versions"])
        self.assertEqual(self.names(t), [f"libmoi-{new}.rlib", f"libsyn-{a}.rlib", f"libsyn-{b}.rlib"])

    def test_output_nobody_builds_goes_whole_and_a_build_at_work_is_left(self):
        idle, busy = self.target("idle"), self.target("busy", **{f"liba__{'a' * 16}_rlib": 0, f"liba__{'b' * 16}_rlib": 30})
        for p in (idle, idle / "debug/deps", idle / "debug/.fingerprint"):
            self.age(p, 20)
        tidy.tidy(self.root)
        self.assertFalse(idle.exists())
        self.assertEqual(len(self.names(busy)), 2)

    def test_the_command_says_what_it_would_free(self):
        t = self.target("idle")
        for p in (t, t / "debug/deps", t / "debug/.fingerprint"):
            self.age(p, 20)
        self.assertIn("nothing built there for 20 days", command("tidy", self.root, "--dry-run")[1])
        self.assertTrue(t.exists())
        self.assertIn("freed", command("tidy", self.root)[1])
        self.assertEqual(command("tidy", self.root)[1], "Nothing to remove.\n")

    def test_a_cmake_build_counts_when_git_ignores_it(self):
        git(self.root, "init", "-q")
        for name in ("build", "kept"):
            (self.root / name).mkdir()
            (self.root / name / "CMakeCache.txt").write_text("")
            self.age(self.root / name, 20)
        (self.root / ".gitignore").write_text("build/\n")
        tidy.tidy(self.root)
        self.assertEqual([(self.root / n).exists() for n in ("build", "kept")], [False, True])

    def test_a_folder_that_only_has_the_name_is_not_touched(self):
        (self.root / "target").mkdir()
        (self.root / "target/precious").write_text("x")
        self.age(self.root / "target", 400)
        self.assertEqual(tidy.tidy(self.root), [])


class Elsewhere(unittest.TestCase):
    def test_a_folder_of_no_repository_is_not_said_to_be_githubs_answer(self):
        with tempfile.TemporaryDirectory() as d:
            env = {k: v for k, v in os.environ.items() if k != "GITHUB_REPOSITORY"}
            done = subprocess.run([sys.executable, str(ROOT / "ci/standards.py"), "why", "1"], cwd=d, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout + done.stderr), (3, "standards: this folder belongs to no repository of GitHub's: it has no remote named origin there\n"))


if __name__ == "__main__":
    unittest.main()
