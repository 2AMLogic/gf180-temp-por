"""Exercise the local handoff reader and installed hooks in disposable Git repos."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
AGENTS = ROOT / ".agents"
CLAUDE_HOOK = ROOT / ".claude/skills/repo/hooks/session-start-handoff.sh"
READER = ROOT / "scripts/read_handoff.py"


class HandoffFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "sample checkout"
        self.note = self.repo / ".claude/handoff.md"
        self.note.parent.mkdir(parents=True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(LOOM_ROLE="", REPO_HANDOFF_SIBLING_ROOT="",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.run_in_repo(["git", "init", "-q"])
        self.run_in_repo(["git", "config", "core.excludesFile", os.devnull])
        shutil.copyfile(ROOT / ".gitignore", self.repo / ".gitignore")

    def run_in_repo(self, command, *, check=True, **kwargs):
        return subprocess.run(
            command, cwd=self.repo, env=self.env, capture_output=True, timeout=10,
            check=check, **kwargs
        )

    def read_note(self, *args):
        return self.run_in_repo([sys.executable, "-I", READER, *args], check=False)

    def assert_reader_rejected(self):
        result = self.read_note()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")


class HandoffReader(HandoffFixture):
    def test_ignored_local_note_can_be_checked_and_read(self):
        ignored_by = self.run_in_repo(
            ["git", "check-ignore", "-v", "--", ".claude/handoff.md"], text=True
        ).stdout
        self.assertTrue(ignored_by.startswith(".gitignore:"), ignored_by)
        self.note.write_bytes(b"Ordinary handoff text.\n")
        check = self.read_note("--check")
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertEqual(check.stdout, b"")
        read = self.read_note()
        self.assertEqual(read.returncode, 0, read.stderr)
        self.assertEqual(read.stdout, self.note.read_bytes())

    def test_missing_note_is_rejected(self):
        self.assert_reader_rejected()

    def test_tracked_note_is_rejected_even_with_ignore_rule(self):
        self.note.write_text("Tracked fixture.")
        self.run_in_repo(["git", "add", "-f", "--", ".claude/handoff.md"])
        self.assert_reader_rejected()

    def test_unignored_note_is_rejected(self):
        (self.repo / ".gitignore").write_text("")
        self.note.write_text("Unignored fixture.")
        self.assert_reader_rejected()

    def test_linked_note_is_rejected(self):
        outside = self.repo.parent / "outside.md"
        outside.write_text("Outside fixture.")
        self.note.symlink_to(outside)
        self.assert_reader_rejected()

    def test_linked_handoff_directory_is_rejected(self):
        self.note.parent.rmdir()
        self.note.parent.symlink_to(self.repo.parent, target_is_directory=True)
        (self.repo.parent / "handoff.md").write_text("Outside directory fixture.")
        self.assert_reader_rejected()

    def test_hard_link_and_fifo_are_rejected(self):
        other = self.repo / "another-note"
        other.write_text("Another file.")
        os.link(other, self.note)
        self.assert_reader_rejected()
        self.note.unlink()
        os.mkfifo(self.note)
        self.assert_reader_rejected()


@unittest.skipUnless(shutil.which("jq"), "handoff hook integration requires jq")
class HandoffHooks(HandoffFixture):
    def setUp(self):
        super().setUp()
        self.subdir = self.repo / "nested"
        self.subdir.mkdir()

    def antigravity(self):
        entry = json.loads((AGENTS / "hooks.json").read_text())["repo-skills-handoff"]
        hook, = entry["SessionStart"]
        self.assertTrue(entry.get("enabled", True) and hook.get("enabled", True))
        payload = {"hookEventName": "SessionStart", "cwd": str(self.subdir)}
        result = subprocess.run(
            [hook["command"]], input=json.dumps(payload), text=True,
            cwd=AGENTS, env=self.env, capture_output=True, check=True, timeout=10,
        )
        return json.loads(result.stdout)

    def claude(self):
        payload = {"source": "resume", "cwd": str(self.repo)}
        return self.run_in_repo([CLAUDE_HOOK], input=json.dumps(payload), text=True).stdout

    def assert_hooks_silent(self):
        self.assertEqual(self.antigravity(), {})
        self.assertEqual(self.claude(), "")

    def test_local_note_is_announced_and_read_separately(self):
        self.note.write_text("Ordinary handoff text.\n")
        response = self.antigravity()
        message = response["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("scripts/read_handoff.py", message)
        self.assertNotIn(str(self.repo), message)
        self.assertNotIn("Ordinary handoff text.", message)
        self.assertIn("Ordinary handoff text.", self.claude())
        self.assertEqual(self.read_note().stdout, self.note.read_bytes())

        self.note.write_text("# Large note heading\n" + "body fixture line\n" * 900)
        self.assertEqual(self.antigravity(), response)
        context = json.loads(self.claude())["hookSpecificOutput"]["additionalContext"]
        self.assertIn("OVERSIZE", context)
        self.assertIn("Large note heading", context)
        self.assertNotIn("body fixture line", context)
        self.assertEqual(self.read_note().stdout, self.note.read_bytes())

        self.assertIn("delete .claude/handoff.md", message)
        self.assertIn("remove its pointer from the memory index", message)
        self.note.unlink()
        self.assert_hooks_silent()

    def test_missing_note_and_role_session_are_silent(self):
        self.assert_hooks_silent()
        self.note.write_text("Operator note.")
        self.env["LOOM_ROLE"] = "doctor"
        self.assert_hooks_silent()
        self.assertTrue(self.note.exists())

    def test_read_rechecks_the_note_after_startup(self):
        self.note.write_text("Local note.")
        self.assertIn("injectSteps", self.antigravity())
        outside = self.repo.parent / "outside.md"
        outside.write_text("Outside fixture.")
        self.note.unlink()
        self.note.symlink_to(outside)
        self.assert_reader_rejected()
        self.assert_hooks_silent()

    def make_sibling_note(self):
        sibling = self.repo.parent / "neighbor" / ".claude"
        sibling.mkdir(parents=True)
        self.run_in_repo(["git", "-C", sibling.parent, "init", "-q"])
        shutil.copyfile(ROOT / ".gitignore", sibling.parent / ".gitignore")
        note = sibling / "handoff.md"
        note.write_text("Sibling fixture.")
        self.env["REPO_HANDOFF_SIBLING_ROOT"] = str(self.repo.parent)
        return note

    def test_sibling_notice_omits_workspace_data(self):
        sibling = self.make_sibling_note().parent
        notice = self.antigravity()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("sibling", notice.lower())
        for text in (str(sibling), self.repo.parent.name, "neighbor", "Sibling fixture."):
            self.assertNotIn(text, notice)
        self.run_in_repo(["git", "-C", sibling.parent, "add", "-f", "--", ".claude/handoff.md"])
        self.assertEqual(self.antigravity(), {})

    def test_only_an_eligible_local_note_takes_precedence_over_a_sibling(self):
        sibling = self.make_sibling_note()
        sibling_notice = self.antigravity()
        self.assertIn("injectSteps", sibling_notice)

        self.note.write_text("Local fixture.")
        local_notice = self.antigravity()["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("scripts/read_handoff.py", local_notice)
        self.assertIn("Local fixture.", self.claude())

        self.run_in_repo(["git", "add", "-f", "--", ".claude/handoff.md"])
        with self.subTest(runtime="Antigravity"):
            self.assertEqual(self.antigravity(), sibling_notice)
        with self.subTest(runtime="Claude"):
            context = json.loads(self.claude())["hookSpecificOutput"]["additionalContext"]
            self.assertIn(str(sibling), context)
            self.assertNotIn("Local fixture.", context)
            self.assertNotIn("Sibling fixture.", context)


if __name__ == "__main__":
    unittest.main()
