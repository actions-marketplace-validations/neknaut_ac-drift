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
