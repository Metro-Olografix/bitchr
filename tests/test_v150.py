"""1.5.0: BitchR can announce a destination with its identity."""

import time

import pytest

from bitchr import cli
from bitchr import config as conf
from bitchr.rrc import announce


class FakeDestination:
    IN, SINGLE = 1, 2
    made = []

    def __init__(self, identity, direction, kind, app, *aspects):
        self.identity, self.app, self.aspects = identity, app, aspects
        self.hash = b"D" * 16
        self.announced = []
        FakeDestination.made.append(self)

    def announce(self, app_data=None):
        self.announced.append(app_data)


class FakeRNS:
    Destination = FakeDestination


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_off_by_default(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[server]\nhub = "7039005a0c3de945a5e6be383cdc3c60"\n')
    assert conf.load(str(path)).announce == 0.0
    assert announce.start(FakeRNS, object(), 0.0, "NeURo") is None
    assert "# announce = 0" in conf.TEMPLATE


@pytest.mark.parametrize("value, ok", [(6, 6.0), (0.25, 0.25), (0, 0.0), (1.5, 1.5)])
def test_config_values(tmp_path, value, ok):
    path = tmp_path / "c.toml"
    path.write_text(f"[server]\nannounce = {value}\n")
    assert conf.load(str(path)).announce == ok


@pytest.mark.parametrize("value", ["-1", "0.1", "true", '"6"'])
def test_config_rejects(tmp_path, value):
    path = tmp_path / "c.toml"
    path.write_text(f"[server]\nannounce = {value}\n")
    with pytest.raises(ValueError):
        conf.load(str(path))


def test_flag_wins_over_config(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('[server]\nhub = "7039005a0c3de945a5e6be383cdc3c60"\nannounce = 6\n')
    assert cli._args(["--config", str(path)]).cfg.announce == 6.0
    assert cli._args(["--config", str(path), "--announce", "0"]).cfg.announce == 0.0
    assert cli._args(["--config", str(path), "--announce", "1"]).cfg.announce == 1.0
    with pytest.raises(SystemExit):
        cli._args(["--config", str(path), "--announce", "0.05"])


def test_announces_at_start_with_the_nick():
    FakeDestination.made.clear()
    ident = object()
    a = announce.start(FakeRNS, ident, 6, "NeURo")
    try:
        assert wait_for(lambda: a.count == 1)
        d = FakeDestination.made[-1]
        assert d.identity is ident
        assert (d.app, d.aspects) == ("bitchr", ("client",))
        assert d.announced == [b"NeURo"]
        assert a.hash == b"D" * 16
    finally:
        a.stop()


def test_announces_again_after_the_interval():
    a = announce.Announcer(FakeRNS, object(), 6, "x")
    a.every = 0.05  # a few announces in a moment, without waiting hours
    a.start()
    try:
        assert wait_for(lambda: a.count >= 3)
    finally:
        a.stop()
    n = a.count
    time.sleep(0.15)
    assert a.count <= n + 1  # stopped


def test_a_failing_announce_does_not_stop_it():
    class Boom(FakeDestination):
        def announce(self, app_data=None):
            raise RuntimeError("no shared instance")

    class R:
        Destination = Boom

    a = announce.Announcer(R, object(), 6, "x")
    a.every = 0.02
    a.start()
    try:
        assert wait_for(lambda: a._thread.is_alive())
        time.sleep(0.1)
        assert a._thread.is_alive()
    finally:
        a.stop()


def test_interval_too_short_is_refused():
    with pytest.raises(ValueError):
        announce.Announcer(FakeRNS, object(), 0.1)
