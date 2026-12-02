"""M4: the radio towards the hub, airtime, cost of a message, duty-cycle queue."""

import threading
import time

import pytest

from bitchr import config as conf
from bitchr.rrc import protocol as p
from bitchr.rrc import radio as rmod
from bitchr.rrc.radio import RadioMonitor, RadioState, airtime_seconds, link_packet_bytes, read_state
from bitchr.rrc.session import Session
from bitchr.ui import theme

HUB = bytes.fromhex("7039005a0c3de945a5e6be383cdc3c60")
ME = bytes.fromhex("14874f531ad24c597ec2c4f1dfd13a10")


def text_of(frags):
    return "".join(t for _, t in frags)


class FakeReticulum:
    """The two RPC answers, shaped like RNS 1.3.7 / 1.5.6 give them (captured on the MacBook)."""

    def __init__(self, airtime_long=0.42, iface="RNodeInterface[HeltecV3]"):
        self.iface, self.airtime_long = iface, airtime_long

    def get_next_hop_if_name(self, h):
        return self.iface

    def get_interface_stats(self):
        return {"interfaces": [
            {"name": "Shared Instance[37428]", "short_name": "Reticulum", "type": "LocalServerInterface",
             "status": True, "bitrate": 1000000000},
            {"name": "RNodeInterface[HeltecV3]", "short_name": "HeltecV3", "type": "RNodeInterface",
             "status": True, "bitrate": 3125.0, "airtime_short": 2.08, "airtime_long": self.airtime_long,
             "channel_load_short": 11.28, "channel_load_long": 5.08, "noise_floor": -109},
        ]}


# ── cost on the air ──────────────────────────────────────────────────────

def test_link_packet_size_and_airtime():
    assert link_packet_bytes(0) == 67 + 16 and link_packet_bytes(15) == 67 + 16 and link_packet_bytes(16) == 67 + 32
    t = airtime_seconds(100, 3125.0)
    assert 0.4 < t < 0.6  # ~179 bytes at 3125 bit/s plus the preamble
    assert airtime_seconds(100, None) is None and airtime_seconds(100, 0) is None


# ── reading the radio ────────────────────────────────────────────────────

def test_read_state_finds_the_radio_towards_the_hub():
    st = read_state(FakeReticulum(), HUB)
    assert st.radio and st.short_name == "HeltecV3" and st.bitrate == 3125.0
    assert st.airtime_long == 0.42 and st.channel_load_long == 5.08 and st.fresh


def test_hub_on_the_lan_is_not_a_radio():
    st = read_state(FakeReticulum(iface="Shared Instance[37428]"), HUB)
    assert not st.radio and st.airtime_long is None
    assert read_state(FakeReticulum(iface=None), HUB).interface is None


# ── the duty-cycle decision ──────────────────────────────────────────────

def mon(limit=0.9):
    return RadioMonitor(FakeReticulum(), HUB, max_airtime=limit)


def test_queue_with_hysteresis():
    m = mon()
    for air, expect in ((0.5, False), (0.9, True), (0.85, True), (0.79, False), (0.88, False)):
        m.update(RadioState(radio=True, airtime_long=air, ts=time.monotonic()))
        assert m.blocking() is expect, air


def test_never_blocks_on_stale_lan_or_disabled():
    m = mon()
    m.update(RadioState(radio=True, airtime_long=1.5, ts=time.monotonic() - rmod.STALE - 1))
    assert not m.blocking()
    m.update(RadioState(radio=False, airtime_long=None, ts=time.monotonic()))
    assert not m.blocking()
    off = mon(limit=0)
    off.update(RadioState(radio=True, airtime_long=5.0, ts=time.monotonic()))
    assert not off.blocking()


def test_monitor_thread_reads_and_survives_errors():
    class Broken(FakeReticulum):
        def get_interface_stats(self):
            raise ConnectionError("rpc down")
    m = RadioMonitor(Broken(), HUB, interval=0.05)
    m.start()
    time.sleep(0.2)
    m.stop()
    assert not m.blocking()  # a dead RPC never blocks the chat
    m2 = RadioMonitor(FakeReticulum(airtime_long=0.95), HUB, max_airtime=0.9, interval=0.05)
    m2.start()
    time.sleep(0.2)
    m2.stop()
    assert m2.blocking() and m2.state.short_name == "HeltecV3"


# ── the UI: queue, status bar ────────────────────────────────────────────

class FakeLink:
    def __init__(self, session):
        self.session, self.sent, self.hops, self.rtt = session, [], 1, 1.2
        self.connected = threading.Event()
        self.connected.set()

    def send(self, env, quiet=False):
        self.session.outgoing(env, quiet=quiet)
        self.sent.append(env)
        return True


def make(air):
    from bitchr.ui.app import BitchRApp
    s = Session(ME, "neuro", lambda e: None)
    s.welcome = p.Welcome(hub="RRC", caps={2: True})
    s.joined.add("olografix")
    app = BitchRApp(s, ["olografix"], logo="none", bell=False)
    app.link = FakeLink(s)
    app.focus(1)  # already in the room, as after the hub's JOINED
    app.radio = mon()
    app.radio.update(RadioState(interface="RNodeInterface[HeltecV3]", short_name="HeltecV3", radio=True,
                                bitrate=3125.0, airtime_long=air, ts=time.monotonic()))
    return app


def test_status_bars_show_radio_airtime_and_cost():
    app = make(0.42)
    assert "[Hub: RRC 1hop HeltecV3]" in text_of(app._status1())
    app.input.text = "ciao a tutti"
    bar = app._status2()
    assert ("", "[Air 0.42%/1%]") in bar
    assert "[Byte 12/1050 ~0." in text_of(bar)  # 1.2.0: over a radio, up to 3 pieces
    app.radio.update(RadioState(radio=True, short_name="HeltecV3", airtime_long=0.7, ts=time.monotonic()))
    assert (theme.AIR_WARN, "[Air 0.70%/1%]") in app._status2()


def test_messages_wait_at_the_limit_and_leave_when_it_drops():
    app = make(0.95)
    app.handle_input("ngiorno")
    app.handle_input("/me saluta")
    assert app.link.sent == [] and len(app.outbox) == 2
    assert "[coda] ngiorno" in text_of(app.lines[-2])
    assert (theme.ACT_MENTION, "[coda 2]") in app._status2()
    assert (theme.AIR_WARN, "[Air 0.95%/1%]") in app._status2()  # colours follow the legal 1%
    app.flush_outbox()
    assert app.link.sent == []  # still at the limit
    app.radio.update(RadioState(radio=True, airtime_long=0.6, ts=time.monotonic()))
    app.flush_outbox()
    app.flush_outbox()
    assert [(e.type, e.body) for e in app.link.sent] == [(p.T_MSG, "ngiorno"), (p.T_ACTION, "saluta")]
    assert not app.outbox


def test_coda_commands():
    app = make(0.95)
    app.handle_input("uno")
    app.handle_input("due")
    app.handle_input("/coda")
    assert "in coda per #olografix: due" in text_of(app.lines[-1])
    app.handle_input("/coda forza")
    assert [e.body for e in app.link.sent] == ["uno", "due"]
    app.handle_input("tre")
    app.handle_input("/coda svuota")
    assert not app.outbox and "1 messaggi scartati" in text_of(app.lines[-1])


def test_lora_config(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("[lora]\nmax_airtime = 0.5\ninterval = 5\n")
    c = conf.load(str(f))
    assert (c.max_airtime, c.radio_interval) == (0.5, 5.0)
    f.write_text("[lora]\nmax_airtime = -1\n")
    with pytest.raises(ValueError):
        conf.load(str(f))
    f.write_text("[lora]\ninterval = 1\n")
    with pytest.raises(ValueError):
        conf.load(str(f))


def test_default_is_measure_only():
    assert conf.Config().max_airtime == 0.0
    m = RadioMonitor(FakeReticulum(), HUB)
    m.update(RadioState(radio=True, airtime_long=1.5, ts=time.monotonic()))
    assert not m.blocking()


def test_legal_limit_warning_once_each_way():
    calls = []
    m = RadioMonitor(FakeReticulum(), HUB, on_limit=lambda over, st: calls.append((over, st.airtime_long)))
    for air in (0.5, 1.2, 1.3, 0.95, 0.85, 1.0):
        m.update(RadioState(radio=True, airtime_long=air, ts=time.monotonic()))
    assert calls == [(True, 1.2), (False, 0.85), (True, 1.0)]
    assert not m.blocking()  # warned, never held


def test_over_the_limit_is_red_and_messages_still_leave():
    app = make(1.2)
    app.radio.max_airtime = 0.0  # the default
    assert (theme.AIR_BAD, "[Air 1.20%/1%]") in app._status2()
    app.handle_input("ngiorno")
    assert [e.body for e in app.link.sent] == ["ngiorno"] and not app.outbox
