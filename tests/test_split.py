"""1.2.0: long messages in pieces of one LoRa frame, sent a little apart."""

import json
import time

import pytest

from bitchr import config as conf
from bitchr.rrc import protocol as p
from bitchr.rrc import split as sp
from bitchr.rrc.radio import RadioState

from test_m3 import ME, make, text_of
from test_m4 import mon
from test_m5 import make as make_headless, lines

TEXT_350 = ("Oggi in terrazzo il transport solare ha tenuto tutta la notte, la batteria "
            "e' scesa solo al 71% e alle otto era gia' in carica. Il ponte ha inoltrato "
            "i messaggi di vjt e di mic senza perdite, e la nuova versione di rrcd manda "
            "le statistiche a righe. Stasera provo il T-Deck in giro per Pescara con "
            "l'antenna nuova e vediamo quanti hop fa.")


def unsplit(bodies):
    return " ".join(b[:-len(sp.CONTINUES)] if b.endswith(sp.CONTINUES) else b for b in bodies)


def sizes(bodies, room="olografix"):
    return [sp.envelope_bytes(p.T_MSG, b, src=ME, nick="NeURo", room=room) for b in bodies]


def test_a_short_message_is_one_piece():
    assert sp.pieces_for(p.T_MSG, "ciao", src=ME, nick="NeURo", room="olografix") == ["ciao"]


def test_350_bytes_become_a_few_pieces_of_one_frame_each():
    assert len(TEXT_350.encode()) > 330
    bodies = sp.pieces_for(p.T_MSG, TEXT_350, src=ME, nick="NeURo", room="olografix")
    assert 3 <= len(bodies) <= 5
    assert all(n <= sp.FRAME_BYTES for n in sizes(bodies))
    assert all(b.endswith(sp.CONTINUES) for b in bodies[:-1]) and not bodies[-1].endswith(sp.CONTINUES)
    assert unsplit(bodies) == TEXT_350


def test_a_word_longer_than_a_frame_is_cut_inside():
    word = "x" * 400
    bodies = sp.pieces_for(p.T_MSG, word, src=ME, nick="NeURo", room="olografix")
    assert len(bodies) > 2 and all(n <= sp.FRAME_BYTES for n in sizes(bodies))
    assert "".join(b.rstrip(sp.CONTINUES) for b in bodies) == word


def test_modes_and_pace():
    assert sp.active("always", False) and sp.active("auto", True)
    assert not sp.active("auto", False) and not sp.active("off", True)
    assert sp.pace(None) == 1.0 and sp.pace(0.01) == 1.0 and sp.pace(2.5) == 2.5 and sp.pace(30) == 4.0


def test_config_and_flag(tmp_path):
    f = tmp_path / "c.toml"
    assert conf.Config().split == "auto"
    f.write_text('[lora]\nsplit = "always"\n')
    assert conf.load(str(f)).split == "always"
    f.write_text('[lora]\nsplit = "sometimes"\n')
    with pytest.raises(ValueError, match="split"):
        conf.load(str(f))
    from bitchr.cli import _args
    f.write_text('[server]\nhub = "7039005a0c3de945a5e6be383cdc3c60"\n')
    assert _args(["--config", str(f), "--split", "off"]).cfg.split == "off"


def _on_radio(app):
    app.radio = mon(0)
    app.radio.update(RadioState(interface="RNodeInterface[HeltecV3]", radio=True, bitrate=3125.0,
                                airtime_long=0.1, ts=time.monotonic()))


def test_ui_over_a_radio_sends_pieces_apart_and_shows_the_whole_message(monkeypatch):
    monkeypatch.setattr(sp, "PACE", (0.1, 0.1))
    app, s = make()
    _on_radio(app)
    app.link.sent.clear()
    app.handle_input(TEXT_350)
    assert len(app.link.sent) == 1  # the first piece at once
    expected = app._bodies(p.T_MSG, TEXT_350, room="olografix")
    deadline = time.monotonic() + 5.0  # slow CI runners (macOS) fire the timers late
    while time.monotonic() < deadline:
        sent = [e for e in app.link.sent if e.type == p.T_MSG]
        if len(sent) >= len(expected):
            break
        time.sleep(0.02)
    assert len(sent) >= 3 and unsplit([e.body for e in sent]) == TEXT_350
    assert TEXT_350 in text_of(app.windows[1].lines[-1])  # shown once, whole


def test_ui_without_a_radio_or_with_split_off_sends_one_message():
    app, s = make()
    app.link.sent.clear()
    app.handle_input("x " * 100)
    assert len(app.link.sent) == 1
    app2, s2 = make()
    _on_radio(app2)
    app2.split = "off"
    app2.link.sent.clear()
    app2.handle_input("x " * 100)
    assert len(app2.link.sent) == 1


def test_ui_accepts_up_to_three_times_the_hub_limit_when_splitting():
    app, s = make()
    _on_radio(app)
    app.handle_input("y" * 400)  # over the hub's 350 bytes: cut, not refused
    assert not any("troppo lungo" in text_of(l) for l in app.windows[1].lines)
    app.handle_input("z" * 1100)
    assert "troppo lungo" in text_of(app.windows[1].lines[-1])


def test_headless_always_sends_pieces_and_ok_after_the_last(monkeypatch):
    monkeypatch.setattr(sp, "PACE", (0.1, 0.1))
    hl, s, out = make_headless()
    hl.split = "always"
    hl.link.sent.clear()
    hl.handle_line(json.dumps({"cmd": "say", "room": "olografix", "text": TEXT_350, "ref": 7}))
    assert not any(o.get("event") == "ok" for o in lines(out))  # not yet: pieces still leaving
    time.sleep(0.6)
    ok = [o for o in lines(out) if o.get("event") == "ok" and o.get("ref") == 7]
    sent = [e for e in hl.link.sent if e.type == p.T_MSG]
    assert len(ok) == 1 and ok[0]["ids"] == [e.mid.hex() for e in sent] and len(sent) >= 3
    assert unsplit([e.body for e in sent]) == TEXT_350


def test_headless_auto_on_a_local_link_sends_one_message():
    hl, s, out = make_headless()
    hl.link.sent.clear()
    hl.handle_line(json.dumps({"cmd": "say", "room": "olografix", "text": TEXT_350, "ref": 8}))
    assert len(hl.link.sent) == 1
    assert any(o.get("event") == "ok" and o.get("ref") == 8 for o in lines(out))
