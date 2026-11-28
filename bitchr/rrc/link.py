"""Reticulum transport for an RRC session: one link to one hub, kept alive.

BitchR is only ever a CLIENT of a running shared instance (rnsd, MeshChatX...):
`require_shared_instance=True`, so it can never start its own instance and
open the radios another program is using.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Callable, Optional

from . import protocol as p
from .session import Event, Session, short

PATH_TIMEOUT = 30.0
LINK_TIMEOUT = 30.0
WELCOME_TIMEOUT = 30.0
BACKOFF = (5, 10, 20, 40, 60)


def load_identity(RNS, path: str):
    """The user's BitchR identity, created on first run (mode 600)."""
    path = os.path.expanduser(path)
    if os.path.isfile(path):
        ident = RNS.Identity.from_file(path)
        if ident is not None:
            return ident
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    ident = RNS.Identity()
    ident.to_file(path)
    os.chmod(path, 0o600)
    return ident


class HubLink:
    def __init__(self, RNS, identity, hub_hash: bytes, session: Session,
                 emit: Callable[[Event], None], rooms: Callable[[], list]) -> None:
        self.RNS = RNS
        self.identity = identity
        self.hub_hash = bytes(hub_hash)
        self.session = session
        self.emit = emit
        self.rooms = rooms  # rooms to (re)join after every WELCOME
        self.link = None
        self.hops: Optional[int] = None
        self.connected = threading.Event()
        self._stop = threading.Event()
        self._closed = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ── lifecycle ────────────────────────────────────────────────────────

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="hub-link", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        link = self.link
        if link is not None:
            try:
                link.teardown()
            except Exception:
                pass

    @property
    def rtt(self) -> Optional[float]:
        link = self.link
        rtt = getattr(link, "rtt", None) if link is not None else None
        return rtt if isinstance(rtt, (int, float)) else None

    def _status(self, text: str) -> None:
        self.emit(Event("status", text=text))

    def _run(self) -> None:
        attempt = 0
        while not self._stop.is_set():
            ok = False
            try:
                ok = self._connect_once()
            except Exception as e:  # never let the thread die
                self._status(f"errore di connessione: {e}")
            if self._stop.is_set():
                return
            if ok:
                attempt = 0
                self._closed.wait()  # until the link goes down
                self.connected.clear()
                if self._stop.is_set():
                    return
                self.emit(Event("disconnected", text="link con l'hub chiuso"))
            delay = BACKOFF[min(attempt, len(BACKOFF) - 1)]
            attempt += 1
            self._status(f"nuovo tentativo tra {delay} s")
            self._stop.wait(delay)

    def _connect_once(self) -> bool:
        RNS = self.RNS
        self._closed.clear()
        self.session.reset()
        hub = short(self.hub_hash)
        if not RNS.Transport.has_path(self.hub_hash):
            self._status(f"cerco il percorso per l'hub [{hub}]…")
            RNS.Transport.request_path(self.hub_hash)
            t0 = time.time()
            while not RNS.Transport.has_path(self.hub_hash) and time.time() - t0 < PATH_TIMEOUT:
                if self._stop.wait(0.2):
                    return False
            if not RNS.Transport.has_path(self.hub_hash):
                self._status(f"nessun percorso per l'hub [{hub}]")
                return False
        self.hops = RNS.Transport.hops_to(self.hub_hash)
        hub_identity = RNS.Identity.recall(self.hub_hash)
        if hub_identity is None:
            self._status(f"identità dell'hub [{hub}] sconosciuta")
            return False
        via = self._via()
        self._status(f"connessione all'hub [{hub}] · {self.hops} hop{(' via ' + via) if via else ''}")
        dest = RNS.Destination(hub_identity, RNS.Destination.OUT, RNS.Destination.SINGLE,
                               p.HUB_APP_NAME, *p.HUB_ASPECTS)
        established = threading.Event()
        link = RNS.Link(dest, established_callback=lambda l: established.set(),
                        closed_callback=lambda l: self._closed.set())
        link.set_packet_callback(self._on_packet)
        link.set_resource_strategy(RNS.Link.ACCEPT_ALL)
        link.set_resource_concluded_callback(self._on_resource)
        self.link = link
        t0 = time.time()
        while not established.is_set() and time.time() - t0 < LINK_TIMEOUT:
            if self._stop.wait(0.1) or self._closed.is_set():
                break
        if not established.is_set():
            self._status("il link con l'hub non si è stabilito")
            link.teardown()
            return False
        link.identify(self.identity)
        self.send(p.hello(self.identity.hash, self.session.nick, _version()))
        t0 = time.time()
        while self.session.welcome is None and time.time() - t0 < WELCOME_TIMEOUT:
            if self._stop.wait(0.1) or self._closed.is_set():
                break
        if self.session.welcome is None:
            self._status("l'hub non ha risposto al HELLO")
            link.teardown()
            return False
        self.connected.set()
        for room in self.rooms():
            self.send(p.Envelope(p.T_JOIN, room=room))
        return True

    def _via(self) -> str:
        try:
            iface = self.RNS.Transport.next_hop_interface(self.hub_hash)
            return str(getattr(iface, "name", "") or "")
        except Exception:
            return ""

    # ── traffic ──────────────────────────────────────────────────────────

    def send(self, env: p.Envelope) -> bool:
        link = self.link
        if link is None or getattr(link, "status", None) != self.RNS.Link.ACTIVE:
            self.emit(Event("error", text="non connesso all'hub"))
            return False
        data = p.encode(self.session.outgoing(env))
        mdu = getattr(link, "mdu", None) or getattr(self.RNS.Link, "MDU", 0)
        if mdu and len(data) > mdu:
            self.emit(Event("error", text=f"messaggio troppo grande per il link ({len(data)} > {mdu} byte)"))
            return False
        self.RNS.Packet(link, data).send()
        return True

    def _on_packet(self, data: bytes, _packet) -> None:
        env = p.decode(data)
        if env is not None:
            self.session.handle(env)

    def _on_resource(self, resource) -> None:
        try:
            data = resource.data.read()
        except Exception:
            return
        env = p.decode(data)
        if env is not None:
            self.session.handle(env)
        elif isinstance(data, (bytes, bytearray)):
            # a large NOTICE / MOTD body sent raw after a RESOURCE_ENVELOPE
            try:
                text = bytes(data).decode("utf-8")
            except UnicodeDecodeError:
                return
            self.emit(Event("hub_notice", nick=self.session.welcome.hub if self.session.welcome else "hub",
                            text=text))


def _version() -> str:
    from .. import __version__
    return __version__
