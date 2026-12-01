"""How every kind of event looks on screen, in the BitchX tradition.

Text uses the 16 standard ANSI colours, so it follows the terminal's palette.
The status bars do not: they use exact colours (the classic BitchX dark blue
with white text). A palette may turn "blue" into a pastel and "white" into a
pale grey (Catppuccin, Solarized...), and the bars became unreadable.
prompt_toolkit maps exact colours to the fixed 6x6x6 cube of the 256-colour
table, never to the 16 colours a theme redefines; on a 16-colour terminal
(the Linux console) they fall back to the nearest ANSI colour. A line is a
list of prompt_toolkit (style, text) fragments.
"""

from __future__ import annotations

import time
from typing import List, Optional, Tuple

from ..rrc.session import Event, short

Line = List[Tuple[str, str]]

# palette
GRAY = "fg:ansigray"
DARK = "fg:ansibrightblack"
WHITE = "fg:ansiwhite bold"
BLUE = "fg:ansiblue"
BBLUE = "fg:ansibrightblue"
CYAN = "fg:ansibrightcyan"
GREEN = "fg:ansibrightgreen"
YELLOW = "fg:ansibrightyellow"
MAGENTA = "fg:ansibrightmagenta"
RED = "fg:ansibrightred"
HILITE = "bg:ansiyellow fg:ansiblack"

BAR_BG = "bg:#0000af"
STATUS_BAR = f"{BAR_BG} fg:#ffffff"
ACT_MENTION = f"{BAR_BG} fg:#ffff00 bold"
AIR_WARN = f"{BAR_BG} fg:#ffff00 bold"
AIR_BAD = "bg:#af0000 fg:#ffffff bold"
INPUT = "fg:ansiwhite"
PROMPT = "fg:ansibrightcyan"
SCREEN = "bg:ansiblack fg:ansigray"

# names a theme file may set in its [colors] table
THEMABLE = ("gray", "dark", "white", "blue", "bblue", "cyan", "green", "yellow", "magenta",
            "red", "hilite", "status_bar", "act_mention", "air_warn", "air_bad", "input", "prompt", "screen")


def load_theme(path: str) -> None:
    """Override colours from a TOML file: [colors] gray = "fg:ansigray", ...

    Values are prompt_toolkit style strings; a bad one fails here, with its
    name, instead of in the middle of drawing.
    """
    import tomllib

    from prompt_toolkit.styles import Style

    with open(path, "rb") as f:
        colors = tomllib.load(f).get("colors", {})
    for name, value in colors.items():
        if name not in THEMABLE:
            raise ValueError(f"theme: unknown colour '{name}' (known: {', '.join(THEMABLE)})")
        if not isinstance(value, str):
            raise ValueError(f"theme: '{name}' must be a style string")
        try:
            Style.from_dict({"x": value}).get_attrs_for_style_str("class:x")
        except Exception as e:
            raise ValueError(f"theme: '{name}' = {value!r} is not a valid style: {e}") from None
        globals()[name.upper()] = value


def stamp(ts: Optional[float] = None) -> Line:
    t = time.strftime("%H:%M", time.localtime(ts if ts is not None else time.time()))
    return [(GREEN, "["), (DARK, t), (GREEN, "]"), ("", " ")]


def _text(text: str, nick: Optional[str], mention: bool) -> Line:
    """Message text with @nick highlighted when it mentions us."""
    if not mention or not nick:
        return [(GRAY, text)]
    out: Line = []
    low, key, i = text.lower(), nick.lower(), 0
    while True:
        j = low.find(key, i)
        if j < 0:
            out.append((GRAY, text[i:]))
            return out
        start = j - 1 if j > 0 and text[j - 1] == "@" else j
        out.append((GRAY, text[i:start]))
        out.append((HILITE, text[start:j + len(nick)]))
        i = j + len(nick)


def format_event(ev: Event, my_nick: str) -> Optional[Line]:
    k = ev.kind
    s = stamp(ev.ts if k in ("msg", "action") else None)
    if k == "status":
        return s + [(CYAN, "-:- "), (GRAY, ev.text)]
    if k == "welcome":
        v = ev.extra.get("version", "?")
        return s + [(CYAN, "-:- "), (GRAY, "Connesso all'hub "), (WHITE, ev.text),
                    (DARK, f" (rrc {v}, max {ev.extra.get('max')} byte)")]
    if k == "disconnected":
        return s + [(RED, "-:- "), (GRAY, ev.text)]
    if k == "joined_self":
        return s + [(GREEN, "[*] "), (CYAN, ev.nick or my_nick), (DARK, f" [{short(ev.src)}]"),
                    (GRAY, " has joined "), (WHITE, f"#{ev.room}")]
    if k == "join":
        return s + [(GREEN, "[*] "), (CYAN, ev.nick or "?"),
                    (DARK, f" [{short(ev.src)}]" if ev.src else ""),
                    (GRAY, " has joined "), (WHITE, f"#{ev.room}")]
    if k in ("part", "part_self"):
        return s + [(GREEN, "[*] "), (CYAN, ev.nick or "?"),
                    (DARK, f" [{short(ev.src)}]" if ev.src else ""),
                    (GRAY, " has left "), (WHITE, f"#{ev.room}")]
    if k == "msg":
        if ev.own:
            return s + [(GREEN, "<"), (YELLOW, ev.nick or my_nick), (GREEN, ">"), ("", " "),
                        (GRAY, ev.text)]
        return s + [(BBLUE, "<"), (WHITE, ev.nick or "?"), (BBLUE, ">"), ("", " ")] + \
            _text(ev.text, my_nick, ev.mention)
    if k == "action":
        return s + [(MAGENTA, "* "), (YELLOW if ev.own else WHITE, ev.nick or "?"), ("", " ")] + \
            _text(ev.text, my_nick, ev.mention)
    if k == "notice":
        return s + [(MAGENTA, f"-{ev.nick}-"), ("", " "), (GRAY, ev.text)]
    if k == "direct_notice":
        return s + [(RED, f"-{ev.nick}-"), (DARK, " (privato) "), (GRAY, ev.text)]
    if k == "direct_out":
        return s + [(GREEN, "-> "), (RED, f"*{ev.nick}*"), ("", " "), (GRAY, ev.text)]
    if k == "hub_notice":
        return s + [(CYAN, "-:- "), (MAGENTA, f"-{ev.nick}-"), ("", " "), (GRAY, ev.text)]
    if k == "error":
        return s + [(RED, "[!] "), (GRAY, ev.text)]
    if k == "info":
        return s + [(CYAN, "-:- "), (GRAY, ev.text)]
    return None


def users_block(room: str, people: dict, me_key: str, marks: Optional[dict] = None) -> List[Line]:
    """The BitchX [Users(#room:N)] block, four names per row, @ops and +voice."""
    marks = marks or {}
    names = sorted({marks.get(k, "") + (v or k[:8]) for k, v in people.items()},
                   key=lambda n: n.lstrip("@+").lower())
    head = stamp() + [(CYAN, "-:- "), (BLUE, "["), (WHITE, "Users"), (BLUE, "("),
                      (GRAY, f"#{room}:{len(names)}"), (BLUE, ")]")]
    rows: List[Line] = [head]
    for i in range(0, len(names), 4):
        row: Line = [("", "  ")]
        for n in names[i:i + 4]:
            row += [(BLUE, "["), (CYAN, f" {n:<15.15}"), (BLUE, "]"), ("", " ")]
        rows.append(row)
    return rows
