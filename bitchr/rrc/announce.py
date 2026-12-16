"""Announce a destination with BitchR's identity, so the network knows it.

BitchR only opens a link to the hub and announces nothing: a hub like rrcd
then has no destination of BitchR's identity, cannot ask its Reticulum
instance which interface the client comes in on, and has to guess from the
link's RTT and MTU. With ``[server] announce = <hours>`` (or
``--announce <hours>``) BitchR registers the destination ``bitchr.client``
with its own identity and announces it at start and then every that many
hours, with the nick as app data. It stays registered while BitchR runs, so
the shared instance keeps a path to it and answers path requests for it.

Every announce also goes out on the radios of the shared instance: well under
a second of airtime each time. Off by default.
"""

from __future__ import annotations

import threading
from typing import Optional

APP_NAME = "bitchr"
ASPECTS = ("client",)
MIN_HOURS = 0.25  # no more than one announce every 15 minutes


class Announcer:
    def __init__(self, RNS, identity, hours: float, nick: str = "") -> None:
        if hours < MIN_HOURS:
            raise ValueError(f"announce interval must be at least {MIN_HOURS} hours")
        self.RNS = RNS
        self.identity = identity
        self.every = hours * 3600.0
        self.nick = nick
        self.count = 0
        self.destination = RNS.Destination(identity, RNS.Destination.IN, RNS.Destination.SINGLE,
                                           APP_NAME, *ASPECTS)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @property
    def hash(self) -> bytes:
        return self.destination.hash

    def announce(self) -> None:
        self.destination.announce(app_data=self.nick.encode("utf-8")[:32] or None)
        self.count += 1

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.announce()
            except Exception:  # a failed announce must not take the client down
                pass
            self._stop.wait(self.every)

    def start(self) -> "Announcer":
        self._thread = threading.Thread(target=self._run, name="bitchr-announce", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()


def start(RNS, identity, hours: float, nick: str = "") -> Optional[Announcer]:
    """An Announcer already running, or None when ``hours`` is 0 (off)."""
    if not hours:
        return None
    return Announcer(RNS, identity, hours, nick).start()
