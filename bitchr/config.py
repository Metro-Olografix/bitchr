"""~/.bitchr/config.toml: hub, nick, rooms to join, Reticulum config dir, theme and logo.

Command-line flags win over the file. A commented template is written on first
run so the file is easy to discover.
"""

from __future__ import annotations

import getpass
import os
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
    return cfg


def default_nick() -> str:
    return getpass.getuser()[:32]


def expand(path: Optional[str]) -> Optional[str]:
    return os.path.expanduser(path) if path else path
