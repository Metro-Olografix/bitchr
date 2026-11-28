"""HubLink against a fake RNS whose air loses packets, as LoRa does."""

import threading
import time
import types

import cbor2

from bitchr.rrc import link as linkmod
from bitchr.rrc import protocol as p
from bitchr.rrc.link import HubLink
from bitchr.rrc.session import Session

HUB_ID = bytes.fromhex("554842f299483a0afc57deb4d992289a")


def fake_rns(lose_welcomes=1, lose_joineds=1, late_close=0.0):
    stats = {"hello": 0, "join": 0, "links": 0, "seq": []}

    class Link:
        ACTIVE = 2

        def __init__(self, dest, established_callback, closed_callback):
            stats["links"] += 1
            self.status, self.rtt, self.mdu = Link.ACTIVE, 1.2, 383
            self.cb, self.closed_cb = None, closed_callback
            Link.current = self
            Link.all.append(self)
            threading.Timer(0.05, lambda: established_callback(self)).start()

        def set_packet_callback(self, cb): self.cb = cb
        def set_resource_strategy(self, s): pass
        def set_resource_callback(self, cb): pass
        def set_resource_concluded_callback(self, cb): pass
        def identify(self, ident): pass
        def teardown(self):
            if self.status == 0:
                return
            self.status = 0
            # RNS often learns that an abandoned link is gone much later
            threading.Timer(late_close, lambda: self.closed_cb(self)).start()

        def deliver(self, t, fields):
            obj = {0: 1, 1: t, 2: bytes([t]) + bytes(7), 3: 1, 4: HUB_ID, **fields}

            def arrive():
                if t == p.T_JOINED:
                    stats["seq"].append(("joined", fields.get(5)))
                self.cb(cbor2.dumps(obj), None)
            threading.Timer(0.05, arrive).start()

    Link.ACCEPT_APP = 1
    Link.all = []

    class Packet:
        def __init__(self, link, data): self.link, self.env = link, cbor2.loads(data)

        def send(self):
            t = self.env[1]
            if t == p.T_HELLO:
                stats["hello"] += 1
                if stats["hello"] > lose_welcomes:
                    self.link.deliver(p.T_WELCOME, {6: {0: "RRC", 1: "0.3.2", 2: {}, 3: {2: 350}}})
                self.link.deliver(p.T_NOTICE, {6: "Reticulum relay Chat"})
            elif t == p.T_JOIN:
                stats["join"] += 1
                stats["seq"].append(("join", self.env[5]))
                if stats["join"] > lose_joineds:
                    self.link.deliver(p.T_JOINED, {5: self.env[5]})

    class Transport:
        has_path = staticmethod(lambda h: True)
        request_path = staticmethod(lambda h: None)
        hops_to = staticmethod(lambda h: 1)
        next_hop_interface = staticmethod(lambda h: types.SimpleNamespace(name="RNodeInterface[HeltecV3]"))

    class Identity:
        recall = staticmethod(lambda h: object())

    class Destination:
        OUT = SINGLE = None

        def __init__(self, *a): pass

    rns = types.SimpleNamespace(Link=Link, Packet=Packet, Transport=Transport, Identity=Identity,
                                Destination=Destination, Resource=types.SimpleNamespace(COMPLETE=6))
    return rns, stats


def run(monkeypatch, **kw):
    monkeypatch.setattr(linkmod, "WATCH_TICK", 0.1)
    monkeypatch.setattr(linkmod, "JOIN_RETRY", 0.3)
    rns, stats = fake_rns(**kw)
    events = []
    me = types.SimpleNamespace(hash=bytes(16))
    s = Session(me.hash, "neuro", events.append)
    hl = HubLink(rns, me, bytes(16), s, events.append, rooms=lambda: ["olografix"])
    hl.start()
    t0 = time.time()
    while "olografix" not in s.joined and time.time() - t0 < 30:
        time.sleep(0.05)
    hl.stop()
    return s, stats, events


def test_lost_welcome_repeats_hello_on_the_same_link(monkeypatch):
    s, stats, events = run(monkeypatch, lose_welcomes=1, lose_joineds=0)
    assert s.welcome is not None and "olografix" in s.joined
    assert stats["links"] == 1 and stats["hello"] == 2  # no second link
    assert any("ripeto HELLO (2/3)" in e.text for e in events if e.kind == "status")


def test_lost_joined_repeats_join(monkeypatch):
    s, stats, events = run(monkeypatch, lose_welcomes=0, lose_joineds=1)
    assert "olografix" in s.joined and stats["join"] == 2 and stats["links"] == 1
    assert not [e for e in events if e.kind == "join"]  # no bogus "? has joined"


def test_duplicate_joined_answer_is_not_a_join_of_someone_else():
    events = []
    s = Session(bytes(16), "neuro", events.append)
    for mid in (b"a" * 8, b"b" * 8):  # answers to the JOIN and to its repetition
        s.handle(p.decode(cbor2.dumps({0: 1, 1: p.T_JOINED, 2: mid, 3: 1, 5: "olografix"})))
    assert [e.kind for e in events] == ["joined_self"]


def test_late_close_of_an_abandoned_link_does_not_drop_the_new_one(monkeypatch):
    """The first link gets no WELCOME and is abandoned; RNS reports it closed only
    after the second link is up and in the room. That must not cost a third link."""
    monkeypatch.setattr(linkmod, "WATCH_TICK", 0.1)
    monkeypatch.setattr(linkmod, "WELCOME_TIMEOUT", 0.5)
    monkeypatch.setattr(linkmod, "BACKOFF", (0.1,))
    rns, stats = fake_rns(lose_welcomes=1, lose_joineds=0, late_close=1.5)
    events = []
    me = types.SimpleNamespace(hash=bytes(16))
    s = Session(me.hash, "neuro", events.append)
    hl = HubLink(rns, me, bytes(16), s, events.append, rooms=lambda: ["olografix"])
    hl.start()
    t0 = time.time()
    while "olografix" not in s.joined and time.time() - t0 < 10:
        time.sleep(0.05)
    assert "olografix" in s.joined and stats["links"] == 2
    time.sleep(2.0)  # the first link's close callback fires in here
    try:
        assert stats["links"] == 2 and stats["hello"] == 2 and stats["join"] == 1
        first, second = rns.Link.all
        assert first.status == 0 and second.status == rns.Link.ACTIVE and hl.link is second
        assert not [e for e in events if e.kind == "disconnected"]
    finally:
        hl.stop()


def test_a_new_connection_closes_the_previous_link_if_still_up(monkeypatch):
    rns, _ = fake_rns(lose_welcomes=0, lose_joineds=0)
    me = types.SimpleNamespace(hash=bytes(16))
    s = Session(me.hash, "neuro", lambda e: None)
    hl = HubLink(rns, me, bytes(16), s, lambda e: None, rooms=lambda: [])
    old = types.SimpleNamespace(status=rns.Link.ACTIVE)
    old.teardown = lambda: setattr(old, "status", 0)
    hl.link = old
    assert hl._connect_once()
    assert old.status == 0 and hl.link is rns.Link.all[-1]
    hl.stop()


def test_joins_go_one_at_a_time(monkeypatch):
    """Two rooms at start: the second JOIN waits for the first JOINED (LoRa is half
    duplex, back-to-back JOINs collided with the hub's answers)."""
    monkeypatch.setattr(linkmod, "WATCH_TICK", 0.1)
    rns, stats = fake_rns(lose_welcomes=0, lose_joineds=0)
    events = []
    me = types.SimpleNamespace(hash=bytes(16))
    s = Session(me.hash, "neuro", events.append)
    hl = HubLink(rns, me, bytes(16), s, events.append, rooms=lambda: ["olografix", "romhack"])
    hl.start()
    t0 = time.time()
    while not {"olografix", "romhack"} <= s.joined and time.time() - t0 < 10:
        time.sleep(0.05)
    hl.stop()
    assert stats["seq"] == [("join", "olografix"), ("joined", "olografix"),
                            ("join", "romhack"), ("joined", "romhack")]


def test_a_room_that_never_answers_does_not_block_the_next(monkeypatch):
    monkeypatch.setattr(linkmod, "WATCH_TICK", 0.05)
    monkeypatch.setattr(linkmod, "JOIN_RETRY", 0.2)
    rns, stats = fake_rns(lose_welcomes=0, lose_joineds=3)  # olografix: every JOINED lost
    events = []
    me = types.SimpleNamespace(hash=bytes(16))
    s = Session(me.hash, "neuro", events.append)
    hl = HubLink(rns, me, bytes(16), s, events.append, rooms=lambda: ["olografix", "romhack"])
    hl.start()
    t0 = time.time()
    while "romhack" not in s.joined and time.time() - t0 < 10:
        time.sleep(0.05)
    hl.stop()
    joins = [r for k, r in stats["seq"] if k == "join"]
    assert joins == ["olografix"] * linkmod.JOIN_TRIES + ["romhack"]
    assert "romhack" in s.joined and "olografix" not in s.joined
