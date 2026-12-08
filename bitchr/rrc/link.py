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
# Single packets on a link are not retransmitted, and over LoRa one gets lost
# now and then. A lost WELCOME must not cost a whole new link (seen on the air
# on 28 Nov 2026: HELLO answered, WELCOME never arrived, the greeting did), so
# HELLO is repeated on the same link; rrcd and MeshChatX accept a re-HELLO. A
# lost JOINED would leave a room "outside" for good, so JOIN is repeated too.
HELLO_TRIES = 3
WATCH_TICK = 5.0
JOIN_RETRY = 15.0
JOIN_TRIES = 3
BACKOFF = (5, 10, 20, 40, 60)
# A hub that dies without closing the link is only noticed by RNS after its
# keepalive gives up (minutes). After IDLE_PING seconds with nothing from the
# hub BitchR sends one PING; no answer within PING_TIMEOUT tears the link down
# and the reconnect loop takes over. One small packet per quiet period.
IDLE_PING = 300.0
PING_TIMEOUT = 60.0
# Delivery proofs (rrcd 0.6, protocol.CAP_PROVE_MINE): how long to wait for the
# hub's proof of a room message before sending it once more. Six link RTTs, as
# RNS itself reckons, within these seconds.
PROOF_WAIT = (4.0, 25.0)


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
        self.on_path: Optional[Callable[[], None]] = None  # called as a link is opened, when the hops are read
        self.connected = threading.Event()
        self.idle_ping = IDLE_PING
        # Delivery proofs with a hub that does them ([lora] confirm): our room
        # messages are sent once more if the hub's proof does not come, and we
        # prove the ones we receive so the hub can do the same for us.
        self.confirm = True
        self.confirmed = 0    # our room messages the hub proved
        self.resent = 0       # sent once more for lack of a proof
        self.unconfirmed = 0  # never proved: told to the user
        self._join_sent: dict = {}  # room -> (monotonic time of last JOIN, tries)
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
                self._watch()  # until the link goes down
                self.connected.clear()
                if self._stop.is_set():
                    return
                self.emit(Event("disconnected", text="link con l'hub chiuso"))
            delay = BACKOFF[min(attempt, len(BACKOFF) - 1)]
            attempt += 1
            self._status(f"nuovo tentativo tra {delay} s")
            self._stop.wait(delay)

    def _watch(self) -> None:
        ping_at = None
        while not self._closed.wait(WATCH_TICK):
            if self._stop.is_set():
                return
            self._retry_joins()
            idle = time.monotonic() - self.session.last_rx
            if ping_at is None and self.idle_ping and idle > self.idle_ping:
                if self.send(p.Envelope(p.T_PING), quiet=True):
                    ping_at = time.monotonic()
            elif ping_at is not None:
                if self.session.last_rx > ping_at:
                    ping_at = None  # the hub answered (PONG or anything else)
                elif time.monotonic() - ping_at > PING_TIMEOUT:
                    self._status("l'hub non risponde al PING: chiudo il link")
                    try:
                        self.link.teardown()
                    except Exception:
                        pass
                    self._closed.set()

    def _retry_joins(self) -> None:
        # One JOIN in the air at a time. Each JOIN makes the hub answer with a
        # burst (our JOINED plus the "has joined" notice to every member, some
        # of them behind our own radio), and LoRa is half duplex: a second JOIN
        # sent 0.4 s after the first collided with those answers, both were lost
        # and repeated, and every repeat was one more "NeURo joined" in the
        # room (28 Nov 2026, olografix + romhack). The next room waits for the
        # JOINED of the previous one, or for its retries to run out.
        now = time.monotonic()
        for room in self.rooms():
            if room in self.session.joined:
                self._join_sent.pop(room, None)
                continue
            sent, tries = self._join_sent.get(room, (0.0, 0))
            if tries and now - sent <= JOIN_RETRY:
                return  # its answer may still come: wait
            if tries < JOIN_TRIES:
                self.send(p.Envelope(p.T_JOIN, room=room))
                return
            # this room gave up after JOIN_TRIES: go on with the next one

    def _link_closed(self, link) -> None:
        # Only the current link counts. An abandoned link is often noticed by RNS
        # minutes later (its close packet lost in the air, or the hub restarted):
        # before 1.0.1 that late callback marked the healthy link as closed, so
        # BitchR opened another one and left the good one open on the hub, which
        # then saw the same nick twice and every JOIN again (28 Nov 2026).
        if link is self.link:
            self._closed.set()

    def _drop_link(self) -> None:
        """Close the previous link before opening a new one, if it is still up."""
        link, self.link = self.link, None
        if link is not None and getattr(link, "status", None) == self.RNS.Link.ACTIVE:
            try:
                link.teardown()
            except Exception:
                pass

    def _connect_once(self) -> bool:
        RNS = self.RNS
        self._drop_link()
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
        if self.on_path is not None:
            try:
                self.on_path()  # hops and interface are read at the same moment
            except Exception:
                pass
        hub_identity = RNS.Identity.recall(self.hub_hash)
        if hub_identity is None:
            self._status(f"identità dell'hub [{hub}] sconosciuta")
            return False
        via = self._via()
        self._status(f"connessione all'hub [{hub}] · {self.hops} hop{(' via ' + via) if via else ''}")
        dest = RNS.Destination(hub_identity, RNS.Destination.OUT, RNS.Destination.SINGLE,
                               p.HUB_APP_NAME, *p.HUB_ASPECTS)
        established = threading.Event()
        if self.confirm and hasattr(dest, "set_proof_requested_callback"):
            dest.set_proof_strategy(RNS.Destination.PROVE_APP)
            dest.set_proof_requested_callback(self._proof_requested)
        link = RNS.Link(dest, established_callback=lambda l: established.set(),
                        closed_callback=self._link_closed)
        link.set_packet_callback(self._on_packet)
        # only resources a RESOURCE_ENVELOPE announced, by size; checked by SHA-256 at the end
        link.set_resource_strategy(RNS.Link.ACCEPT_APP)
        link.set_resource_callback(lambda adv: self.session.accept_resource(adv.get_data_size()))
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
        rtt = self.rtt or 1.0
        retry = max(6.0, 4 * rtt)  # 1 hop of LoRa answers in 2-3 s
        t0 = time.time()
        tries = 0
        while self.session.welcome is None and time.time() - t0 < WELCOME_TIMEOUT:
            if tries < HELLO_TRIES and time.time() - t0 >= tries * retry:
                if tries:
                    self._status(f"nessun WELCOME: ripeto HELLO ({tries + 1}/{HELLO_TRIES})")
                self.send(p.hello(self.identity.hash, self.session.nick, _version(),
                                  confirm=self.confirm))
                tries += 1
            if self._stop.wait(0.1) or self._closed.is_set():
                break
        if self.session.welcome is None:
            self._status("l'hub non ha risposto al HELLO")
            link.teardown()
            return False
        self.connected.set()
        self._join_sent.clear()
        self._retry_joins()  # first JOIN; the watchdog sends the others one by one
        return True

    def _via(self) -> str:
        try:
            iface = self.RNS.Transport.next_hop_interface(self.hub_hash)
            return str(getattr(iface, "name", "") or "")
        except Exception:
            return ""

    # ── traffic ──────────────────────────────────────────────────────────

    def send(self, env: p.Envelope, quiet: bool = False) -> bool:
        link = self.link
        if link is None or getattr(link, "status", None) != self.RNS.Link.ACTIVE:
            self.emit(Event("error", text="non connesso all'hub"))
            return False
        if not self.session.allow_send(env):
            self.emit(Event("error", text="troppi messaggi in un minuto: aspetta un momento"))
            return False
        data = p.encode(self.session.outgoing(env, quiet=quiet))
        if env.type == p.T_JOIN and env.room:
            _, tries = self._join_sent.get(env.room, (0.0, 0))
            self._join_sent[env.room] = (time.monotonic(), tries + 1)
        mdu = getattr(link, "mdu", None) or getattr(self.RNS.Link, "MDU", 0)
        if mdu and len(data) > mdu:
            self.emit(Event("error", text=f"messaggio troppo grande per il link ({len(data)} > {mdu} byte)"))
            return False
        receipt = self.RNS.Packet(link, data).send()
        if self._wants_proof(env):
            self._await_proof(receipt, env, data, link, tries=0)
        return True

    # ── delivery proofs ──────────────────────────────────────────────────

    def _wants_proof(self, env: p.Envelope) -> bool:
        """A room message (not a command) to a hub that proves them."""
        w = self.session.welcome
        if not (self.confirm and w is not None and w.proves_mine):
            return False
        if env.type not in (p.T_MSG, p.T_ACTION) or not env.room:
            return False
        return not (env.type == p.T_MSG and isinstance(env.body, str)
                    and env.body.lstrip().startswith("/"))

    def _await_proof(self, receipt, env: p.Envelope, data: bytes, link, tries: int) -> None:
        if not receipt or not hasattr(receipt, "set_timeout_callback"):
            return
        lo, hi = PROOF_WAIT
        rtt = getattr(link, "rtt", None)
        wait = 6.0 * rtt if isinstance(rtt, (int, float)) else lo
        receipt.set_timeout(min(max(wait, lo), hi))
        receipt.set_delivery_callback(lambda _r: self._proved())
        receipt.set_timeout_callback(lambda _r: self._not_proved(env, data, link, tries))

    def _proved(self) -> None:
        self.confirmed += 1

    def _not_proved(self, env: p.Envelope, data: bytes, link, tries: int) -> None:
        """RNS's thread: the hub's proof did not come in time. Once more, with
        the same id (the hub does not pass a copy on twice); then say so."""
        alive = link is self.link and getattr(link, "status", None) == self.RNS.Link.ACTIVE
        if tries == 0 and alive:
            self.resent += 1
            try:
                receipt = self.RNS.Packet(link, data).send()
            except Exception:
                receipt = None
            self._await_proof(receipt, env, data, link, tries=1)
            if receipt:
                return
        self.unconfirmed += 1
        text = env.body if isinstance(env.body, str) else ""
        shown = text if len(text) <= 40 else text[:39] + "…"
        self.emit(Event("error", room=env.room,
                        text=f"non confermato dall'hub, forse non è arrivato: «{shown}»"))

    def _proof_requested(self, packet) -> bool:
        """RNS asks, packet by packet, whether to prove what the hub sent us:
        yes for a room message, if the hub said it sends again without a proof
        (other hubs never asked, and a proof is airtime)."""
        try:
            w = self.session.welcome
            link = self.link
            if w is None or not w.wants_proofs or link is None:
                return False
            plain = link.decrypt(packet.data)
            return any(e.type in (p.T_MSG, p.T_ACTION) and e.room
                       for e in p.decode_stream(plain or b""))
        except Exception:
            return False

    def _on_packet(self, data: bytes, _packet) -> None:
        for env in p.decode_stream(data):
            self.session.handle(env)

    def _on_resource(self, resource) -> None:
        if getattr(resource, "status", None) != self.RNS.Resource.COMPLETE:
            return
        try:
            data = resource.data.read()
        except Exception:
            return
        self.session.resource_complete(bytes(data))


def _version() -> str:
    from .. import __version__
    return __version__
