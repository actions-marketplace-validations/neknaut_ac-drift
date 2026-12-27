import os
import tempfile
import unittest

from ac_drift import analyze

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "shipping")


def read(name):
    with open(os.path.join(DEMO, "ac", name), encoding="utf-8") as fh:
        return fh.read()


def summary(result):
    return {
        (c.label, f.test): (f.confidence, [h.suggest for h in f.hits if h.suggest])
        for c in result.changes for f in c.findings
    }


EXPECTED = {
    ("AC1", "test_free_shipping_at_threshold"): ("high", ["500_000 → 300_000"]),
    ("AC1", "test_fee_just_below_threshold"): ("medium", ["499_999 → 299_999"]),
    ("AC3", "test_guest_checkout_allowed"): ("medium", []),
    ("AC4", "test_coupon_waives_fee"): ("high", ['"FREESHIP" → "SHIPFREE"']),
}


class DemoTests(unittest.TestCase):
    def test_english_demo(self):
        res = analyze(read("v1.md"), read("v2.md"), DEMO)
        self.assertEqual(summary(res), EXPECTED)
        self.assertEqual(res.unchanged, 1)
        by_id = {c.label: c for c in res.changes}
        self.assertEqual(by_id["AC1"].untested, ["300,000"])
        self.assertEqual(by_id["AC5"].status, "added")

    def test_vietnamese_ac_against_english_tests(self):
        res = analyze(read("v1.vi.md"), read("v2.vi.md"), DEMO)
        self.assertEqual(summary(res), EXPECTED)

    def test_no_change_means_no_scan(self):
        res = analyze(read("v1.md"), read("v1.md"), DEMO)
        self.assertEqual((res.changes, res.files), ([], 0))


def run_on(files, old, new, **kw):
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in files.items():
            path = os.path.join(tmp, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
        return analyze(old, new, tmp, **kw)


class ScenarioTests(unittest.TestCase):
    def test_percent_written_as_fraction_in_code(self):
        res = run_on(
            {"discount.test.js": "test('vip discount', () => {\n  expect(discountRate('vip')).toBe(0.3);\n});\n"},
            "- VIP members get a 30% discount.", "- VIP members get a 25% discount.",
        )
        f = res.changes[0].findings[0]
        self.assertEqual((f.test, f.confidence, f.hits[0].suggest), ("vip discount", "high", "0.3 → 0.25"))

    def test_minutes_written_as_seconds(self):
        res = run_on(
            {"session_test.go": "func TestSessionTimeout(t *testing.T) {\n\tif SessionTimeout() != 1800 {\n\t\tt.Fatal()\n\t}\n}\n"},
            "- The session times out after 30 minutes.", "- The session times out after 15 minutes.",
        )
        f = res.changes[0].findings[0]
        self.assertEqual((f.test, f.hits[0].suggest), ("TestSessionTimeout", "1800 → 900"))

    def test_number_inside_expected_message(self):
        res = run_on(
            {"test_msg.py": "def test_banner():\n    assert banner() == 'Miễn phí vận chuyển từ 500.000đ'\n"},
            "- Banner: free shipping from 500,000đ", "- Banner: free shipping from 300,000đ",
        )
        f = res.changes[0].findings[0]
        self.assertEqual((f.confidence, f.hits[0].suggest), ("high", "500.000 → 300.000"))

    def test_unrelated_small_numbers_are_hidden(self):
        res = run_on(
            {"test_x.py": "def test_pagination():\n    assert len(page(1)) == 3\n"},
            "- Users can save 3 addresses.", "- Users can save 5 addresses.",
        )
        self.assertEqual(res.changes[0].findings, [])

    def test_removed_criterion_flags_its_tests(self):
        res = run_on(
            {"test_c.py": "def test_coupon():\n    assert apply('WELCOME10') == 10\n\n"
                          "def test_fee():\n    assert fee(1) == 30000\n"},
            "- Code \"WELCOME10\" gives 10% off.\n- Fee is 30,000.", "- Fee is 30,000.",
        )
        ch = res.changes[0]
        self.assertEqual(ch.status, "removed")
        self.assertEqual([f.test for f in ch.findings], ["test_coupon"])

    def test_gherkin_feature_files_are_scanned(self):
        res = run_on(
            {"features/ship.feature": "Feature: ship\n\nScenario: free shipping\n  Given a cart of 500.000đ\n  Then shipping is free\n"},
            "- Free shipping from 500,000đ", "- Free shipping from 300,000đ",
        )
        self.assertEqual([f.test for f in res.changes[0].findings], ["free shipping"])


class ContextTests(unittest.TestCase):
    def test_matching_number_without_shared_words_stays_low(self):
        files = {"test_chess.py": "def test_clock():\n    assert parse_clock('90+30') == (5400, 30)\n"}
        old, new = "- Sessions expire after 30 minutes.", "- Sessions expire after 15 minutes."
        self.assertEqual(run_on(files, old, new).changes[0].findings, [])
        low = run_on(files, old, new, min_confidence="low").changes[0].findings
        self.assertEqual([f.confidence for f in low], ["low"])

    def test_scaled_number_in_string_keeps_its_style(self):
        res = run_on(
            {"test_banner.py": "def test_free_shipping_banner():\n    assert banner() == 'Free shipping over 500k'\n"},
            "- Free shipping over 500,000đ", "- Free shipping over 300,000đ",
        )
        self.assertEqual(res.changes[0].findings[0].hits[0].suggest, "500k → 300k")


def one_test(name, body, old, new, **kw):
    """Findings for a single Python test as [(confidence, suggestion of the first hit)]."""
    res = run_on({"test_a.py": f"def {name}():\n    {body}\n"}, old, new, **kw)
    return [(f.confidence, f.hits[0].suggest) for c in res.changes for f in c.findings]


class ChangeKindTests(unittest.TestCase):
    def test_unit_change(self):
        body = "assert session_timeout() == 1800"
        for new, want in (("30 seconds", "1800 → 30"), ("1 hour", "1800 → 3600")):
            found = one_test("test_session_timeout", body, "- Session expires after 30 minutes.",
                             f"- Session expires after {new}.")
            self.assertEqual(found, [("medium", want)])
        self.assertEqual(one_test("test_session_timeout", body, "- Session expires after 30 minutes.",
                                  "- Session expires after 0.5 hours."), [])

    def test_negation(self):
        self.assertEqual(one_test("test_guest_checkout", "assert can_checkout('guest')",
                                  "- Guest can checkout.", "- Guest cannot checkout."), [("medium", None)])

    def test_comparison(self):
        self.assertEqual(one_test("test_minimum_customer_age", "assert allowed(customer(age=18))",
                                  "- Customer age is at least 18.", "- Customer age is over 18."), [("medium", None)])

    def test_added_condition_is_a_low_hint(self):
        old, new = "- Order shipping is free.", "- Order shipping is free for VIP members."
        body = "assert order_shipping() == 0"
        self.assertEqual(one_test("test_order_shipping", body, old, new), [])
        self.assertEqual(one_test("test_order_shipping", body, old, new, min_confidence="low"), [("low", None)])

    def test_swapped_values(self):
        self.assertEqual([c for c, _ in one_test("test_password_length", "assert password_length_limits() == (10, 30)",
                                                 "- Password length minimum 10 and maximum 30.",
                                                 "- Password length minimum 30 and maximum 10.")], ["medium"])

    def test_updated_test_is_not_flagged(self):
        old, new = "- Customer minimum age is 18.", "- Customer minimum age is 19."
        for body in ("assert allowed_age(19)", "assert allowed_age(19) and not allowed_age(18)"):
            self.assertEqual(one_test("test_customer_minimum_age", body, old, new), [])
        self.assertEqual(one_test("test_customer_minimum_age", "assert allowed_age(18)", old, new), [("high", "18 → 19")])

    def test_all_values_on_a_line_are_reported(self):
        found = one_test("test_order_shipping_fee", "assert fee(500_000) == (0, 30_000)",
                         "- Order shipping is free from 500,000, else fee 30,000.",
                         "- Order shipping is free from 300,000, else fee 20,000.")
        self.assertEqual(found, [("high", "500_000 → 300_000, 30_000 → 20_000")])

    def test_strings_match_whole_words_and_case(self):
        self.assertEqual(one_test("test_order_status", "assert order_status() == 'token'",
                                  '- Order status shows "OK".', '- Order status shows "DONE".'), [])
        old, new = '- Login error is "Invalid Password".', '- Login error is "Invalid password".'
        self.assertEqual(len(one_test("test_login_error", "assert error() == 'Invalid Password'", old, new)), 1)
        self.assertEqual(one_test("test_login_error", "assert error() == 'Invalid password'", old, new), [])

    def test_new_text_that_contains_the_old_one(self):
        self.assertEqual(one_test("test_login_error", "assert login_error() == 'Wrong password, try again'",
                                  '- Login error is "Wrong password".', '- Login error is "Wrong password, try again".'), [])
