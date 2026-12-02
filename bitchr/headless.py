"""bitchr --headless: BitchR for programs. JSON lines out (events), JSON lines in (commands).

One JSON object per line on stdout, one per line on stdin; nothing else is ever
written to stdout (RNS logs to ~/.bitchr/rns.log, problems go to stderr).

Events (stdout), always with "event" and "ts" (unix seconds):
  welcome   hub, version, max_bytes, private (bool: hub supports private messages)
  joined    room                         we are in
  parted    room                         we left
  join      room, nick, src              someone else arrived
  part      room, nick, src
  msg       room, nick, src, text, id, mention
  action    room, nick, src, text, id, mention
  notice    room, nick, src, text, id    a NOTICE from a user in a room
  private   nick, src, text, id          a private message to us
  hub       room|null, text              a line from the hub (greeting, replies)
  who       room, people {prefix: nick}, marks {prefix: "@" op | "+" voice}
  status    text                         connection progress, radio warnings
  disconnected text
  error     text [, cmd, ref]            from the hub, or about a command
  lag       seconds
  ok        cmd [, ref, id, ids]         a command was sent (id: envelope id; a long
                                         message cut in pieces: ids of all, ok after the last)
  state     connected, hub, nick, rooms, members, radio   answer to {"cmd":"state"}

Commands (stdin); "ref" is optional and comes back in "ok" / "error":
  {"cmd":"say", "room":"olografix", "text":"..."}
  {"cmd":"action", "room":"...", "text":"..."}
  {"cmd":"private", "to":"<nick or 32 hex>", "text":"..."}
  {"cmd":"join", "room":"..."}   {"cmd":"part", "room":"..."}
  {"cmd":"who", "room":"..."}    {"cmd":"hub", "room":"...", "text":"/stats"}
  {"cmd":"nick", "nick":"..."}   {"cmd":"ping"}   {"cmd":"state"}   {"cmd":"quit"}

The process ends on {"cmd":"quit"} or when stdin closes.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from typing import IO, List, Optional

from .rrc import protocol as p
from .rrc import split as sp
from .rrc.session import Event, Session

# Event kinds of the session -> names on the wire
_NAMES = {"joined_self": "joined", "part_self": "parted", "direct_notice": "private",
          "hub_notice": "hub", "info": "status"}


def _hex(b) -> Optional[str]:
    return bytes(b).hex() if isinstance(b, (bytes, bytearray)) else None


class Headless:
    def __init__(self, session: Session, rooms: List[str], out: IO[str] = sys.stdout,
                 split: str = "auto") -> None:
        self.session = session
        self.split = split  # long messages in pieces of one LoRa frame (rrc/split.py)
        self.link = None  # HubLink
        self.radio = None  # RadioMonitor, optional
        self.out = out
        self._rooms: List[str] = [p.normalize_room(r) for r in rooms if p.normalize_room(r)]
        self._lock = threading.Lock()
        self.done = threading.Event()

    # ── output ───────────────────────────────────────────────────────────

    def write(self, obj: dict) -> None:
        obj.setdefault("ts", round(time.time(), 3))
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self.out.write(line + "\n")
            self.out.flush()

    def rooms(self) -> List[str]:
        """Rooms to (re)join after every WELCOME."""
        return list(self._rooms)

    def on_event(self, ev: Event) -> None:
        k = _NAMES.get(ev.kind, ev.kind)
        o: dict = {"event": k}
        if k == "welcome":
            w = self.session.welcome
            o.update(hub=ev.text, version=ev.extra.get("version"), max_bytes=ev.extra.get("max"),
                     private=bool(w and w.direct_notice))
        elif k in ("joined", "parted"):
            o["room"] = ev.room
            if k == "parted" and ev.room in self._rooms:
                self._rooms.remove(ev.room)
        elif k in ("join", "part"):
            o.update(room=ev.room, nick=ev.nick, src=_hex(ev.src))
        elif k in ("msg", "action", "notice", "private"):
            o.update(nick=ev.nick, src=_hex(ev.src), text=ev.text, id=ev.extra.get("id"))
            if k != "private":
                o["room"] = ev.room
                o["mention"] = bool(ev.mention)
        elif k == "hub":
            o.update(room=ev.room, text=ev.text)
        elif k == "who":
            o.update(room=ev.room, people=ev.extra.get("people", {}), marks=ev.extra.get("marks", {}))
        elif k == "lag":
            o["seconds"] = round(ev.extra.get("seconds") or 0.0, 3)
        else:  # status, disconnected, error
            o["text"] = ev.text
            if ev.room:
                o["room"] = ev.room
        self.write(o)

    # ── input ────────────────────────────────────────────────────────────

    def _err(self, cmd, ref, text: str) -> None:
        o = {"event": "error", "cmd": cmd, "text": text}
        if ref is not None:
            o["ref"] = ref
        self.write(o)

    def _ok(self, cmd, ref, env: Optional[p.Envelope] = None) -> None:
        o = {"event": "ok", "cmd": cmd}
        if ref is not None:
            o["ref"] = ref
        if env is not None:
            o["id"] = env.mid.hex()
        self.write(o)

    def _splitting(self) -> bool:
        r = self.radio.state if self.radio is not None else None
        return sp.active(self.split, bool(r is not None and r.fresh and r.radio))

    def _bodies(self, mtype: int, text: str, room: Optional[str] = None,
                dst: Optional[bytes] = None) -> List[str]:
        if not self._splitting():
            return [text]
        s = self.session
        return sp.pieces_for(mtype, text, src=s.my_hash, nick=s.nick, room=room, dst=dst)

    def _send_pieces(self, cmd, ref, envs: List[p.Envelope]) -> None:
        """One piece: as _send. More: the first now, the others a little apart
        in the background; "ok" (with all the ids) once the last has left."""
        if len(envs) == 1:
            self._send(cmd, ref, envs[0])
            return
        fail = "non inviato: non connesso all'hub o limite di messaggi"
        if self.link is None or not self.link.send(envs[0]):
            self._err(cmd, ref, fail)
            return
        gap = sp.pace(getattr(self.link, "rtt", None))

        def rest() -> None:
            for env in envs[1:]:
                time.sleep(gap)
                if not self.link.send(env):
                    self._err(cmd, ref, fail + f" (pezzo {envs.index(env) + 1} di {len(envs)})")
                    return
            o = {"event": "ok", "cmd": cmd, "id": envs[0].mid.hex(), "ids": [e.mid.hex() for e in envs]}
            if ref is not None:
                o["ref"] = ref
            self.write(o)

        threading.Thread(target=rest, name="bitchr-pieces", daemon=True).start()

    def _send(self, cmd, ref, env: p.Envelope) -> None:
        if self.link is not None and self.link.send(env):
            self._ok(cmd, ref, env)
        else:
            self._err(cmd, ref, "non inviato: non connesso all'hub o limite di messaggi")

    def handle_line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        try:
            c = json.loads(line)
            if not isinstance(c, dict):
                raise ValueError
        except ValueError:
            self._err(None, None, "una riga deve essere un oggetto JSON")
            return
        cmd, ref = c.get("cmd"), c.get("ref")
        s = self.session

        def text_arg() -> Optional[str]:
            t = c.get("text")
            if not isinstance(t, str) or not t.strip():
                self._err(cmd, ref, "manca \"text\"")
                return None
            limit = s.max_body() * (sp.MAX_PIECES if self._splitting() else 1)
            if len(t.encode("utf-8")) > limit:
                self._err(cmd, ref, f"troppo lungo: il massimo è {limit} byte")
                return None
            return t

        def room_arg() -> Optional[str]:
            r = p.normalize_room(c.get("room") or "") if isinstance(c.get("room"), str) else ""
            if not r:
                self._err(cmd, ref, "manca \"room\"")
                return None
            return r

        if cmd in ("say", "action"):
            room, text = room_arg(), None
            if room:
                text = text_arg()
            if room and text:
                mtype = p.T_MSG if cmd == "say" else p.T_ACTION
                self._send_pieces(cmd, ref, [p.Envelope(mtype, room=room, body=b)
                                             for b in self._bodies(mtype, text, room=room)])
        elif cmd == "private":
            to = c.get("to")
            peer = s.resolve(to) if isinstance(to, str) else None
            if peer is None:
                self._err(cmd, ref, f"identità sconosciuta: {to!r}")
                return
            text = text_arg()
            if not text:
                return
            try:
                envs = [s.direct_notice(peer, b) for b in self._bodies(p.T_NOTICE, text, dst=peer)]
            except ValueError as e:
                self._err(cmd, ref, str(e))
                return
            self._send_pieces(cmd, ref, envs)
        elif cmd == "join":
            room = room_arg()
            if room:
                if room not in self._rooms:
                    self._rooms.append(room)
                self._send(cmd, ref, p.Envelope(p.T_JOIN, room=room))
        elif cmd == "part":
            room = room_arg()
            if room:
                if room in self._rooms:
                    self._rooms.remove(room)
                self._send(cmd, ref, p.Envelope(p.T_PART, room=room))
        elif cmd in ("who", "hub"):
            room = room_arg()
            if not room:
                return
            body = f"/who {room}" if cmd == "who" else c.get("text")
            if not isinstance(body, str) or not body.startswith("/"):
                self._err(cmd, ref, "\"text\" deve essere un comando che inizia con /")
                return
            self._send(cmd, ref, p.Envelope(p.T_MSG, room=room, body=body))
        elif cmd == "nick":
            new = p.clean_nick(c.get("nick"))
            if not new:
                self._err(cmd, ref, "manca \"nick\"")
                return
            s.nick = new
            self._ok(cmd, ref)
        elif cmd == "ping":
            self._send(cmd, ref, p.Envelope(p.T_PING))
        elif cmd == "state":
            r = self.radio.state if self.radio is not None else None
            radio = None
            if r is not None and r.fresh:
                radio = {"interface": r.interface, "radio": r.radio, "airtime_long": r.airtime_long,
                         "airtime_short": r.airtime_short, "channel_load_long": r.channel_load_long,
                         "bitrate": r.bitrate}
            o = {"event": "state",
                 "connected": bool(self.link is not None and self.link.connected.is_set()),
                 "hub": s.welcome.hub if s.welcome else None, "nick": s.nick,
                 "rooms": sorted(s.joined), "members": {r_: sorted(v for v in m.values() if v)
                                                        for r_, m in s.members.items()},
                 "radio": radio}
            if ref is not None:
                o["ref"] = ref
            self.write(o)
        elif cmd == "quit":
            self._ok(cmd, ref)
            self.done.set()
        else:
            self._err(cmd, ref, f"comando sconosciuto: {cmd!r}")

    def run(self, inp: IO[str] = sys.stdin) -> None:
        """Read commands until quit or EOF (blocking; call from the main thread)."""
        for line in inp:
            self.handle_line(line)
            if self.done.is_set():
                break
        self.done.set()
