import os
import tempfile
import unittest

from ac_drift import analyze, analyze_history
from ac_drift.report import fit, render_markdown


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def write(self, text):
        with open(os.path.join(self.root, "test_a.py"), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_criteria_cannot_ping_people_or_inject_html(self):
        md = render_markdown(analyze("- Ask @acme/team <img> 5", "- Ask @acme/team <img> 6", self.root))
        self.assertNotIn("@acme", md)
        self.assertNotIn("<img>", md)

    def test_fit(self):
        self.assertEqual(fit("short", 100), "short")
        cut = fit("line\n" * 1000, 500)
        self.assertLessEqual(len(cut), 500)
        self.assertIn("shortened", cut)

    def test_history_does_not_repeat_findings(self):
        self.write("def test_order_free_shipping():\n    assert order_shipping(500_000) == 0\n")
        old = "- Order free shipping from 500,000."
        res = analyze_history([old, "- Order has free shipping from 500,000."],
                              "- Order free shipping from 300,000.", self.root)
        self.assertEqual(len(res.findings()), 1)
        self.assertFalse(res.changes[0].earlier)

    def test_history_without_stale_tests_is_silent(self):
        self.write("def test_other():\n    assert other() == 1\n")
        res = analyze_history(["- Order free shipping from 300,000.", "- Order free shipping from 500,000."],
                              "- Order free shipping from 200,000.", self.root)
        self.assertEqual([c.earlier for c in res.changes], [False])
        self.assertEqual(res.changes[0].untested, ["200,000"])


if __name__ == "__main__":
    unittest.main()
