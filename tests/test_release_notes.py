import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("release_notes", os.path.join(ROOT, "scripts", "release_notes.py"))
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

CHANGELOG = """# Changelog

## [Unreleased]

## [0.2.0] - 2027-01-05

### Added

- Issues.

## [0.1.0] - 2026-12-27

### Added

- First.

[Unreleased]: https://example.com/compare/v0.2.0...HEAD
[0.2.0]: https://example.com/v0.2.0
"""


class ReleaseNotesTests(unittest.TestCase):
    def test_picks_one_section(self):
        self.assertEqual(release_notes.notes("0.2.0", CHANGELOG), "### Added\n\n- Issues.")
        self.assertEqual(release_notes.notes("0.1.0", CHANGELOG), "### Added\n\n- First.")

    def test_missing_version(self):
        self.assertEqual(release_notes.notes("9.9.9", CHANGELOG), "")
