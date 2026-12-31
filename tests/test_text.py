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

    def test_money_can_be_in_cents(self):
        self.assertEqual(alts("$50"), [50, 5000])
        self.assertEqual(alts("50 USD"), [50, 5000])
        self.assertEqual(alts("$1.5k"), [1.5, 1500, 150000])
        self.assertEqual(alts("50 items"), [50])
        self.assertEqual(alts("500.000đ"), [500000])

    def test_number_words(self):
        self.assertEqual(values("at least eight characters, twenty-five dollars, Ten items"), [8, 25, 10])
        self.assertEqual(values("five thousand and two hundred"), [5000, 200])
        self.assertEqual(alts("twenty-five dollars"), [25, 2500])

    def test_one_as_a_pronoun_is_not_a_number(self):
        self.assertEqual(values("no one can, one of the users, each one"), [])
        self.assertEqual(values("only one coupon"), [1])

    def test_folded_words_are_not_number_words(self):
        self.assertEqual(values("Tên đơn hàng"), [])

    def test_long_times_in_shorter_units(self):
        self.assertIn(14, alts("two weeks"))
        self.assertIn(730, alts("2 years"))
        self.assertIn(30, alts("1 month"))
        self.assertIn(48, alts("2 days"))
        self.assertIn(120, alts("2 hours"))

    def test_label(self):
        self.assertEqual(parse_numbers("30%")[0].label, "30%")
        self.assertEqual(parse_numbers("500.000đ")[0].label, "500,000")

    def test_label_keeps_plain_digits(self):
        self.assertEqual([n.label for n in parse_numbers("The promotion ends on 2026-12-31.")], ["2026", "12", "31"])
        self.assertEqual(parse_numbers("Orders from 1500 ship free.")[0].label, "1500")
        self.assertEqual(parse_numbers("Orders from $1,500 ship free.")[0].label, "1,500")
        self.assertEqual(parse_numbers("Transfers above 10k need approval.")[0].label, "10,000")

    def test_percent_written_as_words(self):
        for text in ("30 percent off", "30 per cent off", "30 pct off", "thirty percent off", "giảm 30 phần trăm"):
            self.assertEqual([(n.value, n.unit) for n in parse_numbers(text)], [(30, "%")], text)
        self.assertEqual(parse_numbers("30 percent off")[0].written(20), "20 percent")
        self.assertEqual(parse_numbers("30 percentage points")[0].unit, "")

    def test_scaled_numbers_drop_an_empty_decimal(self):
        self.assertEqual(parse_numbers("$1.5k")[0].written(1000), "1k")
        self.assertEqual(parse_numbers("1,5tr")[0].written(2_000_000), "2tr")
        self.assertEqual(parse_numbers("1.5k")[0].written(2500), "2.5k")
        self.assertEqual(parse_numbers("1,000k")[0].written(2_000_000), "2,000k")

    def test_vietnamese_months_and_years(self):
        self.assertEqual([(n.value, n.unit) for n in parse_numbers("bảo hành 12 tháng")], [(12, "month")])
        self.assertEqual([(n.value, n.unit) for n in parse_numbers("hết hạn sau 2 năm")], [(2, "year")])
        # a date, and words that only look alike once the accents are gone
        self.assertEqual([n.unit for n in parse_numbers("ngày 5 tháng 12 năm 2026")], ["", "", ""])
        self.assertEqual([n.unit for n in parse_numbers("phòng 5 nam giới, bậc 3 thang")], ["", ""])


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
        self.assertEqual(format_like("1_000.01", 2000.01), "2_000.01")

    def test_keeps_cents(self):
        self.assertEqual(format_like("50.00", 35), "35.00")
        self.assertEqual(format_like("9.99", 7.5), "7.50")
        self.assertEqual(format_like("1,5", 2.5), "2,5")
        self.assertEqual(format_like("0.0825", 0.075), "0.075")
        self.assertEqual(format_like("0.30", 0.125), "0.125")


class MeaningTests(unittest.TestCase):
    def test_comparisons(self):
        self.assertEqual(comparisons("from 5"), comparisons("at least 5"))
        self.assertEqual(comparisons("no more than 5"), ["at most"])
        self.assertEqual(comparisons("takes 10 min"), [])
        self.assertNotEqual(comparisons("từ 5"), comparisons("trên 5"))

    def test_negations(self):
        self.assertEqual([negations(t) for t in ("Guests can pay", "Guests can't pay", "no more than 5", "chi phí 5", "chỉ khách")],
                         [0, 1, 0, 0, 1])

    def test_vietnamese_words_that_only_look_like_only(self):
        for text in ("Xem chi tiết đơn hàng", "Chi nhánh gần nhất", "Hạn mức chi tiêu"):
            self.assertEqual(negations(text), 0, text)
        self.assertEqual(negations("Chỉ thành viên được giảm giá"), 1)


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

    def test_typed_literals(self):
        nums = code_literals("assert_eq!(fee(50u32, 500_000u64, 49_i64, 2.5f32, 7usize), 0);", "//")[0]
        self.assertEqual(nums, [("50", 50.0), ("500_000", 500000.0), ("49", 49.0), ("2.5", 2.5), ("7", 7.0),
                                ("0", 0.0)])

    def test_an_escaped_slash_does_not_start_a_comment(self):
        for line in (r"path.replace(/\/*$/, '') === 50", r"url.match(/http:\/\//) && total === 50"):
            self.assertEqual(code_literals(line, "//")[0], [("50", 50.0)], line)

    def test_phpunit_test_data_in_a_doc_comment(self):
        self.assertEqual(code_literals("/** @testWith [49, 5] */", "//")[0], [("49", 49.0), ("5", 5.0)])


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

    def test_the_longest_glossary_phrase_wins(self):
        words = Lexicon().keywords
        self.assertIn("invalid", words("mã không hợp lệ"))
        self.assertNotIn("valid", words("mã không hợp lệ"))
        self.assertIn("customer", words("khách hàng"))
        self.assertNotIn("guest", words("khách hàng"))
        self.assertIn("cart", words("giỏ hàng"))
        self.assertNotIn("hour", words("giỏ hàng"))
        self.assertLessEqual({"free", "shipping"}, words("miễn phí vận chuyển"))
        self.assertLessEqual({"shipping", "fee"}, words("phí vận chuyển"))
        self.assertIn("guest", words("khách vãng lai"))


class UnitParsingTests(unittest.TestCase):
    def test_time_of_day(self):
        self.assertEqual([(n.label, n.value) for n in parse_numbers("open from 9:30am until 6 pm")],
                         [("9:30", 9.5), ("18:00", 18.0)])
        self.assertEqual(parse_numbers("12 am")[0].value, 0)
        self.assertIn((1080, 60.0), parse_numbers("6 pm")[0].alts)  # minutes after midnight
        # 23:50 in a timestamp is a time, not the numbers 23 and 50
        self.assertEqual([n.label for n in parse_numbers("Fri, 23 Oct 2026 23:50:00 +0700")], ["23", "2026", "23:50", "0700"])
        self.assertEqual([n.label for n in parse_numbers("ratio 16:9")], ["16", "9"])

    def test_sizes(self):
        mb = parse_numbers("up to 5 MB")[0]
        self.assertEqual(mb.label, "5 MB")
        self.assertTrue({5 * 1024 ** 2, 5_000_000, 5120} <= {alt for alt, _ in mb.alts})
        self.assertEqual(parse_numbers("512 MB")[0].convert(1.0, parse_numbers("1 GB")[0]), 1024)

    def test_weeks_in_days(self):
        self.assertIn((14.0, 7.0), parse_numbers("2 weeks")[0].alts)

    def test_products_in_code(self):
        self.assertEqual(code_literals("x = 30*60  # half an hour", "#")[0][0], ("30 * 60", 1800.0))
        self.assertEqual(code_literals("y = a * 2", "#")[0], [("2", 2.0)])
        self.assertEqual(format_like("5 * 1024 * 1024", 10 * 1024 ** 2), "10 * 1024 * 1024")
        self.assertEqual(format_like("30 * 60", 1000), "1000")
