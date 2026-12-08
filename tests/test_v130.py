"""1.3.0: /help hub, and /logo save writing one line of the config."""

import os
import stat
import tomllib

import pytest

from bitchr import config as conf
from bitchr.ui import app as A

from test_m3 import make, text_of

# Every command the rrcd hub understands (rrcd/commands.py).
HUB_COMMANDS = ["list", "who", "names", "topic", "kick", "ban", "invite", "op", "deop", "voice",
                "devoice", "mode", "register", "unregister", "stats", "reload", "announce", "kline",
                "whois", "history"]

USER_CONFIG = """\
# BitchR configuration. Command-line flags override these values.

[server]
hub = "7039005a0c3de945a5e6be383cdc3c60"
nick = "NeURo"
# stanze aperte all'avvio e dopo ogni riconnessione
rooms = ["olografix", "romhack"]
configdir = "~/.reticulum-bitchr"   # seconda istanza, solo T-Deck (2 dic 2026)

[ui]
# logo: "random" (a BitchX logo at every start), "bx:<name>", "auto", "none", or a file
logo = "random"   # il mio preferito cambia spesso
# theme = "~/.bitchr/theme.toml"
bell = true

[lora]
# max_airtime = 0
"""


def changed_lines(before: str, after: str):
    b, a = before.splitlines(), after.splitlines()
    assert len(a) == len(b), "lines were added or removed"
    return [(x, y) for x, y in zip(b, a) if x != y]


# ── /help hub ──────────────────────────────────────────────────────────────

def test_help_hub_names_every_hub_command():
    text = "\n".join(A.HELP_HUB)
    for cmd in HUB_COMMANDS:
        assert "/" + cmd in text, cmd
    assert max(len(line) for line in A.HELP_HUB) <= 72  # fits an 80-column terminal with the line prefix


def test_help_points_to_help_hub_and_both_print():
    app, _ = make()
    app.handle_input("/help")
    shown = [text_of(line) for line in app.win.lines]
    assert any("/help hub" in s for s in shown)
    assert not any("/kline" in s for s in shown)
    app.handle_input("/help hub")
    shown = [text_of(line) for line in app.win.lines]
    assert any("/kline add|del" in s for s in shown) and any("/announce" in s for s in shown)


# ── config.set_ui_logo ─────────────────────────────────────────────────────

def test_only_the_logo_line_changes_and_its_comment_stays(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(USER_CONFIG, encoding="utf-8")
    os.chmod(path, 0o600)
    conf.set_ui_logo(str(path), "bx:22-lutkax")
    after = path.read_text(encoding="utf-8")
    assert changed_lines(USER_CONFIG, after) == [
        ('logo = "random"   # il mio preferito cambia spesso',
         'logo = "bx:22-lutkax"   # il mio preferito cambia spesso')]
    assert conf.load(str(path)).logo == "bx:22-lutkax"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert [f for f in os.listdir(tmp_path) if f != "config.toml"] == []  # no temp file left
    conf.set_ui_logo(str(path), "random")
    assert path.read_text(encoding="utf-8") == USER_CONFIG  # and back, byte for byte


def test_logo_is_added_when_only_commented_or_absent(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(conf.TEMPLATE, encoding="utf-8")  # every setting commented out
    conf.set_ui_logo(str(path), "auto")
    lines = path.read_text(encoding="utf-8").splitlines()
    i = lines.index('logo = "auto"')
    assert lines[i - 1] == '# logo = "random"'  # right under the commented example
    assert len(lines) == len(conf.TEMPLATE.splitlines()) + 1
    assert conf.load(str(path)).logo == "auto"

    bare = tmp_path / "bare.toml"
    bare.write_text('[server]\nnick = "x"', encoding="utf-8")  # no [ui], no final newline
    conf.set_ui_logo(str(bare), "none")
    data = tomllib.loads(bare.read_text(encoding="utf-8"))
    assert data == {"server": {"nick": "x"}, "ui": {"logo": "none"}}


def test_a_logo_key_of_another_table_is_left_alone(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[other]\nlogo = "mine"\n\n[ui]\nbell = true\n\n[lora]\nsplit = "off"\n', encoding="utf-8")
    conf.set_ui_logo(str(path), "wide")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["other"]["logo"] == "mine" and data["ui"] == {"logo": "wide", "bell": True}
    assert data["lora"] == {"split": "off"}


def test_windows_line_ends_and_paths_with_quotes(tmp_path):
    path = tmp_path / "config.toml"
    path.write_bytes(b'[ui]\r\nlogo = "random"\r\nbell = true\r\n')
    conf.set_ui_logo(str(path), 'C:\\art\\my "logo".ans')
    raw = path.read_bytes()
    assert raw.count(b"\r\n") == 3 and b"\n" not in raw.replace(b"\r\n", b"")
    assert conf.load(str(path)).logo == 'C:\\art\\my "logo".ans'


def test_an_unwritable_place_raises_and_leaves_the_file(tmp_path):
    folder = tmp_path / "ro"
    folder.mkdir()
    path = folder / "config.toml"
    path.write_text(USER_CONFIG, encoding="utf-8")
    os.chmod(folder, 0o500)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("running as a user that can write anywhere")
        with pytest.raises(OSError):
            conf.set_ui_logo(str(path), "auto")
        assert path.read_text(encoding="utf-8") == USER_CONFIG
    finally:
        os.chmod(folder, 0o700)


# ── /logo save ─────────────────────────────────────────────────────────────

def make_with_config(tmp_path, text=USER_CONFIG):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    app, s = make()
    app.config_path = str(path)
    return app, path


def last(app):
    return text_of(app.win.lines[-1])


def test_save_the_logo_just_shown(tmp_path):
    app, path = make_with_config(tmp_path)
    app.handle_input("/logo save")  # started with logo "none": nothing shown yet
    assert "nessun logo mostrato" in last(app) and path.read_text(encoding="utf-8") == USER_CONFIG
    app.handle_input("/logo pandur")
    app.handle_input("/logo save")
    assert conf.load(str(path)).logo == "bx:24-pandur"
    assert "logo predefinito: bx:24-pandur" in last(app) and "config.toml" in last(app)
    assert len(changed_lines(USER_CONFIG, path.read_text(encoding="utf-8"))) == 1


def test_save_a_random_one_keeps_the_one_that_was_drawn(tmp_path):
    app, path = make_with_config(tmp_path)
    app.handle_input("/logo")
    shown = app.last_logo
    assert shown and (shown.startswith("bx:") or shown == "auto")
    app.handle_input("/logo save")
    assert conf.load(str(path)).logo == shown


def test_save_by_value_and_back_to_random_or_auto(tmp_path):
    app, path = make_with_config(tmp_path)
    app.handle_input("/logo save 22")
    assert conf.load(str(path)).logo == "bx:22-lutkax"
    app.handle_input("/logo save auto")
    assert conf.load(str(path)).logo == "auto" and "il logo di BitchR" in last(app)
    app.handle_input("/logo save RANDOM")
    assert conf.load(str(path)).logo == "random" and "a caso a ogni avvio" in last(app)
    assert path.read_text(encoding="utf-8") == USER_CONFIG  # the user's file is as it was
    app.handle_input("/logo save nonexistent")
    assert "no logo" in last(app) and conf.load(str(path)).logo == "random"


def test_save_without_a_config_or_unwritable_says_so(tmp_path):
    app, _ = make()
    app.handle_input("/logo save auto")
    assert "nessun file di configurazione" in last(app)
    app.config_path = str(tmp_path / "missing-dir" / "x" / "config.toml")
    os.chmod(tmp_path, 0o500)
    try:
        if not os.access(tmp_path, os.W_OK):
            app.handle_input("/logo save auto")
            assert "logo non salvato" in last(app)
    finally:
        os.chmod(tmp_path, 0o700)
