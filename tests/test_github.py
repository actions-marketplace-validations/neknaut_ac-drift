import unittest
from unittest import mock

from ac_drift import github
from ac_drift.github import find_section, issue_revisions, parse_issue_ref, pick_old, select_section, upsert_comment


class RefTests(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(parse_issue_ref("acme/shop#42"), ("acme", "shop", 42))
        self.assertEqual(parse_issue_ref("https://github.com/acme/shop/issues/42"), ("acme", "shop", 42))
        self.assertEqual(parse_issue_ref("https://github.com/acme/shop/pull/7/"), ("acme", "shop", 7))
        with self.assertRaises(ValueError):
            parse_issue_ref("shop#42")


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
                return [{"id": 5, "body": "hi"}, {"id": 9, "body": github.COMMENT_MARKER + "\nold"}]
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
