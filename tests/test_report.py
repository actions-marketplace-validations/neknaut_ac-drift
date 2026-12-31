import os
import tempfile
import unittest

from ac_drift import analyze, analyze_history
from ac_drift.report import fit, render_markdown, render_text, strip_ansi, to_dict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "shipping")


def demo_result():
    def read(name):
        with open(os.path.join(DEMO, "ac", name), encoding="utf-8") as fh:
            return fh.read()
    return analyze(read("v1.md"), read("v2.md"), DEMO)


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

    def test_colour_only_adds_escape_codes(self):
        res = demo_result()
        plain, coloured = render_text(res), render_text(res, color=True)
        self.assertNotIn("\x1b[", plain)
        self.assertEqual(strip_ansi(coloured), plain)
        self.assertIn("\x1b[1;31mHIGH\x1b[0m", coloured)
        self.assertIn("\x1b[33mMEDIUM\x1b[0m", coloured)
        self.assertIn("\x1b[31m- Orders from $50 get free shipping.\x1b[0m", coloured)
        self.assertIn("\x1b[32m+ Orders from $35 get free shipping.\x1b[0m", coloured)
        self.assertIn("\x1b[32m50 → 35\x1b[0m", coloured)
        for line in coloured.splitlines():  # every line ends with its colours reset
            self.assertEqual(line.count("\x1b[0m"), line.count("\x1b[") - line.count("\x1b[0m"), line)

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

    def test_renumbered_criteria_show_the_new_number(self):
        self.write("def test_coupon():\n    assert fee(coupon='OLD') == 0\n")
        res = analyze('AC1: Orders from $5 ship free.\nAC2: The coupon "OLD" waives the fee.',
                      'AC1: Orders from $5 ship free.\nAC2: Guests can check out.\nAC3: The coupon "NEW" waives the fee.',
                      self.root)
        self.assertEqual([(c.label, c.status, c.was) for c in res.changes],
                         [("AC3", "changed", "AC2"), ("AC2", "added", None)])
        self.assertIn("AC3 (was AC2)  changed", render_text(res))
        self.assertIn("### AC3 (was AC2) · changed", render_markdown(res))
        self.assertEqual((to_dict(res)["criteria"][0]["id"], to_dict(res)["criteria"][0]["was"]), ("AC3", "AC2"))

    def test_a_test_flagged_for_two_criteria_is_one_test(self):
        self.write("def test_free_shipping_coupon():\n    assert shipping_fee(50, coupon='OLD') == 0\n")
        res = analyze('- Orders from $50 get free shipping.\n- The coupon "OLD" waives the shipping fee.',
                      '- Orders from $35 get free shipping.\n- The coupon "NEW" waives the shipping fee.', self.root)
        self.assertEqual(len(res.findings()), 2)
        self.assertIn("1 test to review (1 high)", render_text(res))

    def test_markdown_paths_are_not_formatting(self):
        os.makedirs(os.path.join(self.root, "__tests__"))
        with open(os.path.join(self.root, "__tests__", "fee.js"), "w", encoding="utf-8") as fh:
            fh.write("it('ships free', () => expect(fee(50)).toBe(0))\n")
        md = render_markdown(analyze("- Orders from $50 get free shipping.",
                                     "- Orders from $35 get free shipping.", self.root))
        self.assertIn("\\_\\_tests\\_\\_/fee.js:1", md)


if __name__ == "__main__":
    unittest.main()


class IgnoredCountTests(unittest.TestCase):
    def test_summary_counts_ignored_tests(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "tests"))
            with open(os.path.join(root, "tests", "test_shipping.py"), "w", encoding="utf-8") as fh:
                fh.write("def test_legacy():  # ac-drift: ignore\n    assert legacy_fee(50) == 0\n\n"
                         "def test_other():\n    assert other() == 1\n")
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", root)
        self.assertIn("scanned 1 file, 2 tests (1 ignored)", render_text(res, color=False))
        self.assertEqual(to_dict(res)["summary"]["ignored_tests"], 1)


class NothingScannedTests(unittest.TestCase):
    def test_warns_instead_of_reassuring(self):
        with tempfile.TemporaryDirectory() as root:
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", root)
        text = render_text(res)
        self.assertIn("warning: no test files were found", text)
        self.assertNotIn("no test seems to assert", text)
        self.assertIn("[!WARNING]", render_markdown(res))
