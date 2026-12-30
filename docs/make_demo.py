"""Render docs/demo.svg: an animated terminal running ac-drift on examples/shipping.

The output, colours included, is produced by running the real tool with --color always,
so regenerate after changing the report format or its colours:

    python docs/make_demo.py
"""
from __future__ import annotations

import html
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from ac_drift.report import STYLES, strip_ansi  # noqa: E402

DEMO = os.path.join(ROOT, "examples", "shipping")
OUT = os.path.join(ROOT, "docs", "demo.svg")
COMMAND = "ac-drift ac/v1.md ac/v2.md --repo ."

FONT = 14
LINE = 20
CHAR = 8.43  # advance width of a 14px monospace glyph
PAD_X, PAD_TOP, PAD_BOTTOM = 20, 52, 20
TYPE_START, TYPE_SPEED = 0.4, 0.035  # seconds
OUTPUT_START_GAP, LINE_GAP = 0.5, 0.06

COLORS = {
    "fg": "#d6deeb", "muted": "#7f8ea3", "prompt": "#82aaff", "high": "#ff6b6b",
    "medium": "#ffcb6b", "low": "#82aaff", "add": "#addb67", "del": "#ef6f6c", "accent": "#7fdbca", "bg": "#011627",
}
ROLE_OF = {code: role for role, code in STYLES.items()}  # ANSI code -> colour role
ANSI_RE = re.compile(r"\x1b\[([0-9;]*)m")


def run() -> list:
    env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-m", "ac_drift", *COMMAND.split()[1:], "--color", "always"], cwd=DEMO,
                         capture_output=True, text=True, encoding="utf-8", env=env, check=True)
    return out.stdout.rstrip("\n").splitlines()


def spans(line: str) -> str:
    """Turn one line of ANSI-coloured output into <tspan>s."""
    parts, role, pos = [], "fg", 0
    for m in ANSI_RE.finditer(line):
        parts.append((line[pos:m.start()], role))
        role, pos = ROLE_OF.get(m.group(1), "fg"), m.end()
    parts.append((line[pos:], role))
    return "".join(f'<tspan fill="{COLORS[r]}">{html.escape(text)}</tspan>' for text, r in parts if text)


def render(lines: list) -> str:
    cols = max(len(COMMAND) + 2, *(len(strip_ansi(l)) for l in lines))
    width = round(cols * CHAR + 2 * PAD_X)
    height = PAD_TOP + (len(lines) + 1) * LINE + PAD_BOTTOM
    typed_end = TYPE_START + len(COMMAND) * TYPE_SPEED
    cmd_width = round(len(COMMAND) * CHAR + 2)
    y0 = PAD_TOP
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="{FONT}">',
        "<title>ac-drift finding tests that still assert changed acceptance criteria</title>",
        f'<rect width="{width}" height="{height}" rx="10" fill="{COLORS["bg"]}"/>',
        '<circle cx="20" cy="18" r="6" fill="#ff5f57"/><circle cx="40" cy="18" r="6" fill="#febc2e"/>'
        '<circle cx="60" cy="18" r="6" fill="#28c840"/>',
        f'<text x="{width / 2}" y="22" text-anchor="middle" fill="{COLORS["muted"]}" font-size="12">examples/shipping</text>',
        f'<clipPath id="typing"><rect x="{PAD_X + 2 * CHAR}" y="{y0 - 16}" height="22" width="0">'
        f'<animate attributeName="width" from="0" to="{cmd_width}" begin="{TYPE_START}s" '
        f'dur="{typed_end - TYPE_START:.2f}s" fill="freeze" calcMode="discrete" '
        f'values="{";".join(str(round(i * CHAR)) for i in range(len(COMMAND) + 1))}"/></rect></clipPath>',
        f'<text x="{PAD_X}" y="{y0}"><tspan fill="{COLORS["prompt"]}">$ </tspan>'
        f'<tspan fill="{COLORS["fg"]}" clip-path="url(#typing)">{html.escape(COMMAND)}</tspan></text>',
    ]
    start = typed_end + OUTPUT_START_GAP
    for i, line in enumerate(lines):
        if not strip_ansi(line).strip():
            continue
        y = y0 + (i + 1) * LINE
        begin = start + i * LINE_GAP
        parts.append(
            f'<text x="{PAD_X}" y="{y}" xml:space="preserve" opacity="0">{spans(line)}'
            f'<set attributeName="opacity" to="1" begin="{begin:.2f}s" fill="freeze"/></text>'
        )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main() -> None:
    svg = render(run())
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)
    print(f"wrote {os.path.relpath(OUT, ROOT)}")


if __name__ == "__main__":
    main()
