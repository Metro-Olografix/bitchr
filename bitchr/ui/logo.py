"""The start-up logos.

By default a BitchX logo at random (see "BitchX logos" below). BitchR's own
logo, 16 ANSI colours, comes in two sizes: the classic 46 columns for
80-column terminals, and a wide one (92 columns, 11 rows) for today's
terminals. "Bitch" fades from white to blue, row by row; the R, the new
letter, is red.

The wide logo is not drawn by hand: it is the classic logo's filled pixels
doubled in both directions, with the shadow recomputed by the same rule as the
"ANSI Shadow" figlet font (a cell takes a double-line box character from which
of its left, upper and upper-left neighbours are filled). That rule regenerates
the classic logo exactly, so both sizes are the same design.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import List, Optional, Tuple

from .. import __version__

Line = List[Tuple[str, str]]

WIDE_MIN_COLUMNS = 100  # the wide logo needs 92 columns plus a margin

_BITCH = [
    "██████╗  ██╗  ██╗            ██╗     ",
    "██╔══██╗ ╚═╝  ██║            ██║     ",
    "██████╔╝ ██╗ ██████╗  █████╗ ██████╗ ",
    "██╔══██╗ ██║  ██╔══╝ ██╔═══╝ ██╔══██╗",
    "██████╔╝ ██║  ╚████╗ ╚█████╗ ██║  ██║",
    "╚═════╝  ╚═╝   ╚═══╝  ╚════╝ ╚═╝  ╚═╝",
]
_R = [
    "██████╗ ",
    "██╔══██╗",
    "██████╔╝",
    "██╔══██╗",
    "██║  ██║",
    "╚═╝  ╚═╝",
]

# (left, up, up-left) filled -> shadow character
_SHADOW = {(1, 0, 0): "╗", (1, 0, 1): "║", (1, 1, 1): "╔", (0, 1, 1): "═",
           (0, 1, 0): "╚", (0, 0, 1): "╝", (1, 1, 0): "╔", (0, 0, 0): " "}


def _bitmap(rows: List[str]) -> List[List[int]]:
    width = max(len(r) for r in rows)
    return [[1 if c < len(r) and r[c] == "█" else 0 for c in range(width)] for r in rows]


def _scale(bm: List[List[int]], sx: int, sy: int) -> List[List[int]]:
    return [[v for v in row for _ in range(sx)] for row in bm for _ in range(sy)]


def shadow_render(bm: List[List[int]]) -> List[str]:
    """Filled cells as █, the rest as the font's shadow; one extra row and column."""
    def filled(r, c):
        return 1 if 0 <= r < len(bm) and 0 <= c < len(bm[0]) and bm[r][c] else 0
    return ["".join("█" if filled(r, c) else _SHADOW[(filled(r, c - 1), filled(r - 1, c), filled(r - 1, c - 1))]
                    for c in range(len(bm[0]) + 1)).rstrip()
            for r in range(len(bm) + 1)]


def _wide(rows: List[str]) -> List[str]:
    return shadow_render(_scale(_bitmap(rows[:5]), 2, 2))


_FADE_6 = ["fg:ansiwhite bold", "fg:ansibrightcyan", "fg:ansibrightcyan",
           "fg:ansicyan", "fg:ansibrightblue", "fg:ansiblue"]
_RED_6 = ["fg:ansibrightred bold", "fg:ansibrightred", "fg:ansibrightred",
          "fg:ansired", "fg:ansired", "fg:ansired"]
_FADE_11 = ["fg:ansiwhite bold", "fg:ansiwhite bold", "fg:ansibrightcyan", "fg:ansibrightcyan",
            "fg:ansibrightcyan", "fg:ansicyan", "fg:ansicyan", "fg:ansibrightblue",
            "fg:ansibrightblue", "fg:ansiblue", "fg:ansiblue"]
_RED_11 = ["fg:ansibrightred bold", "fg:ansibrightred bold", "fg:ansibrightred", "fg:ansibrightred",
           "fg:ansibrightred", "fg:ansired", "fg:ansired", "fg:ansired", "fg:ansired",
           "fg:ansired", "fg:ansired"]


def _bar(width: int) -> Line:
    return [("fg:ansibrightblue", "░▒▓"), ("fg:ansiblue", "█" * (width - 6)), ("fg:ansibrightblue", "▓▒░")]


def _centered(fragments: Line, width: int) -> Line:
    used = sum(len(t) for _, t in fragments)
    return [("", " " * max(0, (width - used) // 2))] + fragments


def logo_lines(columns: int = 80) -> List[Line]:
    """The logo for a terminal `columns` wide: wide from WIDE_MIN_COLUMNS up."""
    wide = columns >= WIDE_MIN_COLUMNS
    if wide:
        bitch, r, fade, red = _wide(_BITCH), _wide(_R), _FADE_11, _RED_11
        bitch_w = max(len(x) for x in bitch)
        width, gap = 2 + bitch_w + 2 + max(len(x) for x in r), "  "
    else:
        bitch, r, fade, red = _BITCH, _R, _FADE_6, _RED_6
        bitch_w, width, gap = len(_BITCH[0]), 52, " "

    lines: List[Line] = [_bar(width), []]
    for row, (b, rr) in enumerate(zip(bitch, r)):
        lines.append([("", "  "), (fade[row], b.ljust(bitch_w)), ("", gap), (red[row], rr)])
    lines.append([])
    rule = "─" * (6 if wide else 2)
    sub: Line = [("fg:ansiblue", rule), ("fg:ansiwhite", "─ "),
                 ("fg:ansibrightcyan", "Reticulum Relay Chat"), ("fg:ansibrightblack", " · "),
                 ("fg:ansiwhite", f"v{__version__}"), ("fg:ansibrightblack", " · "),
                 ("fg:ansibrightyellow", "LoRa ready"), ("fg:ansiwhite", " ─"),
                 ("fg:ansiblue", rule + ("" if wide else "─"))]
    credit: Line = [("fg:ansibrightblack", "a tribute to BitchX · by NeURo · Metro Olografix")]
    if wide:
        lines.append(_centered(sub, width))
        lines.append(_centered(credit, width))
    else:
        lines.append([("", "  ")] + sub)
        lines.append([("fg:ansibrightblack", "     " + credit[0][1])])
    lines.append([])
    lines.append(_bar(width))
    return lines


# ── BitchX logos ─────────────────────────────────────────────────────────
# The original BitchX start-up art (source/art.c and doc/misc/*.ans of BitchX,
# BSD licence, see logos/CREDITS.md), redrawn to read "BitchR" by kNt
# (shapeless). As in BitchX, one is picked at random at every start.

LOGO_DIR = Path(__file__).resolve().parent.parent / "logos"
SCREEN_RESERVED = 3   # rows taken by the two status bars and the prompt
CAPTION_ROWS = 1      # the line under a BitchX logo


def bx_logos() -> List[Path]:
    """The bundled BitchX logos, in file order."""
    return sorted(p for p in LOGO_DIR.glob("*-BitchR.*") if p.suffix in (".ans", ".asc"))


def bx_name(path: Path) -> str:
    """'22-lutkax-BitchR.ans' -> '22-lutkax'."""
    return path.stem[: -len("-BitchR")] if path.stem.endswith("-BitchR") else path.stem


def find_bx(name: str) -> Path:
    """A bundled logo by number ('22'), by full name ('22-lutkax') or by a
    unique part of it ('lutkax', 'pandur'). ValueError if none or ambiguous."""
    key = name.strip().lower()
    logos = bx_logos()
    if key.isdigit():
        hits = [p for p in logos if bx_name(p).split("-")[0] == key.zfill(2)]
    else:
        hits = [p for p in logos if bx_name(p).lower() == key] or \
               [p for p in logos if key in bx_name(p).lower()]
    if len(hits) != 1:
        what = "no logo" if not hits else f"{len(hits)} logos ({', '.join(bx_name(p) for p in hits)})"
        raise ValueError(f"{what} match '{name}': bitchr --logos lists them")
    return hits[0]


def ansi_file(path) -> List[Line]:
    """A text file as lines of fragments; ANSI colour codes are kept, other
    escape codes dropped, Windows line ends accepted."""
    from prompt_toolkit.formatted_text import ANSI, to_formatted_text

    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read(64 * 1024).replace("\r\n", "\n")
    lines: List[Line] = [[]]
    for style, chunk in to_formatted_text(ANSI(text)):
        parts = chunk.split("\n")
        for i, part in enumerate(parts):
            if i:
                lines.append([])
            if part:
                cur = lines[-1]
                if cur and cur[-1][0] == style:
                    cur[-1] = (style, cur[-1][1] + part)  # merge runs of one style
                else:
                    cur.append((style, part))
    while lines and not lines[-1]:
        lines.pop()
    return lines[:60]


def size(lines: List[Line]) -> Tuple[int, int]:
    """(columns, rows) a logo takes on screen, trailing blanks excluded."""
    width = max((len("".join(t for _, t in ln).rstrip()) for ln in lines), default=0)
    return width, len(lines)


def _caption(name: str) -> Line:
    return [("fg:ansibrightblack", f"BitchR v{__version__} · Reticulum Relay Chat · logo "),
            ("fg:ansiwhite", name), ("fg:ansibrightblack", ": BitchX art, adapted by kNt")]


def bx_logo(path: Path) -> List[Line]:
    """A bundled logo with its caption line."""
    return ansi_file(path) + [_caption(bx_name(path))]


def fits(path: Path, columns: int, rows: int) -> bool:
    w, h = size(ansi_file(path))
    return w <= columns and h + CAPTION_ROWS <= rows - SCREEN_RESERVED


def random_pick(columns: int, rows: int, rng: Optional[random.Random] = None) -> Tuple[List[Line], str]:
    """A random BitchX logo that fits a `columns` x `rows` terminal with the
    status bars and the prompt, and the setting that names it ("bx:22-lutkax");
    BitchR's own logo and "auto" if none fits."""
    choices = [p for p in bx_logos() if fits(p, columns, rows)]
    if not choices:
        return logo_lines(columns), "auto"
    path = (rng or random).choice(choices)
    return bx_logo(path), "bx:" + bx_name(path)


def random_logo(columns: int, rows: int, rng: Optional[random.Random] = None) -> List[Line]:
    """The lines of random_pick()."""
    return random_pick(columns, rows, rng)[0]


def shown_spec(spec: str, columns: int, rows: int = 24) -> Tuple[List[Line], Optional[str]]:
    """load_logo(), plus the setting that would show this same logo again:
    for "random" the one that was drawn, for "none" nothing."""
    if spec in ("", "random"):
        return random_pick(columns, rows)
    if spec.startswith("bx:"):
        path = find_bx(spec[3:])
        return bx_logo(path), "bx:" + bx_name(path)
    lines = load_logo(spec, columns, rows)
    return lines, (None if spec == "none" else spec)


def load_logo(spec: str, columns: int, rows: int = 24) -> List[Line]:
    """The start-up logo from the [ui] logo setting.

    "random" (default: a BitchX logo that fits the terminal), "bx:<name>" (one
    of them by number or name), "auto" (BitchR's own, wide from 100 columns),
    "classic", "wide", "none", or the path of a text file whose ANSI colour
    codes are kept (other escape codes are dropped).
    """
    if spec in ("", "random"):
        return random_logo(columns, rows)
    if spec.startswith("bx:"):
        return bx_logo(find_bx(spec[3:]))
    if spec == "auto":
        return logo_lines(columns)
    if spec == "classic":
        return logo_lines(80)
    if spec == "wide":
        return logo_lines(WIDE_MIN_COLUMNS)
    if spec == "none":
        return []
    import os

    return ansi_file(os.path.expanduser(spec))
