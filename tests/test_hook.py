import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

from ac_drift.cli import main

SPEC = "## Acceptance criteria\n- AC1: The account locks after {} failed attempts.\n"
TEST = ('def test_account_locks_after_failed_attempts():\n'
        '    """AC1"""\n'
        '    for _ in range(5):\n'
        '        fail_login()\n'
        '    assert account.failed_attempts == 5\n'
        '    assert account.locked\n')


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.git("init", "-q")
        self.write("specs/login/spec.md", SPEC.format(5))
        self.write("notes.md", "# Notes\n\nWe lock accounts after 5 failed attempts.\n")
        self.write("tests/test_login.py", TEST)
        self.commit()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                        *args], cwd=self.repo, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def write(self, name, text):
        path = os.path.join(self.repo, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def run_main(self, *args, stdin=""):
        out = io.StringIO()
        data = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        with contextlib.redirect_stdout(out), unittest.mock.patch.object(sys, "stdin", data):
            code = main(list(args))
        return code, out.getvalue()

    def edited(self, path, **extra):
        """What Claude Code sends to a PostToolUse hook after an Edit or Write."""
        event = {"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": self.repo,
                 "tool_input": {"file_path": path}, **extra}
        code, out = self.run_main("--hook", "claude-code", stdin=json.dumps(event))
        self.assertEqual(code, 0)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def test_an_edited_spec_tells_the_agent_which_tests_are_stale(self):
        note = self.edited(self.write("specs/login/spec.md", SPEC.format(3)))
        self.assertEqual(note["hookEventName"], "PostToolUse")
        text = note["additionalContext"]
        for part in ("specs/login/spec.md", "tests/test_login.py", "test_account_locks_after_failed_attempts", "AC1"):
            self.assertIn(part, text)

    def test_a_relative_path_is_taken_from_the_session_folder(self):
        self.write("specs/login/spec.md", SPEC.format(3))
        self.assertIsNotNone(self.edited("specs/login/spec.md"))

    def test_silent_when_there_is_nothing_to_say(self):
        self.assertIsNone(self.edited(self.write("specs/login/spec.md", SPEC.format(5))))  # unchanged
        self.assertIsNone(self.edited(self.write("specs/new/spec.md", SPEC.format(3))))  # not committed yet
        self.assertIsNone(self.edited(self.write("notes.md", "# Notes\n\nWe lock accounts after 3 failed attempts.\n")))
        self.assertIsNone(self.edited(os.path.join(self.repo, "tests", "test_login.py")))  # not a spec
        self.assertIsNone(self.edited(os.path.join(self.repo, "gone.md")))

    def test_never_gets_in_the_way(self):
        for stdin in ("", "not json", "[]", '{"tool_input": {}}', '{"tool_input": {"file_path": 3}}'):
            with self.subTest(stdin):
                self.assertEqual(self.run_main("--hook", "claude-code", stdin=stdin), (0, ""))
        path = self.write("specs/login/spec.md", SPEC.format(3))
        with unittest.mock.patch.dict(os.environ, {"AC_DRIFT_HOOK": "off"}):
            self.assertIsNone(self.edited(path))

    def test_pre_commit_fails_on_stale_tests(self):
        path = self.write("specs/login/spec.md", SPEC.format(3))
        notes = os.path.join(self.repo, "notes.md")
        code, out = self.run_main("--hook", "pre-commit", "--fail-on", "medium", notes, path)
        self.assertEqual(code, 1)
        self.assertIn("test_account_locks_after_failed_attempts", out)
        self.assertIn("specs/login/spec.md", out)
        self.assertEqual(self.run_main("--hook", "pre-commit", "--fail-on", "never", path)[0], 0)

    def test_pre_commit_passes_once_the_test_is_updated(self):
        path = self.write("specs/login/spec.md", SPEC.format(3))
        self.write("tests/test_login.py", TEST.replace("5", "3"))
        self.assertEqual(self.run_main("--hook", "pre-commit", path), (0, ""))


if __name__ == "__main__":
    unittest.main()
