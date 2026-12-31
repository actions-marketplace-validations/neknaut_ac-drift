import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock

from ac_drift import cli
from ac_drift.cli import main

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "shipping")
V1 = os.path.join(DEMO, "ac", "v1.md")
V2 = os.path.join(DEMO, "ac", "v2.md")


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(list(args))
    return code, out.getvalue()


class CliTests(unittest.TestCase):
    def test_text_and_exit_codes(self):
        code, out = run(V1, V2, "--repo", DEMO)
        self.assertEqual(code, 0)
        self.assertIn("test_free_shipping_at_threshold", out)
        self.assertEqual(run(V1, V2, "--repo", DEMO, "--fail-on", "high")[0], 1)
        self.assertEqual(run(V1, V1, "--repo", DEMO, "--fail-on", "low")[0], 0)

    def test_json(self):
        _, out = run(V1, V2, "--repo", DEMO, "-f", "json")
        data = json.loads(out)
        self.assertEqual(data["summary"]["high"], 2)
        self.assertEqual(data["criteria"][0]["findings"][0]["hits"][0]["suggest"], "50 → 35")

    def test_min_confidence_filter(self):
        _, out = run(V1, V2, "--repo", DEMO, "--min-confidence", "high", "-f", "json")
        self.assertEqual(json.loads(out)["summary"]["findings"], 2)

    def test_criteria_from_standard_input(self):
        with open(V1, "rb") as fh:
            stdin = io.TextIOWrapper(io.BytesIO(fh.read()), encoding="utf-8")
        with unittest.mock.patch("sys.stdin", stdin):
            code, out = run("-", V2, "--repo", DEMO)
        self.assertEqual(code, 0)
        self.assertIn("test_free_shipping_at_threshold", out)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as cm:
            main(["-", "-", "--repo", DEMO])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("standard input", err.getvalue())

    def test_color(self):
        self.assertIn("\x1b[", run(V1, V2, "--repo", DEMO, "--color", "always")[1])
        self.assertNotIn("\x1b[", run(V1, V2, "--repo", DEMO, "--color", "never")[1])
        self.assertNotIn("\x1b[", run(V1, V2, "--repo", DEMO)[1])  # auto, and the output is not a terminal
        self.assertNotIn("\x1b[", run(V1, V2, "--repo", DEMO, "--color", "always", "-f", "md")[1])
        self.assertNotIn("\x1b[", run(V1, V2, "--repo", DEMO, "--color", "always", "-f", "json")[1])

    def test_color_auto_follows_the_terminal_and_environment(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        cases = [({}, Tty(), True), ({}, io.StringIO(), False), ({"NO_COLOR": "1"}, Tty(), False),
                 ({"TERM": "dumb"}, Tty(), False), ({"FORCE_COLOR": "1"}, io.StringIO(), True),
                 ({"NO_COLOR": ""}, Tty(), True)]
        for env, stream, want in cases:
            with unittest.mock.patch.dict(os.environ, env, clear=False), \
                    unittest.mock.patch.object(cli.sys, "platform", "linux"):
                for name in ("NO_COLOR", "FORCE_COLOR", "TERM"):
                    if name not in env:
                        os.environ.pop(name, None)
                self.assertEqual(cli.use_color("auto", stream), want, env)
        self.assertTrue(cli.use_color("always", io.StringIO()))
        with unittest.mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
            self.assertTrue(cli.use_color("always", io.StringIO()))  # the flag wins over NO_COLOR
        self.assertFalse(cli.use_color("never", Tty()))

    def test_input_errors_exit_2(self):
        for args in ([V1, "missing.md"], ["--ac", "no/such/file.md"], [V1, V2, "--glossary", "missing.json"],
                     [V1, V2, "--section", "No such heading"]):
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as cm:
                main(args)
            self.assertEqual(cm.exception.code, 2, args)
            self.assertIn("ac-drift:", err.getvalue())

    def test_encodings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ac.md")
            for data, want in (("- phí 5\r\n".encode("utf-16"), "- phí 5\n"), (b"\xef\xbb\xbf- a", "- a")):
                with open(path, "wb") as fh:
                    fh.write(data)
                self.assertEqual(cli._read(path), want)
            with open(path, "wb") as fh:
                fh.write(b"- caf\xe9")
            with self.assertRaises(cli.InputError):
                cli._read(path)

    def test_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            main([V1])
        self.assertEqual(cm.exception.code, 2)

    @unittest.skipIf(shutil.which("git") is None, "git not installed")
    def test_shallow_clone_fetches_the_old_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)  # the long name on Windows, not RUNNER~1
            origin = os.path.join(tmp, "origin")

            def git(*a, cwd=origin):
                out = subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
                self.assertEqual(out.returncode, 0, f"git {' '.join(a)}: {out.stderr}")
                return out.stdout.strip()

            os.makedirs(origin)
            git("init", "-q")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            shutil.copytree(os.path.join(DEMO, "tests"), os.path.join(origin, "tests"))
            shutil.copy(V1, os.path.join(origin, "story.md"))
            git("add", ".")
            git("commit", "-qm", "v1")
            base = git("rev-parse", "HEAD")
            shutil.copy(V2, os.path.join(origin, "story.md"))
            git("commit", "-qam", "v2")
            for n, ref in enumerate(("HEAD~1", base)):
                clone = os.path.join(tmp, f"clone{n}")  # git's read-only files make rmtree fail on Windows
                # --no-local: a path clone that honours --depth, as a remote one does
                git("clone", "-q", "--no-local", "--depth", "1", origin, clone, cwd=tmp)
                self.assertEqual(git("rev-parse", "--is-shallow-repository", cwd=clone), "true")
                code, out = run("--ac", os.path.join(clone, "story.md"), "--base", ref, "--repo", clone, "-f", "json")
                self.assertEqual(json.loads(out)["summary"]["high"], 2, ref)
            with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as cm:
                main(["--ac", os.path.join(clone, "story.md"), "--base", "0" * 40, "--repo", clone])
            self.assertEqual(cm.exception.code, 2)
            self.assertIn("shallow clone", err.getvalue())

    @unittest.skipIf(shutil.which("git") is None, "git not installed")
    def test_git_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*a):
                subprocess.run(["git", *a], cwd=tmp, check=True, capture_output=True)

            git("init", "-q")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            shutil.copytree(os.path.join(DEMO, "tests"), os.path.join(tmp, "tests"))
            ac = os.path.join(tmp, "story.md")
            shutil.copy(V1, ac)
            git("add", ".")
            git("commit", "-qm", "v1")
            shutil.copy(V2, ac)
            code, out = run("--ac", ac, "--base", "HEAD", "--repo", tmp, "-f", "json")
            self.assertEqual(json.loads(out)["summary"]["high"], 2)
            # a brand-new AC file has no old version: everything is "added"
            new_ac = os.path.join(tmp, "new.md")
            shutil.copy(V2, new_ac)
            _, out = run("--ac", new_ac, "--repo", tmp, "-f", "json")
            self.assertEqual({c["status"] for c in json.loads(out)["criteria"]}, {"added"})

    def test_glossary_values_must_be_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "g.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"order": ["cart"]}')
            with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()) as err:
                run(V1, V2, "--repo", DEMO, "--glossary", path)
            self.assertEqual(stop.exception.code, 2)
            self.assertIn("--glossary must be", err.getvalue())

    @unittest.skipIf(shutil.which("git") is None, "git not installed")
    def test_criteria_files_in_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            def git(*a):
                subprocess.run(["git", *a], cwd=tmp, check=True, capture_output=True)

            git("init", "-q")
            git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "empty", "--allow-empty")
            story = os.path.join(tmp, "story.md")
            with open(story, "w", encoding="utf-8") as fh:
                fh.write("## Acceptance criteria\n- AC1: Orders from $35 get free shipping.\n\n"
                         "## Notes\nLive in 7 shops.\n")
            # A file that is new since --base: only its criteria, not the rest of the story.
            _, out = run("--ac", story, "--repo", tmp, "--format", "json")
            self.assertEqual([c["id"] for c in json.loads(out)["criteria"]], ["AC1"])
            # A file that is in neither version is a typo, not "nothing changed".
            with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()) as err:
                run("--ac", os.path.join(tmp, "stroy.md"), "--head", "HEAD", "--repo", tmp)
            self.assertEqual(stop.exception.code, 2)
            self.assertIn("neither", err.getvalue())
            # A folder that is gone from the checkout does not hide what git has in it.
            os.makedirs(os.path.join(tmp, "docs"))
            moved = os.path.join(tmp, "docs", "story.md")
            shutil.copy(story, moved)
            git("add", ".")
            git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "docs")
            shutil.rmtree(os.path.join(tmp, "docs"))
            _, out = run("--ac", moved, "--head", "HEAD", "--repo", tmp, "--format", "json")
            self.assertEqual(json.loads(out)["criteria"], [])

    def test_a_change_in_a_later_criteria_section_is_found(self):
        story = ("# Checkout\n## Story 1\n### Acceptance criteria\n- Orders from $50 get free shipping.\n"
                 "## Story 2\n### Acceptance criteria\n- Orders from ${} get a gift.\n")
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, value in (("old.md", "80"), ("new.md", "90")):
                paths.append(os.path.join(tmp, name))
                with open(paths[-1], "w", encoding="utf-8") as fh:
                    fh.write(story.format(value))
            _, out = run(*paths, "--repo", DEMO, "--format", "json")
        changed = [(c["status"], c["new_line"]) for c in json.loads(out)["criteria"]]
        self.assertEqual(changed, [("changed", 7)])
