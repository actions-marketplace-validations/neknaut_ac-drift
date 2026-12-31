import contextlib
import io
import json
import os
import tempfile
import unittest

from ac_drift.cli import main
from ac_drift.coverage import cover

SPEC = """# Checkout

## Acceptance criteria
- AC1: Orders from $35 get free shipping.
- AC2: Passwords need at least 8 characters.
- AC3: Guest users cannot check out without an account.
- AC4: Free shipping is capped at 3 orders per day per user.
- AC5: Refunds are sent to the original card.
"""

TESTS = """def test_free_shipping_at_threshold():
    assert shipping_fee(50) == 0


def test_password_min_length():
    assert not valid_password("x" * 7)
    assert valid_password("x" * 8)


def test_guest_checkout_refused():
    assert checkout(user=None).status == 403


# AC5
def test_money_goes_back():
    assert refund(order).card == order.card


def test_page_size():
    assert len(page(items, 3)) == 3
"""

JS = """describe('AC1: shipping', () => {
  it('is free at the threshold', () => {
    expect(fee(35)).toBe(0)
  })
})
describe('guest checkout account', () => {
  it('is refused', () => {
    expect(checkout(null).status).toBe(403)
  })
})
"""


class CoverageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        self.spec = self.write("docs/checkout.md", SPEC)
        self.write("tests/test_checkout.py", TESTS)

    def write(self, name, text):
        path = os.path.join(self.repo, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def report(self):
        with open(self.spec, encoding="utf-8") as fh:
            items = cover(fh.read(), self.repo).items
        return {i.criterion.id: (i.status, [(e.test, e.by) for e in i.tests], i.missing) for i in items}

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(list(args))
        return code, out.getvalue()

    def test_each_criterion_is_judged_by_its_values_its_words_or_its_id(self):
        got = self.report()
        self.assertEqual(got["AC1"], ("values-not-tested", [("test_free_shipping_at_threshold", "words")], ["35"]))
        self.assertEqual(got["AC2"], ("tested", [("test_password_min_length", "value")], []))
        self.assertEqual(got["AC3"], ("tested", [("test_guest_checkout_refused", "words")], []))
        self.assertEqual(got["AC4"][0], "no-test")  # a 3 in an unrelated test is not the daily cap
        self.assertEqual(got["AC5"], ("tested", [("test_money_goes_back", "id")], []))

    def test_titles_of_enclosing_blocks_count(self):
        self.write("tests/checkout.test.js", JS)
        got = self.report()
        self.assertEqual(got["AC1"][0], "tested")
        self.assertIn(("is free at the threshold", "id"), got["AC1"][1])
        self.assertIn(("is refused", "words"), got["AC3"][1])

    def test_a_spec_template_is_not_all_criteria(self):
        spec = ("# Feature: Checkout\n\n**Status**: Draft\n\n### User Story 1 - Free shipping (Priority: P1)\n\n"
                "Buyers see the fee before they pay.\n\n1. **Given** a cart of $50, **Then** shipping is free\n\n"
                "### Key Entities\n\n- **Cart**: holds 20 items at most\n\n## Requirements\n\n"
                "- **FR-001**: System MUST show the fee\n")
        self.assertEqual([i.criterion.line for i in cover(spec, self.repo).items], [9, 17])
        plain = "Orders from $50 ship free.\n"
        self.assertEqual([i.criterion.text for i in cover(plain, self.repo).items], ["Orders from $50 ship free."])

    def test_boundaries_are_named_as_such(self):
        spec = "## Acceptance criteria\n- Orders from $50 get free shipping.\n"
        self.write("tests/test_checkout.py", "def test_shipping_fee_below():\n    assert shipping_fee(49) == 5\n")
        item = cover(spec, self.repo).items[0]
        self.assertEqual([(e.by, e.found) for e in item.tests], [("boundary", "50")])
        self.assertEqual(item.missing, ["50"])

    def test_report_formats_and_exit_codes(self):
        code, out = self.run_main("--coverage", self.spec, "--repo", self.repo)
        self.assertEqual(code, 0)
        self.assertIn("5 criteria in " + self.spec + " · 3 tested, 1 with untested values, 1 without a test", out)
        self.assertIn("test_password_min_length", out)
        self.assertEqual(self.run_main("--coverage", self.spec, "--repo", self.repo, "--fail-uncovered")[0], 1)

        code, out = self.run_main("--coverage", self.spec, "--repo", self.repo, "--format", "json")
        data = json.loads(out)
        self.assertEqual(data["summary"], {"criteria": 5, "tested": 3, "values_not_tested": 1, "no_test": 1,
                                           "files": 1, "tests": 5})
        self.assertEqual(data["criteria"][1]["tests"][0]["line"], 5)

        md = self.run_main("--coverage", self.spec, "--repo", self.repo, "--format", "md")[1]
        self.assertIn("| AC4 |", md)

    def test_wrong_combinations_are_refused(self):
        for args in (["--coverage", self.spec, self.spec], ["--coverage", self.spec, "--fail-on", "high"],
                     [self.spec, self.spec, "--fail-uncovered"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    main(args + ["--repo", self.repo])
                self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
