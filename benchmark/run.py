"""Measure ac-drift on the labelled cases: python benchmark/run.py [--min-confidence low]"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from typing import List, Set, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "benchmark")]

from ac_drift import analyze  # noqa: E402
from cases import CASES, Case  # noqa: E402


def flagged(case: Case, min_confidence: str) -> Set[str]:
    with tempfile.TemporaryDirectory() as tmp:
        for name, body in case.files.items():
            path = os.path.join(tmp, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
        result = analyze(case.old, case.new, tmp, min_confidence=min_confidence)
    return {f.test for f in result.findings()}


def measure(min_confidence: str = "medium") -> Tuple[int, int, int, List[str]]:
    """(stale tests found, wrong reports, stale tests missed, one line per mistake)."""
    found = wrong = missed = 0
    notes: List[str] = []
    for case in CASES:
        got, want = flagged(case, min_confidence), set(case.stale)
        found += len(got & want)
        wrong += len(got - want)
        missed += len(want - got)
        notes += [f"wrong   {case.name}: {t}" for t in sorted(got - want)]
        notes += [f"missed  {case.name}: {t}" for t in sorted(want - got)]
    return found, wrong, missed, notes


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--min-confidence", choices=["low", "medium", "high"], default="medium")
    level = p.parse_args().min_confidence
    found, wrong, missed, notes = measure(level)
    print("\n".join(notes))
    print(f"{len(CASES)} cases at {level}: {found} of {found + missed} stale tests found, {wrong} wrong reports")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
