"""Command line entry point: ``ac-drift OLD NEW`` or ``ac-drift --ac FILE --base REF``."""
from __future__ import annotations

import argparse
import codecs
import json
import os
import re
import subprocess
import sys
from typing import List, Optional, TextIO, Tuple

from . import __version__
from .analyze import CONFIDENCE, analyze_history
from .coverage import cover, render
from .github import GitHubError, earlier_texts, issue_revisions, parse_issue_ref, pick_old, select_section, select_sections
from .report import render_json, render_markdown, render_text


class InputError(Exception):
    """Bad input: reported in one line, exit code 2."""


def _decode(data: bytes, name: str) -> str:
    """UTF-8, or UTF-16 with a byte order mark (what ``>`` writes in Windows PowerShell 5.1)."""
    utf16 = data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)
    try:
        return data.decode("utf-16" if utf16 else "utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise InputError(f"{name} is not UTF-8 text") from None


def _read(path: str) -> str:
    if path == "-":
        stream = getattr(sys.stdin, "buffer", None)
        data = stream.read() if stream is not None else sys.stdin.read().encode("utf-8")
        return _decode(data, "standard input")
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror or exc}") from None
    return _decode(data, path)


def _windows_ansi() -> bool:
    """Ask the Windows console to understand ANSI colours. False if it cannot."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # standard output
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (AttributeError, ImportError, OSError):
        return False


def use_color(choice: str, stream: TextIO) -> bool:
    """--color: always, never, or auto (a terminal, unless NO_COLOR is set or TERM is dumb; FORCE_COLOR forces it)."""
    if choice != "auto":
        if choice == "always" and sys.platform == "win32":
            _windows_ansi()
        return choice == "always"
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    isatty = getattr(stream, "isatty", None)
    if not (isatty and isatty()) or os.environ.get("TERM") == "dumb":
        return False
    return sys.platform != "win32" or _windows_ansi()


def _git(args: List[str], cwd: str) -> subprocess.CompletedProcess:
    if not os.path.isdir(cwd):
        raise InputError(f"no such folder: {cwd}")
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True)
    except OSError as exc:
        raise InputError(f"cannot run git: {exc.strerror or exc}") from None


def _has_commit(ref: str, folder: str) -> bool:
    return _git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], folder).returncode == 0


def _fetch_missing(ref: str, folder: str) -> bool:
    """A shallow checkout (actions/checkout fetches one commit) may lack the old version: fetch
    just that commit, or deepen the history for HEAD~N. True if something was fetched."""
    shallow = _git(["rev-parse", "--is-shallow-repository"], folder)
    if shallow.returncode != 0 or shallow.stdout.decode().strip() != "true":
        return False
    relative = re.fullmatch(r"HEAD(?:~(\d*)|(\^+))", ref)
    if relative:
        depth = int(relative.group(1) or 1) if relative.group(2) is None else len(relative.group(2))
        args = ["fetch", "--no-tags", "--quiet", f"--deepen={depth}", "origin"]
    elif re.fullmatch(r"[0-9a-f]{7,40}", ref):
        args = ["fetch", "--no-tags", "--quiet", "--depth=1", "origin", ref]
    elif ref.startswith("origin/") and re.fullmatch(r"[\w./-]+", ref):
        branch = ref[len("origin/"):]
        args = ["fetch", "--no-tags", "--quiet", "--depth=1", "origin", f"+{branch}:refs/remotes/origin/{branch}"]
    else:
        return False
    return _git(args, folder).returncode == 0


def git_show(ref: str, path: str) -> Optional[str]:
    """File contents at ``ref``; None if the file was not there."""
    abspath = os.path.abspath(path)
    folder = os.path.dirname(abspath)
    while not os.path.isdir(folder) and folder != os.path.dirname(folder):
        folder = os.path.dirname(folder)  # removed from the checkout, or misspelled
    # Ask git where the folder sits in the repo instead of comparing paths ourselves:
    # symlinks and Windows short names (RUNNER~1) make path arithmetic unreliable.
    prefix = _git(["rev-parse", "--show-prefix"], folder)
    if prefix.returncode != 0:
        raise InputError(f"{path} is not inside a git repository")
    rel = prefix.stdout.decode().strip() + os.path.relpath(abspath, folder).replace(os.sep, "/")
    # A commit missing from a shallow clone looks like a file missing from the commit ("exists on
    # disk, but not in ..."), so make sure the commit is there before trusting that answer.
    if not _has_commit(ref, folder) and not (_fetch_missing(ref, folder) and _has_commit(ref, folder)):
        shallow = _git(["rev-parse", "--is-shallow-repository"], folder).stdout.decode().strip() == "true"
        hint = (": this is a shallow clone, fetch more history (actions/checkout with fetch-depth: 0)"
                if shallow else "")
        raise InputError(f"{ref} is not a commit in this repository{hint}")
    shown = _git(["show", f"{ref}:{rel}"], folder)
    if shown.returncode != 0:
        err = shown.stderr.decode(errors="replace").strip()
        if "does not exist" in err or "exists on disk, but not in" in err:
            return None
        raise InputError(f"git show {ref}:{rel} failed: {err}")
    return _decode(shown.stdout, f"{ref}:{rel}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ac-drift",
        description="Find tests that still assert acceptance criteria that have changed.",
        epilog="examples:\n"
               "  ac-drift story-v1.md story-v2.md --repo .\n"
               "  git show main:docs/checkout.md | ac-drift - docs/checkout.md\n"
               "  ac-drift --ac docs/checkout.md --base origin/main --format md\n"
               "  ac-drift --issue acme/shop#42 --repo .\n"
               "  ac-drift --coverage docs/checkout.md --repo .        (which criteria have no test)\n"
               "  ac-drift --hook pre-commit specs/login/spec.md   (see docs/agents.md)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("old", nargs="?", help="file with the old acceptance criteria (- reads standard input)")
    p.add_argument("new", nargs="?", help="file with the new acceptance criteria (- reads standard input)")
    p.add_argument("--ac", metavar="FILE", help="AC file tracked in git: compare --base with the working tree (or --head)")
    p.add_argument("--base", default="HEAD", metavar="REF", help="git ref holding the old AC (default: HEAD)")
    p.add_argument("--head", metavar="REF", help="git ref holding the new AC (default: the file on disk)")
    p.add_argument("--issue", metavar="OWNER/REPO#N",
                   help="GitHub issue or PR: compare its body with an earlier version (needs a token or `gh`)")
    p.add_argument("--issue-old", default="all", metavar="WHICH",
                   help="earlier version to compare with: all (default), previous, first, or a date like 2026-12-01")
    p.add_argument("--section", metavar="HEADING",
                   help='only read what is under headings with this name (default: "Acceptance criteria" headings if any)')
    p.add_argument("--repo", "-C", default=".", metavar="DIR", help="where to look for tests (default: .)")
    p.add_argument("--include", action="append", default=[], metavar="GLOB", help="scan these files as tests (repeatable)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="skip these files (repeatable)")
    p.add_argument("--glossary", metavar="JSON", help='extra word mappings, e.g. {"đơn hàng": "order"}')
    p.add_argument("--format", "-f", choices=["text", "md", "json"], default="text")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto",
                   help="colour the text report (default: auto, in a terminal unless NO_COLOR is set)")
    p.add_argument("--min-confidence", choices=["low", "medium", "high"], default="medium",
                   help="hide weaker findings (default: medium)")
    p.add_argument("--fail-on", choices=["never", "low", "medium", "high"], default="never",
                   help="exit 1 when a finding at this level or above exists (for CI)")
    p.add_argument("--coverage", action="store_true",
                   help="instead of drift, list which criteria of one spec (OLD, --ac or --issue) have a test")
    p.add_argument("--fail-uncovered", action="store_true",
                   help="with --coverage: exit 1 when a criterion has no test of it")
    p.add_argument("--version", action="version", version=f"ac-drift {__version__}")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass

    argv = sys.argv[1:] if argv is None else list(argv)
    if any(a == "--hook" or a.startswith("--hook=") for a in argv):
        from .hook import main as hook_main  # imported here: the hook uses this module

        return hook_main(argv)

    parser = build_parser()
    args = parser.parse_args(argv)

    sources = sum(bool(x) for x in (args.ac, args.issue, args.old or args.new))
    if sources > 1:
        parser.error("use only one of: OLD NEW, --ac FILE, --issue REF")
    if args.old == "-" and args.new == "-":
        parser.error("only one of OLD and NEW can be - (standard input)")
    if args.coverage and (args.new or args.fail_on != "never"):
        parser.error("--coverage reads one spec and finds no drift: give one file, and use --fail-uncovered")
    if args.fail_uncovered and not args.coverage:
        parser.error("--fail-uncovered goes with --coverage")
    try:
        old_texts, new_text = _load(parser, args)
    except InputError as exc:
        parser.exit(2, f"ac-drift: {exc}\n")

    try:
        if args.coverage:
            new_text = select_section(new_text, args.section)
        else:
            old_texts, new_text = select_sections(old_texts, new_text, args.section)
    except ValueError as exc:
        parser.exit(2, f"ac-drift: {exc}\n")

    glossary = None
    if args.glossary:
        try:
            glossary = json.loads(_read(args.glossary))
        except (InputError, ValueError) as exc:
            parser.exit(2, f"ac-drift: --glossary: {exc}\n")
        if not isinstance(glossary, dict) or not all(isinstance(v, str) for v in glossary.values()):
            parser.error('--glossary must be a JSON object of words, such as {"basket": "cart"}')
    return _run(parser, args, old_texts, new_text, glossary)


def _load(parser: argparse.ArgumentParser, args: argparse.Namespace) -> Tuple[List[str], str]:
    """(earlier versions, newest first; current version)."""
    if args.issue:
        try:
            owner, repo, number = parse_issue_ref(args.issue)
            revisions = issue_revisions(owner, repo, number)
            new_text = revisions[-1][1]
            if args.coverage:
                return [], new_text
            if len(revisions) == 1:
                print(f"ac-drift: {args.issue} has never been edited, nothing to compare", file=sys.stderr)
            if args.issue_old == "all":
                return earlier_texts(revisions, new_text) or [new_text], new_text
            old_text = pick_old(revisions, args.issue_old)
        except (ValueError, GitHubError) as exc:
            parser.exit(2, f"ac-drift: {exc}\n")
    elif args.ac and args.coverage:
        new = git_show(args.head, args.ac) if args.head else _read(args.ac)
        if new is None:
            raise InputError(f"{args.ac} is not in {args.head}")
        return [], new
    elif args.coverage and args.old:
        return [], _read(args.old)
    elif args.ac:
        old = git_show(args.base, args.ac)
        new = git_show(args.head, args.ac) if args.head else _read(args.ac)
        if old is None and new is None:  # a typo would otherwise read as "nothing changed"
            raise InputError(f"{args.ac} is in neither {args.base} nor {args.head}")
        old_text, new_text = old or "", new or ""
    elif args.old and args.new:
        old_text, new_text = _read(args.old), _read(args.new)
    else:
        parser.error("give OLD and NEW files, --ac FILE or --issue REF")
    return [old_text], new_text


def _run(parser: argparse.ArgumentParser, args: argparse.Namespace, old_texts: List[str], new_text: str,
         glossary: Optional[dict]) -> int:
    if not os.path.exists(args.repo):
        parser.error(f"--repo {args.repo} does not exist")
    if args.coverage:
        cov = cover(new_text, args.repo, include=args.include, exclude=args.exclude, glossary=glossary)
        name = args.ac or args.issue or (args.old if args.old != "-" else "")
        sys.stdout.write(render(cov, args.format, name, color=args.format == "text" and use_color(args.color, sys.stdout)))
        return 1 if args.fail_uncovered and cov.count("tested") < len(cov.items) else 0

    # Failing on something the report hides would be a riddle, so --fail-on also shows it.
    min_confidence = args.min_confidence
    if args.fail_on != "never" and CONFIDENCE[args.fail_on] < CONFIDENCE[min_confidence]:
        min_confidence = args.fail_on

    result = analyze_history(old_texts, new_text, args.repo, include=args.include, exclude=args.exclude,
                             glossary=glossary, min_confidence=min_confidence)

    if args.format == "text":
        sys.stdout.write(render_text(result, color=use_color(args.color, sys.stdout)))
    else:
        sys.stdout.write({"md": render_markdown, "json": render_json}[args.format](result))

    if args.fail_on != "never":
        floor = CONFIDENCE[args.fail_on]
        if any(CONFIDENCE[f.confidence] >= floor for f in result.findings()):
            return 1
    return 0
