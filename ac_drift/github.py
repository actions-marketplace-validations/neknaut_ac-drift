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

from .criteria import _COMMENT, SECTION_BREAK
from .text import fold

COMMENT_MARKER = "<!-- ac-drift -->"

_REF_RE = re.compile(  # a URL may carry what the browser adds: /files, ?query, #issuecomment-1
    r"^(?:https?://[^/]+/)?(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+)(?:#|/issues/|/pull/)(?P<number>\d+)"
    r"(?:/(?:files|commits|checks|changes))?/?(?:[?#]\S*)?$"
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


def _graphql_url() -> str:
    if os.environ.get("GITHUB_GRAPHQL_URL"):
        return os.environ["GITHUB_GRAPHQL_URL"]
    # GitHub Enterprise Server: REST is /api/v3 but GraphQL is /api/graphql.
    return re.sub(r"/v3$", "", _api_url()) + "/graphql"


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
    except OSError as exc:  # URLError, and timeouts while reading
        raise GitHubError(f"{method} {url} failed: {getattr(exc, 'reason', exc)}") from None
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
    url = _graphql_url()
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


def earlier_texts(revisions: List[Revision], current: str) -> List[str]:
    """Every distinct earlier body, newest first, without the current one."""
    out: List[str] = []
    for _, body in reversed(revisions):
        if body != current and body not in out:
            out.append(body)
    return out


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


def _is_ours(comment: dict) -> bool:
    """Anyone can paste the marker; only update comments from a bot or from the repo's own people."""
    return ((comment.get("user") or {}).get("type") == "Bot"
            or comment.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR"))


def upsert_comment(owner: str, repo: str, number: int, body: str, tok: Optional[str] = None,
                   create: bool = True) -> str:
    """Create the ac-drift comment on an issue or PR, or update the one already there.

    With ``create=False`` only an existing comment is touched.
    """
    tok = tok or token()
    body = f"{COMMENT_MARKER}\n{body}"
    base = f"{_api_url()}/repos/{owner}/{repo}"
    page = 1
    while True:
        comments = request("GET", f"{base}/issues/{number}/comments?per_page=100&page={page}", tok) or []
        for c in comments:
            if (c.get("body") or "").startswith(COMMENT_MARKER) and _is_ours(c):
                request("PATCH", f"{base}/issues/comments/{c['id']}", tok, {"body": body})
                return "updated"
        if len(comments) < 100:
            break
        page += 1
    if not create:
        return "no"
    request("POST", f"{base}/issues/{number}/comments", tok, {"body": body})
    return "created"


# -- picking the criteria out of a larger document ------------------------------------

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
_HTML_HEADING_RE = re.compile(r"^\s*<h([1-6])[^>]*>(.*?)</h\1>\s*$", re.I)
_BOLD_HEADING_RE = re.compile(r"^\s*(?:\*\*|__)(.+?)(?:\*\*|__)\s*:?\s*$")
_PLAIN_HEADING_RE = re.compile(r"^\s*([^\s|>*+-][^|]{1,60}):\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_CRITERION_RE = re.compile(r"^(?:ac|sc|req|r|us|tc|scenario)[-_ .]?\d", re.I)
_BOLD_LEVEL = 7

# Tried in order, so "Definition of done" is only used when nothing is called acceptance criteria.
_AC_TITLES = (  # headings in the first group win over those in the next one
    (re.compile(r"\bacceptance criteri(?:a|on)\b|\btieu chi (?:chap nhan|nghiem thu)\b|\bdieu kien chap nhan\b"),
     re.compile(r"^(?:acceptance|acs?)$")),
    (re.compile(r"^definition of done\b"),),
)
# What may stand around the words in a heading that is about the criteria, not merely about
# criteria in general: "Story 2: ACs", "US-12 acceptance criteria", "Acceptance criteria - refunds".
_BEFORE_TITLE = re.compile(r"(?:[-–—:|(\[]|^(?:user )?(?:story|us|feature|epic)\s*#?[\w.-]*\d[\w.-]*)$")
_AFTER_TITLE = re.compile(r"[-–—:|(\[]|(?:for|of|cho)\b")


def _title(text: str) -> str:
    """'3. ✅ Acceptance Criteria:' -> 'acceptance criteria'."""
    return re.sub(r"^[\W\d_]+|[\W_]+$", "", fold(re.sub(r"<[^>]+>", "", text)))


def _headings(lines: List[str]) -> List[Tuple[int, int, str, bool]]:
    """(line index, level, title, plain) for each heading outside code fences."""
    out: List[Tuple[int, int, str, bool]] = []
    fenced = False
    for i, line in enumerate(lines):
        if _FENCE_RE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = _HEADING_RE.match(line)
        if m:
            out.append((i, len(m.group(1)), _title(m.group(2)), False))
            continue
        m = _HTML_HEADING_RE.match(line)
        if m:
            out.append((i, int(m.group(1)), _title(m.group(2)), False))
            continue
        m = _BOLD_HEADING_RE.match(line)
        if m:
            out.append((i, _BOLD_LEVEL, _title(m.group(1)), False))
            continue
        m = _PLAIN_HEADING_RE.match(line)
        if m:
            out.append((i, _BOLD_LEVEL, _title(m.group(1)), True))
    return out


def _about(pattern: "re.Pattern[str]", title: str) -> bool:
    """"Refunds: acceptance criteria" is about them; "How we write acceptance criteria" is not."""
    m = pattern.search(title)
    if not m:
        return False
    before, after = title[:m.start()].rstrip(), title[m.end():].lstrip()
    return (not before or bool(_BEFORE_TITLE.search(before))) and (not after or bool(_AFTER_TITLE.match(after)))


def _matching(headings: List[Tuple[int, int, str, bool]], wanted: Optional[str]) -> List[int]:
    """Positions in ``headings`` of those that introduce the criteria."""
    found: List[int] = []
    if wanted:
        title = _title(wanted)
        hits = [pos for pos, h in enumerate(headings) if title and h[2].startswith(title)]
        found = [pos for pos in hits if headings[pos][2] == title] or hits
    else:
        for patterns in _AC_TITLES:
            hits = [pos for pos, h in enumerate(headings) if any(p.search(h[2]) for p in patterns)]
            if hits:
                # A heading that is about the criteria beats one that merely mentions them.
                found = [pos for pos in hits if any(_about(p, headings[pos][2]) for p in patterns)] or hits
                break
    return [pos for pos in found if not headings[pos][3]] or found  # "...criteria:" lines come last


def find_section(text: str, wanted: Optional[str] = None) -> Optional[str]:
    """The text under the acceptance-criteria headings, or None if there is no such heading.

    Every such section is read (a file may hold several stories), and lines keep their numbers:
    what is outside the sections is blank. ``wanted`` picks headings by name; without it, those
    that look like "Acceptance criteria" (in English or Vietnamese) are used. Markdown, HTML,
    bold-line and "Acceptance criteria:" headings count, with or without an emoji or number in
    front.
    """
    lines = _COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), text).splitlines()
    headings = _headings(lines)
    matches = _matching(headings, wanted)
    if not matches:
        return None
    out = [""] * len(lines)
    for pos in matches:
        start, level, _, _ = headings[pos]
        # "Orders:" or "**AC2**" inside the section are part of it, not the next section.
        end = next((line for line, other, name, plain in headings[pos + 1:]
                    if other <= level and not plain and not _CRITERION_RE.match(name)), len(lines))
        out[start] = SECTION_BREAK
        out[start + 1:end] = lines[start + 1:end]
    return "\n".join(out)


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


def select_sections(olds: List[str], new: str, wanted: Optional[str] = None) -> Tuple[List[str], str]:
    """``select_section`` for several versions of one document, never section against whole.

    When only some versions have the heading, all are compared whole, unless the heading was
    asked for by name: then a version without it counts as empty. So does a version with no
    text at all, such as a file that did not exist yet.
    """
    old_parts = [find_section(t, wanted) for t in olds]
    new_part = find_section(new, wanted)
    parts = old_parts + [new_part]
    if wanted:
        if all(p is None for p in parts):
            raise ValueError(f"no heading named {wanted!r}")
        return [p or "" for p in old_parts], new_part or ""
    if all(p is None for p in parts) or any(p is None and t.strip() for p, t in zip(parts, [*olds, new])):
        return list(olds), new
    return [p or "" for p in old_parts], new_part or ""
