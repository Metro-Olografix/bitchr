"""RRC wire format: CBOR maps with integer keys ("envelopes").

Reference: the RRC documentation (https://rrc.kc1awv.net/) and the rrcd hub.
Nothing here imports RNS, so the encoding rules are tested without a network.
"""

from __future__ import annotations

import io
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Optional

import cbor2

RRC_VERSION = 1
HUB_APP_NAME = "rrc"
HUB_ASPECTS = ("hub",)

# envelope keys
K_V, K_T, K_ID, K_TS, K_SRC, K_ROOM, K_BODY, K_NICK, K_DST = 0, 1, 2, 3, 4, 5, 6, 7, 8

# message types
T_HELLO, T_WELCOME = 1, 2
T_JOIN, T_JOINED, T_PART, T_PARTED = 10, 11, 12, 13
T_MSG, T_NOTICE, T_ACTION = 20, 21, 22
T_PING, T_PONG = 30, 31
T_ERROR = 40
T_RESOURCE_ENVELOPE = 50

TYPE_NAMES = {T_HELLO: "HELLO", T_WELCOME: "WELCOME", T_JOIN: "JOIN", T_JOINED: "JOINED",
              T_PART: "PART", T_PARTED: "PARTED", T_MSG: "MSG", T_NOTICE: "NOTICE",
              T_ACTION: "ACTION", T_PING: "PING", T_PONG: "PONG", T_ERROR: "ERROR",
              T_RESOURCE_ENVELOPE: "RESOURCE_ENVELOPE"}

# HELLO / WELCOME bodies
B_HELLO_NAME, B_HELLO_VER, B_HELLO_CAPS = 0, 1, 2
B_WELCOME_HUB, B_WELCOME_VER, B_WELCOME_CAPS, B_WELCOME_LIMITS = 0, 1, 2, 3

# WELCOME limits
L_MAX_NICK_BYTES, L_MAX_ROOM_NAME_BYTES, L_MAX_MSG_BODY_BYTES = 0, 1, 2
L_MAX_ROOMS_PER_SESSION, L_RATE_LIMIT_MSGS_PER_MINUTE = 3, 4

# capabilities
CAP_RESOURCE_ENVELOPE, CAP_ACTION, CAP_DIRECT_NOTICE = 0, 1, 2
# rrcd fork: hub, do not send my own room messages back to me (we match them by
# id and drop them; over LoRa each is a packet on the air). Other hubs ignore it.
CAP_NO_ECHO = 64
# rrcd 0.6 (Metro Olografix line): delivery proofs, asked for in HELLO and
# listed by the hub in WELCOME. A proof is a Reticulum packet proof, about 115
# bytes on the air.
CAP_PROVE_MINE = 65  # hub, prove the room messages I send: I know they arrived
CAP_I_PROVE = 66     # I prove the room messages I receive: send again if I do not

# resource envelope body
B_RES_ID, B_RES_KIND, B_RES_SIZE, B_RES_SHA256, B_RES_ENCODING = 0, 1, 2, 3, 4

DEFAULT_MAX_MSG_BODY_BYTES = 350
CLIENT_NAME = "bitchr"


@dataclass
class Envelope:
    type: int
    src: Optional[bytes] = None
    room: Optional[str] = None
    body: Any = None
    nick: Optional[str] = None
    dst: Optional[bytes] = None
    mid: bytes = field(default_factory=lambda: os.urandom(8))
    ts: int = field(default_factory=lambda: int(time.time() * 1000))

    @property
    def type_name(self) -> str:
        return TYPE_NAMES.get(self.type, str(self.type))


def encode(env: Envelope) -> bytes:
    obj: dict = {K_V: RRC_VERSION, K_T: int(env.type), K_ID: bytes(env.mid), K_TS: int(env.ts)}
    if env.src is not None:
        obj[K_SRC] = bytes(env.src)
    if env.room is not None:
        obj[K_ROOM] = env.room
    if env.body is not None:
        obj[K_BODY] = env.body
    if env.nick:
        obj[K_NICK] = env.nick
    if env.dst is not None:
        obj[K_DST] = bytes(env.dst)
    return cbor2.dumps(obj, canonical=True)


def decode(data: bytes) -> Optional[Envelope]:
    """An Envelope, or None for anything that is not a well-formed one."""
    try:
        obj = cbor2.loads(data)
    except Exception:
        return None
    return _from_obj(obj)


def decode_stream(data: bytes) -> list:
    """Every well-formed envelope in a packet (a hub may concatenate several)."""
    out = []
    fp = io.BytesIO(data)
    dec = cbor2.CBORDecoder(fp)
    while fp.tell() < len(data):
        try:
            obj = dec.decode()
        except Exception:
            break
        env = _from_obj(obj)
        if env is not None:
            out.append(env)
    return out


def _from_obj(obj) -> Optional[Envelope]:
    if not isinstance(obj, dict) or not isinstance(obj.get(K_T), int) or isinstance(obj.get(K_T), bool):
        return None
    if K_V in obj and obj[K_V] != RRC_VERSION:
        return None  # a future protocol version: do not guess its meaning

    def _bytes(v):
        return bytes(v) if isinstance(v, (bytes, bytearray)) else None

    def _str(v):
        return v if isinstance(v, str) else None

    mid = _bytes(obj.get(K_ID))
    ts = obj.get(K_TS)
    return Envelope(
        type=obj[K_T],
        src=_bytes(obj.get(K_SRC)),
        room=_str(obj.get(K_ROOM)),
        body=obj.get(K_BODY),
        nick=_str(obj.get(K_NICK)),
        dst=_bytes(obj.get(K_DST)),
        mid=mid if mid is not None else b"",
        ts=ts if isinstance(ts, int) and not isinstance(ts, bool) else int(time.time() * 1000),
    )


# Everything a hub or another user sends is shown in our terminal. Control
# characters (ESC sequences, BEL, backspace) and invisible format characters
# (bidi overrides that reorder text, zero-width spaces) must never reach it.
_KEEP_FORMAT = {"\u200d"}  # zero-width joiner: needed by emoji sequences
TEXT_LIMIT = 4000


def clean(text, newlines: bool = False, limit: int = TEXT_LIMIT) -> str:
    if not isinstance(text, str):
        return ""
    out = []
    for ch in text[: limit * 2]:
        if ch == "\n" and newlines:
            out.append(ch)
        elif ch in "\t\r\n":
            out.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cs") or (
                unicodedata.category(ch) == "Cf" and ch not in _KEEP_FORMAT):
            continue
        else:
            out.append(ch)
    s = "".join(out)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def clean_nick(nick) -> Optional[str]:
    n = " ".join(clean(nick, limit=64).split())
    return n[:32] or None


def hello(src: bytes, nick: str, version: str, confirm: bool = True) -> Envelope:
    caps = {CAP_NO_ECHO: True}
    if confirm:
        caps[CAP_PROVE_MINE] = True
        caps[CAP_I_PROVE] = True
    return Envelope(T_HELLO, src=src, nick=nick,
                    body={B_HELLO_NAME: CLIENT_NAME, B_HELLO_VER: version, B_HELLO_CAPS: caps})


def normalize_room(room: str) -> str:
    return (room or "").strip().lower().lstrip("#")


@dataclass
class Welcome:
    hub: str = "?"
    version: str = "?"
    caps: dict = field(default_factory=dict)
    max_msg_body_bytes: int = DEFAULT_MAX_MSG_BODY_BYTES
    max_nick_bytes: int = 32
    rate_per_minute: int = 240

    @property
    def direct_notice(self) -> bool:
        return bool(self.caps.get(CAP_DIRECT_NOTICE))

    @property
    def proves_mine(self) -> bool:
        """The hub proves the room messages we send (if we asked in HELLO)."""
        return bool(self.caps.get(CAP_PROVE_MINE))

    @property
    def wants_proofs(self) -> bool:
        """The hub sends a room message again if we do not prove it."""
        return bool(self.caps.get(CAP_I_PROVE))


def parse_welcome(body: Any) -> Welcome:
    w = Welcome()
    if not isinstance(body, dict):
        return w
    if isinstance(body.get(B_WELCOME_HUB), str):
        w.hub = body[B_WELCOME_HUB][:64]
    if isinstance(body.get(B_WELCOME_VER), (str, int)):
        w.version = str(body[B_WELCOME_VER])[:32]
    if isinstance(body.get(B_WELCOME_CAPS), dict):
        w.caps = body[B_WELCOME_CAPS]
    limits = body.get(B_WELCOME_LIMITS)
    if isinstance(limits, dict):
        v = limits.get(L_MAX_MSG_BODY_BYTES)
        if isinstance(v, int) and v > 0:
            w.max_msg_body_bytes = v
        v = limits.get(L_MAX_NICK_BYTES)
        if isinstance(v, int) and v > 0:
            w.max_nick_bytes = v
        v = limits.get(L_RATE_LIMIT_MSGS_PER_MINUTE)
        if isinstance(v, int) and v > 0:
            w.rate_per_minute = v
    w.hub = clean_nick(w.hub) or "?"
    w.version = clean(w.version, limit=32) or "?"
    return w


@dataclass
class ResourceOffer:
    rid: bytes
    kind: str
    size: int
    sha256: bytes
    encoding: str
    room: Optional[str]
    ts: float = field(default_factory=time.monotonic)


def parse_resource_envelope(env: "Envelope") -> Optional[ResourceOffer]:
    b = env.body
    if not isinstance(b, dict):
        return None
    rid, kind, size, sha = b.get(B_RES_ID), b.get(B_RES_KIND), b.get(B_RES_SIZE), b.get(B_RES_SHA256)
    if not (isinstance(rid, (bytes, bytearray)) and isinstance(kind, str) and isinstance(size, int)
            and not isinstance(size, bool) and size > 0 and isinstance(sha, (bytes, bytearray)) and len(sha) == 32):
        return None
    enc = b.get(B_RES_ENCODING) if isinstance(b.get(B_RES_ENCODING), str) else "utf-8"
    return ResourceOffer(bytes(rid), kind, size, bytes(sha), enc, env.room)


def member_hashes(body: Any) -> list:
    """Member identity hashes carried by JOINED/PARTED (a list of bytes)."""
    if not isinstance(body, list):
        return []
    return [bytes(x) for x in body if isinstance(x, (bytes, bytearray))]


def mentions(text: str, nick: str) -> bool:
    if not nick or not isinstance(text, str):
        return False
    return re.search(r"(?<![A-Za-z0-9_])@?" + re.escape(nick) + r"(?![A-Za-z0-9_])",
                     text, re.IGNORECASE) is not None
