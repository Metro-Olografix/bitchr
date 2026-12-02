"""M3: windows, commands, private messages, Tab completion, scrolling, config, themes."""

import threading

import cbor2
import pytest

from bitchr import config as conf
from bitchr.rrc import protocol as p
from bitchr.rrc.session import Event, Session
from bitchr.ui import theme
from bitchr.ui.windows import ChatWindow

ME = bytes.fromhex("14874f531ad24c597ec2c4f1dfd13a10")
BOB = bytes.fromhex("bb176a034d085902727c698e4295f484")
HUB = bytes.fromhex("554842f299483a0afc57deb4d992289a")


def text_of(line):
    return "".join(t for _, t in line)


class FakeLink:
    """Like HubLink.send: every outgoing envelope goes through Session.outgoing."""

    def __init__(self, session=None):
        self.session = session
        self.sent, self.hops, self.rtt = [], 0, 0.4
        self.connected = threading.Event()
        self.connected.set()

    def send(self, env, quiet=False):
        if self.session is not None:
            self.session.outgoing(env, quiet=quiet)
        self.sent.append(env)
        return True


def make(rooms=("olografix",), caps=None):
    from bitchr.ui.app import BitchRApp
    s = Session(ME, "neuro", lambda e: None)
    app = BitchRApp(s, list(rooms), logo="none", bell=False)
    s.emit = app._on_event  # deliver session events straight to the UI
    app.link = FakeLink(s)
    s.handle(env(p.T_WELCOME, b"w" * 8, {4: HUB, 6: {0: "RRC", 1: "0.3.2", 2: caps or {2: True}, 3: {2: 350}}}))
    for r in rooms:
        s.handle(env(p.T_JOINED, b"j" + r.encode()[:7], {5: r}))
    return app, s


def env(t, mid, fields):
    return p.decode(cbor2.dumps({0: 1, 1: t, 2: mid, 3: 1, **fields}))


def bob_says(s, room, text, mid=b"b" * 8):
    s.handle(env(p.T_MSG, mid, {4: BOB, 5: room, 6: text, 7: "bob"}))


# ── windows ──────────────────────────────────────────────────────────────

def test_status_plus_one_window_per_room_and_rejoin_list():
    app, s = make(("olografix", "romhack"))
    assert [w.label for w in app.windows] == ["status", "#olografix", "#romhack"]
    assert app.current == 1 and app.rooms() == ["olografix", "romhack"]


def test_messages_go_to_their_room_and_light_up_act():
    app, s = make(("olografix", "romhack"))
    bob_says(s, "romhack", "nella seconda")
    assert any("nella seconda" in text_of(l) for l in app.windows[2].lines)
    assert not any("nella seconda" in text_of(l) for l in app.windows[1].lines)
    assert app.windows[2].unread == 1
    bar = text_of(app._status1())
    assert "[Act: 3]" in bar and "[2:#olografix]" in bar
    bob_says(s, "romhack", "ehi @neuro", mid=b"c" * 8)
    assert (theme.ACT_MENTION, "3") in app._status1()
    app.focus(2)
    assert app.windows[2].unread == 0 and not app.windows[2].mention


def test_alt_keys_and_next_prev():
    app, s = make(("olografix", "romhack"))
    app.focus(0)
    assert app.win.kind == "status"
    app.focus(9)  # no such window: nothing happens
    assert app.current == 0


def test_join_opens_and_focuses_on_answer():
    app, s = make()
    app.handle_input("/join #test")
    assert app.link.sent[-1].type == p.T_JOIN and app.link.sent[-1].room == "test"
    assert app.win.label == "#test" and "(fuori)" in text_of(app._status1())
    s.handle(env(p.T_JOINED, b"jt000000", {5: "test"}))
    assert app.win.label == "#test" and "(fuori)" not in text_of(app._status1())
    assert app.link.sent[-1].body == "/who test"


def test_part_closes_the_window_when_the_hub_confirms():
    app, s = make(("olografix", "romhack"))
    app.focus(2)
    app.handle_input("/part")
    assert app.link.sent[-1].type == p.T_PART and app.link.sent[-1].room == "romhack"
    s.handle(env(p.T_PARTED, b"pr000000", {5: "romhack"}))
    assert [w.label for w in app.windows] == ["status", "#olografix"] and app.current == 1


def test_status_window_refuses_plain_text_but_passes_hub_commands():
    app, s = make()
    app.focus(0)
    n = len(app.link.sent)
    app.handle_input("ciao")
    assert len(app.link.sent) == n and "/join" in text_of(app.lines[-1])
    app.handle_input("/stats")
    assert app.link.sent[-1].body == "/stats" and app.link.sent[-1].room == "olografix"


# ── commands ─────────────────────────────────────────────────────────────

def test_room_commands_get_the_room_added_once():
    app, s = make()
    app.handle_input("/kick bob")
    assert app.link.sent[-1].body == "/kick olografix bob"
    app.handle_input("/kick #olografix bob")
    assert app.link.sent[-1].body == "/kick olografix bob"
    app.handle_input("/mode +m")
    assert app.link.sent[-1].body == "/mode olografix +m"
    app.handle_input("/op bob")
    assert app.link.sent[-1].body == "/op olografix bob"


def test_nick_change_is_local_and_capped():
    app, s = make()
    app.handle_input("/nick NeURo_nuovo")
    assert s.nick == "NeURo_nuovo"
    app.handle_input("/msg x")  # usage error, not a crash
    assert "uso: /msg" in text_of(app.lines[-1])


# ── private messages ─────────────────────────────────────────────────────

def test_msg_needs_a_known_identity_then_opens_a_query():
    app, s = make()
    app.handle_input("/msg bob ciao")
    assert "non conosco l'identità di bob" in text_of(app.lines[-1])
    bob_says(s, "olografix", "eccomi")  # now his full hash is known
    app.handle_input("/msg bob ciao in privato")
    sent = app.link.sent[-1]
    assert sent.type == p.T_NOTICE and sent.dst == BOB and sent.body == "ciao in privato"
    q = app._find("query", peer=BOB)
    assert q is not None and app.current == 1  # /msg does not steal focus
    assert "-> *bob* ciao in privato" in text_of(app.windows[q].lines[-1])
    assert "-> *bob* ciao in privato" in text_of(app.lines[-1])  # echoed where you typed


def test_incoming_private_opens_a_query_and_typing_there_replies():
    app, s = make()
    s.handle(env(p.T_NOTICE, b"d" * 8, {4: BOB, 6: "psst", 7: "bob", 8: ME}))
    q = app._find("query", peer=BOB)
    assert q is not None and app.windows[q].mention
    app.focus(q)
    app.handle_input("dimmi")
    assert app.link.sent[-1].dst == BOB and app.link.sent[-1].body == "dimmi"


def test_private_refused_when_the_hub_lacks_the_capability():
    app, s = make(caps={1: True})
    bob_says(s, "olografix", "eccomi")
    n = len(app.link.sent)
    app.handle_input("/msg bob ciao")
    assert len(app.link.sent) == n and "non supporta" in text_of(app.lines[-1])


def test_resolve_accepts_a_full_hash():
    s = Session(ME, "neuro", lambda e: None)
    assert s.resolve(BOB.hex()) == BOB and s.resolve("nobody") is None


# ── Tab completion ───────────────────────────────────────────────────────

def test_tab_completes_and_cycles_nicks_of_the_room():
    app, s = make()
    s.members["olografix"].update({"a": "bob", "b": "bobby", "c": "mic"})
    app.input.text = "bo"
    app.input.cursor_position = 2
    app.complete()
    assert app.input.text == "bob: "
    app.complete()
    assert app.input.text == "bobby: "
    app.input.text = "ciao @m"
    app.input.cursor_position = len(app.input.text)
    app._tab = None
    app.complete()
    assert app.input.text == "ciao @mic "


# ── scrolling ────────────────────────────────────────────────────────────

def test_page_up_down_and_view_stays_put_while_reading():
    w = ChatWindow("room", "x")
    for i in range(100):
        w.add([("", f"riga {i}")])
    w.page(20, up=True)
    assert w.scroll == 18 and text_of(w.visible()[-1]) == "riga 81"
    w.add([("", "nuova")])
    assert text_of(w.visible()[-1]) == "riga 81"  # not pushed by the new line
    w.page(20, up=False)
    w.page(20, up=False)
    assert w.scroll == 0 and text_of(w.visible()[-1]) == "nuova"


# ── config and themes ────────────────────────────────────────────────────

def test_config_file(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('[server]\nhub = "7039005a0c3de945a5e6be383cdc3c60"\nnick = "NeURo"\nrooms = ["olografix", "romhack"]\n'
                 '[ui]\nlogo = "classic"\nbell = false\n')
    c = conf.load(str(f))
    assert (c.hub, c.nick, c.rooms, c.logo, c.bell) == (
        "7039005a0c3de945a5e6be383cdc3c60", "NeURo", ["olografix", "romhack"], "classic", False)
    f.write_text('[server]\nrooms = 3\n')
    with pytest.raises(ValueError):
        conf.load(str(f))
    assert conf.load(str(tmp_path / "missing.toml")).rooms == []


def test_cli_flags_win_over_the_config(tmp_path):
    from bitchr.cli import _args
    f = tmp_path / "c.toml"
    f.write_text('[server]\nhub = "7039005a0c3de945a5e6be383cdc3c60"\nnick = "dalfile"\nrooms = ["olografix"]\n')
    a = _args(["--config", str(f)])
    assert a.nick == "dalfile" and a.rooms == ["olografix"]
    a = _args(["--config", str(f), "--nick", "dariga", "--room", "a", "--room", "b"])
    assert a.nick == "dariga" and a.rooms == ["a", "b"]
    with pytest.raises(SystemExit):
        _args(["--config", str(tmp_path / "none.toml")])  # no hub anywhere


def test_theme_file(tmp_path):
    saved = theme.STATUS_BAR
    f = tmp_path / "t.toml"
    try:
        f.write_text('[colors]\nstatus_bar = "bg:ansired fg:ansiwhite"\n')
        theme.load_theme(str(f))
        assert theme.STATUS_BAR == "bg:ansired fg:ansiwhite"
        f.write_text('[colors]\nnope = "fg:ansired"\n')
        with pytest.raises(ValueError, match="unknown colour"):
            theme.load_theme(str(f))
        f.write_text('[colors]\nred = "fg:notacolour"\n')
        with pytest.raises(ValueError, match="not a valid style"):
            theme.load_theme(str(f))
    finally:
        theme.STATUS_BAR = saved


def test_logo_from_an_ansi_file(tmp_path):
    from bitchr.ui.logo import load_logo
    f = tmp_path / "logo.ans"
    f.write_text("\x1b[1;31mROSSO\x1b[0m\nriga due\n\n")
    lines = load_logo(str(f), 80)
    assert [text_of(l) for l in lines] == ["ROSSO", "riga due"]
    assert any("ansired" in st for st, _ in lines[0])
    assert load_logo("none", 80) == [] and len(load_logo("wide", 80)) > len(load_logo("classic", 200)) - 1


def test_version_and_clock_sit_on_the_right_edge():
    app, s = make()
    import re
    from bitchr import __version__
    assert not re.search(r"\[\d\d:\d\d\]", text_of(app._status1()))  # not among the fields
    assert f"-bitchr {__version__}-" not in text_of(app._status2())
    assert re.fullmatch(r"\[\d\d:\d\d\]", text_of(app._status1_right()).strip())
    assert text_of(app._status2_right()).strip() == f"-bitchr {__version__}-"


def hub_notice(s, text, mid=b"h" * 8, room="olografix"):
    s.handle(env(p.T_NOTICE, mid, {4: HUB, 5: room, 6: text}))


def test_who_marks_ops_and_voice_in_users_and_status_bar():
    app, s = make()
    hub_notice(s, f"members in olografix: @neuro ({ME.hex()[:12]}), +bob ({BOB.hex()[:12]}), "
                  f"mic (4ddece029796)")
    assert s.members["olografix"][BOB.hex()[:12]] == "bob"  # the nick without the mark
    users = " ".join(text_of(l) for l in app.windows[1].lines)
    assert "@neuro" in users and "+bob" in users and " mic" in users
    assert "[O/1 N/1 V/1]" in text_of(app._status2())


def test_mode_notices_update_the_marks_and_still_show():
    app, s = make()
    hub_notice(s, f"members in olografix: neuro ({ME.hex()[:12]}), bob ({BOB.hex()[:12]})")
    assert "[O/0 N/2 V/0]" in text_of(app._status2())
    hub_notice(s, f"mode for olografix is now: +o bob ({BOB.hex()[:12]}) by neuro", mid=b"m1" * 4)
    assert "[O/1 N/1 V/0]" in text_of(app._status2())
    assert any("+o bob" in text_of(l) and "by neuro" in text_of(l) for l in app.windows[1].lines)
    hub_notice(s, f"mode for olografix is now: -o {BOB.hex()[:12]}", mid=b"m2" * 4)  # upstream format
    assert "[O/0 N/2 V/0]" in text_of(app._status2())
    hub_notice(s, f"mode for olografix is now: +v bob ({BOB.hex()[:12]}) by neuro", mid=b"m3" * 4)
    assert "[O/0 N/1 V/1]" in text_of(app._status2())


def test_own_nick_in_the_bar_carries_our_mode():
    app, s = make()
    assert text_of(app._status1()).startswith("[neuro] ")
    hub_notice(s, f"members in olografix: @neuro ({ME.hex()[:12]}), bob ({BOB.hex()[:12]})")
    assert text_of(app._status1()).startswith("[@neuro] ")
    hub_notice(s, f"mode for olografix is now: -o neuro ({ME.hex()[:12]}) by bob", mid=b"m4" * 4)
    assert text_of(app._status1()).startswith("[neuro] ")
    app.current = 0  # the status window belongs to no room
    assert text_of(app._status1()).startswith("[neuro] ")


def test_status_bars_do_not_depend_on_the_terminal_palette():
    """1.0.8: with Catppuccin "ansiblue" is a pastel and "ansiwhite" a pale grey,
    and the bars were unreadable. Exact colours land in the fixed 256-colour cube."""
    import io

    from prompt_toolkit.output.color_depth import ColorDepth
    from prompt_toolkit.output.vt100 import Vt100_Output
    from prompt_toolkit.styles import Style

    for name in ("STATUS_BAR", "ACT_MENTION", "AIR_WARN", "AIR_BAD"):
        assert "ansi" not in getattr(theme, name), name
    buf = io.StringIO()
    out = Vt100_Output(buf, lambda: None, term="xterm-256color")
    out.set_attributes(Style.from_dict({"x": theme.STATUS_BAR}).get_attrs_for_style_str("class:x"),
                       ColorDepth.DEPTH_8_BIT)
    out.flush()
    codes = buf.getvalue()
    assert "48;5;19" in codes and "38;5;231" in codes   # cube colours, not 0-15


def _app_before_join(rooms=("olografix", "romhack")):
    from bitchr.ui.app import BitchRApp
    s = Session(ME, "neuro", lambda e: None)
    app = BitchRApp(s, list(rooms), logo="none", bell=False)
    s.emit = app._on_event
    app.link = FakeLink(s)
    s.handle(env(p.T_WELCOME, b"w" * 8, {4: HUB, 6: {0: "RRC", 1: "0.3.2", 2: {2: True}, 3: {2: 350}}}))
    return app, s


def test_start_on_the_status_window_until_the_hub_confirms_the_room():
    """1.1.1: the logo and the connection lines stay on screen until the join."""
    app, s = _app_before_join()
    assert app.current == 0
    s.handle(env(p.T_JOINED, b"jolograf", {5: "olografix"}))
    assert app.current == 1 and app.win.name == "olografix"
    app.focus(0)
    s.handle(env(p.T_JOINED, b"jagain00", {5: "olografix"}))  # a reconnect does not move us
    assert app.current == 0


def test_no_jump_if_the_user_already_moved():
    app, s = _app_before_join()
    app.focus(2)  # went to #romhack while connecting
    s.handle(env(p.T_JOINED, b"jolograf", {5: "olografix"}))
    assert app.current == 2


def test_kick_and_ban_take_the_person_out_of_users_and_show():
    """1.1.3: the rrcd fork announces kick and ban to the whole room."""
    app, s = make()
    hub_notice(s, f"members in olografix: neuro ({ME.hex()[:12]}), +bob ({BOB.hex()[:12]}), "
                  f"mic (4ddece029796)")
    assert "[O/0 N/2 V/1]" in text_of(app._status2())
    hub_notice(s, f"bob ({BOB.hex()[:12]}) was kicked from olografix by neuro: basta", mid=b"k1" * 4)
    assert BOB.hex()[:12] not in s.members["olografix"] and "[O/0 N/2 V/0]" in text_of(app._status2())
    assert any("was kicked from olografix by neuro: basta" in text_of(l) for l in app.windows[1].lines)
    hub_notice(s, "mic (4ddece029796) was banned from olografix by neuro", mid=b"k2" * 4)
    assert "4ddece029796" not in s.members["olografix"]
    hub_notice(s, "mic (4ddece029796) was unbanned from olografix by neuro", mid=b"k3" * 4)
    assert "4ddece029796" not in s.members["olografix"]  # unban does not bring anyone back
    assert any("was unbanned" in text_of(l) for l in app.windows[1].lines)
