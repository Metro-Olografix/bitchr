"""BitchR against real hubs, over a real (isolated) Reticulum shared instance.

Skipped unless BITCHR_LAB points at a lab. Each hub is given by the path of
its identity file; the rrc.hub destination is derived from it:

    BITCHR_LAB=1 RNS_CONFIGDIR=~/rrc-lab/rns \\
    BITCHR_HUBS="rrcd=~/rrc-lab/rrcd-home/hub_identity,mcx=~/rrc-lab/mcx-home/hub_identity" \\
    BITCHR_LONG_MOTD="<the greeting configured on the hubs>" \\
    pytest -q tests/integration

Two headless clients (Session + HubLink, no UI) share one process.
"""

import os
import threading
import time

import pytest

from bitchr.rrc import protocol as p
from bitchr.rrc.link import HubLink
from bitchr.rrc.session import Session

pytestmark = pytest.mark.skipif(not os.environ.get("BITCHR_LAB"), reason="needs a hub lab (BITCHR_LAB)")

HUBS = dict(item.split("=", 1) for item in os.environ.get("BITCHR_HUBS", "").split(",") if "=" in item)


@pytest.fixture(scope="module")
def RNS():
    import RNS as rns
    rns.Reticulum(configdir=os.path.expanduser(os.environ["RNS_CONFIGDIR"]), require_shared_instance=True,
                  loglevel=rns.LOG_WARNING)
    return rns


class Client:
    def __init__(self, RNS, nick, hub_hash, room):
        self.events = []
        self.cv = threading.Condition()
        self.identity = RNS.Identity()
        self.session = Session(self.identity.hash, nick, self._emit)
        self.link = HubLink(RNS, self.identity, hub_hash, self.session, self._emit, rooms=lambda: [room])
        self.link.start()

    def _emit(self, ev):
        with self.cv:
            self.events.append(ev)
            self.cv.notify_all()

    def wait(self, pred, timeout=30.0, after=0):
        end = time.time() + timeout
        with self.cv:
            while True:
                for ev in self.events[after:]:
                    if pred(ev):
                        return ev
                left = end - time.time()
                if left <= 0:
                    raise AssertionError(f"timed out; events: {[(e.kind, e.text) for e in self.events][-12:]}")
                self.cv.wait(left)

    def count(self, pred):
        with self.cv:
            return sum(1 for e in self.events if pred(e))

    def say(self, room, text, mtype=p.T_MSG):
        assert self.link.send(p.Envelope(mtype, room=room, body=text))


@pytest.fixture(params=sorted(HUBS))
def pair(request, RNS):
    ident = RNS.Identity.from_file(os.path.expanduser(HUBS[request.param]))
    hub_hash = RNS.Destination.hash(ident, p.HUB_APP_NAME, *p.HUB_ASPECTS)
    room = "m2-" + os.urandom(3).hex()
    a = Client(RNS, "alice", hub_hash, room)
    a.wait(lambda e: e.kind == "joined_self")
    b = Client(RNS, "bob", hub_hash, room)
    b.wait(lambda e: e.kind == "joined_self")
    a.wait(lambda e: e.kind == "join" and e.nick == "bob")  # alice saw bob arrive
    yield request.param, room, a, b
    for c in (a, b):
        c.link.stop()


def test_welcome_reports_limits(pair):
    name, room, a, b = pair
    w = a.session.welcome
    assert w is not None and w.max_msg_body_bytes > 0 and w.rate_per_minute > 0


def test_messages_both_ways_and_repeated_text(pair):
    name, room, a, b = pair
    n = len(b.events)
    a.say(room, "ngiorno")
    b.wait(lambda e: e.kind == "msg" and e.text == "ngiorno", after=n)
    a.say(room, "ngiorno")
    deadline = time.time() + 15
    while time.time() < deadline and b.count(lambda e: e.kind == "msg" and e.text == "ngiorno") < 2:
        time.sleep(0.1)
    assert b.count(lambda e: e.kind == "msg" and e.text == "ngiorno") == 2, "repeated text lost"
    n = len(a.events)
    b.say(room, "risposta da bob")
    ev = a.wait(lambda e: e.kind == "msg" and e.text == "risposta da bob", after=n)
    assert ev.nick == "bob" and not ev.own
    assert a.count(lambda e: e.kind == "msg" and e.text == "ngiorno") == 0  # own echo dropped


def test_action_and_mention(pair):
    name, room, a, b = pair
    a.say(room, "saluta @bob", p.T_ACTION)
    ev = b.wait(lambda e: e.kind == "action" and "saluta" in e.text)
    assert ev.mention and ev.nick == "alice"


def test_who_lists_both(pair):
    name, room, a, b = pair
    n = len(a.events)
    a.say(room, f"/who {room}")
    ev = a.wait(lambda e: e.kind == "who", after=n)
    assert {"alice", "bob"} <= set(ev.extra["people"].values())


def test_hostile_text_is_cleaned(pair):
    name, room, a, b = pair
    a.say(room, "rosso\x1b[31m!\x07")
    ev = b.wait(lambda e: e.kind == "msg" and e.text.startswith("rosso"))
    assert "\x1b" not in ev.text and "\x07" not in ev.text


def test_direct_notice(pair):
    name, room, a, b = pair
    if not a.session.welcome.direct_notice:
        with pytest.raises(ValueError):
            a.session.direct_notice(b.identity.hash, "psst")
        pytest.skip(f"{name} does not support direct notices")
    assert a.link.send(a.session.direct_notice(b.identity.hash, "solo per te"))
    ev = b.wait(lambda e: e.kind == "direct_notice")
    assert ev.text == "solo per te" and ev.nick == "alice"


def test_long_motd_arrives_whole(pair):
    motd = os.environ.get("BITCHR_LONG_MOTD")
    if not motd:
        pytest.skip("BITCHR_LONG_MOTD not set")
    name, room, a, b = pair
    got = " ".join(e.text for e in a.events if e.kind == "hub_notice")
    assert motd[:40] in got and motd[-40:] in got, got[:200]
