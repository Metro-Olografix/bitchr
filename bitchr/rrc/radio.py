"""What sending costs on the air: the radio the hub is reached through, and its airtime.

Everything comes from the shared instance over its RPC, the same calls rnstatus
and rnpath use: the name of the next-hop interface towards the hub, and that
interface's statistics. An RNode reports airtime over a short (~15 s) and a
long (~1 h) window, in percent.

On 868 MHz the legal duty cycle is 1% of the time per hour (EU, g1 sub-band).
BitchR always measures it and says when our radio goes over (and back under)
LEGAL_LIMIT. Holding messages is optional: with `max_airtime` > 0 room messages
wait in a queue while the long-window airtime is at that value and leave again
below `max_airtime - RESUME_GAP`. That is our own transmitter: the hub's echo to
everyone else is the hub's budget.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

LEGAL_LIMIT = 1.0  # percent of the last hour (EU 868 MHz, g1 sub-band)
RESUME_GAP = 0.1  # percent points of hysteresis
STALE = 60.0  # seconds: older readings are not trusted (and do not block)

# RNS link DATA packet around an RRC envelope: header (2) + link id (16) +
# context (1), then the token: IV (16) + AES-CBC ciphertext (PKCS7) + HMAC (32)
_LINK_OVERHEAD = 2 + 16 + 1 + 16 + 32
# LoRa preamble and header, roughly, at the settings Reticulum uses (SF7-SF10)
_LORA_FIXED_S = 0.04


def link_packet_bytes(envelope_bytes: int) -> int:
    ciphertext = (envelope_bytes // 16 + 1) * 16
    return _LINK_OVERHEAD + ciphertext


def airtime_seconds(envelope_bytes: int, bitrate: Optional[float]) -> Optional[float]:
    """Rough time on the air for one envelope on a radio of `bitrate` bit/s."""
    if not bitrate or bitrate <= 0:
        return None
    return link_packet_bytes(envelope_bytes) * 8 / bitrate + _LORA_FIXED_S


@dataclass
class RadioState:
    interface: Optional[str] = None  # next-hop interface towards the hub
    short_name: Optional[str] = None
    radio: bool = False  # an RNode (LoRa) or something else (LAN, local)
    up: bool = True
    bitrate: Optional[float] = None
    airtime_short: Optional[float] = None  # percent
    airtime_long: Optional[float] = None  # percent
    channel_load_long: Optional[float] = None  # percent
    noise_floor: Optional[int] = None
    ts: float = 0.0

    @property
    def fresh(self) -> bool:
        return bool(self.ts) and time.monotonic() - self.ts < STALE


def read_state(reticulum, hub_hash: bytes) -> RadioState:
    """One reading; raises if the shared instance does not answer."""
    name = reticulum.get_next_hop_if_name(hub_hash)
    name = str(name) if name else None
    st = RadioState(interface=name, ts=time.monotonic())
    if not name or name == "None":
        st.interface = None
        return st
    stats = reticulum.get_interface_stats() or {}
    for i in stats.get("interfaces", []):
        if i.get("name") != name:
            continue
        st.short_name = i.get("short_name")
        st.up = bool(i.get("status", True))
        st.bitrate = i.get("bitrate")
        st.radio = "airtime_long" in i or "RNode" in str(i.get("type", ""))
        st.airtime_short = i.get("airtime_short")
        st.airtime_long = i.get("airtime_long")
        st.channel_load_long = i.get("channel_load_long")
        st.noise_floor = i.get("noise_floor")
        break
    return st


class RadioMonitor:
    def __init__(self, reticulum, hub_hash: bytes, max_airtime: float = 0.0,
                 interval: float = 10.0, on_change: Optional[Callable[[], None]] = None,
                 on_limit: Optional[Callable[[bool, RadioState], None]] = None) -> None:
        self.reticulum = reticulum
        self.hub_hash = bytes(hub_hash)
        self.max_airtime = max_airtime  # percent; 0 disables the queue
        self.interval = interval
        self.on_change = on_change
        self.on_limit = on_limit  # called with (over, state) when crossing LEGAL_LIMIT
        self.state = RadioState()
        self.throttled = False
        self.over_legal = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="radio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.update(read_state(self.reticulum, self.hub_hash))
            except Exception:
                pass  # keep the last reading; it goes stale and stops blocking
            self._stop.wait(self.interval)

    def update(self, st: RadioState) -> None:
        self.state = st
        self.throttled = self.decide(st, self.throttled)
        if st.radio and st.airtime_long is not None and st.fresh:
            # same hysteresis as the queue, so a reading hovering at 1% warns once
            over = st.airtime_long >= (LEGAL_LIMIT - RESUME_GAP if self.over_legal else LEGAL_LIMIT)
            if over != self.over_legal:
                self.over_legal = over
                if self.on_limit is not None:
                    self.on_limit(over, st)
        if self.on_change is not None:
            self.on_change()

    def decide(self, st: RadioState, throttled: bool) -> bool:
        if not self.max_airtime or not st.radio or st.airtime_long is None or not st.fresh:
            return False
        if throttled:
            return st.airtime_long >= self.max_airtime - RESUME_GAP
        return st.airtime_long >= self.max_airtime

    def blocking(self) -> bool:
        """True while room messages must wait (re-checked against freshness)."""
        return self.throttled and self.decide(self.state, True)
