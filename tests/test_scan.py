import unittest

from ac_drift.scan import is_test_file, units_for_file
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
