"""Read acceptance criteria from GitHub issues, and post results back as a comment.

Uses only the standard library. A token comes from GITHUB_TOKEN / GH_TOKEN, or from
the GitHub CLI (`gh auth token`) when it is installed and signed in.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple

from .text import fold

COMMENT_MARKER = "<!-- ac-drift -->"

_REF_RE = re.compile(
    r"^(?:https?://[^/]+/)?(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)(?:#|/issues/|/pull/)(?P<number>\d+)/?$"
)


class GitHubError(RuntimeError):
    pass


def parse_issue_ref(ref: str) -> Tuple[str, str, int]:
    """'owner/repo#12' or 'https://github.com/owner/repo/issues/12' -> (owner, repo, 12)."""
    m = _REF_RE.match(ref.strip())
    if not m:
        raise ValueError(f"not an issue reference: {ref!r} (expected owner/repo#123 or an issue URL)")
    return m.group("owner"), m.group("repo"), int(m.group("number"))


def token() -> str:
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(name):
            return os.environ[name]
    if shutil.which("gh"):
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    raise GitHubError("no GitHub token: set GITHUB_TOKEN or sign in with `gh auth login`")


def _api_url() -> str:
    return os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")


def request(method: str, url: str, tok: str, body: Optional[dict] = None) -> Any:
    """One GitHub API call. Kept in one place so tests can replace it."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {tok}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "ac-drift",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        raise GitHubError(f"{method} {url} failed: {exc.code} {detail}") from None
    except urllib.error.URLError as exc:
        raise GitHubError(f"{method} {url} failed: {exc.reason}") from None
    return json.loads(raw) if raw else None


_REVISIONS_QUERY = """
query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    issueOrPullRequest(number: $number) {
      ... on Issue { body createdAt
        newest: userContentEdits(first: 100) { nodes { editedAt deletedAt diff } }
        oldest: userContentEdits(last: 1) { nodes { editedAt deletedAt diff } } }
      ... on PullRequest { body createdAt
        newest: userContentEdits(first: 100) { nodes { editedAt deletedAt diff } }
        oldest: userContentEdits(last: 1) { nodes { editedAt deletedAt diff } } }
    }
  }
}
"""

Revision = Tuple[str, str]  # (ISO time the text became current, body)


def issue_revisions(owner: str, repo: str, number: int, tok: Optional[str] = None) -> List[Revision]:
    """Every known version of an issue's body, oldest first.

    GitHub returns each edit's full body in ``diff``, newest first; the oldest entry is
    the text the issue was created with.
    """
    tok = tok or token()
    url = os.environ.get("GITHUB_GRAPHQL_URL", _api_url() + "/graphql")
    data = request("POST", url, tok, {
        "query": _REVISIONS_QUERY, "variables": {"owner": owner, "repo": repo, "number": number},
    })
    if data.get("errors"):
        raise GitHubError("; ".join(e.get("message", "?") for e in data["errors"]))
    item = ((data.get("data") or {}).get("repository") or {}).get("issueOrPullRequest")
    if not item:
        raise GitHubError(f"{owner}/{repo}#{number} not found")

    nodes = list(reversed(item["newest"]["nodes"]))
    oldest = item["oldest"]["nodes"]
    if oldest and (not nodes or oldest[0]["editedAt"] != nodes[0]["editedAt"]):
        nodes = oldest + nodes  # more than 100 edits: keep the original text
    revisions = [(n["editedAt"], n["diff"] or "") for n in nodes if not n.get("deletedAt")]
    if not revisions:
        revisions = [(item["createdAt"], item["body"] or "")]
    if revisions[-1][1] != (item["body"] or ""):
        revisions.append((datetime.now(timezone.utc).isoformat(), item["body"] or ""))
    return revisions


def _parse_time(value: str) -> datetime:
    value = value.strip().replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        value += "T23:59:59+00:00"
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def pick_old(revisions: List[Revision], which: str = "previous") -> str:
    """The body to compare against the current one: 'previous', 'first', or as of a date."""
    if which == "previous":
        return revisions[-2][1] if len(revisions) > 1 else revisions[-1][1]
    if which == "first":
        return revisions[0][1]
    when = _parse_time(which)
    older = [body for at, body in revisions if _parse_time(at) <= when]
    return older[-1] if older else ""


# -- comments -------------------------------------------------------------------------


def upsert_comment(owner: str, repo: str, number: int, body: str, tok: Optional[str] = None) -> str:
    """Create the ac-drift comment on an issue or PR, or update the one already there."""
    tok = tok or token()
    body = f"{COMMENT_MARKER}\n{body}"
    base = f"{_api_url()}/repos/{owner}/{repo}"
    page = 1
    while True:
        comments = request("GET", f"{base}/issues/{number}/comments?per_page=100&page={page}", tok) or []
        for c in comments:
            if COMMENT_MARKER in (c.get("body") or ""):
                request("PATCH", f"{base}/issues/comments/{c['id']}", tok, {"body": body})
                return "updated"
        if len(comments) < 100:
            break
        page += 1
    request("POST", f"{base}/issues/{number}/comments", tok, {"body": body})
    return "created"


# -- picking the criteria out of a larger document ------------------------------------

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_BOLD_HEADING_RE = re.compile(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__)\s*:?\s*$")
_AC_TITLES = ("acceptance criteria", "acceptance criterion", "acceptance", "tieu chi chap nhan",
              "dieu kien chap nhan", "definition of done", "ac")


def find_section(text: str, wanted: Optional[str] = None) -> Optional[str]:
    """The text under the acceptance-criteria heading, or None if there is no such heading.

    ``wanted`` picks a heading by name; without it, the first heading that looks like
    "Acceptance criteria" (in English or Vietnamese) is used.
    """
    lines = text.splitlines()
    titles = (fold(wanted).strip(),) if wanted else _AC_TITLES
    start = level = None
    for i, line in enumerate(lines):
        m = _HEADING_RE.match(line)
        bold = None if m else _BOLD_HEADING_RE.match(line)
        if not (m or bold):
            continue
        title = fold((m.group(2) if m else bold.group(1))).strip(" :")
        this_level = len(m.group(1)) if m else 7
        if start is not None:
            if this_level <= level:
                return "\n".join(lines[start:i])
            continue
        if any(title == t or (len(t) > 3 and title.startswith(t)) for t in titles):
            start, level = i + 1, this_level
    if start is not None:
        return "\n".join(lines[start:])
    return None


def select_section(text: str, wanted: Optional[str] = None) -> str:
    """The acceptance-criteria part of a document, or all of it when there is no such heading.

    A heading asked for by name must exist.
    """
    found = find_section(text, wanted)
    if found is not None:
        return found
    if wanted:
        raise ValueError(f"no heading named {wanted!r}")
    return text
