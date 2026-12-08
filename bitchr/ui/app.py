"""The full-screen BitchX-style interface: windows, two blue status bars, input line.

Window 1 is the hub (status); every room and every private chat gets its own
window. Alt+1..9 (or Ctrl-N / Ctrl-P) switch, PageUp/PageDown scroll back, Tab
completes nicks.

RNS calls back from its own threads; every event is handed to the UI loop with
call_soon_threadsafe, so screen state is only ever touched from one thread.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import threading
import time
from typing import List, Optional

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.data_structures import Point
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.styles import Style

from .. import __version__
from ..rrc import protocol as p
from ..rrc.radio import LEGAL_LIMIT, airtime_seconds
from ..rrc.session import Event, Session
from . import theme
from ..rrc import split as sp
from .logo import bx_logo, bx_name, find_bx, load_logo, random_pick, shown_spec
from .. import config as conf
from .windows import ChatWindow

HELP = [
    "testo                  messaggio nella finestra corrente (stanza o privato)",
    "/join <stanza>         entra in una stanza, apre la sua finestra",
    "/part [stanza]         esce dalla stanza (default: quella corrente)",
    "/msg <nick> <testo>    messaggio privato (se l'hub lo supporta)",
    "/query <nick>          apre una finestra di chat privata",
    "/close                 chiude la finestra (esce se è una stanza)",
    "/me <azione>           azione in terza persona",
    "/topic [testo]         mostra o cambia il topic della stanza",
    "/who, /names           chi c'è nella stanza",
    "/kick /op /deop /voice /devoice /ban /invite <nick>   moderazione",
    "/mode <flag>           modi della stanza (+m +i +k +p +t +n)",
    "/nick <nuovo>          cambia nick",
    "/window <n>            va alla finestra n (anche Alt+1…9, Ctrl-N, Ctrl-P)",
    "/ping, /clear, /quit   lag, pulisce lo schermo, esce",
    "/logo [nome]           un logo di BitchX, a caso o per nome (bitchr --logos li elenca)",
    "/logo save [valore]    rende predefinito il logo appena visto, o: un nome, random, auto, none",
    "/coda [svuota|forza]   messaggi trattenuti per il duty cycle della radio",
    "/<altro> ...           qualsiasi altro comando va all'hub: /help hub li elenca",
    "PageUp/PageDown scorrono, Tab completa i nick, Ctrl-L ridisegna",
]
# /help hub: what the hub understands, as it is typed in BitchR (which adds
# the room of the current window to the room commands). Local text: nothing is
# asked of the hub. Every command the hub knows must be here (see the test).
HELP_HUB = [
    "Comandi dell'hub, come si scrivono qui: la stanza della finestra",
    "la aggiunge BitchR (o mettila tu per prima: /kick #stanza nick).",
    "<nick> può essere l'inizio dell'identità (almeno 6 cifre hex).",
    "",
    "Per tutti",
    "  /list                    le stanze pubbliche registrate, con il topic",
    "  /who [stanza]            chi c'è: @ operatore, + voce (anche /names)",
    "  /topic                   mostra il topic",
    "  /whois <nick>            chi è: identità intera, radio o diretto,",
    "                           da quanto è collegato, in che stanze *",
    "  /history [n]             ultimi messaggi della stanza (10, max 30) *",
    "",
    "Per gli operatori della stanza (@)",
    "  /topic <testo>           cambia il topic (con +t solo gli operatori)",
    "  /kick <nick> [motivo]    toglie qualcuno dalla stanza; può rientrare",
    "  /ban add|del <nick>      bandisce o riammette; /ban list li elenca",
    "  /invite add|del <nick>   invita in una stanza +i; /invite list",
    "  /op /deop <nick>         dà o toglie @",
    "  /voice /devoice <nick>   dà o toglie + (parla in una stanza +m)",
    "  /mode <flag>             +m parlano solo @ e +   +i solo su invito",
    "                           +k <chiave> con chiave  +t topic solo agli @",
    "                           +n niente da fuori      +p nascosta a /list",
    "                           con - si toglie; +o -o +v -v <nick>",
    "  /register                stanza permanente (solo chi l'ha fondata)",
    "  /unregister              la fa tornare temporanea",
    "",
    "Per gli operatori dell'hub",
    "  /stats                   contatori: client, stanze, pacchetti, coda",
    "  /reload                  rilegge la configurazione e le stanze",
    "  /announce                annuncia l'hub sulla rete adesso *",
    "  /kline add|del <nick>    bandisce da tutto l'hub; /kline list",
    "",
    "* solo sull'hub rrcd di Metro Olografix, come il motivo di /kick e",
    "  gli annunci alla stanza di kick, ban, op e voce. Un altro hub può",
    "  rispondere \"unrecognized command\" a ciò che non conosce.",
    "  Lo storico sta nella memoria dell'hub: un suo riavvio lo azzera.",
]
ROOM_COMMANDS = {"kick", "op", "deop", "voice", "devoice", "ban", "invite", "mode",
                 "register", "unregister", "topic"}
ACTIVITY = {"msg", "action", "notice", "direct_notice"}


class BitchRApp:
    def __init__(self, session: Session, rooms: List[str], logo: str = "random", bell: bool = True,
                 split: str = "auto", config_path: Optional[str] = None) -> None:
        self.session = session
        self.link = None  # HubLink, set by the caller before run()
        self.radio = None  # RadioMonitor, optional
        self.outbox: List[tuple] = []  # (kind, target, nick, text) held for the duty cycle
        self.bell = bell
        self.split = split  # long messages in pieces of one LoRa frame (rrc/split.py)
        self.config_path = config_path  # where /logo save writes
        self.logo_setting = logo  # the [ui] logo in force
        self.last_logo: Optional[str] = None  # the setting that shows the logo last seen
        self.lag: Optional[float] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._pending: List[Event] = []
        self._focus_on_join: Optional[str] = None
        self._tab: Optional[dict] = None

        self.windows: List[ChatWindow] = [ChatWindow("status", "status")]
        term = shutil.get_terminal_size((80, 24))
        lines, self.last_logo = shown_spec(logo, term.columns, term.lines)
        for line in lines:
            self.windows[0].lines.append(line)
        for room in rooms:
            self._room_window(p.normalize_room(room))
        # Start on the status window, with the logo and the connection lines;
        # move to the first room only when the hub confirms the join, and only
        # if the user is still there (1.1.1).
        self.current = 0
        self._focus_at_start: Optional[str] = p.normalize_room(rooms[0]) if rooms else None

        self.input = Buffer(multiline=False, accept_handler=self._accept)
        screen = Window(
            content=FormattedTextControl(self._screen_text, focusable=False,
                                         get_cursor_position=self._bottom),
            wrap_lines=True, always_hide_cursor=True, style=theme.SCREEN)
        # each bar: the fields on the left, a fixed tag on the right edge
        # (clock above, version below), as wide as its text
        bar1 = VSplit([Window(FormattedTextControl(self._status1), height=1),
                       Window(FormattedTextControl(self._status1_right), height=1,
                              dont_extend_width=True)], style=theme.STATUS_BAR)
        bar2 = VSplit([Window(FormattedTextControl(self._status2), height=1),
                       Window(FormattedTextControl(self._status2_right), height=1,
                              dont_extend_width=True)], style=theme.STATUS_BAR)
        # the window label in a window of its own, fixed on the left: as a
        # BeforeInput it scrolled away with a line longer than the terminal
        # ("ix]" left of "[#olografix]"), common since 1.2.0 allows 1050 bytes
        prompt = VSplit([
            Window(FormattedTextControl(lambda: [(theme.PROMPT, f"[{self.win.label}] ")]),
                   height=1, dont_extend_width=True),
            input_window := Window(BufferControl(self.input), height=1),
        ], style=theme.INPUT)
        self.app = Application(
            layout=Layout(HSplit([screen, bar1, bar2, prompt]), focused_element=input_window),
            key_bindings=self._keys(), full_screen=True, mouse_support=False,
            style=Style.from_dict({}), refresh_interval=1.0)

    # ── windows ──────────────────────────────────────────────────────────

    @property
    def win(self) -> ChatWindow:
        return self.windows[self.current]

    @property
    def lines(self):  # the current window's scrollback
        return self.win.lines

    def rooms(self) -> List[str]:
        """Rooms to (re)join after every WELCOME: one per open room window."""
        return [w.name for w in self.windows if w.kind == "room"]

    def _find(self, kind: str, name: Optional[str] = None, peer: Optional[bytes] = None) -> Optional[int]:
        for i, w in enumerate(self.windows):
            if w.kind == kind and (name is None or w.name == name) and (peer is None or w.peer == peer):
                return i
        return None

    def _room_window(self, room: str) -> int:
        i = self._find("room", room)
        if i is None:
            self.windows.append(ChatWindow("room", room))
            i = len(self.windows) - 1
        return i

    def _query_window(self, nick: str, peer: bytes) -> int:
        i = self._find("query", peer=peer)
        if i is None:
            self.windows.append(ChatWindow("query", nick, peer=peer))
            i = len(self.windows) - 1
        else:
            self.windows[i].name = nick  # follow nick changes
        return i

    def focus(self, i: int) -> None:
        if 0 <= i < len(self.windows):
            self.current = i
            self.win.unread = 0
            self.win.mention = False
            self._tab = None

    def close(self, i: int) -> None:
        if i <= 0 or i >= len(self.windows):
            return
        self.windows.pop(i)
        if self.current >= i:
            self.current = max(0, self.current - 1)
        self.focus(self.current)

    def _to(self, i: int, line: Optional[theme.Line], activity: bool = False, mention: bool = False) -> None:
        if line is None:
            return
        w = self.windows[i]
        w.add(line)
        if i != self.current and activity:
            w.unread += 1
            w.mention = w.mention or mention
        if mention and self.bell and (i != self.current or w.kind == "query"):
            self._ring()

    def _here(self, line: Optional[theme.Line]) -> None:
        self._to(self.current, line)

    def _system(self, line: Optional[theme.Line]) -> None:
        """Hub-wide messages: the status window, and the current one too."""
        self._to(0, line)
        if self.current != 0:
            self._to(self.current, line)

    def _ring(self) -> None:
        try:
            self.app.output.bell()
        except Exception:
            pass

    # ── events from other threads ────────────────────────────────────────

    def post(self, ev: Event) -> None:
        loop = self._loop
        if loop is None:
            self._pending.append(ev)
        else:
            loop.call_soon_threadsafe(self._on_event, ev)

    def _on_event(self, ev: Event) -> None:
        nick = self.session.nick
        k = ev.kind
        if k == "lag":
            self.lag = ev.extra.get("seconds")
            if not ev.extra.get("quiet"):
                self._here(theme.format_event(Event("info", text=f"lag fino all'hub: {self.lag:.2f} s"), nick))
        elif k == "who":
            i = self._find("room", ev.room) if ev.room else None
            for line in theme.users_block(ev.room or self.win.name, ev.extra.get("people", {}), "",
                                          ev.extra.get("marks")):
                self._to(self.current if i is None else i, line)
        elif k == "joined_self":
            i = self._room_window(ev.room)
            self._to(i, theme.format_event(ev, nick))
            if self._focus_on_join == ev.room:
                self._focus_on_join = None
                self.focus(i)
            if self._focus_at_start == ev.room:
                self._focus_at_start = None  # only the first join, not after reconnects
                if self.current == 0:
                    self.focus(i)
            if self.link is not None:
                # with include_joined_member_list off the hub sends no names: ask once
                self.link.send(p.Envelope(p.T_MSG, room=ev.room, body=f"/who {ev.room}"))
        elif k == "part_self":
            self._to(0, theme.format_event(ev, nick))
            i = self._find("room", ev.room)
            if i is not None:
                self.close(i)
        elif k == "direct_notice":
            i = self._query_window(ev.nick or "?", ev.src)
            self._to(i, theme.format_event(ev, nick), activity=True, mention=True)
        elif k in ("msg", "action", "notice", "join", "part") and ev.room:
            i = self._room_window(ev.room)
            self._to(i, theme.format_event(ev, nick), activity=k in ACTIVITY, mention=ev.mention)
        elif k == "hub_notice" and ev.room and self._find("room", ev.room) is not None:
            self._to(self._find("room", ev.room), theme.format_event(ev, nick))
        elif k in ("status", "welcome", "disconnected"):
            self._system(theme.format_event(ev, nick))
        else:
            self._here(theme.format_event(ev, nick))
        if self.app.is_running:
            self.app.invalidate()

    # ── rendering ────────────────────────────────────────────────────────

    def _screen_text(self) -> StyleAndTextTuples:
        out: StyleAndTextTuples = []
        for i, line in enumerate(self.win.visible()):
            if i:
                out.append(("", "\n"))
            out.extend(line)
        return out

    def _bottom(self) -> Point:
        return Point(0, max(0, len(self.win.visible()) - 1))

    def _status1(self) -> StyleAndTextTuples:
        s, w = self.session, self.win
        hub = s.welcome.hub if s.welcome else "—"
        hops = self.link.hops if self.link is not None and self.link.hops is not None else "?"
        # our own mode in the room on screen, as BitchX does: [@NeURo], [+NeURo]
        mark = s.modes.get(w.name, {}).get(s.key(s.my_hash), "") if w.kind == "room" else ""
        out: StyleAndTextTuples = [("", f"[{mark}{s.nick}] ")]
        out.append(("", f"[{self.current + 1}:{w.label}"))
        if w.kind == "room" and w.name not in s.joined:
            out.append(("", "(fuori)"))
        out.append(("", "] [Act: "))
        first = True
        for i, x in enumerate(self.windows):
            if i != self.current and x.unread:
                out.append(("", "" if first else ","))
                out.append((theme.ACT_MENTION if x.mention else "", str(i + 1)))
                first = False
        out.append(("", f"] [Hub: {hub} {hops}hop{self._radio_label()}] "))
        return out

    def _radio_label(self) -> str:
        r = self.radio.state if self.radio is not None else None
        if r is None or not r.fresh or not r.interface:
            return ""
        return f" {r.short_name or r.interface}" if r.radio else " LAN"

    def _status2(self) -> StyleAndTextTuples:
        s, w = self.session, self.win
        people = s.members.get(w.name, {}) if w.kind == "room" else {}
        lag = self.lag
        if lag is None and self.link is not None:
            lag = self.link.rtt
        lag_s = f"{lag:.1f}s" if isinstance(lag, (int, float)) else "?"
        used = len(self.input.text.encode("utf-8"))
        marks = s.modes.get(w.name, {}) if w.kind == "room" else {}
        ops = sum(1 for k in people if marks.get(k) == "@")
        voiced = sum(1 for k in people if marks.get(k) == "+")
        out: StyleAndTextTuples = [("", f"[O/{ops} N/{len(people) - ops - voiced} V/{voiced}] [Lag {lag_s}] ")]
        out += self._air()
        cost = self._cost(self.input.text) if self.input.text else None
        limit = s.max_body() * (sp.MAX_PIECES if self._splitting() else 1)
        parts = len(self._bodies(p.T_MSG, self.input.text, room=w.name if w.kind == "room" else None)) \
            if used and self._splitting() else 1
        out.append(("", f"[Byte {used}/{limit}" + (f" in {parts}" if parts > 1 else "")
                    + (f" ~{cost:.1f}s" if cost is not None else "") + "]"))
        if self.outbox:
            out += [("", " "), (theme.ACT_MENTION, f"[coda {len(self.outbox)}]")]
        if not (self.link is not None and self.link.connected.is_set()):
            out.append(("", " [non connesso]"))
        if w.scroll:
            out.append(("", " [-- MORE --]"))
        return out

    def _status1_right(self) -> StyleAndTextTuples:
        return [("", f" [{time.strftime('%H:%M')}] ")]

    def _status2_right(self) -> StyleAndTextTuples:
        return [("", f" -bitchr {__version__}- ")]

    def _air(self) -> StyleAndTextTuples:
        """[Air 0.84%/1%]: our radio's airtime over the last hour, coloured by margin."""
        r = self.radio.state if self.radio is not None else None
        if r is None or not r.fresh or not r.radio or r.airtime_long is None:
            return []
        style = ""
        if r.airtime_long >= LEGAL_LIMIT:
            style = theme.AIR_BAD
        elif r.airtime_long >= LEGAL_LIMIT * 0.66:
            style = theme.AIR_WARN
        return [(style, f"[Air {r.airtime_long:.2f}%/1%]"), ("", " ")]

    def _cost(self, text: str) -> Optional[float]:
        """Seconds on the air for this text, all its pieces, if we go over a radio."""
        r = self.radio.state if self.radio is not None else None
        if r is None or not r.radio or not r.fresh or not r.bitrate:
            return None
        w = self.win
        mtype = p.T_MSG if w.kind != "query" else p.T_NOTICE
        room = w.name if w.kind == "room" else None
        dst = w.peer if w.kind == "query" else None
        total = 0.0
        for body in self._bodies(mtype, text, room=room, dst=dst):
            env = p.Envelope(mtype, src=self.session.my_hash, room=room, body=body,
                             nick=self.session.nick, dst=dst)
            total += airtime_seconds(len(p.encode(env)), r.bitrate) or 0.0
        return total

    # ── keys ─────────────────────────────────────────────────────────────

    def _keys(self) -> KeyBindings:
        kb = KeyBindings()

        @kb.add("c-c")
        @kb.add("c-d")
        def _quit(event):
            event.app.exit()

        @kb.add("c-l")
        def _redraw(event):
            event.app.renderer.clear()

        for n in range(1, 10):
            @kb.add("escape", str(n))
            def _alt(event, n=n):
                self.focus(n - 1)

        @kb.add("c-n")
        @kb.add("escape", "right")
        def _next(event):
            self.focus((self.current + 1) % len(self.windows))

        @kb.add("c-p")
        @kb.add("escape", "left")
        def _prev(event):
            self.focus((self.current - 1) % len(self.windows))

        @kb.add("pageup")
        def _up(event):
            self.win.page(self._rows(), up=True)

        @kb.add("pagedown")
        def _down(event):
            self.win.page(self._rows(), up=False)

        @kb.add("tab")
        def _tab(event):
            self.complete()

        return kb

    def _rows(self) -> int:
        try:
            return self.app.output.get_size().rows - 3
        except Exception:
            return 20

    def complete(self) -> None:
        """Tab: complete the nick before the cursor; Tab again cycles."""
        buf = self.input
        if self._tab and buf.text == self._tab.get("result"):
            t = self._tab
            t["i"] = (t["i"] + 1) % len(t["matches"])
        else:
            text = buf.document.text_before_cursor
            start = text.rfind(" ") + 1
            at = text[start:].startswith("@")
            word = text[start:].lstrip("@")
            names = set()
            w = self.win
            if w.kind == "room":
                names |= {n for n in self.session.members.get(w.name, {}).values() if n}
            names |= {x.name for x in self.windows if x.kind == "query"}
            names.discard(self.session.nick)
            matches = sorted((n for n in names if n.lower().startswith(word.lower())), key=str.lower)
            if not matches:
                return
            t = self._tab = {"head": text[:start] + ("@" if at else ""),
                             "tail": buf.document.text_after_cursor, "matches": matches, "i": 0,
                             "first": start == 0 and not at}
        name = t["matches"][t["i"]]
        new = t["head"] + name + (": " if t["first"] else " ")
        buf.text = new + t["tail"]
        buf.cursor_position = len(new)
        t["result"] = buf.text

    # ── input ────────────────────────────────────────────────────────────

    def _accept(self, buf: Buffer) -> bool:
        text = buf.text.strip()
        self._tab = None
        if text:
            self.win.scroll = 0
            self.handle_input(text)
        return False  # clear the line

    def _show_logo(self, name: str) -> None:
        """/logo [name]: a BitchX logo in the current window, as at start.
        /logo save [value]: make it the logo BitchR starts with."""
        first, _, rest = name.partition(" ")
        if first.lower() == "save":
            self._save_logo(rest.strip())
            return
        if name:
            try:
                path = find_bx(name)
            except ValueError as e:
                self._error(str(e))
                return
            lines, self.last_logo = bx_logo(path), "bx:" + bx_name(path)
        else:
            term = shutil.get_terminal_size((80, 24))
            lines, self.last_logo = random_pick(term.columns, term.lines)
        w = self.win
        for line in lines:
            w.add(line)
        w.scroll = 0

    LOGO_WORDS = ("random", "auto", "classic", "wide", "none")

    def _save_logo(self, value: str) -> None:
        """/logo save: write [ui] logo in the config in use (one line of it).

        With no value, the logo last shown (at start, or by /logo). Else one
        of LOGO_WORDS, a BitchX logo by number or name, or the path of a file.
        """
        if not value:
            if self.last_logo is None:
                self._error("nessun logo mostrato finora: /logo save <nome|random|auto|classic|wide|none>")
                return
            spec = self.last_logo
        elif value.lower() in self.LOGO_WORDS:
            spec = value.lower()
        else:
            name = value[3:] if value.lower().startswith("bx:") else value
            try:
                spec = "bx:" + bx_name(find_bx(name))
            except ValueError as e:
                path = os.path.expanduser(value)
                if not os.path.isfile(path):
                    self._error(f"{e}; oppure random, auto, classic, wide, none, o un file")
                    return
                spec = value
        if not self.config_path:
            self._error("nessun file di configurazione in uso: non so dove salvare")
            return
        try:
            load_logo(spec, 80, 24)  # it must be showable before it becomes the default
            conf.set_ui_logo(self.config_path, spec)
        except (OSError, ValueError) as e:
            self._error(f"logo non salvato: {e}")
            return
        self.logo_setting = spec
        what = {"random": "uno a caso a ogni avvio", "auto": "il logo di BitchR",
                "none": "nessun logo"}.get(spec, spec)
        self._info(f"logo predefinito: {what} (salvato in {self._short(self.config_path)})")

    @staticmethod
    def _short(path: str) -> str:
        home = os.path.expanduser("~")
        return "~" + path[len(home):] if path.startswith(home + os.sep) else path

    def _error(self, text: str) -> None:
        self._here(theme.format_event(Event("error", text=text), self.session.nick))

    def _info(self, text: str) -> None:
        self._here(theme.format_event(Event("info", text=text), self.session.nick))

    def _room_or_error(self) -> Optional[str]:
        if self.win.kind == "room":
            return self.win.name
        self._error("questo comando va dato in una finestra di stanza")
        return None

    def _send(self, env: p.Envelope) -> bool:
        return self.link is not None and self.link.send(env)

    def handle_input(self, text: str) -> None:
        s, w = self.session, self.win
        if not text.startswith("/"):
            if w.kind == "room":
                self._say(p.T_MSG, w.name, text)
            elif w.kind == "query":
                self._private(w.peer, w.name, text)
            else:
                self._error("sei nella finestra dell'hub: /join <stanza> per entrare in una stanza")
            return
        cmd, _, rest = text[1:].partition(" ")
        cmd, rest = cmd.lower(), rest.strip()
        if cmd in ("quit", "exit", "bye"):
            self.app.exit()
        elif cmd == "clear":
            w.lines.clear()
            w.scroll = 0
        elif cmd == "help":
            for h in (HELP_HUB if rest.lower() in ("hub", "server", "mod") else HELP):
                self._info(h)
        elif cmd == "logo":
            self._show_logo(rest)
        elif cmd in ("window", "win", "w"):
            if rest.isdigit():
                self.focus(int(rest) - 1)
        elif cmd == "join":
            room = p.normalize_room(rest.split(" ")[0]) if rest else ""
            if not room:
                self._error("uso: /join <stanza>")
                return
            i = self._find("room", room)
            if i is not None and room in s.joined:
                self.focus(i)
                return
            self.focus(self._room_window(room))
            self._focus_on_join = room
            self._send(p.Envelope(p.T_JOIN, room=room))
        elif cmd in ("part", "leave"):
            room = p.normalize_room(rest.split(" ")[0]) if rest else (w.name if w.kind == "room" else "")
            if not room:
                self._error("uso: /part <stanza>")
                return
            if room in s.joined:
                self._send(p.Envelope(p.T_PART, room=room))
            else:
                i = self._find("room", room)
                if i is not None:
                    self.close(i)
        elif cmd in ("close", "wc"):
            if w.kind == "room":
                self.handle_input(f"/part {w.name}")
            elif w.kind == "query":
                self.close(self.current)
        elif cmd in ("msg", "notice"):
            who, _, body = rest.partition(" ")
            if not who or not body.strip():
                self._error("uso: /msg <nick> <testo>")
                return
            peer = s.resolve(who)
            if peer is None:
                self._error(f"non conosco l'identità di {who}: deve aver scritto o essere entrato mentre c'eri")
                return
            self._private(peer, who if len(who) != 32 else s.name_for(peer), body.strip(), open_window=False)
        elif cmd == "query":
            peer = s.resolve(rest) if rest else None
            if peer is None:
                self._error(f"non conosco l'identità di {rest or '?'}")
                return
            self.focus(self._query_window(rest if len(rest) != 32 else s.name_for(peer), peer))
        elif cmd == "me":
            room = self._room_or_error()
            if room and rest:
                self._say(p.T_ACTION, room, rest)
        elif cmd == "nick":
            new = p.clean_nick(rest)
            if not new:
                self._error("uso: /nick <nuovo nick>")
                return
            limit = s.welcome.max_nick_bytes if s.welcome else 32
            new = new.encode("utf-8")[:limit].decode("utf-8", "ignore")
            old, s.nick = s.nick, new
            self._system(theme.format_event(Event("info", text=f"ora sei {new} (prima {old})"), new))
        elif cmd in ("coda", "queue"):
            if rest in ("svuota", "clear"):
                n = len(self.outbox)
                self.outbox.clear()
                self._info(f"coda svuotata: {n} messaggi scartati")
            elif rest in ("forza", "force"):
                while self.outbox:
                    self.flush_outbox(force=True)
            elif not self.outbox:
                self._info("nessun messaggio in coda")
            else:
                for kind, target, nick, text in self.outbox:
                    where = f"*{nick}*" if kind == "private" else f"#{target}"
                    self._info(f"in coda per {where}: {text}")
        elif cmd == "ping":
            self._send(p.Envelope(p.T_PING))
        elif cmd in ("who", "names"):
            room = p.normalize_room(rest) if rest else self._room_or_error()
            if room:
                self._send(p.Envelope(p.T_MSG, room=room, body=f"/who {room}"))
        elif cmd == "history":
            # "/history", "/history 20", "/history #stanza 20": the hub wants
            # the room without "#", and gets the one of this window if none
            args = rest.split()
            count = args.pop() if args and args[-1].isdigit() else ""
            room = p.normalize_room(args[0]) if args else self._room_or_error()
            if room:
                self._send(p.Envelope(p.T_MSG, room=room, body=f"/history {room} {count}".strip()))
        elif cmd in ROOM_COMMANDS:
            first = rest.split(" ")[0] if rest else ""
            if first.startswith("#") or (first and p.normalize_room(first) in s.joined):
                # "/kick #room nick", the IRC way: the room is already there
                room, rest = p.normalize_room(first), rest[len(first):].strip()
            else:
                room = self._room_or_error()
            if room:
                self._send(p.Envelope(p.T_MSG, room=room, body=f"/{cmd} {room} {rest}".strip()))
        else:
            # anything else is a hub command (/list, /stats, /kline...): it
            # travels as a room message, so it needs some room to ride on
            room = w.name if w.kind == "room" else next(iter(sorted(s.joined)), None)
            if room is None:
                self._error("entra prima in una stanza: i comandi viaggiano dentro una stanza")
                return
            self._send(p.Envelope(p.T_MSG, room=room, body=f"/{cmd} {rest}".strip()))

    def _splitting(self) -> bool:
        r = self.radio.state if self.radio is not None else None
        return sp.active(self.split, bool(r is not None and r.fresh and r.radio))

    def _too_long(self, text: str) -> bool:
        n = len(text.encode("utf-8"))
        limit = self.session.max_body() * (sp.MAX_PIECES if self._splitting() else 1)
        if n > limit:
            self._error(f"troppo lungo: {n} byte, il massimo è {limit}")
            return True
        return False

    def _send_pieces(self, envs: List[p.Envelope]) -> bool:
        """The first piece now, the others a little apart (rrc/split.py)."""
        if not envs or not self._send(envs[0]):
            return False
        gap = sp.pace(getattr(self.link, "rtt", None))
        for i, env in enumerate(envs[1:], start=1):
            t = threading.Timer(gap * i, self._send, args=(env,))
            t.daemon = True
            t.start()
        return True

    def _bodies(self, mtype: int, text: str, room: Optional[str] = None,
                dst: Optional[bytes] = None) -> List[str]:
        if not self._splitting():
            return [text]
        s = self.session
        return sp.pieces_for(mtype, text, src=s.my_hash, nick=s.nick, room=room, dst=dst)

    def _held(self, kind: str, target, nick: str, text: str) -> bool:
        """Queue the message if the radio is at its duty-cycle limit."""
        if self.radio is None or not self.radio.blocking():
            return False
        self.outbox.append((kind, target, nick, text))
        r = self.radio.state
        self._here([(theme.DARK, f"[coda] {text}  (radio al {r.airtime_long:.2f}% di airtime nell'ultima ora: "
                                 f"parte appena scende sotto il {self.radio.max_airtime - 0.1:.1f}%)")])
        return True

    def flush_outbox(self, force: bool = False) -> None:
        """Send one held message if the radio allows it (or if forced)."""
        if not self.outbox or (not force and self.radio is not None and self.radio.blocking()):
            return
        kind, target, nick, text = self.outbox.pop(0)
        if kind == "private":
            self._private(target, nick, text, open_window=False, queued=True)
        else:
            self._say(p.T_ACTION if kind == "action" else p.T_MSG, target, text, queued=True)

    def _say(self, mtype: int, room: str, text: str, queued: bool = False) -> None:
        s = self.session
        if self._too_long(text):
            return
        if not queued and self._held("action" if mtype == p.T_ACTION else "msg", room, s.nick, text):
            return
        envs = [p.Envelope(mtype, room=room, body=b) for b in self._bodies(mtype, room=room, text=text)]
        if not self._send_pieces(envs):
            return
        # shown at once, whole; the hub's echo carries the same id and is dropped
        self._to(self._room_window(room), theme.format_event(Event(
            "action" if mtype == p.T_ACTION else "msg", room=room, nick=s.nick, src=s.my_hash,
            text=text, own=True), s.nick))

    def _private(self, peer: bytes, nick: str, text: str, open_window: bool = True,
                 queued: bool = False) -> None:
        s = self.session
        if self._too_long(text):
            return
        if not queued and self._held("private", peer, nick, text):
            return
        try:
            envs = [s.direct_notice(peer, b) for b in self._bodies(p.T_NOTICE, text, dst=peer)]
        except ValueError as e:
            self._error(str(e))
            return
        if not self._send_pieces(envs):
            return
        line = theme.format_event(Event("direct_out", nick=nick, text=text), s.nick)
        i = self._query_window(nick, peer)
        self._to(i, line)
        if not open_window and i != self.current:
            self._here(line)

    # ── run ──────────────────────────────────────────────────────────────

    async def _drain(self) -> None:
        # one held message every 2 s at most: the queue must not turn into a burst
        while True:
            await asyncio.sleep(2.0)
            if self.outbox and self.link is not None and self.link.connected.is_set():
                self.flush_outbox()
                self.app.invalidate()

    async def _run_async(self) -> None:
        self._loop = asyncio.get_running_loop()
        for ev in self._pending:
            self._on_event(ev)
        self._pending.clear()
        drain = asyncio.ensure_future(self._drain())
        try:
            await self.app.run_async()
        finally:
            drain.cancel()

    def run(self) -> None:
        asyncio.run(self._run_async())
