"""~/.bitchr/config.toml: hub, nick, rooms to join, Reticulum config dir, theme and logo.

Command-line flags win over the file. A commented template is written on first
run so the file is easy to discover.
"""

from __future__ import annotations

import getpass
import json
import os
import re
import tempfile
import tomllib
from dataclasses import dataclass, field
from typing import List, Optional

HOME = os.path.expanduser("~/.bitchr")
CONFIG_PATH = os.path.join(HOME, "config.toml")

TEMPLATE = """\
# BitchR configuration. Command-line flags override these values.

[server]
# rrc.hub destination hash (32 hex characters)
# hub = "7039005a0c3de945a5e6be383cdc3c60"
# nick = "NeURo"
# rooms joined at start and after every reconnect
# rooms = ["olografix"]
# Reticulum config directory of the running shared instance (default: RNS's own)
# configdir = "~/.reticulum"
# identity = "~/.bitchr/identity"
# announce a destination with this identity every N hours (0 = never, at least
# 0.25), so a hub like rrcd can tell which interface you come in on. Each
# announce also goes out on the radios of the shared instance (under a second
# of airtime).
# announce = 0

[ui]
# logo: "random" (a BitchX logo that fits the terminal, a new one at every
# start), "bx:<name>" (one of them, see bitchr --logos), "auto" (BitchR's own,
# wide from 100 columns), "classic", "wide", "none", or the path of a text
# file (ANSI colour codes allowed)
# logo = "random"
# theme: path of a TOML file with a [colors] table, see README
# theme = "~/.bitchr/theme.toml"
# ring the terminal bell on mentions and private messages
# bell = true

[lora]
# Airtime is always measured and shown against the legal 1% (EU 868 MHz).
# Optional: hold room messages while our radio's airtime over the last hour is
# at this percentage. 0 (default) = never hold, only measure and warn.
# max_airtime = 0
# seconds between readings of the radio statistics
# interval = 10
# long messages in pieces of one LoRa frame each (about 100 bytes of text),
# sent a second or more apart: "auto" when our path to the hub is a radio,
# "always" (for a bridge next to the hub: its messages reach radio listeners),
# "off". With it on a message may be up to 3 times the hub's limit.
# split = "auto"
# delivery proofs with a hub that does them (rrcd 0.6): a room message the hub
# does not confirm is sent once more, then you are told; and BitchR confirms
# the room messages it receives, so the hub can do the same. Each confirmation
# is a packet of about 115 bytes on the air. false = never ask, never confirm.
# confirm = true
"""


@dataclass
class Config:
    hub: Optional[str] = None
    nick: Optional[str] = None
    rooms: List[str] = field(default_factory=list)
    configdir: Optional[str] = None
    identity: str = os.path.join(HOME, "identity")
    logo: str = "random"
    theme: Optional[str] = None
    bell: bool = True
    max_airtime: float = 0.0  # 0 = measure and warn, never hold messages
    radio_interval: float = 10.0
    split: str = "auto"  # long messages in pieces of one LoRa frame: auto, always, off
    confirm: bool = True  # delivery proofs with a hub that does them
    announce: float = 0.0  # hours between announces of our identity; 0 = never


def _str(v, where):
    if v is None or isinstance(v, str):
        return v
    raise ValueError(f"{where} must be a string")


def load(path: str = CONFIG_PATH, write_template: bool = True) -> Config:
    cfg = Config()
    if not os.path.isfile(path):
        if write_template and path == CONFIG_PATH:
            os.makedirs(HOME, mode=0o700, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(TEMPLATE)
        return cfg
    with open(path, "rb") as f:
        data = tomllib.load(f)
    server = data.get("server", {}) or {}
    ui = data.get("ui", {}) or {}
    cfg.hub = _str(server.get("hub"), "server.hub")
    cfg.nick = _str(server.get("nick"), "server.nick")
    rooms = server.get("rooms", [])
    if isinstance(rooms, str):
        rooms = [rooms]
    if not isinstance(rooms, list) or not all(isinstance(r, str) for r in rooms):
        raise ValueError("server.rooms must be a list of strings")
    cfg.rooms = rooms
    cfg.configdir = _str(server.get("configdir"), "server.configdir")
    cfg.identity = _str(server.get("identity"), "server.identity") or cfg.identity
    if "announce" in server:
        cfg.announce = check_announce(server["announce"], "server.announce")
    cfg.logo = _str(ui.get("logo"), "ui.logo") or "random"
    cfg.theme = _str(ui.get("theme"), "ui.theme")
    bell = ui.get("bell", True)
    if not isinstance(bell, bool):
        raise ValueError("ui.bell must be true or false")
    cfg.bell = bell
    lora = data.get("lora", {}) or {}
    for key, attr in (("max_airtime", "max_airtime"), ("interval", "radio_interval")):
        if key in lora:
            v = lora[key]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                raise ValueError(f"lora.{key} must be a number >= 0")
            setattr(cfg, attr, float(v))
    if cfg.radio_interval < 2:
        raise ValueError("lora.interval must be at least 2 seconds")
    if "split" in lora:
        if lora["split"] not in ("auto", "always", "off"):
            raise ValueError('lora.split must be "auto", "always" or "off"')
        cfg.split = lora["split"]
    if "confirm" in lora:
        if not isinstance(lora["confirm"], bool):
            raise ValueError("lora.confirm must be true or false")
        cfg.confirm = lora["confirm"]
    return cfg


def check_announce(v, where: str = "announce") -> float:
    """Hours between announces: 0 (never) or at least 0.25."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise ValueError(f"{where} must be a number of hours >= 0")
    if 0 < v < 0.25:
        raise ValueError(f"{where} must be 0 (never) or at least 0.25 hours")
    return float(v)


def default_nick() -> str:
    return getpass.getuser()[:32]


def expand(path: Optional[str]) -> Optional[str]:
    return os.path.expanduser(path) if path else path


_SECTION = re.compile(r"^\s*\[\s*([^\]\s]+)\s*\]\s*(#.*)?$")


def set_ui_logo(path: str, value: str) -> None:
    """Write `logo = "<value>"` in the [ui] table of the config at `path`,
    changing that one line and nothing else.

    The file is the user's, with their comments, and TOML has no writer in the
    standard library: regenerating it would drop the comments. So the line is
    edited in place: the existing `logo = ...` of [ui] is replaced (a comment
    after the value is kept); without one, the new line goes after a commented
    `# logo = ...` if there is one, else right after the `[ui]` header; without
    a [ui] table, one is appended. The result is parsed back before it
    replaces the file, which is swapped in atomically.

    Raises OSError if the file cannot be written and ValueError if the edit
    would not produce the wanted setting (the file is left as it was).
    """
    line_value = json.dumps(value, ensure_ascii=False)  # a TOML basic string
    try:
        with open(path, encoding="utf-8", newline="") as f:
            text = f.read()
    except FileNotFoundError:
        text = TEMPLATE if os.path.abspath(path) == os.path.abspath(CONFIG_PATH) else ""
    lines = text.splitlines(keepends=True)
    nl = "\r\n" if text.count("\r\n") > text.count("\n") / 2 else "\n"
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl

    start = end = None  # [start, end): the lines of [ui] after its header
    for i, line in enumerate(lines):
        m = _SECTION.match(line.rstrip("\r\n"))
        if m:
            if start is not None:
                end = i
                break
            if m.group(1) == "ui":
                start = i + 1
    if start is not None and end is None:
        end = len(lines)

    new = f"logo = {line_value}"
    if start is None:
        if lines and lines[-1].strip():
            lines.append(nl)
        lines += [f"[ui]{nl}", new + nl]
    else:
        live = commented = None
        for i in range(start, end):
            body = lines[i].rstrip("\r\n")
            if live is None and re.match(r"^\s*logo\s*=", body):
                live = i
            elif commented is None and re.match(r"^\s*#\s*logo\s*=", body):
                commented = i
        if live is not None:
            body = lines[live].rstrip("\r\n")
            eol = lines[live][len(body):]
            m = re.match(r"""^(\s*logo\s*=\s*)("(?:[^"\\]|\\.)*"|'[^']*')(\s*#.*)?\s*$""", body)
            if m:
                lines[live] = m.group(1) + line_value + (m.group(3) or "") + eol
            else:
                indent = body[: len(body) - len(body.lstrip())]
                lines[live] = indent + new + eol
        else:
            at = (commented + 1) if commented is not None else start
            lines.insert(at, new + nl)

    out = "".join(lines)
    try:
        got = (tomllib.loads(out).get("ui") or {}).get("logo")
    except tomllib.TOMLDecodeError as e:
        raise ValueError(f"the edited config would not parse: {e}") from None
    if got != value:
        raise ValueError("could not set [ui] logo in this config: edit the file by hand")

    folder = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(out)
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
        except FileNotFoundError:
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
