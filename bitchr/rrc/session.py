"""Client-side RRC session state: turns incoming envelopes into UI events.

Kept apart from the Reticulum transport so it runs in tests with no network.

Duplicates are recognised ONLY by envelope id. MeshChatX also drops any message
whose sender, nick and text match one already in the last 500 of the room, so
a "good morning" said twice never arrives; BitchR must not do that.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Set

from . import protocol as p

SEEN_IDS_MAX = 4096
RESOURCE_MAX_BYTES = 64 * 1024  # a MOTD or a long notice, not a file transfer
RESOURCE_TTL = 60.0
RESOURCE_PENDING_MAX = 8
PING_MAX_AGE = 120.0  # s: a PING still unanswered by then was lost (the link gives up at 60 s)
RATE_MARGIN = 0.8  # stay under the hub's own limit: an ERROR costs a packet too
WHO_RE = re.compile(r"^members in (?P<room>\S+): (?P<list>.*)$")
WHO_ITEM_RE = re.compile(r"\s*(?P<mark>[@+]?)(?P<nick>[^,()]+?) \((?P<hash>[0-9a-f]{6,32})\)")
# our rrcd fork: "mode for olografix is now: +o mic (4ddece029796) by NeURo";
# upstream rrcd says only "... is now: +o 4ddece029796"
MODE_RE = re.compile(r"^mode for (?P<room>\S+) is now: (?P<flag>[+-][ov]) "
                     r"(?:(?P<nick>[^()]+?) \()?(?P<hash>[0-9a-f]{12})\)?(?: by (?P<by>.+))?$")
# rrcd fork: "mic (4ddece029796) was kicked from olografix by NeURo: reason",
# also "was banned from" and "was unbanned from", sent to the whole room
KICK_RE = re.compile(r"^(?:(?P<nick>[^()]+?) \()?(?P<hash>[0-9a-f]{12})\)? was "
                     r"(?P<what>kicked|banned|unbanned) from #?(?P<room>\S+) by (?P<by>[^:]+?)"
                     r"(?:: (?P<reason>.*))?$")


def short(h: Optional[bytes], n: int = 8) -> str:
    return h.hex()[:n] if isinstance(h, (bytes, bytearray)) else "?"


@dataclass
class Event:
    kind: str  # status welcome joined_self join part part_self msg action notice
    #            direct_notice hub_notice who error lag
    room: Optional[str] = None
    nick: Optional[str] = None
    src: Optional[bytes] = None
    text: str = ""
    ts: float = field(default_factory=time.time)
    own: bool = False
    mention: bool = False
    extra: dict = field(default_factory=dict)


class Session:
    def __init__(self, my_hash: bytes, nick: str, emit: Callable[[Event], None]) -> None:
        self.my_hash = bytes(my_hash)
        self.nick = nick
        self.emit = emit
        self.welcome: Optional[p.Welcome] = None
        self.hub_src: Optional[bytes] = None  # identity hash the hub signs its notices with
        self.joined: Set[str] = set()
        self.parting: Set[str] = set()
        # room -> {hash prefix (12 hex) -> nick or None}
        self.members: Dict[str, Dict[str, Optional[str]]] = {}
        # room -> {hash prefix -> "@" operator / "+" voice}, from /who and mode notices
        self.modes: Dict[str, Dict[str, str]] = {}
        self.nicks: Dict[str, str] = {}  # hash prefix -> last nick seen
        # nick (lower case) -> full identity hash, for private notices; /who
        # gives only a 12-hex prefix, so only people seen speaking or joining
        self.peers: Dict[str, bytes] = {}
        self._seen: "OrderedDict[bytes, None]" = OrderedDict()
        self._sent: "OrderedDict[bytes, None]" = OrderedDict()
        self._ping_sent: Dict[bytes, float] = {}
        self._offers: "OrderedDict[bytes, p.ResourceOffer]" = OrderedDict()
        self._sent_ts: deque = deque()
        self.last_rx = time.monotonic()

    # ── bookkeeping ──────────────────────────────────────────────────────

    @staticmethod
    def key(h: Optional[bytes]) -> str:
        return h.hex()[:12] if isinstance(h, (bytes, bytearray)) else "?"

    def learn(self, h: Optional[bytes], nick: Optional[str]) -> None:
        if isinstance(h, (bytes, bytearray)) and len(h) == 16 and nick and bytes(h) != self.my_hash:
            self.peers[nick.lower()] = bytes(h)
            self.nicks[self.key(h)] = nick

    def resolve(self, who: str) -> Optional[bytes]:
        """Full identity hash for a nick, or for 32 hex characters given as is."""
        w = who.strip()
        if len(w) == 32:
            try:
                return bytes.fromhex(w)
            except ValueError:
                pass
        return self.peers.get(w.lower())

    def name_for(self, h: Optional[bytes], nick: Optional[str] = None) -> str:
        if nick:
            return nick
        return self.nicks.get(self.key(h)) or short(h)

    def _remember(self, store: "OrderedDict[bytes, None]", mid: bytes) -> None:
        store[mid] = None
        while len(store) > SEEN_IDS_MAX:
            store.popitem(last=False)

    def reset(self) -> None:
        """A new link: the hub forgot our rooms; keep nicks and seen ids."""
        self.welcome = None
        self.joined.clear()
        self.parting.clear()
        self.members.clear()
        self.modes.clear()

    # ── outgoing ─────────────────────────────────────────────────────────

    def outgoing(self, env: p.Envelope, quiet: bool = False) -> p.Envelope:
        env.src = self.my_hash
        if env.type in (p.T_MSG, p.T_ACTION, p.T_NOTICE, p.T_HELLO):
            env.nick = self.nick
        self._remember(self._sent, env.mid)
        self._remember(self._seen, env.mid)
        if env.type == p.T_PING:
            # the hub echoes the PING body in the PONG: our id makes the match exact
            if env.body is None:
                env.body = env.mid
            self._ping_sent[env.mid] = (time.monotonic(), quiet)
        if env.type == p.T_PART and env.room:
            self.parting.add(env.room)
        return env

    def allow_send(self, env: p.Envelope, now: Optional[float] = None) -> bool:
        """Client-side rate limit for room content, under the hub's announced limit."""
        if env.type not in (p.T_MSG, p.T_ACTION, p.T_NOTICE):
            return True
        now = time.monotonic() if now is None else now
        while self._sent_ts and now - self._sent_ts[0] > 60.0:
            self._sent_ts.popleft()
        limit = max(1, int((self.welcome.rate_per_minute if self.welcome else 240) * RATE_MARGIN))
        if len(self._sent_ts) >= limit:
            return False
        self._sent_ts.append(now)
        return True

    def direct_notice(self, dst: bytes, text: str) -> p.Envelope:
        """A private NOTICE to one user (rrcd extension, needs CAP_DIRECT_NOTICE)."""
        if not (self.welcome and self.welcome.direct_notice):
            raise ValueError("l'hub non supporta i messaggi privati")
        return p.Envelope(p.T_NOTICE, body=text, dst=bytes(dst))

    # ── large payloads (RESOURCE_ENVELOPE, then an RNS.Resource) ─────────

    def _prune_offers(self) -> None:
        now = time.monotonic()
        for rid in [r for r, o in self._offers.items() if now - o.ts > RESOURCE_TTL]:
            self._offers.pop(rid)
        while len(self._offers) > RESOURCE_PENDING_MAX:
            self._offers.popitem(last=False)

    def accept_resource(self, size: int) -> bool:
        """Called on a resource advertisement: only announced sizes get in."""
        self._prune_offers()
        return any(o.size == size for o in self._offers.values())

    def resource_complete(self, data: bytes) -> None:
        self._prune_offers()
        digest = hashlib.sha256(data).digest()
        offer = next((o for o in self._offers.values() if o.size == len(data) and o.sha256 == digest), None)
        if offer is None:
            self.emit(Event("error", text="contenuto ricevuto senza annuncio o corrotto: scartato"))
            return
        self._offers.pop(offer.rid)
        if offer.kind not in ("motd", "notice"):
            return  # blobs: nothing to show yet
        try:
            text = data.decode(offer.encoding or "utf-8")
        except (LookupError, UnicodeDecodeError):
            text = data.decode("utf-8", "replace")
        self._emit_hub_lines(text, offer.room)

    def _emit_hub_lines(self, text: str, room: Optional[str]) -> None:
        for line in p.clean(text, newlines=True).split("\n"):
            if line.strip():
                self.emit(Event("hub_notice", room=p.normalize_room(room or "") or None,
                                nick=self.welcome.hub if self.welcome else "hub", text=line))

    def max_body(self) -> int:
        return self.welcome.max_msg_body_bytes if self.welcome else p.DEFAULT_MAX_MSG_BODY_BYTES

    # ── incoming ─────────────────────────────────────────────────────────

    def handle(self, env: p.Envelope) -> None:
        self.last_rx = time.monotonic()
        env.nick = p.clean_nick(env.nick) if env.nick else None
        if env.mid:
            if env.mid in self._seen and env.type in (p.T_MSG, p.T_ACTION, p.T_NOTICE):
                return  # our own echo, or a redelivery: same id
            self._remember(self._seen, env.mid)
        handler = {
            p.T_WELCOME: self._welcome, p.T_JOINED: self._joined, p.T_PARTED: self._parted,
            p.T_MSG: self._msg, p.T_ACTION: self._msg, p.T_NOTICE: self._notice,
            p.T_PONG: self._pong, p.T_ERROR: self._error, p.T_PING: lambda e: None,
            p.T_RESOURCE_ENVELOPE: self._resource_envelope,
        }.get(env.type)
        if handler is not None:
            handler(env)

    def _resource_envelope(self, env: p.Envelope) -> None:
        offer = p.parse_resource_envelope(env)
        if offer is None or offer.size > RESOURCE_MAX_BYTES:
            return
        self._offers[offer.rid] = offer
        self._prune_offers()

    def _welcome(self, env: p.Envelope) -> None:
        self.welcome = p.parse_welcome(env.body)
        self.hub_src = env.src
        self.emit(Event("welcome", text=self.welcome.hub,
                        extra={"version": self.welcome.version, "max": self.welcome.max_msg_body_bytes}))

    def _joined(self, env: p.Envelope) -> None:
        room = p.normalize_room(env.room or "")
        hashes = p.member_hashes(env.body)
        if room not in self.joined:  # the hub's answer to our JOIN
            self.joined.add(room)
            self.members[room] = {self.key(h): self.nicks.get(self.key(h)) for h in hashes}
            self.members[room][self.key(self.my_hash)] = self.nick
            self.emit(Event("joined_self", room=room, nick=self.nick, src=self.my_hash, own=True))
            return
        if not env.nick:
            return  # the answer to a repeated JOIN: we are already in
        if hashes:
            for h in hashes:
                self.learn(h, env.nick)
        targets = hashes or [None]
        for h in targets:
            name = env.nick or self.name_for(h)
            if h is not None:
                self.members.setdefault(room, {})[self.key(h)] = name
            self.emit(Event("join", room=room, nick=name, src=h))

    def _parted(self, env: p.Envelope) -> None:
        room = p.normalize_room(env.room or "")
        hashes = p.member_hashes(env.body)
        if room in self.parting and not env.nick:
            self.parting.discard(room)
            self.joined.discard(room)
            self.members.pop(room, None)
            self.emit(Event("part_self", room=room, nick=self.nick, own=True))
            return
        for h in hashes or [None]:
            name = env.nick or self.name_for(h)
            if h is not None:
                self.members.get(room, {}).pop(self.key(h), None)
            else:  # no member list: drop by nick
                for k, v in list(self.members.get(room, {}).items()):
                    if v == name:
                        self.members[room].pop(k)
                        break
            self.emit(Event("part", room=room, nick=name, src=h))

    def _msg(self, env: p.Envelope) -> None:
        if env.nick and env.src:
            self.learn(env.src, env.nick)
            room = p.normalize_room(env.room or "")
            if room in self.members:
                self.members[room][self.key(env.src)] = env.nick
        own = env.src == self.my_hash
        text = p.clean(env.body)
        self.emit(Event("action" if env.type == p.T_ACTION else "msg",
                        room=p.normalize_room(env.room or "") or None,
                        nick=self.name_for(env.src, env.nick), src=env.src, text=text,
                        ts=env.ts / 1000.0, own=own,
                        mention=not own and p.mentions(text, self.nick),
                        extra={"id": env.mid.hex()}))

    def _notice(self, env: p.Envelope) -> None:
        raw = env.body if isinstance(env.body, str) else str(env.body)
        text = p.clean(raw)
        if env.dst is not None:
            self.learn(env.src, env.nick)
            self.emit(Event("direct_notice", nick=self.name_for(env.src, env.nick), src=env.src,
                            text=text, mention=True, extra={"id": env.mid.hex()}))
            return
        from_hub = env.src is None or env.src == self.hub_src
        if from_hub:
            m = WHO_RE.match(text)
            if m:
                room = p.normalize_room(m.group("room"))
                items = list(WHO_ITEM_RE.finditer(m.group("list")))
                people = {it.group("hash")[:12]: it.group("nick").strip() for it in items}
                marks = {it.group("hash")[:12]: it.group("mark") for it in items if it.group("mark")}
                for k, v in people.items():
                    self.nicks[k] = v
                if room in self.joined:
                    self.members[room] = dict(people)
                    self.members[room][self.key(self.my_hash)] = self.nick
                    self.modes[room] = dict(marks)
                self.emit(Event("who", room=room, extra={"people": people, "marks": marks}))
                return
            m = MODE_RE.match(text)
            if m:
                room = p.normalize_room(m.group("room"))
                k, flag = m.group("hash"), m.group("flag")
                marks = self.modes.setdefault(room, {})
                if flag == "+o":
                    marks[k] = "@"
                elif flag == "+v":
                    marks.setdefault(k, "+")  # an operator stays "@"
                elif marks.get(k) == ("@" if flag == "-o" else "+"):
                    marks.pop(k)
                # and the line still shows, as any hub notice
            m = KICK_RE.match(text)
            if m and m.group("what") != "unbanned":
                room, k = p.normalize_room(m.group("room")), m.group("hash")
                self.members.get(room, {}).pop(k, None)   # out of [Users] and the counts
                self.modes.get(room, {}).pop(k, None)
            self._emit_hub_lines(raw, env.room)  # /stats and friends come with newlines
            return
        self.emit(Event("notice", room=p.normalize_room(env.room or "") or None,
                        nick=self.name_for(env.src, env.nick), src=env.src, text=text,
                        extra={"id": env.mid.hex()}))

    def _pong(self, env: p.Envelope) -> None:
        # A PING lost on the air never gets its PONG: left in the table it would
        # be matched by the next PONG and the lag would read "since then" (2054 s
        # on 29 Nov 2026). Old pings are dropped, and the PONG is matched by the
        # id echoed in its body; only a hub that does not echo falls back to the
        # oldest ping.
        now = time.monotonic()
        for mid, (sent, _q) in list(self._ping_sent.items()):
            if now - sent > PING_MAX_AGE:
                del self._ping_sent[mid]
        echo = bytes(env.body) if isinstance(env.body, (bytes, bytearray)) else None
        if echo is not None:
            hit = self._ping_sent.pop(echo, None)
            if hit is None:
                return  # the answer to a ping we already gave up on
            sent, quiet = hit
        elif self._ping_sent:
            mid, (sent, quiet) = next(iter(self._ping_sent.items()))
            self._ping_sent.pop(mid)
        else:
            return
        self.emit(Event("lag", extra={"seconds": now - sent, "quiet": quiet}))

    def _error(self, env: p.Envelope) -> None:
        self.emit(Event("error", room=p.normalize_room(env.room or "") or None,
                        text=p.clean(env.body if isinstance(env.body, str) else str(env.body))))
