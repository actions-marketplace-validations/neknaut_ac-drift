import unittest

from ac_drift.criteria import pair_criteria, parse_criteria


class ParseTests(unittest.TestCase):
    def test_bullets_ids_and_nesting(self):
        crits = parse_criteria(
            "# Story\n\n- **AC1:** Orders from 500k ship free.\n  - not for bulky items\n"
            "- [ ] AC-2 Guests can check out\n1. A third one\n"
        )
        self.assertEqual([c.id for c in crits], ["AC1", "AC-2", None])
        self.assertEqual(crits[0].text, "Orders from 500k ship free.; not for bulky items")
        self.assertEqual(crits[1].text, "Guests can check out")
        self.assertEqual(crits[2].line, 6)

    def test_gherkin(self):
        crits = parse_criteria(
            "Feature: shipping\n\nScenario: free over threshold\n  Given an order of 500000\n"
            "  Then shipping is free\n\nScenario: fee below\n  Then the fee is 30000\n"
        )
        self.assertEqual(len(crits), 2)
        self.assertIn("500000", crits[0].text)
        self.assertIn("30000", crits[1].text)

    def test_heading_ids_and_plain_lines(self):
        crits = parse_criteria("## AC3: Refunds within 7 days\nMore detail.\n")
        self.assertEqual((crits[0].id, crits[0].text), ("AC3", "Refunds within 7 days More detail."))
        plain = parse_criteria("Orders ship free\nGuests can pay\n")
        self.assertEqual([c.text for c in plain], ["Orders ship free", "Guests can pay"])

    def texts(self, doc):
        return [(c.id, c.text) for c in parse_criteria(doc)]

    def test_paragraphs_next_to_bullets(self):
        self.assertEqual(
            self.texts("Story title\n===\n\nOrders ship free\nfrom 500,000.\n\nMore rules:\n- Refund in 7 days\n\n---\n"),
            [(None, "Orders ship free from 500,000."), (None, "Refund in 7 days")])

    def test_tables(self):
        self.assertEqual(
            self.texts("| Order total | Fee |\n|---|:-:|\n| from 500,000 | 0 |\n| below | 30,000 |\n\n- Refund\n"),
            [(None, "Order total from 500,000; Fee 0"), (None, "Order total below; Fee 30,000"), (None, "Refund")])
        self.assertEqual(self.texts("ID | Rule\n---|---\nAC1 | Free from 5\n"), [("AC1", "Rule Free from 5")])
        self.assertEqual(self.texts("| # | Rule |\n|---|---|\n| 1 | Free |\n"), [(None, "Rule Free")])

    def test_text_indented_under_a_bullet_belongs_to_it(self):
        self.assertEqual(self.texts("- AC1: Free shipping\n\n  from 500,000.\n- Other"),
                         [("AC1", "Free shipping from 500,000."), (None, "Other")])

    def test_hidden_comments_are_ignored(self):
        crits = parse_criteria("<!-- write\nyour criteria -->\n- Free\n")
        self.assertEqual([(c.text, c.line) for c in crits], [("Free", 3)])

    def test_heading_that_states_a_rule(self):
        self.assertEqual(self.texts("## 3. Acceptance criteria\n### Free shipping over 500,000\n- Guests pay"),
                         [(None, "Free shipping over 500,000"), (None, "Guests pay")])

    def test_prose_that_looks_like_an_id(self):
        self.assertEqual(self.texts("- US 100 dollar orders ship free\n- REQ 3.1 Works\n- US 7: Pays"),
                         [(None, "US 100 dollar orders ship free"), ("REQ 3.1", "Works"), ("US 7", "Pays")])

    def test_a_leading_rule_is_not_front_matter(self):
        self.assertEqual(self.texts("---\n- AC1: Ship free from 5\n- AC2: Guests pay\n"),
                         [("AC1", "Ship free from 5"), ("AC2", "Guests pay")])
        self.assertEqual(self.texts("---\n\n- Ship free\n\n---\n\n- Guests pay\n"),
                         [(None, "Ship free"), (None, "Guests pay")])
        self.assertEqual(self.texts("---\nAC1: Ship free from 5\n---\n"), [("AC1", "Ship free from 5")])

    def test_front_matter_is_skipped(self):
        doc = "---\ntitle: Shipping\ntags:\n- checkout\nnotes: |\n  from 9\n---\n- Ship free from 5\n"
        self.assertEqual(self.texts(doc), [(None, "Ship free from 5")])
        self.assertEqual(self.texts("---\ndate created: 2026-01-01\n---\n- Ship free\n"), [(None, "Ship free")])
        # criteria between two rules are not front matter, whatever introduces them
        self.assertEqual(self.texts("---\nRules:\n- AC1: Ship free\n---\n"), [("AC1", "Ship free")])

    def test_bold_ids_on_consecutive_lines(self):
        self.assertEqual(self.texts("**AC1:** Ship free from 5\n**AC2:** Guests pay\n"),
                         [("AC1", "Ship free from 5"), ("AC2", "Guests pay")])

    def test_spec_kit_requirement_ids(self):
        doc = "- **FR-001**: System MUST lock after 5 attempts\n- NFR-2: Pages load in 2 seconds\n"
        self.assertEqual([c.id for c in parse_criteria(doc)], ["FR-001", "NFR-2"])


class PairTests(unittest.TestCase):
    def test_pairs_by_id_text_and_similarity(self):
        old = parse_criteria("- AC1: a\n- Orders from 500k ship free\n- Same line\n- Gone entirely\n")
        new = parse_criteria("- AC1: b\n- Same line\n- Orders from 300k ship free\n- Brand new rule\n")
        pairs = [(o.text if o else None, n.text if n else None) for o, n in pair_criteria(old, new)]
        self.assertIn(("a", "b"), pairs)
        self.assertIn(("Same line", "Same line"), pairs)
        self.assertIn(("Orders from 500k ship free", "Orders from 300k ship free"), pairs)
        self.assertIn(("Gone entirely", None), pairs)
        self.assertIn((None, "Brand new rule"), pairs)

    def pairs(self, old, new):
        return [(o.id if o else None, n.id if n else None)
                for o, n in pair_criteria(parse_criteria(old), parse_criteria(new))]

    def test_renumbered_criteria(self):
        old = "- AC1: Order shipping is free from 500,000.\n- AC2: Refund within 7 days."
        self.assertEqual(
            self.pairs(old, "- AC1: Guest must verify email.\n- AC2: Order shipping is free from 500,000.\n"
                            "- AC3: Refund within 7 days."),
            [("AC1", "AC2"), ("AC2", "AC3"), (None, "AC1")])
        self.assertEqual(  # renumbered and edited at once
            self.pairs(old, "- AC1: Guest must verify email.\n- AC2: Order shipping is free from 300,000.\n"
                            "- AC3: Refund within 7 days.")[0], ("AC1", "AC2"))

    def test_id_wins_over_a_similar_sibling(self):
        self.assertEqual(self.pairs("- AC1: Name has at most 10 letters\n- AC2: Code has at most 20 letters",
                                    "- AC1: Name has at most 15 letters\n- AC2: Name has at most 10 digits"),
                         [("AC1", "AC1"), ("AC2", "AC2")])

    def test_dotted_ids_are_not_flattened(self):
        self.assertEqual(self.pairs("- AC1.1: alpha", "- AC11: alphabet soup is served hot"),
                         [("AC1.1", None), (None, "AC11")])


if __name__ == "__main__":
    unittest.main()
