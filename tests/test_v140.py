"""1.4.0: delivery proofs with a hub that does them, /whois and /history in the help."""

import types

import cbor2
import pytest

from bitchr import config as conf
from bitchr.rrc import protocol as p
from bitchr.rrc.link import HubLink
from bitchr.rrc.session import Session
from bitchr.ui import app as A

from test_m3 import make

ME, HUB, BOB = bytes([1]) * 16, bytes([9]) * 16, bytes([2]) * 16


class Receipt:
    def __init__(self):
        self.timeout = self.on_delivery = self.on_timeout = None

    def set_timeout(self, t): self.timeout = t
    def set_delivery_callback(self, cb): self.on_delivery = cb
    def set_timeout_callback(self, cb): self.on_timeout = cb


def setup(caps, confirm=True, rtt=1.5):
    sent = []

    class Link:
        ACTIVE = 2

        def __init__(self):
            self.status, self.rtt, self.mdu = Link.ACTIVE, rtt, 383

        def decrypt(self, data): return data

    class Packet:
        def __init__(self, link, data): self.data = data

        def send(self):
            r = Receipt()
            sent.append((cbor2.loads(self.data), r))
            return r

    rns = types.SimpleNamespace(Link=Link, Packet=Packet)
    events = []
    s = Session(ME, "neuro", events.append)
    s.welcome = p.Welcome(hub="RRC", caps=caps)
    hl = HubLink(rns, types.SimpleNamespace(hash=ME), HUB, s, events.append, rooms=lambda: [])
    hl.confirm = confirm
    hl.link = Link()
    return hl, sent, events


def test_hello_asks_for_proofs_unless_turned_off():
    caps = p.hello(ME, "neuro", "1.4.0").body[p.B_HELLO_CAPS]
    assert caps == {p.CAP_NO_ECHO: True, p.CAP_PROVE_MINE: True, p.CAP_I_PROVE: True}
    assert p.hello(ME, "neuro", "1.4.0", confirm=False).body[p.B_HELLO_CAPS] == {p.CAP_NO_ECHO: True}
    w = p.parse_welcome({p.B_WELCOME_CAPS: {65: True, 66: True}})
    assert w.proves_mine and w.wants_proofs
    assert not p.parse_welcome({p.B_WELCOME_CAPS: {1: True}}).proves_mine


def test_a_room_message_without_the_hubs_proof_is_sent_once_more_then_reported():
    hl, sent, events = setup({p.CAP_PROVE_MINE: True})
    env = p.Envelope(p.T_MSG, room="olografix", body="ciao a tutti")
    assert hl.send(env)
    (first, r1), = sent
    assert r1.timeout == 9.0  # 6 RTTs
    r1.on_timeout(r1)
    assert len(sent) == 2 and hl.resent == 1
    again, r2 = sent[1]
    assert again == first and again[2] == env.mid  # the same envelope, the same id
    assert not [e for e in events if e.kind == "error"]
    r2.on_timeout(r2)
    assert len(sent) == 2 and hl.unconfirmed == 1
    (err,) = [e for e in events if e.kind == "error"]
    assert err.room == "olografix" and "non confermato" in err.text and "ciao a tutti" in err.text


def test_a_proof_ends_it_and_other_packets_are_not_tracked():
    hl, sent, events = setup({p.CAP_PROVE_MINE: True}, rtt=0.01)
    hl.send(p.Envelope(p.T_ACTION, room="olografix", body="saluta"))
    assert sent[0][1].timeout == 4.0  # never under PROOF_WAIT's floor
    sent[0][1].on_delivery(sent[0][1])
    assert hl.confirmed == 1 and len(sent) == 1 and not events
    for env in (p.Envelope(p.T_MSG, room="olografix", body="/who olografix"),  # a command
                p.Envelope(p.T_JOIN, room="olografix"), p.Envelope(p.T_PING),
                p.Envelope(p.T_NOTICE, body="psst", dst=BOB)):
        hl.send(env)
    assert all(r.on_timeout is None for _e, r in sent[1:])


def test_nothing_is_tracked_with_a_hub_that_does_not_prove_or_with_confirm_off():
    for caps, confirm in (({}, True), ({p.CAP_PROVE_MINE: True}, False)):
        hl, sent, _ = setup(caps, confirm=confirm)
        hl.send(p.Envelope(p.T_MSG, room="olografix", body="ciao"))
        assert sent[0][1].on_timeout is None


def test_a_link_that_went_away_gets_no_second_copy():
    hl, sent, events = setup({p.CAP_PROVE_MINE: True})
    hl.send(p.Envelope(p.T_MSG, room="olografix", body="ciao"))
    hl.link.status = 0
    sent[0][1].on_timeout(sent[0][1])
    assert len(sent) == 1 and hl.resent == 0 and hl.unconfirmed == 1
    assert [e.kind for e in events] == ["error"]


def test_we_prove_room_messages_only_to_a_hub_that_sends_again():
    def packet(t, **kw):
        return types.SimpleNamespace(data=p.encode(p.Envelope(t, src=BOB, **kw)))

    hl, _, _ = setup({p.CAP_I_PROVE: True})
    assert hl._proof_requested(packet(p.T_MSG, room="olografix", body="ciao")) is True
    assert hl._proof_requested(packet(p.T_ACTION, room="olografix", body="x")) is True
    assert hl._proof_requested(packet(p.T_NOTICE, room="olografix", body="mode")) is False
    assert hl._proof_requested(packet(p.T_JOINED, room="olografix")) is False
    assert hl._proof_requested(types.SimpleNamespace(data=b"\xff")) is False
    other, _, _ = setup({})  # a hub that never asked: a proof would be airtime for nothing
    assert other._proof_requested(packet(p.T_MSG, room="olografix", body="ciao")) is False


def test_confirm_in_the_config(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('[server]\nhub = "' + "ab" * 16 + '"\n[lora]\nconfirm = false\n')
    assert conf.load(str(f)).confirm is False
    f.write_text('[server]\nhub = "' + "ab" * 16 + '"\n')
    assert conf.load(str(f)).confirm is True
    f.write_text('[lora]\nconfirm = "si"\n')
    with pytest.raises(ValueError):
        conf.load(str(f))


def test_history_goes_to_the_hub_with_the_room_and_without_the_hash_sign():
    app, _ = make()
    sent = app.link.sent
    for typed in ("/history", "/history 20", "/history #olografix 5", "/history olografix"):
        app.handle_input(typed)
    bodies = [e.body for e in sent if e.type == p.T_MSG and str(e.body).startswith("/history")]
    assert bodies == ["/history olografix", "/history olografix 20",
                      "/history olografix 5", "/history olografix"]
    assert any("/whois" in line for line in A.HELP_HUB) and any("/history" in line for line in A.HELP_HUB)
