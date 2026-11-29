"""M2: hostile input, packets with several envelopes, versions, resources, rate limit."""

import hashlib
import time

import cbor2
import pytest

from bitchr.rrc import protocol as p
from bitchr.rrc import session as sess
from bitchr.rrc.session import Session

ME = bytes.fromhex("14874f531ad24c597ec2c4f1dfd13a10")
BOB = bytes.fromhex("bb176a034d085902727c698e4295f484")
HUB = bytes.fromhex("554842f299483a0afc57deb4d992289a")


def raw(t, mid=b"m" * 8, fields=None, v=1):
    return cbor2.dumps({0: v, 1: t, 2: mid, 3: 1, **(fields or {})})


def make(caps=None, rate=240):
    events = []
    s = Session(ME, "neuro", events.append)
    s.handle(p.decode(raw(p.T_WELCOME, b"w" * 8, {4: HUB, 6: {0: "RRC", 1: "0.3.2", 2: caps or {},
                                                              3: {2: 350, 4: rate}}})))
    return s, events


# ── hostile text ─────────────────────────────────────────────────────────

def test_terminal_escapes_never_reach_the_screen():
    s, ev = make()
    s.handle(p.decode(raw(p.T_MSG, b"a" * 8, {4: BOB, 5: "x", 6: "ciao\x1b[2J\x07‮dlrow", 7: "bo\x1b]0;pwn\x07b"})))
    m = ev[-1]
    assert "\x1b" not in m.text and "\x07" not in m.text and "‮" not in m.text
    assert "\x1b" not in m.nick and m.nick.startswith("bo")


def test_clean_keeps_emoji_joiner_and_limits_length():
    family = "\U0001F468‍\U0001F469‍\U0001F467"
    assert p.clean(family) == family
    assert p.clean("a\tb\nc") == "a b c" and p.clean("a\nb", newlines=True) == "a\nb"
    long = p.clean("x" * 10000)
    assert len(long) == p.TEXT_LIMIT and long.endswith("…")
    assert p.clean(None) == "" and p.clean_nick("   ") is None


def test_multiline_hub_notice_becomes_one_line_each():
    s, ev = make()
    s.handle(p.decode(raw(p.T_NOTICE, b"s" * 8, {4: HUB, 6: "rrcd 0.3.2 stats\nuptime_s=93\n\nclients=2"})))
    lines = [e.text for e in ev if e.kind == "hub_notice"]
    assert lines == ["rrcd 0.3.2 stats", "uptime_s=93", "clients=2"]


# ── framing and versions ─────────────────────────────────────────────────

def test_several_envelopes_in_one_packet():
    data = raw(p.T_MSG, b"1" * 8, {5: "r", 6: "uno"}) + raw(p.T_MSG, b"2" * 8, {5: "r", 6: "due"})
    assert [e.body for e in p.decode_stream(data)] == ["uno", "due"]
    assert [e.body for e in p.decode_stream(data + b"\xff\x00")] == ["uno", "due"]  # trailing junk


def test_future_protocol_version_is_ignored():
    assert p.decode(raw(p.T_MSG, fields={6: "x"}, v=2)) is None
    assert p.decode(cbor2.dumps({1: p.T_MSG, 2: b"x" * 8, 6: "no version key"})) is not None


# ── resources ────────────────────────────────────────────────────────────

def offer(s, payload, kind="motd", rid=b"r" * 8, size=None, sha=None):
    body = {0: rid, 1: kind, 2: size if size is not None else len(payload),
            3: sha if sha is not None else hashlib.sha256(payload).digest(), 4: "utf-8"}
    s.handle(p.decode(raw(p.T_RESOURCE_ENVELOPE, rid + b"e", {4: HUB, 6: body})))


def test_announced_motd_is_accepted_and_shown():
    s, ev = make()
    motd = ("Benvenuti su Metro Olografix\n" + "riga lunga " * 60).encode()
    assert not s.accept_resource(len(motd))  # nothing announced yet
    offer(s, motd)
    assert s.accept_resource(len(motd)) and not s.accept_resource(len(motd) + 1)
    s.resource_complete(motd)
    shown = [e.text for e in ev if e.kind == "hub_notice"]
    assert shown[0] == "Benvenuti su Metro Olografix" and shown[1].startswith("riga lunga")
    assert not s.accept_resource(len(motd))  # used once


def test_corrupted_or_unannounced_resource_is_dropped():
    s, ev = make()
    good = b"ciao a tutti"
    offer(s, good)
    s.resource_complete(b"ciao a tutt!")  # same size, wrong hash
    assert ev[-1].kind == "error"
    s.resource_complete(good)
    assert ev[-1].kind == "hub_notice"


def test_oversized_or_expired_offers_are_ignored(monkeypatch):
    s, ev = make()
    offer(s, b"x", size=sess.RESOURCE_MAX_BYTES + 1)
    assert not s.accept_resource(sess.RESOURCE_MAX_BYTES + 1)
    offer(s, b"old")
    real = time.monotonic
    monkeypatch.setattr(sess.time, "monotonic", lambda: real() + sess.RESOURCE_TTL + 1)
    assert not s.accept_resource(3)


def test_blob_resources_are_verified_but_not_shown():
    s, ev = make()
    offer(s, b"\x00\x01binary", kind="blob")
    n = len(ev)
    s.resource_complete(b"\x00\x01binary")
    assert len(ev) == n


# ── rate limit and private notices ───────────────────────────────────────

def test_client_rate_limit_stays_under_the_hub():
    s, _ = make(rate=10)  # 10/min announced -> 8 allowed by the client
    msg = p.Envelope(p.T_MSG, room="r", body="x")
    t0 = 1000.0
    allowed = [s.allow_send(msg, now=t0 + i) for i in range(10)]
    assert allowed == [True] * 8 + [False] * 2
    assert s.allow_send(msg, now=t0 + 61)  # the window moved on
    assert s.allow_send(p.Envelope(p.T_PING), now=t0 + 1)  # control traffic is not counted


def test_direct_notice_needs_the_capability():
    s, _ = make(caps={2: True})
    e = s.direct_notice(BOB, "psst")
    assert e.type == p.T_NOTICE and e.dst == BOB and e.room is None
    s2, _ = make(caps={})
    with pytest.raises(ValueError):
        s2.direct_notice(BOB, "psst")


def test_quiet_ping_updates_lag_without_a_line():
    s, ev = make()
    s.outgoing(p.Envelope(p.T_PING), quiet=True)
    s.handle(p.decode(raw(p.T_PONG, b"p" * 8, {4: HUB})))
    assert ev[-1].kind == "lag" and ev[-1].extra["quiet"] is True


def test_last_rx_moves_on_any_traffic():
    s, _ = make()
    before = s.last_rx
    time.sleep(0.01)
    s.handle(p.decode(raw(p.T_PONG, b"q" * 8, {4: HUB})))
    assert s.last_rx > before


def test_pong_matches_its_own_ping_by_the_echoed_id():
    s, ev = make()
    lost = s.outgoing(p.Envelope(p.T_PING), quiet=True)
    assert lost.body == lost.mid  # the id travels in the body, the hub echoes it
    s._ping_sent[lost.mid] = (time.monotonic() - 2000, True)  # lost on the air long ago
    ping = s.outgoing(p.Envelope(p.T_PING))
    s.handle(p.decode(raw(p.T_PONG, b"r" * 8, {4: HUB, 6: ping.mid})))
    assert ev[-1].kind == "lag" and ev[-1].extra["seconds"] < 5  # not 2000
    assert ev[-1].extra["quiet"] is False


def test_lost_pings_expire_even_without_echo():
    s, ev = make()
    old = s.outgoing(p.Envelope(p.T_PING))
    s._ping_sent[old.mid] = (time.monotonic() - 2000, False)
    s.outgoing(p.Envelope(p.T_PING))
    s.handle(p.decode(raw(p.T_PONG, b"s" * 8, {4: HUB})))  # hub without echo: oldest still alive
    assert ev[-1].kind == "lag" and ev[-1].extra["seconds"] < 5


def test_pong_for_an_expired_ping_is_ignored():
    s, ev = make()
    old = s.outgoing(p.Envelope(p.T_PING))
    s._ping_sent[old.mid] = (time.monotonic() - 2000, False)
    n = len(ev)
    s.handle(p.decode(raw(p.T_PONG, b"t" * 8, {4: HUB, 6: old.mid})))
    assert len(ev) == n or ev[-1].kind != "lag"
