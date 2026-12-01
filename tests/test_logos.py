"""1.1.0: the BitchX logos, redrawn as BitchR by kNt, one at random at every start."""

import random

import pytest

from bitchr import config as conf
from bitchr.ui import logo as L

from test_m3 import make, text_of


def test_all_bundled_logos_load_and_fit_80_columns():
    paths = L.bx_logos()
    assert len(paths) == 25
    for path in paths:
        lines = L.ansi_file(path)
        w, h = L.size(lines)
        assert 0 < w <= 80 and 0 < h <= 25, path.name
        assert not any("\r" in t for line in lines for _, t in line), path.name  # CRLF files


def test_credits_ship_with_the_logos():
    text = (L.LOGO_DIR / "CREDITS.md").read_text()
    assert "Colten Edwards" in text and "Redistribution and use" in text and "kNt" in text


def test_random_picks_only_logos_that_fit_with_bars_and_prompt():
    rng = random.Random(1)
    for _ in range(40):
        lines = L.random_logo(70, 20, rng)
        body, caption = lines[:-1], lines[-1]
        w, h = L.size(body)
        assert w <= 70 and h + 1 <= 20 - L.SCREEN_RESERVED
        assert "adapted by kNt" in text_of(caption)


def test_random_varies_between_starts():
    rng = random.Random(7)
    seen = {text_of(L.random_logo(80, 40, rng)[-1]) for _ in range(30)}
    assert len(seen) > 5


def test_too_small_a_terminal_falls_back_to_bitchrs_own_logo():
    lines = L.random_logo(40, 12)
    assert any("Reticulum Relay Chat" in text_of(l) for l in lines)
    assert not any("kNt" in text_of(l) for l in lines)


def test_pick_by_number_or_name():
    assert L.find_bx("22") == L.find_bx("lutkax") == L.find_bx("22-lutkax") == L.find_bx("bx:22"[3:])
    assert L.bx_name(L.find_bx("pandur")) == "24-pandur"
    lines = L.load_logo("bx:23", 80)
    assert text_of(lines[-1]).endswith("logo 23-Sfbx: BitchX art, adapted by kNt")
    with pytest.raises(ValueError, match="no logo"):
        L.find_bx("nonexistent")
    with pytest.raises(ValueError, match="logos"):
        L.find_bx("ansi")  # many match


def test_random_is_the_default():
    assert conf.Config().logo == "random"
    assert conf.load("/nonexistent/config.toml").logo == "random"


def test_logo_command_shows_one_in_the_current_window():
    app, s = make()
    before = len(app.win.lines)
    app.handle_input("/logo pandur")
    assert len(app.win.lines) > before
    assert text_of(app.win.lines[-1]).endswith("logo 24-pandur: BitchX art, adapted by kNt")
    app.handle_input("/logo nonexistent")
    assert "no logo" in text_of(app.win.lines[-1])


def test_logos_flag_lists_them_without_a_hub(capsys, tmp_path):
    from bitchr.cli import _args
    with pytest.raises(SystemExit) as e:
        _args(["--config", str(tmp_path / "none.toml"), "--logos"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert "22-lutkax" in out and 'logo = "bx:22"' in out and out.count("\n") >= len(L.bx_logos()) + 2
