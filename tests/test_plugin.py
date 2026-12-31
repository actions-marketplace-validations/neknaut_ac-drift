import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from ac_drift import __version__

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "skills", "ac-drift", "scripts", "ac-drift")


def read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as fh:
        return fh.read()


class PluginTests(unittest.TestCase):
    def test_the_plugin_and_the_extension_have_the_package_version(self):
        self.assertEqual(json.loads(read(".claude-plugin", "plugin.json"))["version"], __version__)
        self.assertIn(f'  version: "{__version__}"\n', read("integrations", "spec-kit", "extension.yml"))

    @unittest.skipIf(shutil.which("sh") is None, "no POSIX shell")
    def test_the_launcher_runs_the_bundled_copy_from_any_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", "")}
            out = subprocess.run(["sh", LAUNCHER, "--version"], cwd=tmp, env=env, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), f"ac-drift {__version__}")

    def test_the_launcher_keeps_unix_line_endings(self):
        with open(LAUNCHER, "rb") as fh:
            self.assertNotIn(b"\r\n", fh.read())
