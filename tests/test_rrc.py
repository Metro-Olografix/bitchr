import cbor2

from bitchr.rrc import protocol as p
from bitchr.rrc.session import Session

ME = bytes.fromhex("14874f531ad24c597ec2c4f1dfd13a10")
BOB = bytes.fromhex("bb176a034d085902727c698e4295f484")
HUB = bytes.fromhex("554842f299483a0afc57deb4d992289a")


def env(t, mid=b"m" * 8, fields=None):
    return p.decode(cbor2.dumps({0: 1, 1: t, 2: mid, 3: 1, **(fields or {})}))


def make():
    events = []
    s = Session(ME, "neuro", events.append)
    s.handle(env(p.T_WELCOME, mid=b"w0000000", fields={4: HUB, 6: {0: "RRC", 1: "0.3.2", 2: {2: True},
                                                              3: {2: 350}}}))
    return s, events


# ── protocol ─────────────────────────────────────────────────────────────

def test_hello_roundtrip():
    e = p.hello(ME, "neuro", "0.1.0")
    raw = cbor2.loads(p.encode(e))
    assert raw[1] == p.T_HELLO and raw[4] == ME and raw[7] == "neuro"
    caps = {p.CAP_NO_ECHO: True, p.CAP_PROVE_MINE: True, p.CAP_I_PROVE: True}
    assert raw[6] == {0: "bitchr", 1: "0.1.0", 2: caps} and len(raw[2]) == 8
    back = p.decode(p.encode(e))
    assert back.type == p.T_HELLO and back.mid == e.mid


def test_decode_rejects_garbage():
    assert p.decode(b"\xff\xfe") is None
    assert p.decode(cbor2.dumps([1, 2])) is None
    assert p.decode(cbor2.dumps({1: True})) is None


def test_welcome_limits_and_caps():
    w = p.parse_welcome({0: "RRC", 1: "0.3.2", 2: {1: True, 2: True}, 3: {0: 32, 2: 300}})
    assert (w.hub, w.version, w.max_msg_body_bytes, w.direct_notice) == ("RRC", "0.3.2", 300, True)
    assert p.parse_welcome({0: "mcx", 1: 1}).version == "1"  # MeshChatX's hub sends an int
    assert p.parse_welcome("junk").max_msg_body_bytes == 350


def test_mentions():
    assert p.mentions("ciao @NeURo come va", "neuro")
    assert p.mentions("neuro: ci sei?", "neuro")
    assert not p.mentions("neurologo", "neuro")


# ── session ──────────────────────────────────────────────────────────────

def test_welcome_event_and_max_body():
    s, ev = make()
    assert ev[0].kind == "welcome" and ev[0].text == "RRC"
    assert s.max_body() == 350 and s.hub_src == HUB


def test_join_without_member_list_then_who():
    s, ev = make()
    s.handle(env(p.T_JOINED, mid=b"j1111111", fields={5: "olografix"}))  # rrcd default: no names
    assert ev[-1].kind == "joined_self" and "olografix" in s.joined
    s.handle(env(p.T_NOTICE, mid=b"n1111111", fields={4: HUB, 6: "members in olografix: NeURo_Macmini "
                                                         "(2c9f789db809), bob (bb176a034d08)"}))
    assert ev[-1].kind == "who"
    assert set(s.members["olografix"].values()) == {"NeURo_Macmini", "bob", "neuro"}


def test_join_and_part_of_others():
    s, ev = make()
    s.handle(env(p.T_JOINED, mid=b"j1", fields={5: "olografix"}))
    s.handle(env(p.T_JOINED, mid=b"j2", fields={5: "olografix", 6: [BOB], 7: "bob"}))
    assert ev[-1].kind == "join" and ev[-1].nick == "bob"
    s.handle(env(p.T_PARTED, mid=b"p2", fields={5: "olografix", 6: [BOB], 7: "bob"}))
    assert ev[-1].kind == "part" and s.key(BOB) not in s.members["olografix"]


def test_same_text_twice_is_delivered_twice():
    """The MeshChatX bug BitchR must not have: dedup is by id only."""
    s, ev = make()
    s.handle(env(p.T_JOINED, mid=b"j1", fields={5: "olografix"}))
    for mid in (b"a" * 8, b"b" * 8):
        s.handle(env(p.T_MSG, mid=mid, fields={4: BOB, 5: "olografix", 6: "ngiorno", 7: "bob"}))
    msgs = [e for e in ev if e.kind == "msg"]
    assert [m.text for m in msgs] == ["ngiorno", "ngiorno"]


def test_redelivery_with_same_id_and_own_echo_are_dropped():
    s, ev = make()
    s.handle(env(p.T_MSG, mid=b"x" * 8, fields={4: BOB, 5: "olografix", 6: "ciao", 7: "bob"}))
    s.handle(env(p.T_MSG, mid=b"x" * 8, fields={4: BOB, 5: "olografix", 6: "ciao", 7: "bob"}))
    out = s.outgoing(p.Envelope(p.T_MSG, room="olografix", body="io"))
    s.handle(env(p.T_MSG, mid=out.mid, fields={4: ME, 5: "olografix", 6: "io", 7: "neuro"}))
    assert [e.text for e in ev if e.kind == "msg"] == ["ciao"]


def test_mention_and_direct_notice_and_error():
    s, ev = make()
    s.handle(env(p.T_MSG, mid=b"m1", fields={4: BOB, 5: "olografix", 6: "@neuro ci sei?", 7: "bob"}))
    assert ev[-1].mention
    s.handle(env(p.T_NOTICE, mid=b"n2", fields={4: BOB, 6: "segreto", 7: "bob", 8: ME}))
    assert ev[-1].kind == "direct_notice" and ev[-1].nick == "bob"
    s.handle(env(p.T_ERROR, mid=b"e1", fields={4: HUB, 6: "message too large"}))
    assert ev[-1].kind == "error" and "too large" in ev[-1].text


def test_hub_notice_vs_user_notice():
    s, ev = make()
    s.handle(env(p.T_NOTICE, mid=b"h1", fields={4: HUB, 6: "Reticulum relay Chat"}))
    assert ev[-1].kind == "hub_notice"
    s.handle(env(p.T_NOTICE, mid=b"u1", fields={4: BOB, 5: "olografix", 6: "avviso", 7: "bob"}))
    assert ev[-1].kind == "notice" and ev[-1].nick == "bob"


def test_part_self_and_reset():
    s, ev = make()
    s.handle(env(p.T_JOINED, mid=b"j1", fields={5: "olografix"}))
    s.outgoing(p.Envelope(p.T_PART, room="olografix"))
    s.handle(env(p.T_PARTED, mid=b"p1", fields={5: "olografix"}))
    assert ev[-1].kind == "part_self" and "olografix" not in s.joined
    s.reset()
    assert s.welcome is None and not s.joined


def test_ping_pong_lag():
    s, ev = make()
    s.outgoing(p.Envelope(p.T_PING))
    s.handle(env(p.T_PONG, mid=b"pong0000", fields={4: HUB}))
    assert ev[-1].kind == "lag" and ev[-1].extra["seconds"] >= 0
