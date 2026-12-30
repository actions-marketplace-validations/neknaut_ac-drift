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
