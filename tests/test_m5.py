"""M5: headless mode — JSON events out, JSON commands in."""

import io
import json
import threading

import cbor2

from bitchr.headless import Headless
from bitchr.rrc import protocol as p
from bitchr.rrc.session import Session

ME = bytes.fromhex("14874f531ad24c597ec2c4f1dfd13a10")
BOB = bytes.fromhex("bb176a034d085902727c698e4295f484")
HUB = bytes.fromhex("554842f299483a0afc57deb4d992289a")


def env(t, mid, fields):
    return p.decode(cbor2.dumps({0: 1, 1: t, 2: mid, 3: 1, **fields}))


class FakeLink:
    def __init__(self, session, accept=True):
        self.session, self.sent, self.accept = session, [], accept
        self.connected = threading.Event()
        self.connected.set()

    def send(self, e, quiet=False):
        if not self.accept:
            return False
        self.session.outgoing(e, quiet=quiet)
        self.sent.append(e)
        return True


def make(caps=None):
    out = io.StringIO()
    hl = None
    s = Session(ME, "ponte", lambda ev: hl.on_event(ev))
    hl = Headless(s, ["olografix"], out=out)
    hl.link = FakeLink(s)
    s.handle(env(p.T_WELCOME, b"w" * 8, {4: HUB, 6: {0: "RRC", 1: "0.3.2", 2: caps if caps is not None else {2: True},
                                                     3: {2: 350}}}))
    s.handle(env(p.T_JOINED, b"j" * 8, {5: "olografix"}))
    return hl, s, out


def lines(out):
    return [json.loads(x) for x in out.getvalue().splitlines()]


def test_only_json_lines_on_stdout():
    hl, s, out = make()
    for raw in out.getvalue().splitlines():
        obj = json.loads(raw)
        assert "event" in obj and "ts" in obj
    ev = lines(out)
    assert ev[0]["event"] == "welcome" and ev[0]["hub"] == "RRC" and ev[0]["private"] is True
    assert ev[1] == {"event": "joined", "room": "olografix", "ts": ev[1]["ts"]}


def test_incoming_messages_carry_ids_and_repeats_are_kept():
    hl, s, out = make()
    for mid in (b"a" * 8, b"b" * 8):
        s.handle(env(p.T_MSG, mid, {4: BOB, 5: "olografix", 6: "ngiorno", 7: "bob"}))
    s.handle(env(p.T_ACTION, b"c" * 8, {4: BOB, 5: "olografix", 6: "saluta @ponte", 7: "bob"}))
    s.handle(env(p.T_NOTICE, b"d" * 8, {4: BOB, 6: "psst", 7: "bob", 8: ME}))
    ev = [e for e in lines(out) if e["event"] in ("msg", "action", "private")]
    assert [(e["event"], e["text"], e["id"]) for e in ev] == [
        ("msg", "ngiorno", (b"a" * 8).hex()), ("msg", "ngiorno", (b"b" * 8).hex()),
        ("action", "saluta @ponte", (b"c" * 8).hex()), ("private", "psst", (b"d" * 8).hex())]
    assert ev[0]["nick"] == "bob" and ev[0]["src"] == BOB.hex() and ev[0]["room"] == "olografix"
    assert ev[2]["mention"] is True and "room" not in ev[3]


def test_commands_send_and_answer_ok_with_the_envelope_id():
    hl, s, out = make()
    hl.handle_line('{"cmd":"say","room":"olografix","text":"[tg] Stefano: ciao","ref":7}')
    hl.handle_line('{"cmd":"action","room":"#olografix","text":"saluta"}')
    sent = hl.link.sent
    assert (sent[0].type, sent[0].room, sent[0].body) == (p.T_MSG, "olografix", "[tg] Stefano: ciao")
    assert sent[1].type == p.T_ACTION and sent[1].room == "olografix"
    ok = [e for e in lines(out) if e["event"] == "ok"]
    assert ok[0] == {"event": "ok", "cmd": "say", "ref": 7, "id": sent[0].mid.hex(), "ts": ok[0]["ts"]}


def test_own_messages_are_not_echoed_back():
    hl, s, out = make()
    hl.handle_line('{"cmd":"say","room":"olografix","text":"io"}')
    mine = hl.link.sent[-1]
    s.handle(env(p.T_MSG, mine.mid, {4: ME, 5: "olografix", 6: "io", 7: "ponte"}))
    assert not [e for e in lines(out) if e["event"] == "msg"]


def test_private_join_part_who_hub_nick_ping():
    hl, s, out = make()
    s.handle(env(p.T_MSG, b"e" * 8, {4: BOB, 5: "olografix", 6: "eccomi", 7: "bob"}))
    hl.handle_line('{"cmd":"private","to":"bob","text":"solo per te"}')
    assert hl.link.sent[-1].dst == BOB
    hl.handle_line('{"cmd":"join","room":"romhack"}')
    assert hl.rooms() == ["olografix", "romhack"] and hl.link.sent[-1].type == p.T_JOIN
    hl.handle_line('{"cmd":"part","room":"romhack"}')
    assert hl.rooms() == ["olografix"] and hl.link.sent[-1].type == p.T_PART
    hl.handle_line('{"cmd":"who","room":"olografix"}')
    assert hl.link.sent[-1].body == "/who olografix"
    hl.handle_line('{"cmd":"hub","room":"olografix","text":"/stats"}')
    assert hl.link.sent[-1].body == "/stats"
    hl.handle_line('{"cmd":"nick","nick":"telegram"}')
    assert s.nick == "telegram"
    hl.handle_line('{"cmd":"ping"}')
    assert hl.link.sent[-1].type == p.T_PING


def test_errors_are_events_not_crashes():
    hl, s, out = make()
    for bad in ("not json", "[1,2]", '{"cmd":"say","room":"olografix"}', '{"cmd":"say","text":"x"}',
                '{"cmd":"private","to":"nessuno","text":"x"}', '{"cmd":"hub","room":"r","text":"stats"}',
                '{"cmd":"boh"}', '{"cmd":"say","room":"r","text":"' + "x" * 400 + '"}'):
        hl.handle_line(bad)
    errs = [e for e in lines(out) if e["event"] == "error"]
    assert len(errs) == 8 and not hl.link.sent
    hl.link.accept = False
    hl.handle_line('{"cmd":"say","room":"olografix","text":"x","ref":"r1"}')
    assert lines(out)[-1]["event"] == "error" and lines(out)[-1]["ref"] == "r1"


def test_private_refused_without_the_capability():
    hl, s, out = make(caps={})
    s.handle(env(p.T_MSG, b"e" * 8, {4: BOB, 5: "olografix", 6: "eccomi", 7: "bob"}))
    hl.handle_line('{"cmd":"private","to":"bob","text":"x"}')
    assert lines(out)[-1]["event"] == "error" and "non supporta" in lines(out)[-1]["text"]


def test_state_and_quit_and_eof():
    hl, s, out = make()
    s.handle(env(p.T_NOTICE, b"n" * 8, {4: HUB, 6: "members in olografix: bob (bb176a034d08)"}))
    hl.handle_line('{"cmd":"state","ref":1}')
    st = lines(out)[-1]
    assert st["event"] == "state" and st["connected"] and st["hub"] == "RRC" and st["rooms"] == ["olografix"]
    assert st["members"]["olografix"] == ["bob", "ponte"] and st["ref"] == 1
    hl.run(io.StringIO('{"cmd":"ping"}\n{"cmd":"quit"}\n{"cmd":"ping"}\n'))
    assert hl.done.is_set() and sum(1 for e in hl.link.sent if e.type == p.T_PING) == 1
    hl2, _, _ = make()
    hl2.run(io.StringIO(""))  # stdin closed
    assert hl2.done.is_set()


def test_hub_lines_and_parted():
    hl, s, out = make()
    s.handle(env(p.T_NOTICE, b"g" * 8, {4: HUB, 6: "riga uno\nriga due"}))
    hub = [e["text"] for e in lines(out) if e["event"] == "hub"]
    assert hub == ["riga uno", "riga due"]
    s.outgoing(p.Envelope(p.T_PART, room="olografix"))
    s.handle(env(p.T_PARTED, b"p" * 8, {5: "olografix"}))
    assert lines(out)[-1]["event"] == "parted" and hl.rooms() == []
