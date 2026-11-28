"""The full-screen BitchX-style interface: scrollback, two blue status bars, input line.

RNS calls back from its own threads; every event is handed to the UI loop with
call_soon_threadsafe, so screen state is only ever touched from one thread.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from typing import List, Optional

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.data_structures import Point
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.processors import BeforeInput
from prompt_toolkit.styles import Style

from .. import __version__
from ..rrc import protocol as p
from ..rrc.session import Event, Session
from . import theme
from .logo import logo_lines

SCROLLBACK = 2000

HELP = [
    "/me <azione>     azione in terza persona",
    "/who             chi c'è nella stanza",
    "/ping            misura il lag fino all'hub",
    "/clear           pulisce lo schermo",
    "/quit            esce",
    "/<comando> ...   qualsiasi altro comando va all'hub (/topic, /list, /stats...)",
]


class BitchRApp:
    def __init__(self, session: Session, room: str) -> None:
        self.session = session
        self.room = room
        self.link = None  # HubLink, set by the caller before run()
        self.lines: List[theme.Line] = []
        self.lag: Optional[float] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._pending: List[Event] = []

        self.input = Buffer(multiline=False, accept_handler=self._accept)
        kb = KeyBindings()

        @kb.add("c-c")
        @kb.add("c-d")
        def _quit(event):
            event.app.exit()

        @kb.add("c-l")
        def _redraw(event):
            event.app.renderer.clear()

        screen = Window(
            content=FormattedTextControl(self._screen_text, focusable=False,
                                         get_cursor_position=self._bottom),
            wrap_lines=True, always_hide_cursor=True, style=theme.SCREEN)
        bar1 = Window(FormattedTextControl(self._status1), height=1, style=theme.STATUS_BAR)
        bar2 = Window(FormattedTextControl(self._status2), height=1, style=theme.STATUS_BAR)
        prompt = Window(BufferControl(self.input, input_processors=[
            BeforeInput(lambda: [("fg:ansibrightcyan", f"[#{self.room}] ")])]),
            height=1, style=theme.INPUT)
        self.app = Application(
            layout=Layout(HSplit([screen, bar1, bar2, prompt]), focused_element=prompt),
            key_bindings=kb, full_screen=True, mouse_support=False,
            style=Style.from_dict({}), refresh_interval=1.0)

        for line in logo_lines(shutil.get_terminal_size((80, 24)).columns):
            self.lines.append(line)

    # ── events from other threads ────────────────────────────────────────

    def post(self, ev: Event) -> None:
        loop = self._loop
        if loop is None:
            self._pending.append(ev)
        else:
            loop.call_soon_threadsafe(self._on_event, ev)

    def _on_event(self, ev: Event) -> None:
        if ev.kind == "lag":
            self.lag = ev.extra.get("seconds")
            if not ev.extra.get("quiet"):
                self._add(theme.format_event(Event("info", text=f"lag fino all'hub: {self.lag:.2f} s"),
                                             self.session.nick))
        elif ev.kind == "who":
            for line in theme.users_block(ev.room or self.room, ev.extra.get("people", {}),
                                          self.session.key(self.session.my_hash)):
                self._add(line)
        else:
            self._add(theme.format_event(ev, self.session.nick))
            if ev.kind == "joined_self" and ev.room == self.room and self.link is not None:
                # with include_joined_member_list off the hub sends no names: ask once
                self.link.send(p.Envelope(p.T_MSG, room=self.room, body=f"/who {self.room}"))
        if self.app.is_running:
            self.app.invalidate()

    def _add(self, line: Optional[theme.Line]) -> None:
        if line is None:
            return
        self.lines.append(line)
        if len(self.lines) > SCROLLBACK:
            del self.lines[: len(self.lines) - SCROLLBACK]

    # ── rendering ────────────────────────────────────────────────────────

    def _screen_text(self) -> StyleAndTextTuples:
        out: StyleAndTextTuples = []
        for i, line in enumerate(self.lines):
            if i:
                out.append(("", "\n"))
            out.extend(line)
        return out

    def _bottom(self) -> Point:
        return Point(0, max(0, len(self.lines) - 1))

    def _status1(self) -> StyleAndTextTuples:
        s = self.session
        hub = s.welcome.hub if s.welcome else "—"
        hops = self.link.hops if self.link is not None and self.link.hops is not None else "?"
        modes = "" if self.room in s.joined else "(fuori)"
        return [("", f"[{time.strftime('%H:%M')}] [{s.nick}] [1:#{self.room}{modes}] [Act: ] "
                     f"[Hub: {hub} {hops}hop] ")]

    def _status2(self) -> StyleAndTextTuples:
        s = self.session
        people = s.members.get(self.room, {})
        lag = self.lag
        if lag is None and self.link is not None:
            lag = self.link.rtt
        lag_s = f"{lag:.1f}s" if isinstance(lag, (int, float)) else "?"
        used = len(self.input.text.encode("utf-8"))
        conn = "" if self.link is not None and self.link.connected.is_set() else " [non connesso]"
        return [("", f"[O/0 N/{len(people)} V/0] [Lag {lag_s}] [Byte {used}/{s.max_body()}]{conn}"
                     f"  -bitchr {__version__}-")]

    # ── input ────────────────────────────────────────────────────────────

    def _accept(self, buf: Buffer) -> bool:
        text = buf.text.strip()
        if text:
            self.handle_input(text)
        return False  # clear the line

    def handle_input(self, text: str) -> None:
        s = self.session
        if text.startswith("/"):
            cmd, _, rest = text[1:].partition(" ")
            cmd = cmd.lower()
            if cmd in ("quit", "exit", "bye"):
                self.app.exit()
                return
            if cmd == "clear":
                self.lines.clear()
                return
            if cmd == "help":
                for h in HELP:
                    self._add(theme.format_event(Event("info", text=h), s.nick))
                return
            if cmd == "me":
                if rest.strip():
                    self._say(p.T_ACTION, rest.strip())
                return
            if cmd == "ping":
                if self.link is not None:
                    self.link.send(p.Envelope(p.T_PING))
                return
            if cmd == "who":
                rest = rest.strip() or self.room
            # everything else is a hub command, sent as a room message
            if self.link is not None:
                self.link.send(p.Envelope(p.T_MSG, room=self.room,
                                          body=f"/{cmd} {rest}".strip()))
            return
        self._say(p.T_MSG, text)

    def _say(self, mtype: int, text: str) -> None:
        s = self.session
        if len(text.encode("utf-8")) > s.max_body():
            self._add(theme.format_event(Event(
                "error", text=f"troppo lungo: {len(text.encode('utf-8'))} byte, l'hub ne accetta {s.max_body()}"),
                s.nick))
            return
        if self.link is None or not self.link.send(p.Envelope(mtype, room=self.room, body=text)):
            return
        # shown at once; the hub's echo carries the same id and is dropped
        self._add(theme.format_event(Event("action" if mtype == p.T_ACTION else "msg",
                                           room=self.room, nick=s.nick, src=s.my_hash,
                                           text=text, own=True), s.nick))

    # ── run ──────────────────────────────────────────────────────────────

    async def _run_async(self) -> None:
        self._loop = asyncio.get_running_loop()
        for ev in self._pending:
            self._on_event(ev)
        self._pending.clear()
        await self.app.run_async()

    def run(self) -> None:
        asyncio.run(self._run_async())
