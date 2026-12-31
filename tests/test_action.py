import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from ac_drift import action

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "shipping")


def read(name):
    with open(os.path.join(DEMO, "ac", name), encoding="utf-8") as fh:
        return fh.read()


def bullets(name):
    return read(name).split("\n", 2)[2]  # without the title, which would end a section


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.summary = os.path.join(self.tmp.name, "summary.md")
        self.output = os.path.join(self.tmp.name, "output.txt")

        self.history = []  # earlier issue bodies GitHub knows about, oldest first
        patcher = mock.patch.object(action, "issue_revisions",
                                    side_effect=lambda *a: [(str(i), b) for i, b in enumerate(self.history)])
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_action(self, event=None, event_name="", **inputs):
        env = {"GITHUB_STEP_SUMMARY": self.summary, "GITHUB_OUTPUT": self.output,
               "GITHUB_EVENT_NAME": event_name, "GITHUB_REPOSITORY": "acme/shop", "AC_REPO": DEMO}
        if event is not None:
            path = os.path.join(self.tmp.name, "event.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(event, fh)
            env["GITHUB_EVENT_PATH"] = path
        env.update({"AC_" + k.upper(): v for k, v in inputs.items()})
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), contextlib.redirect_stdout(out):
            code = action.main()
        self.stdout = out.getvalue()
        if not os.path.exists(self.output):
            return code, {}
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

    def test_annotations_on_the_flagged_lines(self):
        files = dict(old=os.path.join(DEMO, "ac", "v1.md"), new=os.path.join(DEMO, "ac", "v2.md"))
        with mock.patch.dict(os.environ, {"GITHUB_WORKSPACE": ROOT}):
            self.run_action(**files)
        commands = [line for line in self.stdout.splitlines() if line.startswith("::")]
        self.assertEqual(len(commands), 4)
        self.assertIn("::warning file=examples/shipping/tests/test_shipping.py,line=10,"
                      "title=ac-drift%3A test_free_shipping_at_threshold may check old criteria (AC1)::AC1 (high): "
                      'was "Orders from $50 get free shipping.", now "Orders from $35 get free shipping."'
                      "%0ASuggested: 50 → 35", commands)
        self.run_action(annotations="false", **files)
        self.assertNotIn("::warning", self.stdout)

    def test_no_annotation_outside_the_checkout(self):
        files = dict(old=os.path.join(DEMO, "ac", "v1.md"), new=os.path.join(DEMO, "ac", "v2.md"))
        with mock.patch.dict(os.environ, {"GITHUB_WORKSPACE": self.tmp.name}):
            code, out = self.run_action(**files)  # ../ from the workspace
        self.assertEqual((code, out["findings"]), (0, "4"))
        self.assertNotIn("::warning", self.stdout)
        # Windows cannot express a path on another drive relative to the workspace.
        relpath = os.path.relpath

        def other_drive(path, start=os.curdir):
            if start == self.tmp.name:
                raise ValueError("path is on mount 'C:', start on mount 'D:'")
            return relpath(path, start)

        with mock.patch.dict(os.environ, {"GITHUB_WORKSPACE": self.tmp.name}), \
                mock.patch.object(os.path, "relpath", side_effect=other_drive):
            code, out = self.run_action(**files)
        self.assertEqual((code, out["findings"]), (0, "4"))
        self.assertNotIn("::warning", self.stdout)

    def test_include_exclude_and_glossary(self):
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, "checks"))
            with open(os.path.join(repo, "checks", "shipping_checks.py"), "w", encoding="utf-8") as fh:
                fh.write("def check_free_basket():\n    assert basket_fee(50) == 0\n")
            glossary = os.path.join(self.tmp.name, "glossary.json")
            with open(glossary, "w", encoding="utf-8") as fh:
                json.dump({"basket": "order"}, fh)
            old, new = os.path.join(self.tmp.name, "old.md"), os.path.join(self.tmp.name, "new.md")
            for path, text in ((old, "- Orders from $50 get free shipping.\n"), (new, "- Orders from $35 get free shipping.\n")):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)
            _, out = self.run_action(old=old, new=new, repo=repo)
            self.assertEqual(out["findings"], "0")  # not a test file by its name
            _, out = self.run_action(old=old, new=new, repo=repo, include="checks/*.py", glossary=glossary)
            self.assertEqual(out["findings"], "1")
            _, out = self.run_action(old=old, new=new, repo=repo, include="checks/*.py", exclude="checks/shipping_*")
            self.assertEqual(out["findings"], "0")
            with open(glossary, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            code, _ = self.run_action(old=old, new=new, repo=repo, glossary=glossary)
            self.assertEqual(code, 2)
            self.assertIn("::error::ac-drift: input `glossary`", self.stdout)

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

    def test_issue_without_criteria_section_is_skipped(self):
        event = {"action": "edited", "changes": {"body": {"from": "Crash when total is 500000"}},
                 "issue": {"number": 3, "body": "Crash when total is 300000"}}
        with mock.patch.object(action, "upsert_comment") as post:
            code, out = self.run_action(event, "issues")
        self.assertEqual((code, out["findings"]), (0, "0"))
        post.assert_not_called()

    def test_whole_body_when_section_not_required(self):
        event = {"action": "edited", "changes": {"body": {"from": read("v1.md")}},
                 "issue": {"number": 3, "body": read("v2.md")}}
        with mock.patch.object(action, "upsert_comment") as post:
            _, out = self.run_action(event, "issues", require_section="false")
        self.assertEqual(out["high"], "2")
        post.assert_called_once()

    def test_section_added_in_this_edit(self):
        crit = "## Acceptance criteria\n- Orders from 500,000đ get free shipping.\n"
        event = {"action": "edited", "changes": {"body": {"from": "Draft, numbers 500000 tbd"}},
                 "issue": {"number": 3, "body": "Draft\n\n" + crit}}
        with mock.patch.object(action, "upsert_comment"):
            _, out = self.run_action(event, "issues")
        self.assertEqual(out["findings"], "0")  # everything is new: nothing can be stale

    def test_comment_failure_is_a_warning(self):
        event = {"action": "edited", "changes": {"body": {"from": "## Acceptance criteria\n" + bullets("v1.md")}},
                 "issue": {"number": 7, "body": "## Acceptance criteria\n" + bullets("v2.md")}}
        with mock.patch.object(action, "upsert_comment", side_effect=action.GitHubError("403")) as post:
            code, _ = self.run_action(event, "issues")
        post.assert_called_once()
        self.assertEqual(code, 0)

    def test_drift_from_an_earlier_edit_is_kept(self):
        head = "## Acceptance criteria\n- AC1: Orders from "
        v1, v2, v3 = (head + t for t in ("$50 get free shipping.\n", "$35 get free shipping.\n",
                                         "$35 always get free shipping.\n"))
        self.history = [v1, v2, v3]
        event = {"action": "edited", "changes": {"body": {"from": v2}}, "issue": {"number": 1, "body": v3}}
        with mock.patch.object(action, "upsert_comment") as post:
            self.run_action(event, "issues")
        self.assertIn("50 → 35", post.call_args[0][3])
        self.assertIn("in an earlier edit", post.call_args[0][3])

    def test_unreadable_history_falls_back_to_the_event(self):
        event = {"action": "edited", "changes": {"body": {"from": "## Acceptance criteria\n" + bullets("v1.md")}},
                 "issue": {"number": 7, "body": "## Acceptance criteria\n" + bullets("v2.md")}}
        with mock.patch.object(action, "issue_revisions", side_effect=action.GitHubError("403")), \
                mock.patch.object(action, "upsert_comment"):
            _, out = self.run_action(event, "issues")
        self.assertEqual(out["high"], "2")

    def test_bad_input_is_an_error(self):
        env = {"AC_FAIL_ON": "hihg", "GITHUB_EVENT_NAME": ""}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
            self.assertEqual(action.main(), 2)
        self.assertIn("::error::", out.getvalue())

    def test_reverted_criteria_refresh_an_existing_comment(self):
        v1 = os.path.join(DEMO, "ac", "v1.md")
        with mock.patch.object(action, "upsert_comment") as post:
            self.run_action({"pull_request": {"number": 5}}, "pull_request", old=v1, new=v1, comment="true")
        self.assertEqual(post.call_args[1], {"create": False})

    def write(self, name, text):
        path = os.path.join(self.tmp.name, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def test_include_adds_to_the_detected_tests(self):
        self.write("repo/tests/test_a.py", "def test_shipping_threshold():\n    assert shipping_fee(50) == 0\n")
        self.write("repo/checks/b.py", "def test_shipping_orders():\n    assert shipping_fee(50) == 0\n")
        v1, v2 = os.path.join(DEMO, "ac", "v1.md"), os.path.join(DEMO, "ac", "v2.md")
        _, out = self.run_action(old=v1, new=v2, repo=os.path.join(self.tmp.name, "repo"), include="checks/*.py")
        self.assertEqual(out["findings"], "2")

    def test_a_repo_folder_that_does_not_exist_is_an_error(self):
        v1, v2 = os.path.join(DEMO, "ac", "v1.md"), os.path.join(DEMO, "ac", "v2.md")
        code, _ = self.run_action(old=v1, new=v2, repo=os.path.join(self.tmp.name, "tsets"))
        self.assertEqual(code, 2)
        self.assertIn("::error::ac-drift: input `repo`", self.stdout)

    def test_glossary_values_must_be_words(self):
        glossary = self.write("g.json", '{"order": ["cart"]}')
        v1, v2 = os.path.join(DEMO, "ac", "v1.md"), os.path.join(DEMO, "ac", "v2.md")
        code, _ = self.run_action(old=v1, new=v2, glossary=glossary)
        self.assertEqual(code, 2)
        self.assertIn("::error::ac-drift: input `glossary`", self.stdout)

    @unittest.skipIf(shutil.which("git") is None, "git not installed")
    def test_a_listed_criteria_file_that_is_nowhere(self):
        present = self.write("repo/ac.md", "- Orders from $50 get free shipping.\n")
        folder = os.path.dirname(present)
        for args in (["init", "-q"], ["add", "."], ["-c", "user.email=t@example.com", "-c", "user.name=t",
                                                    "commit", "-qm", "v1"]):
            subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)
        typo = os.path.join(folder, "acc.md")
        code, _ = self.run_action(ac_files=typo, base="HEAD", fail_on="high")
        self.assertEqual(code, 2)
        self.assertIn("::error::ac-drift: input `ac-files`", self.stdout)
        code, _ = self.run_action(ac_files=f"{present} {typo}", base="HEAD")
        self.assertEqual(code, 0)
        self.assertIn("::warning::ac-drift: input `ac-files`", self.stdout)

    def test_outputs_count_tests_not_findings(self):
        self.write("repo/tests/test_a.py",
                   "def test_free_shipping_coupon():\n    assert shipping_fee(50, coupon='OLD') == 0\n")
        old = self.write("old.md", '- Orders from $50 get free shipping.\n- The coupon "OLD" waives the shipping fee.\n')
        new = self.write("new.md", '- Orders from $35 get free shipping.\n- The coupon "NEW" waives the shipping fee.\n')
        _, out = self.run_action(old=old, new=new, repo=os.path.join(self.tmp.name, "repo"))
        self.assertEqual((out["findings"], out["high"]), ("1", "1"))


class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.folder = os.path.join(self.root, "app one")
        os.makedirs(self.folder)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def place(self, path, line=7):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "acme/shop", "GITHUB_SERVER_URL": "https://ghe.example"}):
            return action._linker(self.folder)(path, line)

    def commit(self, origin):
        self.git("init", "-q")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        self.git("remote", "add", "origin", origin)

    def test_link_from_the_top_of_the_repository(self):
        self.commit("https://ghe.example/acme/shop")
        sha = self.git("rev-parse", "HEAD")
        self.assertEqual(self.place("tests/test_a.py"),
                         f"[app one/tests/test\\_a.py:7](https://ghe.example/acme/shop/blob/{sha}/app%20one/tests/test_a.py#L7)")

    def test_plain_path_for_another_repository(self):
        self.commit("https://ghe.example/acme/shop-tests.git")
        self.assertEqual(self.place("tests/test_a.py"), "tests/test_a.py:7")

    def test_plain_path_outside_git(self):
        with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": os.path.dirname(self.root)}):
            self.assertEqual(self.place("tests/test_a.py"), "tests/test_a.py:7")
