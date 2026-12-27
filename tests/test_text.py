import unittest

from ac_drift.text import Lexicon, code_literals, format_like, parse_numbers, quoted_strings


def values(text):
    return [n.value for n in parse_numbers(text)]


def alts(text):
    return sorted(round(a, 9) for a, _ in parse_numbers(text)[0].alts)


class NumberTests(unittest.TestCase):
    def test_grouped_thousands_both_styles(self):
        self.assertEqual(values("from 500,000đ"), [500000])
        self.assertEqual(values("từ 500.000đ"), [500000])
        self.assertEqual(values("1.000.000 VND"), [1000000])

    def test_decimals(self):
        self.assertEqual(values("rate 1,5 and 3.14 and 0.125"), [1.5, 3.14, 0.125])

    def test_scale_words(self):
        self.assertEqual(values("500k"), [500000])
        self.assertEqual(values("2 triệu"), [2000000])
        self.assertEqual(values("1.5tr"), [1500000])
        self.assertIn(500, alts("500k"))

    def test_percent_and_time(self):
        self.assertEqual(alts("30%"), [0.3, 30])
        self.assertEqual(alts("30 phút"), [30, 1800, 1800000])
        self.assertEqual(alts("500ms"), [0.5, 500])

    def test_ids_and_versions_are_not_numbers(self):
        self.assertEqual(values("AC1: v2 works"), [])

    def test_label(self):
        self.assertEqual(parse_numbers("30%")[0].label, "30%")
        self.assertEqual(parse_numbers("500.000đ")[0].label, "500,000")


class FormatLikeTests(unittest.TestCase):
    def test_keeps_style(self):
        self.assertEqual(format_like("500_000", 300000), "300_000")
        self.assertEqual(format_like("500000", 300000), "300000")
        self.assertEqual(format_like("500.000", 300000), "300.000")
        self.assertEqual(format_like("500,000", 300000), "300,000")
        self.assertEqual(format_like("0.3", 0.25), "0.25")
        self.assertEqual(format_like("500000.0", 300000), "300000.0")


class StringAndCodeTests(unittest.TestCase):
    def test_quoted_strings(self):
        self.assertEqual(quoted_strings('code "FREESHIP" or `VIP10`'), ["FREESHIP", "VIP10"])
        self.assertEqual(quoted_strings("the user's cart isn't empty"), [])

    def test_code_literals(self):
        nums, strings = code_literals('assert fee(500_000, "VIP") == 0.5  # was 400', "#")
        self.assertEqual([v for _, v in nums], [500000, 0.5])
        self.assertEqual(strings, ["VIP"])
        nums, _ = code_literals("expect(total(1e6, 500L)).toBe(x1) // 7", "//")
        self.assertEqual([v for _, v in nums], [1000000, 500])


class LexiconTests(unittest.TestCase):
    def test_vietnamese_glossary(self):
        kw = Lexicon().keywords("Đơn hàng được miễn phí vận chuyển")
        self.assertTrue({"order", "free", "shipping"} <= kw)
        self.assertNotIn("duoc", kw)

    def test_code_identifiers(self):
        kw = Lexicon().keywords("def test_freeShippingThreshold(orders)")
        self.assertTrue({"free", "shipping", "threshold", "order"} <= kw)

    def test_custom_glossary(self):
        kw = Lexicon({"hội viên": "member"}).keywords("Hội viên vàng")
        self.assertIn("member", kw)
