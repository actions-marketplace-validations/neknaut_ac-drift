import unittest

from ac_drift.text import (Lexicon, code_literals, comparisons, contains_phrase, format_like, negations,
                           parse_numbers, quoted_strings)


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

    def test_grouping_and_decimals_together(self):
        self.assertEqual(values("$1,500.50, 1.500,50 EUR and 1,000,000.5"), [1500.5, 1500.5, 1000000.5])

    def test_odd_digits_do_not_crash(self):
        self.assertEqual(values("0.001.235"), [1235])
        self.assertEqual(values("9" * 400), [])
        self.assertEqual(code_literals("x = 1e999", "#")[0], [])

    def test_attached_m_is_million_but_metres_are_not(self):
        self.assertEqual(values("5m and 100 m"), [5000000, 100])

    def test_time_is_compared_as_time(self):
        hour, sixty, seconds = parse_numbers("1 hour, 60 minutes, 60 seconds")
        self.assertTrue(hour.same_as(sixty))
        self.assertFalse(sixty.same_as(seconds))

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


    def test_grouped_decimals(self):
        self.assertEqual(format_like("1,500.50", 1200), "1,200.00")
        self.assertEqual(format_like("1.500,50", 1200.5), "1.200,50")


class MeaningTests(unittest.TestCase):
    def test_comparisons(self):
        self.assertEqual(comparisons("from 5"), comparisons("at least 5"))
        self.assertEqual(comparisons("no more than 5"), ["at most"])
        self.assertEqual(comparisons("takes 10 min"), [])
        self.assertNotEqual(comparisons("từ 5"), comparisons("trên 5"))

    def test_negations(self):
        self.assertEqual([negations(t) for t in ("Guests can pay", "Guests can't pay", "no more than 5", "chi phí 5", "chỉ khách")],
                         [0, 1, 0, 0, 1])


class StringAndCodeTests(unittest.TestCase):
    def test_contains_phrase(self):
        self.assertTrue(contains_phrase("status: ok!", "ok"))
        self.assertFalse(contains_phrase("token", "ok"))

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

    def test_synonyms_count_as_one_concept(self):
        lex = Lexicon()
        self.assertEqual(lex.keywords("Anonymous visitors can check out"), {"guest", "checkout"})
        self.assertEqual(lex.keywords("test_guestCheckOut"), {"guest", "checkout"})
        self.assertEqual(lex.keywords("signed-in, log_in, logging in"), {"login"})
        self.assertEqual(lex.keywords("sign up, sign out"), {"register", "logout"})
