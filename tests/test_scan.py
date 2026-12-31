import unittest

from ac_drift.scan import ASSERT_RE, is_test_file, units_for_file
from ac_drift.text import Lexicon

LEX = Lexicon()


def spans(path, src):
    return [(u.name, u.start, u.end) for u in units_for_file(path, src, LEX)]


class TestFileDetection(unittest.TestCase):
    def test_names(self):
        for path in ["test_x.py", "x_test.go", "a/b.test.ts", "c.spec.js", "ShippingTest.java",
                     "tests/helpers.py", "spec/x_spec.rb", "features/ship.feature"]:
            self.assertTrue(is_test_file(path), path)
        self.assertTrue(is_test_file("src/CheckoutIT.java"))
        for path in ["shipping.py", "src/app.ts", "README.md", "tests/data.json", "src/AUDIT.java", "BENEFIT.py"]:
            self.assertFalse(is_test_file(path), path)

    def test_more_languages_and_test_data(self):
        for path in ["test/shipping_test.exs", "src/test/groovy/ShippingSpec.groovy", "shipping_test.cc",
                     "shipping_unittest.cpp", "tests/shipping.cpp", "shipping.test.mts", "tests/fixtures/order.json",
                     "pkg/testdata/cases.yaml", "__tests__/__snapshots__/cart.test.js.snap", "tests/cases/fees.csv"]:
            self.assertTrue(is_test_file(path), path)
        for path in ["src/shipping.cc", "config/settings.json", "tests/data.json", "fixtures.json"]:
            self.assertFalse(is_test_file(path), path)

    def test_units_in_more_languages(self):
        self.assertEqual(spans("a_test.cc", "TEST(Shipping, Free) {\n  EXPECT_EQ(fee(50), 0);\n}\n"),
                         [("Shipping.Free", 1, 3)])
        self.assertEqual(spans("a.cpp", 'TEST_CASE("free shipping", "[x]") {\n  REQUIRE(fee(50) == 0);\n}\n'),
                         [("free shipping", 1, 3)])
        self.assertEqual(spans("ShippingSpec.groovy", 'class S {\n  def "ships free"() {\n    expect:\n    fee(50) == 0\n  }\n}\n')[0],
                         ("ships free", 2, 5))
        self.assertEqual(spans("a_test.exs", 'test "ships free" do\n  assert fee(50) == 0\nend\n'), [("ships free", 1, 3)])

    def test_jest_each_table(self):
        src = "it.each`\n  total | fee\n  ${50} | ${0}\n`('fee for $total', ({ total, fee }) => {\n  expect(f(total)).toBe(fee);\n});\n"
        units = units_for_file("a.test.js", src, LEX)
        self.assertEqual([(u.name, u.start, u.end) for u in units], [("fee for $total", 1, 6)])
        self.assertTrue(next(ln for ln in units[0].lines if ln.no == 3).strong)  # a table row is test data

    def test_rust_tests_next_to_the_code(self):
        src = ("pub const LIMIT: u32 = 50;\nfn fee(t: u32) -> u32 { if t >= LIMIT { 0 } else { 5 } }\n"
               "#[cfg(test)]\nmod tests {\n    #[test]\n    fn free_shipping() {\n        assert_eq!(super::fee(50), 0);\n    }\n}\n")
        self.assertEqual(spans("src/shipping.rs", src), [("free_shipping", 5, 8), ("(module level)", 3, 9)])

    def test_dotted_test_and_spec_names(self):
        for name in ("src/fee.tests.js", "src/fee.specs.ts", "src/fee.test-d.ts", "src/order.tests.integration.js"):
            self.assertTrue(is_test_file(name), name)

    def test_test_has_to_be_a_whole_part_of_the_name(self):
        for path in ["src/ab_testing.py", "web/user_testimonials.tsx", "src/load_tester.go", "lib/cart.spectrum.ts",
                     "api.specification.ts", "penetration_testing.rb", "src/locale/cy.ts"]:
            self.assertFalse(is_test_file(path), path)
        for path in ["shop/tests.py", "shop/test.py", "src/fee/tests.rs", "app/shipping_tests.py",
                     "cart.test.integration.ts", "src/components/Fee.cy.tsx"]:
            self.assertTrue(is_test_file(path), path)


class DescribeEachTests(unittest.TestCase):
    def test_rows_count_for_the_tests_in_the_block(self):
        for table in ("describe.each([\n  [49.99, 5],\n  [50, 0],\n])('order of %d', (total, fee) => {\n",
                      "describe.each`\n  total | fee\n  ${49.99} | ${5}\n  ${50} | ${0}\n`('order of $total', ({total, fee}) => {\n"):
            src = table + "  test('pays the shipping fee', () => {\n    expect(shippingFee(total)).toBe(fee);\n  });\n});\n"
            units = units_for_file("shipping.test.js", src, Lexicon())
            test = next(u for u in units if u.name == "pays the shipping fee")
            values = sorted(v for ln in test.lines for _, v in ln.nums)
            self.assertEqual(values, [0, 5, 49.99, 50], table)
            self.assertIn("[table line", "".join(ln.note for ln in test.lines))
            self.assertFalse([v for u in units if u.name.startswith("(") for ln in u.lines for v in ln.nums], table)


class UnitTests(unittest.TestCase):
    def test_python_decorators_and_multiline_signature(self):
        src = (
            "import pytest\n\n"
            "@pytest.mark.parametrize('total,fee', [\n    (500_000, 0),\n])\n"
            "def test_fee(\n    total,\n    fee,\n):\n    assert shipping_fee(total) == fee\n\n"
            "class TestX:\n    def test_a(self):\n        x = 1\n\n        assert x\n    def helper(self):\n        pass\n"
        )
        units = units_for_file("test_x.py", src, LEX)
        names = [(u.name, u.start, u.end) for u in units]
        self.assertIn(("test_fee", 3, 10), names)
        self.assertIn(("test_a", 13, 16), names)
        fee = units[0]
        self.assertTrue(fee.lines[1].strong)  # data row inside the decorator

    def test_table_rows_inside_a_test_are_test_data(self):
        go = ("func TestFee(t *testing.T) {\n\tcases := []struct{ total, want int }{\n"
              "\t\t{50, 0},\n\t\t{total: 20, want: 5},\n\t}\n\tfor _, c := range cases {\n"
              "\t\tlimit := 50\n\t\tfoo(c, limit)\n\t}\n}\n")
        lines = {ln.text.strip(): ln.strong for ln in units_for_file("fee_test.go", go, LEX)[0].lines}
        self.assertTrue(lines["{50, 0},"])
        self.assertTrue(lines["{total: 20, want: 5},"])
        self.assertFalse(lines["limit := 50"])
        self.assertFalse(lines["foo(c, limit)"])
        py = ("def test_fee():\n    for total, fee in [\n        (50, 0),\n        ('bulky', 30_000),\n"
              "        (order(50), 0),\n    ]:\n        check(total, fee)\n")
        lines = {ln.text.strip(): ln.strong for ln in units_for_file("test_fee.py", py, LEX)[0].lines}
        self.assertTrue(lines["(50, 0),"])
        self.assertTrue(lines["('bulky', 30_000),"])
        self.assertFalse(lines["(order(50), 0),"])  # a call, not plain data

    def test_js(self):
        src = (
            "describe('fees', () => {\n"
            "  it('is free from 500k', () => {\n    expect(fee(500000)).toBe(0);\n  });\n"
            "  test('one liner', () => expect(fee(1)).toBe(30000));\n"
            "});\n"
        )
        self.assertEqual(spans("fee.test.ts", src)[:2], [("is free from 500k", 2, 4), ("one liner", 5, 5)])
        unit = units_for_file("fee.test.ts", src, LEX)[0]
        self.assertEqual([n.value for n in unit.name_nums], [500000])

    def test_go_java_kotlin_csharp(self):
        go = "func TestFee(t *testing.T) {\n\tif got := Fee(500000); got != 0 {\n\t\tt.Errorf(\"x\")\n\t}\n}\n"
        self.assertEqual(spans("fee_test.go", go), [("TestFee", 1, 5)])
        java = (
            "class FeeTest {\n  @ParameterizedTest\n  @CsvSource({\"500000, 0\"})\n"
            "  void freeShipping(int total, int fee) {\n    assertEquals(fee, fee(total));\n  }\n}\n"
        )
        self.assertIn(("freeShipping", 2, 6), spans("FeeTest.java", java))
        kt = "class T {\n  @Test\n  fun `free from 500k`() {\n    assertEquals(0, fee(500000))\n  }\n}\n"
        self.assertIn(("free from 500k", 2, 5), spans("FeeTest.kt", kt))
        cs = "public class T {\n  [Fact]\n  public void Free()\n  {\n    Assert.Equal(0, Fee(500000));\n  }\n}\n"
        self.assertIn(("Free", 2, 6), spans("FeeTests.cs", cs))

    def test_ruby_and_feature(self):
        rb = "describe Fee do\n  it 'is free' do\n    expect(fee(500_000)).to eq(0)\n  end\nend\n"
        self.assertIn(("is free", 2, 4), spans("fee_spec.rb", rb))
        feat = "Feature: x\n\nScenario: free\n  Then the fee for 500.000đ is 0\n\nScenario: paid\n  Then fee 1\n"
        self.assertEqual(spans("ship.feature", feat)[:2], [("free", 3, 4), ("paid", 6, 7)])

    def test_module_level_lines(self):
        src = "THRESHOLD = 500_000\n\ndef test_a():\n    assert fee(THRESHOLD) == 0\n"
        self.assertEqual(spans("test_m.py", src), [("test_a", 3, 4), ("(module level)", 1, 1)])

    def names(self, path, src):
        return [u for u in spans(path, src) if u[0] != "(module level)"]

    def test_annotation_on_the_same_line(self):
        kt = ("class T {\n  @Test fun one() {\n    a()\n  }\n  @Test\n  fun two() = assertEquals(0, b())\n"
              "  fun helper() {\n    x()\n  }\n}\n")
        self.assertEqual(self.names("T.kt", kt), [("one", 2, 4), ("two", 5, 6)])
        cs = "class T {\n  [Fact] public void A() => Assert.Equal(0,\n    Fee(1));\n}\n"
        self.assertEqual(self.names("FeeTests.cs", cs), [("A", 2, 3)])
        rs = "#[test] fn one() {\n  let x: &'static str = \"}\";\n}\n#[test]\nfn two<'a>(x: &'a str) {\n  y('{');\n}\n"
        self.assertEqual(self.names("a_test.rs", rs), [("one", 1, 3), ("two", 4, 7)])

    def test_call_style_tests(self):
        dart = ("void main() {\n  test('free', () {\n    expect(a, 0);\n  });\n"
                "  testWidgets(\n    'paid',\n    (t) async {\n      b();\n    },\n  );\n}\n")
        self.assertEqual(self.names("fee_test.dart", dart), [("free", 2, 4), ("paid", 5, 10)])
        scala = "class F {\n  test(\"free\") {\n    a()\n  }\n  \"A cart\" should \"ship free\" in {\n    b()\n  }\n}\n"
        self.assertEqual(self.names("FeeSpec.scala", scala), [("free", 2, 4), ("A cart ship free", 5, 7)])
        php = "<?php\nit('is free', function () {\n  expect(1)->toBe(0);\n});\n/** @test */\nfunction paid() {\n  b();\n}\n"
        self.assertEqual(self.names("FeeTest.php", php), [("is free", 2, 4), ("paid", 5, 8)])
        kotest = "class K : StringSpec({\n  \"ships free\" {\n    a()\n  }\n})\n"
        self.assertEqual(self.names("K.kt", kotest), [("ships free", 2, 4)])

    def test_js_layouts(self):
        src = ("test.describe('g', () => {\n  test.beforeEach(() => { x() });\n"
               "  it(\n    'free',\n    () => {\n      e(`a\n }) ${b}`);\n    },\n  );\n"
               "  test.each([\n    ['a', 1],\n  ])('row %s', (a) => {\n    q();\n  });\n"
               "  /* it('old', () => {}) */\n});\n")
        self.assertEqual(self.names("a.test.ts", src), [("free", 3, 9), ("row %s", 10, 14)])

    def test_python_multiline_strings_and_comments(self):
        src = 'def test_sql():\n    q = """\nselect 1\n"""\n# note\n    assert run(q)\n\n# trailing\nX = 1\n'
        self.assertEqual(self.names("test_q.py", src), [("test_sql", 1, 6)])

    def test_checkout_and_require_are_not_assertions(self):
        for line, want in (("  checkout(cart)", False), ("const x = require('x')", False),
                           ("  check(x)", True), ("  require.Equal(t, 1, x)", True), ("  requireThat(x)", True)):
            self.assertEqual(bool(ASSERT_RE.search(line)), want, line)

    def test_gherkin_tags_belong_to_their_scenario(self):
        src = ("Feature: fees\n\n# ac-drift: ignore\n@legacy\nScenario: old rule\n  Then the fee is 5\n\n"
               "@new\nScenario: new rule\n  Then the fee is 4\n")
        units = units_for_file("t/x.feature", src, LEX)
        self.assertEqual([(u.name, u.start, u.ignored) for u in units if not u.name.startswith("(")],
                         [("old rule", 4, True), ("new rule", 8, False)])

    def test_gherkin_comments_and_tags_hold_no_values(self):
        units = units_for_file("t/x.feature", "# was 50\n@ticket-50\nScenario: a\n  Then it is free\n", LEX)
        self.assertEqual([n for u in units for ln in u.lines for n in ln.nums], [])

    def test_a_comment_between_decorator_and_def(self):
        src = ("@pytest.mark.parametrize('total', [50])\n# the limit\ndef test_free(total):\n"
               "    assert fee(total) == 0\n")
        self.assertEqual(spans("tests/test_x.py", src), [("test_free", 1, 4)])

    def test_brackets_in_a_backticked_name(self):
        src = ("@Test\nfun `not free :(`() {\n    assertEquals(0, fee(50))\n}\n\n"
               "@Test\nfun `other`() {\n    assertEquals(5, fee(1))\n}\n")
        self.assertEqual(spans("a/FeeTest.kt", src), [("not free :(", 1, 4), ("other", 6, 9)])

    def test_values_in_comments_are_not_read(self):
        src = ("it('ships', () => {\n  expect(fee(35)).toBe(0) /* was 50 */\n"
               "  expect(code()).toBe('SHIPFREE') // was 'FREESHIP'\n})\n")
        [unit] = units_for_file("a.test.js", src, LEX)
        self.assertEqual([v for ln in unit.lines for _, v in ln.nums], [35, 0])
        self.assertEqual([s for ln in unit.lines for s, _ in ln.strings], ["ships", "SHIPFREE"])
        [unit] = units_for_file("test_a.py", "def test_x():\n    assert code() == 'B#1'  # was 'A' or 9\n", LEX)
        self.assertEqual(([s for ln in unit.lines for s, _ in ln.strings], unit.lines[1].nums), (["B#1"], []))
