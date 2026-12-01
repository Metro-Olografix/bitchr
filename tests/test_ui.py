import threading

from bitchr.rrc import protocol as p
from bitchr.rrc.session import Event, Session
from bitchr.ui import theme
from bitchr.ui.logo import logo_lines

ME = bytes.fromhex("14874f531ad24c597ec2c4f1dfd13a10")


def text_of(line):
    return "".join(t for _, t in line)


def test_logo_is_46_columns_and_says_bitchr():
    rows = [text_of(l) for l in logo_lines(80)]
    art = rows[2:8]  # between the top bar and the blank line
    assert len(art) == 6
    assert max(len(r.rstrip()) for r in art) == 2 + 37 + 1 + 8
    assert any("tribute to BitchX" in r for r in rows)


def test_wide_logo_for_modern_terminals():
    from bitchr.ui.logo import WIDE_MIN_COLUMNS
    rows = [text_of(l) for l in logo_lines(WIDE_MIN_COLUMNS)]
    art = rows[2:13]
    assert len(art) == 11 and all("█" in r or "═" in r for r in art)
    assert max(len(r.rstrip()) for r in rows) == 92
    assert len(rows[0]) == 92 and rows[0].startswith("░▒▓") and rows[-1] == rows[0]
    assert any("tribute to BitchX" in r for r in rows)
    assert len(logo_lines(WIDE_MIN_COLUMNS - 1)) == len(logo_lines(80))  # narrow: classic


def test_shadow_rule_regenerates_the_classic_logo():
    from bitchr.ui.logo import _BITCH, _R, _bitmap, shadow_render
    assert shadow_render(_bitmap(_R[:5])) == [r.rstrip() for r in _R]
    got = shadow_render(_bitmap(_BITCH[:5]))
    # the only difference: the font puts a corner under the left arm of the t,
    # which the hand-drawn classic logo leaves out
    assert [g for g, e in zip(got, _BITCH) if g != e.rstrip()] == [got[3]]
    assert got[3].replace("╚██╔", " ██╔") == _BITCH[3].rstrip()


def test_formats():
    f = theme.format_event
    assert text_of(f(Event("msg", nick="bob", text="ciao", ts=0), "neuro")).endswith("<bob> ciao")
    assert "* bob saluta" in text_of(f(Event("action", nick="bob", text="saluta"), "neuro"))
    assert "has joined #olografix" in text_of(f(Event("join", nick="bob", room="olografix"), "neuro"))
    assert "-bob- (privato) psst" in text_of(f(Event("direct_notice", nick="bob", text="psst"), "neuro"))
    assert text_of(f(Event("error", text="no"), "neuro")).endswith("[!] no")


def test_mention_is_highlighted():
    line = theme.format_event(Event("msg", nick="bob", text="ehi @neuro!", mention=True), "neuro")
    assert (theme.HILITE, "@neuro") in line


def test_users_block():
    rows = theme.users_block("olografix", {"a": "bob", "b": "NeURo_MBP", "c": None}, "x")
    assert "Users(#olografix:3)" in text_of(rows[0])


class FakeLink:
    def __init__(self):
        self.sent = []
        self.hops = 0
        self.rtt = 0.5
        self.connected = threading.Event()
        self.connected.set()

    def send(self, env):
        self.sent.append(env)
        return True


def make_app():
    from bitchr.ui.app import BitchRApp
    s = Session(ME, "neuro", lambda e: None)
    s.welcome = p.Welcome(hub="RRC", max_msg_body_bytes=20)
    app = BitchRApp(s, ["olografix"])
    app.link = FakeLink()
    app.focus(1)  # already in the room, as after the hub's JOINED
    return app


def test_input_message_action_and_hub_command():
    app = make_app()
    app.handle_input("ciao a tutti")
    app.handle_input("/me saluta")
    app.handle_input("/topic nuovo topic")
    app.handle_input("/who")
    sent = app.link.sent
    assert (sent[0].type, sent[0].body, sent[0].room) == (p.T_MSG, "ciao a tutti", "olografix")
    assert (sent[1].type, sent[1].body) == (p.T_ACTION, "saluta")
    assert sent[2].body == "/topic olografix nuovo topic"
    assert sent[3].body == "/who olografix"
    assert "<neuro> ciao a tutti" in text_of(app.lines[-2]) or any(
        "<neuro> ciao a tutti" in text_of(l) for l in app.lines)


def test_too_long_is_refused_locally():
    app = make_app()
    app.handle_input("x" * 21)
    assert not app.link.sent
    assert "troppo lungo" in text_of(app.lines[-1])


def test_status_bars():
    app = make_app()
    app.input.text = "abc"
    assert "[Byte 3/20]" in text_of(app._status2())
    assert "[Lag 0.5s]" in text_of(app._status2())
    assert "[Hub: RRC 0hop]" in text_of(app._status1())

