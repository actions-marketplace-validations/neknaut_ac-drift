import os
import unittest
from unittest import mock

from ac_drift import github
from ac_drift.criteria import parse_criteria
from ac_drift.github import (earlier_texts, find_section, issue_revisions, parse_issue_ref, pick_old,
                             select_section, select_sections, upsert_comment)


class RefTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_issue_ref("acme/shop#42"), ("acme", "shop", 42))
        self.assertEqual(parse_issue_ref("https://github.com/acme/shop/issues/42"), ("acme", "shop", 42))
        self.assertEqual(parse_issue_ref("https://github.com/acme/shop/pull/7/"), ("acme", "shop", 7))
        with self.assertRaises(ValueError):
            parse_issue_ref("shop#42")

    def test_urls_copied_from_the_browser(self):
        for url, number in (("https://github.com/acme/shop/issues/42#issuecomment-99", 42),
                            ("https://github.com/acme/shop/issues/42?notification_referrer_id=x", 42),
                            ("https://github.com/acme/shop/pull/7/files", 7)):
            self.assertEqual(parse_issue_ref(url), ("acme", "shop", number), url)


def graphql_reply(body, edits, created="2026-01-01T00:00:00Z"):
    """Edits are (editedAt, body) oldest first; GitHub returns them newest first."""
    nodes = [{"editedAt": at, "deletedAt": None, "diff": text} for at, text in reversed(edits)]
    item = {"body": body, "createdAt": created, "newest": {"nodes": nodes}, "oldest": {"nodes": nodes[-1:]}}
    return {"data": {"repository": {"issueOrPullRequest": item}}}


class RevisionTests(unittest.TestCase):
    def test_revisions_are_oldest_first(self):
        edits = [("2026-01-01T00:00:00Z", "v1"), ("2026-01-02T00:00:00Z", "v2"), ("2026-01-03T00:00:00Z", "v3")]
        with mock.patch.object(github, "request", return_value=graphql_reply("v3", edits)):
            revs = issue_revisions("a", "b", 1, tok="t")
        self.assertEqual([b for _, b in revs], ["v1", "v2", "v3"])
        self.assertEqual(pick_old(revs), "v2")
        self.assertEqual(pick_old(revs, "first"), "v1")
        self.assertEqual(pick_old(revs, "2026-01-02"), "v2")
        self.assertEqual(pick_old(revs, "2025-12-31"), "")

    def test_never_edited_issue_compares_with_itself(self):
        with mock.patch.object(github, "request", return_value=graphql_reply("only", [])):
            revs = issue_revisions("a", "b", 1, tok="t")
        self.assertEqual(pick_old(revs), revs[-1][1])

    def test_errors(self):
        with mock.patch.object(github, "request", return_value={"errors": [{"message": "nope"}]}):
            with self.assertRaises(github.GitHubError):
                issue_revisions("a", "b", 1, tok="t")


class CommentTests(unittest.TestCase):
    def test_updates_existing_comment(self):
        calls = []

        def fake(method, url, tok, body=None):
            calls.append((method, url))
            if method == "GET":
                return [{"id": 5, "body": "hi"}, {"id": 8, "body": github.COMMENT_MARKER + "\nfake", "user": {"type": "User"}, "author_association": "NONE"},
                        {"id": 9, "body": github.COMMENT_MARKER + "\nold", "user": {"type": "Bot"}}]
            return {}

        with mock.patch.object(github, "request", side_effect=fake):
            self.assertEqual(upsert_comment("a", "b", 3, "report", tok="t"), "updated")
        self.assertEqual(calls[-1], ("PATCH", "https://api.github.com/repos/a/b/issues/comments/9"))

    def test_creates_comment(self):
        with mock.patch.object(github, "request", return_value=[]) as req:
            self.assertEqual(upsert_comment("a", "b", 3, "report", tok="t"), "created")
        method, url, _, body = req.call_args[0]
        self.assertEqual((method, url), ("POST", "https://api.github.com/repos/a/b/issues/3/comments"))
        self.assertTrue(body["body"].startswith(github.COMMENT_MARKER))


class SectionTests(unittest.TestCase):
    ISSUE = (
        "## Context\n- Orders ship in 3 days\n\n"
        "## Acceptance criteria\n- AC1: Free from 500k\n### Notes inside\n- AC2: Guests pay\n\n"
        "## Out of scope\n- Refunds\n"
    )

    def test_auto_finds_acceptance_criteria(self):
        part = select_section(self.ISSUE)
        self.assertIn("AC1", part)
        self.assertIn("AC2", part)
        self.assertNotIn("Refunds", part)
        self.assertNotIn("3 days", part)

    def test_vietnamese_and_bold_headings(self):
        self.assertIn("AC1", select_section("**Tiêu chí chấp nhận**\n- AC1: x\n\n**Ghi chú**\n- y\n"))
        self.assertNotIn("- y", select_section("**Tiêu chí chấp nhận**\n- AC1: x\n\n**Ghi chú**\n- y\n"))

    def test_find_section_reports_absence(self):
        self.assertIsNone(find_section("- just bullets"))
        self.assertIsNotNone(find_section(self.ISSUE))

    def test_named_section_and_fallback(self):
        self.assertIn("Refunds", select_section(self.ISSUE, "Out of scope"))
        self.assertEqual(select_section("- just bullets"), "- just bullets")
        with self.assertRaises(ValueError):
            select_section(self.ISSUE, "Missing")

    def test_heading_variants(self):
        for heading in ("## ✅ Acceptance Criteria", "## 3. Acceptance criteria", "## User acceptance criteria",
                        "Acceptance criteria:", "<h2>Acceptance criteria</h2>", "**Acceptance Criteria:**",
                        "### Definition of done"):
            with self.subTest(heading):
                self.assertEqual(find_section(heading + "\n- x").strip(), "- x")
        self.assertIsNone(find_section("## Acceptance testing notes\n- x"))
        self.assertIsNone(find_section("```\n## Acceptance criteria\n```\n- x"))

    def test_real_heading_beats_a_mention(self):
        text = "This changes acceptance criteria for:\n- billing\n\n## Acceptance criteria\n- x"
        self.assertEqual(find_section(text).strip(), "- x")

    def test_labels_and_criteria_inside_a_section_do_not_end_it(self):
        self.assertIn("- y", find_section("**Acceptance criteria**\n**AC1**\n- x\nRefunds:\n- y"))

    def test_versions_are_compared_like_with_like(self):
        self.assertEqual(select_sections(["- a"], "## Acceptance criteria\n- a"),
                         (["- a"], "## Acceptance criteria\n- a"))
        self.assertEqual(self.said(select_sections(["- a"], "## Rules\n- a", "Rules")), ([""], "- a"))
        with self.assertRaises(ValueError):
            select_sections(["- a"], "- b", "Rules")

    def test_a_version_with_no_text_has_an_empty_section(self):
        story = "## Acceptance criteria\n- a\n## Notes\n- b\n"
        self.assertEqual(self.said(select_sections([""], story)), ([""], "- a"))
        self.assertEqual(self.said(select_sections([story], "")), (["- a"], ""))

    @staticmethod
    def said(sections):
        """What select_sections() kept, without the blank lines that hold the line numbers."""
        olds, new = sections
        return [o.strip() for o in olds], new.strip()

    def criteria(self, document):
        return [(c.text, c.line) for c in parse_criteria(find_section(document))]

    def test_every_criteria_section_is_read_with_the_files_line_numbers(self):
        story = ("# Checkout\n\n## Story 1\n### Acceptance criteria\n- A\n\n"
                 "## Story 2\n### Acceptance criteria\n- B\n")
        self.assertEqual(self.criteria(story), [("A", 5), ("B", 9)])
        kiro = ("## Requirements\n\n### Requirement 1\n#### Acceptance Criteria\n1. WHEN a THE SYSTEM SHALL b\n\n"
                "### Requirement 2\n#### Acceptance Criteria\n1. WHEN c THE SYSTEM SHALL d\n")
        self.assertEqual([line for _, line in self.criteria(kiro)], [5, 9])

    def test_headings_that_name_the_story_count_and_mentions_do_not(self):
        story = ("## How we write acceptance criteria\n- note\n## Acceptance criteria - refunds\n- A\n"
                 "## Story 2: acceptance criteria\n- B\n## Acceptance criteria for guests\n- C\n")
        self.assertEqual([t for t, _ in self.criteria(story)], ["A", "B", "C"])
        only_mentions = "## Shipping acceptance criteria\n- A\n## Refund acceptance criteria\n- B\n"
        self.assertEqual([t for t, _ in self.criteria(only_mentions)], ["A", "B"])

    def test_a_scenario_does_not_swallow_the_next_section(self):
        story = ("## Acceptance criteria\nScenario: free\n  When I pay\n  Then it ships\n"
                 "## Notes\n- n\n## Acceptance criteria (refunds)\nRefunds take 7 days\n")
        self.assertEqual([t for t, _ in self.criteria(story)], ["free When I pay Then it ships", "Refunds take 7 days"])

    def test_a_heading_inside_a_comment_is_not_a_section(self):
        issue = "<!--\n## Acceptance criteria\n- hint\n-->\n## Acceptance criteria\n- A\n"
        self.assertEqual(self.criteria(issue), [("A", 6)])


class UrlTests(unittest.TestCase):
    def test_graphql_url(self):
        for api, want in (("https://api.github.com", "https://api.github.com/graphql"),
                          ("https://ghe.example/api/v3", "https://ghe.example/api/graphql")):
            with mock.patch.dict("os.environ", {"GITHUB_API_URL": api}):
                os.environ.pop("GITHUB_GRAPHQL_URL", None)
                self.assertEqual(github._graphql_url(), want)


class HistoryTests(unittest.TestCase):
    def test_earlier_texts(self):
        self.assertEqual(earlier_texts([("1", "a"), ("2", "b"), ("3", "a"), ("4", "c")], "c"), ["a", "b"])

    def test_no_new_comment_when_only_updating(self):
        with mock.patch.object(github, "request", return_value=[]) as req:
            upsert_comment("a", "b", 3, "report", tok="t", create=False)
        self.assertEqual([c[0][0] for c in req.call_args_list], ["GET"])
