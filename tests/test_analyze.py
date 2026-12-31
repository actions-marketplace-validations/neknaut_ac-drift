import os
import tempfile
import unittest

from ac_drift import analyze, analyze_history
from ac_drift.report import fit, render_json, render_markdown, render_text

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
    ("AC1", "test_free_shipping_at_threshold"): ("high", ["50 → 35"]),
    ("AC1", "test_fee_just_below_threshold"): ("medium", ["49 → 34"]),
    ("AC3", "test_guest_checkout_allowed"): ("medium", []),
    ("AC4", "test_coupon_waives_fee"): ("high", ['"FREESHIP" → "SHIPFREE"']),
}


class DemoTests(unittest.TestCase):
    def test_english_demo(self):
        res = analyze(read("v1.md"), read("v2.md"), DEMO)
        self.assertEqual(summary(res), EXPECTED)
        self.assertEqual(res.unchanged, 1)
        by_id = {c.label: c for c in res.changes}
        self.assertEqual(by_id["AC1"].untested, ["35"])
        self.assertEqual(by_id["AC5"].status, "added")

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


class FloodTests(unittest.TestCase):
    """A value that many tests use, such as exit code 0, identifies no test by itself."""

    OLD = "- When help is shown because no_args_is_help is enabled, the command exits with code 0."
    NEW = "- When help is shown because no_args_is_help is enabled, the command exits with code 2."
    UNRELATED = "def test_run_{}(runner):\n    result = runner.invoke(command, [])\n    assert result.exit_code == 0\n"
    STALE = ("def test_bare_call(runner):\n    cmd = Command(no_args_is_help=True)\n"
             "    result = runner.invoke(cmd)\n    assert result.exit_code == 0\n")

    def run_with(self, unrelated, extra, earlier=(), **kw):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "tests"))
            with open(os.path.join(tmp, "tests", "test_cli.py"), "w", encoding="utf-8") as fh:
                fh.write("\n\n".join([self.UNRELATED.format(i) for i in range(unrelated)] + [extra]))
            return analyze_history([self.OLD, *earlier], self.NEW, tmp, **kw)

    def names(self, result, tied=None):
        return [f.test for c in result.changes for f in c.findings if tied is None or f.tied is tied]

    def test_a_flood_puts_tied_tests_first_and_hides_none(self):
        result = self.run_with(40, self.STALE)
        self.assertEqual((len(self.names(result)), self.names(result, tied=True)), (41, ["test_bare_call"]))
        self.assertEqual(self.names(result)[0], "test_bare_call")
        self.assertEqual(result.count("low"), 0)  # not tied is not the same as weak

    def test_the_rest_of_a_flood_is_listed_briefly(self):
        result = self.run_with(40, self.STALE)
        text, markdown = render_text(result), render_markdown(result)
        head = "40 more tests use these values, with nothing else tying them to this rule"
        for report in (text, markdown):
            self.assertIn(head, report)
            self.assertEqual(report.count("assert result.exit_code == 0"), 1)  # only the tied one in full
        self.assertIn("test_cli.py:3, 8, 13,", text)  # the lines with the value
        self.assertIn(f"<summary>{head}</summary>", markdown)
        self.assertEqual(render_json(result).count('"tied": false'), 40)
        cut = fit(markdown, len(markdown) - 200)
        self.assertEqual((cut.count("<details>"), cut.count("</details>")), (1, 1))
        self.assertIn("Report shortened", cut.split("</details>")[1])

    def test_nothing_is_marked_when_the_reports_are_few_or_none_is_tied(self):
        self.assertEqual(len(self.names(self.run_with(5, self.STALE), tied=True)), 6)
        untied = self.run_with(40, "def test_nothing():\n    pass\n")
        self.assertEqual(len(self.names(untied, tied=True)), 40)

    def test_an_older_version_does_not_report_the_same_tests_twice(self):
        result = self.run_with(40, self.STALE, earlier=["- The command exits with code 0."])
        self.assertEqual((len(result.changes), len(self.names(result))), (1, 41))

    def test_the_value_and_the_words_that_name_it_tie_nothing(self):
        old, new = "- The export endpoint returns status 200.", "- The export endpoint returns status 204."
        pages = "".join(f'def test_page_{i}(client):\n    assert client.get("/export/{i}") == 200\n\n\n'
                        for i in range(30))
        health = 'def test_health(client):\n    assert client.get("/export").status == 200\n\n\n'
        stale = 'def test_export_endpoint(client):\n    assert client.get("/export") == 200\n'
        result = run_on({"tests/test_web.py": pages + health + stale}, old, new)
        self.assertEqual((len(self.names(result)), self.names(result, tied=True)), (32, ["test_export_endpoint"]))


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

    def test_dollars_kept_in_cents(self):
        res = run_on(
            {"test_shipping.py": "def test_free_shipping():\n    assert shipping_fee(5000) == 0\n"},
            "- Orders over $50 get free shipping.", "- Orders over $35 get free shipping.",
        )
        f = res.changes[0].findings[0]
        self.assertEqual((f.confidence, f.hits[0].suggest), ("high", "5000 → 3500"))

    def test_price_keeps_its_cents(self):
        res = run_on(
            {"test_shipping.py": "def test_free_shipping():\n    assert shipping_fee(Decimal('50.00')) == 0\n"},
            "- Orders over $50 get free shipping.", "- Orders over $35 get free shipping.",
        )
        self.assertEqual(res.changes[0].findings[0].hits[0].suggest, "50.00 → 35.00")

    def test_spelled_out_time(self):
        res = run_on(
            {"test_session.py": "def test_session_expiry():\n    assert SESSION_TTL == timedelta(days=14)\n"},
            "- Sessions expire after two weeks.", "- Sessions expire after one week.",
        )
        f = res.changes[0].findings[0]
        self.assertEqual(f.hits[0].suggest, "14 → 7")
        self.assertEqual(res.changes[0].removed_words, [])

    def test_unrelated_small_numbers_are_hidden(self):
        res = run_on(
            {"test_x.py": "def test_pagination():\n    assert len(page(1)) == 3\n"},
            "- Users can save 3 addresses.", "- Users can save 5 addresses.",
        )
        self.assertEqual(res.changes[0].findings, [])

    def test_table_driven_go_test(self):
        go = ("func TestShippingFee(t *testing.T) {\n\tcases := []struct{ total, want int }{\n"
              "\t\t{50, 0},\n\t\t{20, 5},\n\t}\n\tfor _, c := range cases {\n"
              "\t\tif got := ShippingFee(c.total); got != c.want {\n\t\t\tt.Errorf(\"fee(%d) = %d\", c.total, got)\n"
              "\t\t}\n\t}\n}\n")
        res = run_on({"shipping_test.go": go}, "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.")
        self.assertEqual([(f.test, f.confidence) for f in res.findings()], [("TestShippingFee", "medium")])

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

    def test_rust_typed_literals_are_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "tests"))
            with open(os.path.join(tmp, "tests", "fee.rs"), "w", encoding="utf-8") as fh:
                fh.write("#[test]\nfn free_shipping_orders() {\n    assert_eq!(shipping_fee(50u32), 0);\n}\n"
                         "#[test]\nfn free_shipping_rows() {\n    for (total, fee) in [\n        (49u32, 5u32),\n"
                         "    ] {\n        check(total, fee);\n    }\n}\n"
                         "#[test]\nfn rider_age() {\n    ship(Order { free: true, age: 50u32 });\n}\n")
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", tmp)
        self.assertEqual(summary(res), {
            ("line 1", "free_shipping_orders"): ("high", ["50 → 35"]),
            ("line 1", "free_shipping_rows"): ("medium", ["49 → 34"]),
        })

    def test_junit_csv_rows_with_their_own_delimiter(self):
        java = ('@ParameterizedTest\n@CsvSource(value = {"49,5;5", "50,0;0"}, delimiter = \';\')\n'
                'void freeShippingOrders(String total, int fee) {\n    assertEquals(fee, shippingFee(total));\n}\n')
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "ShippingTest.java"), "w", encoding="utf-8") as fh:
                fh.write(java)
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", tmp)
        self.assertEqual(summary(res), {("line 1", "freeShippingOrders"): ("high", ["50,0 → 35,0"])})

    def test_junit_csv_rows_without_spaces(self):
        java = ('@ParameterizedTest\n@CsvSource({\n    "49,5",\n    "50,0",\n})\n'
                'void freeShippingOrders(int total, int fee) {\n    assertEquals(fee, shippingFee(total));\n}\n')
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "ShippingTest.java"), "w", encoding="utf-8") as fh:
                fh.write(java)
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", tmp)
        self.assertEqual(summary(res), {("line 1", "freeShippingOrders"): ("high", ["49 → 34", "50 → 35"])})

    def test_an_included_rust_file_without_a_test_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "checks"))
            with open(os.path.join(tmp, "checks", "fee.rs"), "w", encoding="utf-8") as fh:
                fh.write("#[test]\nfn free_shipping_orders() {\n    assert_eq!(shipping_fee(50), 0);\n}\n")
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", tmp,
                          include=["checks/*.rs"])
        self.assertEqual([f.test for f in res.findings()], ["free_shipping_orders"])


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

    def test_added_condition(self):
        old, new = "- Order shipping is free.", "- Order shipping is free for VIP members."
        check = "assert order_shipping() == 0"
        self.assertEqual(one_test("test_free_order_shipping", check, old, new), [("medium", None)])
        for name, body in (("test_order_shipping", check),  # the name covers only part of the rule
                           ("test_free_order_shipping", "assert order_shipping(vip_member) == 0")):
            self.assertEqual(one_test(name, body, old, new), [])
            self.assertEqual(one_test(name, body, old, new, min_confidence="low"), [("low", None)])
        polished = "- Order shipping is always free."
        self.assertEqual(one_test("test_free_order_shipping", check, old, polished, min_confidence="low"), [])

    def test_swapped_values(self):
        self.assertEqual([c for c, _ in one_test("test_password_length", "assert password_length_limits() == (10, 30)",
                                                 "- Password length minimum 10 and maximum 30.",
                                                 "- Password length minimum 30 and maximum 10.")], ["medium"])

    def test_updated_test_is_not_flagged(self):
        old, new = "- Customer minimum age is 18.", "- Customer minimum age is 19."
        for body in ("assert allowed_age(19)", "assert allowed_age(19) and not allowed_age(18)"):
            self.assertEqual(one_test("test_customer_minimum_age", body, old, new), [])
        self.assertEqual(one_test("test_customer_minimum_age", "assert allowed_age(18)", old, new), [("high", "18 → 19")])

    def test_assertion_that_already_follows_the_new_limit(self):
        old, new = "- Passwords need at least 10 characters.", "- Passwords need at least 11 characters."
        updated = "test('rejects shorter passwords', () => {\n  expect(valid('a'.repeat(10))).toBe(false);\n});\n"
        stale = "test('accepts long enough passwords', () => {\n  expect(valid('a'.repeat(10))).toBe(true);\n});\n"
        self.assertEqual(run_on({"password.test.js": updated}, old, new, min_confidence="low").findings(), [])
        self.assertEqual([f.test for f in run_on({"password.test.js": stale}, old, new).findings()],
                         ["accepts long enough passwords"])
        for line in ("assert not valid_password('a' * 10)", "assert valid_password('a' * 10) is False",
                     "self.assertFalse(valid_password('a' * 10))"):
            res = run_on({"test_password.py": f"def test_password_length():\n    {line}\n"}, old, new, min_confidence="low")
            self.assertEqual(res.findings(), [], line)

    def test_boolean_argument_is_not_the_asserted_outcome(self):
        res = run_on({"test_shipping.py": "def test_free_shipping_at_threshold():\n"
                                          "    assert shipping_fee(order(50), gift=False) == 0\n"},
                     "- Orders from $50 get free shipping.", "- Orders from $60 get free shipping.")
        self.assertEqual([f.test for f in res.findings()], ["test_free_shipping_at_threshold"])

    def test_assertion_direction_needs_a_plain_rule(self):
        # "less than" 30 -> 31: 30 is now inside the rule, so a passing test at 30 follows the new one.
        res = run_on({"test_age.py": "def test_children_ride_free():\n    assert rides_free(age=30) is True\n"},
                     "- Riders less than 30 ride free.", "- Riders less than 31 ride free.", min_confidence="low")
        self.assertEqual(res.findings(), [])
        # Without a true/false assertion the direction is unknown, so the test is still reported.
        res = run_on({"test_age.py": "def test_children_ride_free():\n    assert fare(age=30) == 0\n"},
                     "- Riders less than 30 ride free.", "- Riders less than 31 ride free.")
        self.assertEqual([f.test for f in res.findings()], ["test_children_ride_free"])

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


class ConstantTests(unittest.TestCase):
    OLD, NEW = "- Orders from 500,000 ship free.", "- Orders from 300,000 ship free."

    def hits(self, files):
        res = run_on(files, self.OLD, self.NEW, min_confidence="low")
        return [(f.path, f.test, h.line, h.code, h.suggest) for f in res.findings() for h in f.hits if h.suggest]

    def test_reported_at_the_test_and_only_there(self):
        src = "LIMIT = 500_000\n\ndef test_order_ships_free():\n    assert ship(order(LIMIT)) == 0\n"
        self.assertEqual(self.hits({"test_a.py": src}),
                         [("test_a.py", "test_order_ships_free", 4,
                           "assert ship(order(LIMIT)) == 0  [LIMIT: line 1]", "500_000 → 300_000")])

    def test_imported_from_a_helper(self):
        files = {"tests/data.py": "LIMIT = 500_000\n",
                 "tests/test_a.py": "from tests.data import LIMIT\n\ndef test_order_ships_free():\n"
                                    "    assert ship(order(LIMIT)) == 0\n"}
        self.assertEqual([h[:4] for h in self.hits(files)],
                         [("tests/test_a.py", "test_order_ships_free", 4,
                           "assert ship(order(LIMIT)) == 0  [LIMIT: data line 1]")])

    def test_names_that_are_not_the_constant(self):
        for body in ("def test_order_ships_free():\n    total = 300_000\n    assert ship(order(total)) == 0\n",
                     "def test_order_ships_free(total):\n    assert ship(order(total)) == 0\n",
                     "def test_order_ships_free():\n    assert ship(order(total=1)) == 0\n",
                     "def test_order_ships_free():\n    assert ship(order().total) == 0\n"):
            tests = [h[1] for h in self.hits({"test_a.py": "total = 500_000\n\n" + body})]
            self.assertNotIn("test_order_ships_free", tests, body)

    def test_ruby_let_and_setup_attributes(self):
        rb = "describe Order do\n  let(:total) { 500_000 }\n  it 'ships an order free' do\n    expect(ship(total)).to eq(0)\n  end\nend\n"
        self.assertEqual([h[1] for h in self.hits({"order_spec.rb": rb})], ["ships an order free"])
        py = ("class TestOrder:\n    def setup_method(self):\n        self.total = 500_000\n\n"
              "    def test_order_ships_free(self):\n        assert ship(order(self.total)) == 0\n")
        self.assertEqual([h[1] for h in self.hits({"test_a.py": py})], ["test_order_ships_free"])


class FixtureTests(unittest.TestCase):
    OLD, NEW = "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping."

    def hits(self, files):
        res = run_on(files, self.OLD, self.NEW, min_confidence="low")
        return [(f.path, f.test, f.confidence, h.code, h.suggest) for f in res.findings() for h in f.hits if h.suggest]

    def test_fixture_in_the_same_file(self):
        src = ("import pytest\n\n@pytest.fixture\ndef threshold_order():\n    return order(total=50)\n\n"
               "def test_free_shipping_at_threshold(threshold_order):\n    assert shipping_fee(threshold_order) == 0\n\n"
               "def test_free_shipping_label():\n    assert label() == 'Free shipping'\n")
        self.assertEqual(self.hits({"tests/test_shipping.py": src}), [
            ("tests/test_shipping.py", "test_free_shipping_at_threshold", "high",
             "assert shipping_fee(threshold_order) == 0  [threshold_order: fixture line 5]", "50 → 35")])

    def test_fixture_params_and_multi_line_signature(self):
        src = ("@pytest.fixture(params=[50, 20])\ndef total(request):\n    return request.param\n\n"
               "def test_free_shipping(\n    total,\n):\n    assert shipping_fee(total) in (0, 5)\n")
        self.assertEqual([h[1] for h in self.hits({"tests/test_shipping.py": src})], ["test_free_shipping"])

    def test_fixture_from_conftest(self):
        files = {"conftest.py": "import pytest\n\n@pytest.fixture(name='big_order')\ndef big_order_fixture():\n"
                                "    return order(total=50)\n",
                 "tests/test_shipping.py": "def test_free_shipping_for_big_orders(big_order):\n"
                                           "    assert shipping_fee(big_order) == 0\n"}
        self.assertEqual([h[:3] for h in self.hits(files)],
                         [("tests/test_shipping.py", "test_free_shipping_for_big_orders", "high")])

    def test_other_fixture_decorators(self):
        src = ("@pytest_asyncio.fixture\nasync def threshold_order():\n    return order(total=50)\n\n"
               "async def test_free_shipping_at_threshold(threshold_order):\n    assert shipping_fee(threshold_order) == 0\n")
        self.assertEqual([h[1] for h in self.hits({"tests/test_shipping.py": src})], ["test_free_shipping_at_threshold"])

    def test_nearest_conftest_wins(self):
        files = {"conftest.py": "@pytest.fixture\ndef big_order():\n    return order(total=20)\n",
                 "tests/conftest.py": "@pytest.fixture\ndef big_order():\n    return order(total=50)\n",
                 "tests/test_shipping.py": "def test_free_shipping_for_big_orders(big_order):\n"
                                           "    assert shipping_fee(big_order) == 0\n"}
        res = run_on(files, self.OLD, self.NEW, min_confidence="low")
        [finding] = [f for f in res.findings() if f.test == "test_free_shipping_for_big_orders"]
        self.assertEqual([h.code for h in finding.hits],
                         ["assert shipping_fee(big_order) == 0  [big_order: conftest fixture line 3]"])

    def test_test_without_the_fixture_is_not_linked(self):
        src = ("@pytest.fixture\ndef threshold_order():\n    return order(total=50)\n\n"
               "def test_free_shipping_label(threshold):\n    assert label(threshold_order) == 'x'\n")
        self.assertNotIn("test_free_shipping_label", [h[1] for h in self.hits({"tests/test_shipping.py": src})])


SHIP_OLD, SHIP_NEW = "- Orders from $50 get free shipping.", "- Orders from $35 get free shipping."


def flagged(files, old=SHIP_OLD, new=SHIP_NEW, **kw):
    return [f.test for f in run_on(files, old, new, **kw).findings()]


class SetupAndHelperTests(unittest.TestCase):
    """Values in setup code and helper functions count at the tests that use them."""

    def test_unittest_setup_and_later_calls_on_the_same_object(self):
        src = ("import unittest\nclass ShippingTest(unittest.TestCase):\n    def setUp(self):\n"
               "        self.cart = Cart()\n        self.cart.add(Item(price=50))\n\n"
               "    def test_free_shipping(self):\n        self.assertEqual(self.cart.shipping, 0)\n")
        res = run_on({"tests/test_s.py": src}, SHIP_OLD, SHIP_NEW)
        self.assertEqual([f.test for f in res.findings()], ["test_free_shipping"])
        self.assertIn("[cart: setup line 5]", res.findings()[0].hits[0].code)  # where the 50 is

    def test_setup_in_other_languages(self):
        files = {
            "tests/s.test.js": "let cart;\nbeforeEach(() => {\n  cart = new Cart({ total: 50 });\n});\n\n"
                               "test('free shipping', () => {\n  expect(cart.shipping).toBe(0);\n});\n",
            "src/test/java/ShippingTest.java": "class ShippingTest {\n  private Cart cart;\n  @BeforeEach\n  void setUp() {\n"
                                               "    cart = new Cart(50);\n  }\n  @Test\n  void freeShipping() {\n"
                                               "    assertEquals(0, cart.shipping());\n  }\n}\n",
            "spec/shipping_spec.rb": "describe Shipping do\n  let(:cart) { Cart.new(total: 50) }\n\n  it 'is free' do\n"
                                     "    expect(cart.shipping).to eq(0)\n  end\nend\n",
            "tests/ShippingTests.cs": "public class ShippingTests {\n  private Cart _cart;\n  [SetUp]\n  public void Init() {\n"
                                      "    _cart = new Cart(50);\n  }\n  [Test]\n  public void FreeShipping() {\n"
                                      "    Assert.AreEqual(0, _cart.Shipping);\n  }\n}\n",
        }
        for path, src in files.items():
            self.assertEqual(len(flagged({path: src})), 1, path)

    def test_helper_functions(self):
        for path, src in {
            "tests/test_s.py": "def make_cart(total=50):\n    return Cart(total)\n\n"
                               "def test_free_shipping():\n    assert make_cart().shipping == 0\n",
            "tests/s.test.js": "const makeCart = (total = 50) => new Cart({ total });\n\n"
                               "test('free shipping', () => {\n  expect(makeCart().shipping).toBe(0);\n});\n",
            "src/test/java/ShippingTest.java": "class ShippingTest {\n  private Cart cartOf() {\n    return new Cart(50);\n  }\n"
                                               "  @Test\n  void freeShipping() {\n    assertEquals(0, cartOf().shipping());\n  }\n}\n",
            "shipping/shipping_test.go": "package shipping\n\nfunc newCart() Cart {\n\treturn Cart{Total: 50}\n}\n\n"
                                         "func TestFreeShipping(t *testing.T) {\n\tif newCart().Shipping() != 0 {\n"
                                         "\t\tt.Errorf(\"want free\")\n\t}\n}\n",
        }.items():
            self.assertEqual(len(flagged({path: src})), 1, path)

    def test_helper_imported_from_another_test_file(self):
        files = {"tests/factories.py": "def make_cart(total=50):\n    return Cart(total)\n",
                 "tests/test_s.py": "from tests.factories import make_cart\n\n"
                                    "def test_free_shipping():\n    assert make_cart().shipping == 0\n"}
        self.assertEqual(flagged(files), ["test_free_shipping"])

    def test_unused_helper_is_not_given_to_tests(self):
        src = "def unused(total=50):\n    return Cart(total)\n\ndef test_free_shipping():\n    assert add(1, 2) == 3\n"
        self.assertEqual(flagged({"tests/test_s.py": src}), [])

    def test_a_helper_name_that_is_not_a_plain_word(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "tests"))
            for name, text in (
                ("Helpers.kt", "fun `cart :-( items`() = Cart(total = 50)\n"),
                ("FeeTest.kt", "import Helpers\nimport Helpers.`cart :-( items`\n\n@Test\n"
                               "fun freeShippingOrders() {\n    assertEquals(0, shippingFee(`cart :-( items`()))\n}\n"),
            ):
                with open(os.path.join(tmp, "tests", name), "w", encoding="utf-8") as fh:
                    fh.write(text)
            res = analyze("- Orders from $50 get free shipping.", "- Orders from $35 get free shipping.", tmp)
        self.assertEqual([f.test for f in res.findings()], ["freeShippingOrders"])


class BoundNameTests(unittest.TestCase):
    """A literal bound to a name such as age=50 is about that name."""

    def test_a_name_that_cannot_hold_the_amount(self):
        for code in ("assert User(age=50).can_order()", "assert fetch_orders(timeout=50).ok",
                     "assert list_orders({'page_size': 50}).ok"):
            self.assertEqual(flagged({"tests/test_o.py": f"def test_user_can_order():\n    {code}\n"}), [], code)

    def test_the_name_counts_when_the_criterion_has_no_unit(self):
        src = "def test_children_ride_free():\n    assert fare(age=30) == 0\n"
        self.assertEqual(flagged({"tests/test_age.py": src}, "- Riders less than 30 ride free.",
                                 "- Riders less than 31 ride free."), ["test_children_ride_free"])
        src = "def test_session_expires():\n    assert Session(timeout_minutes=30).expired_after(31)\n"
        self.assertEqual(flagged({"tests/test_s.py": src}, "- Sessions expire after 30 minutes.",
                                 "- Sessions expire after 15 minutes."), ["test_session_expires"])

    def test_every_occurrence_must_be_bound(self):
        src = "def test_orders_page():\n    assert len(list_orders(page_size=50)) == 50\n"
        self.assertEqual(flagged({"tests/test_o.py": src}), ["test_orders_page"])


class UnitTests(unittest.TestCase):
    def test_duration_with_its_unit_in_the_name(self):
        src = ("def test_return_window():\n    assert RETURN_DAYS == 14\n\n"
               "def test_upload_limit():\n    assert MAX_UPLOAD_MB == 14\n")
        res = run_on({"tests/test_r.py": src}, "- Returns are accepted within 2 weeks.",
                     "- Returns are accepted within 30 days.", min_confidence="low")
        self.assertEqual([f.test for f in res.findings()], ["test_return_window"])
        self.assertEqual(res.changes[0].removed_words, [])  # "week" left with the number

    def test_a_name_in_another_unit(self):
        src = ("def test_ttl_in_seconds():\n    assert CODE_TTL_SECONDS == 1800\n\n"
               "def test_ttl_wrong_unit():\n    assert CODE_TTL_SECONDS == 30\n")
        self.assertEqual(flagged({"tests/test_c.py": src}, "- Codes expire after 30 minutes.",
                                 "- Codes expire after 15 minutes.", min_confidence="low"), ["test_ttl_in_seconds"])

    def test_size_as_a_product(self):
        src = "def test_upload_limit():\n    assert MAX_UPLOAD == 5 * 1024 * 1024\n"
        res = run_on({"tests/test_u.py": src}, "- Uploads up to 5 MB are accepted.", "- Uploads up to 10 MB are accepted.")
        self.assertEqual([f.test for f in res.findings()], ["test_upload_limit"])
        self.assertIn("5 * 1024 * 1024 → 10 * 1024 * 1024", res.findings()[0].hits[0].suggest)

    def test_time_of_day(self):
        src = "def test_support_hours():\n    assert closes_at() == time(18, 0)\n"
        res = run_on({"tests/test_s.py": src}, "- Support is open until 6 pm.", "- Support is open until 8 pm.")
        self.assertEqual([(f.test, f.hits[0].suggest) for f in res.findings()], [("test_support_hours", "18 → 20")])
        src = "def test_support_hours():\n    assert CLOSING == '18:00'\n"
        res = run_on({"tests/test_s.py": src}, "- Support is open until 6 pm.", "- Support is open until 8 pm.")
        self.assertEqual([f.hits[0].suggest for f in res.findings()], ["18:00 → 20:00"])


class SmallNumberTests(unittest.TestCase):
    PW_OLD, PW_NEW = "- Passwords must have at least 8 characters.", "- Passwords must have at least 12 characters."

    def test_small_number_set_to_a_name_from_the_criterion(self):
        for line in ("assert MIN_PASSWORD_LENGTH == 8", "assert len(password) >= 8", "self.assertEqual(MIN_PASSWORD_LENGTH, 8)",
                     "assert 8 <= policy.password_min", "expect(PASSWORD_MIN).toBe(8)"):
            src = f"def test_policy():\n    {line}\n"
            self.assertEqual(flagged({"tests/test_pw.py": src}, self.PW_OLD, self.PW_NEW), ["test_policy"], line)

    def test_small_number_in_a_named_constant(self):
        src = "MIN_PASSWORD_LENGTH = 8\n\ndef test_policy():\n    assert valid(\"x\" * MIN_PASSWORD_LENGTH)\n"
        self.assertEqual(flagged({"tests/test_pw.py": src}, self.PW_OLD, self.PW_NEW), ["test_policy"])

    def test_small_number_with_another_name_stays_weak(self):
        for line in ("assert PAGE_SIZE == 8", "assert client.retries == 8", "assert len(items) == 8",
                     "assert password_reset(attempts=8)", "assert password_page == 8"):
            src = f"def test_policy():\n    {line}\n"
            self.assertEqual(flagged({"tests/test_pw.py": src}, self.PW_OLD, self.PW_NEW), [], line)

    def test_an_id_is_not_a_count(self):
        old, new = "- Orders ship within 3 days.", "- Orders ship within 5 days."
        src = ("def test_shipping_days():\n    assert SHIPPING_DAYS == 3\n\n"
               "def test_order_lookup():\n    assert find_order(order_id=3).shipped\n")
        self.assertEqual(flagged({"tests/test_orders.py": src}, old, new), ["test_shipping_days"])


class MoneyBoundaryTests(unittest.TestCase):
    def test_cents_next_to_the_limit(self):
        src = ("def test_just_over():\n    assert needs_approval(Decimal(\"1000.01\"))\n\n"
               "def test_just_under():\n    assert not needs_approval(999.99)\n\n"
               "def test_python_style():\n    assert needs_approval(1_000.01)\n")
        res = run_on({"tests/test_order_approval.py": src}, "- Orders over $1,000 need approval.", "- Orders over $2,000 need approval.")
        self.assertEqual(sorted((f.test, f.hits[0].suggest) for f in res.findings()),
                         [("test_just_over", "1000.01 → 2000.01"), ("test_just_under", "999.99 → 1999.99"),
                          ("test_python_style", "1_000.01 → 2_000.01")])

    def test_cents_only_for_money(self):
        src = "def test_ratio():\n    assert approval_ratio(order) == 50.01\n"
        res = run_on({"tests/test_order_approval.py": src}, "- Approve orders over 50 items.", "- Approve orders over 60 items.")
        self.assertEqual(res.findings(), [])


class IgnoreTests(unittest.TestCase):
    """An "ac-drift: ignore" comment keeps a test that checks the old rule on purpose out of the report."""

    def test_whole_test(self):
        for src in ("def test_legacy():  # ac-drift: ignore - v1 orders keep $50\n    assert legacy_fee(50) == 0\n",
                    "# ac-drift: ignore\n@pytest.mark.parametrize('total', [50])\ndef test_legacy(total):\n    assert fee(total) == 0\n",
                    "@pytest.mark.parametrize('total', [50])  # ac-drift: ignore\ndef test_legacy(total):\n    assert fee(total) == 0\n"):
            res = run_on({"tests/test_shipping.py": src}, SHIP_OLD, SHIP_NEW)
            self.assertEqual((res.findings(), res.ignored), ([], 1), src)
        js = "// ac-drift: ignore\ntest('legacy free shipping', () => {\n  expect(legacyFee(50)).toBe(0);\n});\n"
        self.assertEqual(flagged({"tests/shipping.test.js": js}), [])

    def test_one_line_or_row(self):
        src = ("@pytest.mark.parametrize('total, fee', [\n    (50, 0),  # ac-drift: ignore\n    (49, 5),\n])\n"
               "def test_shipping(total, fee):\n    assert fee_for(total) == fee\n\n"
               "def test_free_shipping():\n    # ac-drift: ignore\n    assert legacy_fee(50) == 0\n    assert fee(50) == 0\n")
        res = run_on({"tests/test_shipping.py": src}, SHIP_OLD, SHIP_NEW)
        self.assertEqual(sorted((f.test, [h.line for h in f.hits if h.kind != "word"]) for f in res.findings()),
                         [("test_free_shipping", [11]), ("test_shipping", [3])])
        self.assertEqual(res.ignored, 0)

    def test_constant_and_file(self):
        self.assertEqual(flagged({"tests/test_shipping.py": "FREE_FROM = 50  # ac-drift: ignore\n\n"
                                  "def test_free_shipping():\n    assert fee(FREE_FROM) == 0\n"}), [])
        self.assertEqual(flagged({"tests/test_legacy.py": "# ac-drift: ignore-file (frozen v1 behaviour)\n"
                                  "def test_free_shipping():\n    assert fee(50) == 0\n"}), [])
        self.assertEqual(flagged({"tests/fixtures/shipping.yaml": "# ac-drift: ignore\nlegacy_total: 50\ntotal: 50\n"}),
                         ["(data) shipping.yaml"])

    def test_only_in_comments(self):
        src = 'def test_free_shipping():\n    note = "# ac-drift: ignore"\n    assert fee(50) == 0\n'
        self.assertEqual(flagged({"tests/test_shipping.py": src}), ["test_free_shipping"])


class DataFileTests(unittest.TestCase):
    def test_fixtures_tables_and_snapshots(self):
        for path, body in {
            "tests/fixtures/free_shipping.json": '{"total": 50, "expected_fee": 0}\n',
            "tests/cases/shipping.yaml": "- name: free shipping at threshold\n  total: 50\n  fee: 0\n",
            "__tests__/__snapshots__/cart.test.js.snap": 'exports[`cart free shipping 1`] = `"Free shipping from $50"`;\n',
        }.items():
            self.assertEqual(flagged({path: body}), ["(data) " + os.path.basename(path)], path)

    def test_unrelated_fixture(self):
        self.assertEqual(flagged({"tests/fixtures/users.json": '{"name": "Ann", "age": 50}\n'}), [])
