"""bitchr command line: read the config, attach to the shared instance, open the UI."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from . import config as conf


def _args(argv=None):
    ap = argparse.ArgumentParser(prog="bitchr", description="Reticulum Relay Chat client, a tribute to BitchX")
    ap.add_argument("--hub", default=None, help="rrc.hub destination hash (32 hex); default from the config")
    ap.add_argument("--room", action="append", default=None,
                    help="room to join (repeatable); default: [server] rooms in the config")
    ap.add_argument("--nick", default=None, help="nickname (default: config, then your user name)")
    ap.add_argument("--configdir", default=None, help="Reticulum config directory of the shared instance")
    ap.add_argument("--identity", default=None, help="BitchR identity file, created on first run")
    ap.add_argument("--config", default=conf.CONFIG_PATH, help=f"config file (default {conf.CONFIG_PATH})")
    ap.add_argument("--headless", action="store_true",
                    help="no screen: JSON events on stdout, JSON commands on stdin (see bitchr/headless.py)")
    ap.add_argument("--split", choices=("auto", "always", "off"), default=None,
                    help="long messages in pieces of one LoRa frame (default: [lora] split, else auto)")
    ap.add_argument("--announce", type=float, default=None, metavar="HOURS",
                    help="announce our identity every HOURS hours (0 = never; default: [server] announce, 0)")
    ap.add_argument("--logos", action="store_true",
                    help="list the BitchX logos (for [ui] logo = \"bx:<name>\" and /logo) and exit")
    ap.add_argument("--version", action="version", version=f"bitchr {__version__}")
    a = ap.parse_args(argv)
    if a.logos:
        _list_logos()
        raise SystemExit(0)
    try:
        cfg = conf.load(os.path.expanduser(a.config))
    except (OSError, ValueError) as e:
        ap.error(f"config {a.config}: {e}")
    hub = a.hub or cfg.hub
    if not hub:
        ap.error(f"no hub: pass --hub or set [server] hub in {a.config}")
    try:
        a.hub_hash = bytes.fromhex(hub)
        if len(a.hub_hash) != 16:
            raise ValueError
    except ValueError:
        ap.error("the hub must be 32 hex characters")
    a.rooms = a.room if a.room else cfg.rooms
    a.nick = (a.nick or cfg.nick or conf.default_nick())[:32]
    a.configdir = conf.expand(a.configdir or cfg.configdir)
    a.identity = conf.expand(a.identity or cfg.identity)
    if a.split:
        cfg.split = a.split
    if a.announce is not None:
        try:
            cfg.announce = conf.check_announce(a.announce, "--announce")
        except ValueError as e:
            ap.error(str(e))
    a.cfg = cfg
    return a


def _list_logos() -> None:
    from .ui.logo import ansi_file, bx_logos, bx_name, size

    print("BitchX logos, redrawn as BitchR by kNt (credits: bitchr/logos/CREDITS.md)")
    for path in bx_logos():
        w, h = size(ansi_file(path))
        print(f"  {bx_name(path):26} {w:3}x{h:<3} logo = \"bx:{bx_name(path).split('-')[0]}\"")
    print("Default: logo = \"random\", one that fits the terminal at every start.")


def main(argv=None) -> None:
    a = _args(argv)
    os.makedirs(conf.HOME, mode=0o700, exist_ok=True)
    rns_log = open(os.path.join(conf.HOME, "rns.log"), "a", buffering=1, encoding="utf-8")

    if a.cfg.theme and not a.headless:
        from .ui import theme
        try:
            theme.load_theme(conf.expand(a.cfg.theme))
        except (OSError, ValueError) as e:
            print(f"bitchr: {e}", file=sys.stderr)
            raise SystemExit(2) from None

    import RNS

    from .rrc import protocol as p
    from .rrc.link import HubLink, load_identity
    from .rrc.session import Session
    from .ui.app import BitchRApp

    from . import shared_instance

    # Look before attaching: RNS binds the shared-instance listener before it
    # checks require_shared_instance, so an attempt without an instance would
    # hold the endpoint for a moment (see shared_instance.py).
    where = shared_instance.endpoint(a.configdir)
    if not shared_instance.listening(where):
        print(f"bitchr: nessuna shared instance in ascolto su {where[0]}:{where[1]}.\n"
              "Avvia prima rnsd o MeshChatX (shared instance).", file=sys.stderr)
        raise SystemExit(2)

    try:
        # Only ever a client: without a running shared instance this raises
        # instead of opening the radios in the config.
        RNS.Reticulum(configdir=a.configdir, require_shared_instance=True,
                      loglevel=RNS.LOG_WARNING, logdest=lambda line: rns_log.write(line.rstrip() + "\n"))
    except SystemError as e:
        print(f"bitchr: {e}.\nAvvia prima rnsd o MeshChatX (shared instance).", file=sys.stderr)
        raise SystemExit(2) from None

    identity = load_identity(RNS, a.identity)
    if a.headless:
        _run_headless(RNS, a, identity)
        return
    ui = None
    session = Session(identity.hash, a.nick, lambda ev: ui.post(ev))
    try:
        ui = BitchRApp(session, [p.normalize_room(r) for r in a.rooms], logo=a.cfg.logo, bell=a.cfg.bell,
                       split=a.cfg.split, config_path=os.path.expanduser(a.config))
    except (OSError, ValueError) as e:
        print(f"bitchr: logo: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    link = HubLink(RNS, identity, a.hub_hash, session, ui.post, rooms=ui.rooms)
    link.confirm = a.cfg.confirm
    ui.link = link
    from .rrc.radio import RadioMonitor
    from .rrc.session import Event

    def on_limit(over, st):
        name = st.short_name or st.interface
        ui.post(Event("status", text=(
            f"radio {name} oltre l'1% di airtime nell'ultima ora ({st.airtime_long:.2f}%): "
            "BitchR continua a trasmettere, valuta tu se aspettare" if over else
            f"radio {name} rientrata sotto l'1% di airtime ({st.airtime_long:.2f}%)")))

    radio = RadioMonitor(RNS.Reticulum.get_instance(), a.hub_hash, max_airtime=a.cfg.max_airtime,
                         interval=a.cfg.radio_interval,
                         on_change=lambda: ui.app.invalidate() if ui.app.is_running else None,
                         on_limit=on_limit)
    ui.radio = radio
    link.on_path = radio.pin
    link.start()
    radio.start()
    from .rrc import announce
    announcer = announce.start(RNS, identity, a.cfg.announce, a.nick)
    try:
        ui.run()
    finally:
        if announcer:
            announcer.stop()
        radio.stop()
        link.stop()


def _run_headless(RNS, a, identity) -> None:
    from .headless import Headless
    from .rrc import protocol as p
    from .rrc.link import HubLink
    from .rrc.radio import RadioMonitor
    from .rrc.session import Event, Session

    hl = None
    session = Session(identity.hash, a.nick, lambda ev: hl.on_event(ev))
    hl = Headless(session, [p.normalize_room(r) for r in a.rooms], split=a.cfg.split)
    link = HubLink(RNS, identity, a.hub_hash, session, hl.on_event, rooms=hl.rooms)
    link.confirm = a.cfg.confirm
    hl.link = link

    def on_limit(over, st):
        name = st.short_name or st.interface
        hl.on_event(Event("status", text=(f"radio {name} oltre l'1% di airtime nell'ultima ora ({st.airtime_long:.2f}%)"
                                          if over else f"radio {name} rientrata sotto l'1% ({st.airtime_long:.2f}%)")))

    radio = RadioMonitor(RNS.Reticulum.get_instance(), a.hub_hash, max_airtime=0.0,
                         interval=a.cfg.radio_interval, on_limit=on_limit)
    hl.radio = radio
    link.on_path = radio.pin
    link.start()
    radio.start()
    from .rrc import announce
    announcer = announce.start(RNS, identity, a.cfg.announce, a.nick)
    try:
        hl.run()
    except KeyboardInterrupt:
        pass
    finally:
        if announcer:
            announcer.stop()
        radio.stop()
        link.stop()
