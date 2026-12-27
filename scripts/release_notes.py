"""Print the CHANGELOG.md section for one version, for the GitHub release body.

    python scripts/release_notes.py 0.2.0
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def notes(version: str, changelog: str) -> str:
    pattern = re.compile(r"^## \[" + re.escape(version) + r"\][^\n]*\n(.*?)(?=^## \[|^\[[^\]]+\]: |\Z)", re.M | re.S)
    m = pattern.search(changelog)
    return m.group(1).strip() if m else ""


def main() -> int:
    version = sys.argv[1].lstrip("v")
    path = os.path.join(ROOT, "CHANGELOG.md")
    text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    body = notes(version, text)
    print(body or f"Release {version}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
