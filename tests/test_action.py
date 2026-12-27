import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from ac_drift import action

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "shipping")


def read(name):
    with open(os.path.join(DEMO, "ac", name), encoding="utf-8") as fh:
        return fh.read()


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.summary = os.path.join(self.tmp.name, "summary.md")
        self.output = os.path.join(self.tmp.name, "output.txt")

    def run_action(self, event=None, event_name="", **inputs):
        env = {"GITHUB_STEP_SUMMARY": self.summary, "GITHUB_OUTPUT": self.output,
               "GITHUB_EVENT_NAME": event_name, "GITHUB_REPOSITORY": "acme/shop", "AC_REPO": DEMO}
        if event is not None:
            path = os.path.join(self.tmp.name, "event.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(event, fh)
            env["GITHUB_EVENT_PATH"] = path
        env.update({"AC_" + k.upper(): v for k, v in inputs.items()})
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(io.StringIO()):
            code = action.main()
        with open(self.output, encoding="utf-8") as fh:
            outputs = dict(line.strip().split("=", 1) for line in fh if "=" in line)
        return code, outputs

    def test_old_and_new_files(self):
        code, out = self.run_action(old=os.path.join(DEMO, "ac", "v1.md"), new=os.path.join(DEMO, "ac", "v2.md"),
                                    fail_on="high")
        self.assertEqual(code, 1)
        self.assertEqual((out["findings"], out["high"], out["untested"]), ("4", "2", "3"))
        with open(self.summary, encoding="utf-8") as fh:
            self.assertIn("test_free_shipping_at_threshold", fh.read())

    def test_issue_edit_comments_on_the_issue(self):
        body_old = "## Context\nShipping rules.\n\n## Acceptance criteria\n" + read("v1.md").split("\n", 2)[2]
        body_new = "## Context\nShipping rules.\n\n## Acceptance criteria\n" + read("v2.md").split("\n", 2)[2]
        event = {"action": "edited", "changes": {"body": {"from": body_old}},
                 "issue": {"number": 42, "body": body_new}}
        with mock.patch.object(action, "upsert_comment", return_value="created") as post:
            code, out = self.run_action(event, "issues")
        self.assertEqual(code, 0)
        self.assertEqual(out["high"], "2")
        owner, repo, number, text = post.call_args[0]
        self.assertEqual((owner, repo, number), ("acme", "shop", 42))
        self.assertIn("may still check the old version", text)

    def test_issue_title_edit_does_nothing(self):
        event = {"action": "edited", "changes": {"title": {"from": "x"}}, "issue": {"number": 1, "body": "b"}}
        with mock.patch.object(action, "upsert_comment") as post:
            code, out = self.run_action(event, "issues")
        self.assertEqual((code, out["findings"]), (0, "0"))
        post.assert_not_called()

    def test_edit_outside_the_criteria_does_not_comment(self):
        crit = "## Acceptance criteria\n- AC1: Orders from 500,000đ get free shipping.\n"
        event = {"action": "edited", "changes": {"body": {"from": "Old intro\n\n" + crit}},
                 "issue": {"number": 1, "body": "New intro\n\n" + crit}}
        with mock.patch.object(action, "upsert_comment") as post:
            self.run_action(event, "issues")
        post.assert_not_called()

    def test_comment_failure_is_a_warning(self):
        event = {"action": "edited", "changes": {"body": {"from": read("v1.md")}},
                 "issue": {"number": 7, "body": read("v2.md")}}
        with mock.patch.object(action, "upsert_comment", side_effect=action.GitHubError("403")):
            code, _ = self.run_action(event, "issues")
        self.assertEqual(code, 0)
