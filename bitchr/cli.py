"""bitchr command line: attach to the shared instance, connect to a hub, open the UI."""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from . import __version__

DEFAULT_HOME = "~/.bitchr"


def _args(argv=None):
    ap = argparse.ArgumentParser(prog="bitchr", description="Reticulum Relay Chat client, a tribute to BitchX")
    ap.add_argument("--hub", required=True, help="rrc.hub destination hash (32 hex)")
    ap.add_argument("--room", required=True, help="room to join, e.g. olografix")
    ap.add_argument("--nick", default=None, help="nickname (default: your user name)")
    ap.add_argument("--configdir", default=None, help="Reticulum config directory (default: RNS's own)")
    ap.add_argument("--identity", default=os.path.join(DEFAULT_HOME, "identity"),
                    help="BitchR identity file, created on first run")
    ap.add_argument("--version", action="version", version=f"bitchr {__version__}")
    a = ap.parse_args(argv)
    try:
        a.hub_hash = bytes.fromhex(a.hub)
        if len(a.hub_hash) != 16:
            raise ValueError
    except ValueError:
        ap.error("--hub must be 32 hex characters")
    a.nick = (a.nick or getpass.getuser())[:32]
    return a


def main(argv=None) -> None:
    a = _args(argv)
    home = os.path.expanduser(DEFAULT_HOME)
    os.makedirs(home, mode=0o700, exist_ok=True)
    rns_log = open(os.path.join(home, "rns.log"), "a", buffering=1, encoding="utf-8")

    import RNS

    from .rrc import protocol as p
    from .rrc.link import HubLink, load_identity
    from .rrc.session import Session
    from .ui.app import BitchRApp

    try:
        # Only ever a client: without a running shared instance this raises
        # instead of opening the radios in the config.
        RNS.Reticulum(configdir=a.configdir, require_shared_instance=True,
                      loglevel=RNS.LOG_WARNING, logdest=lambda line: rns_log.write(line.rstrip() + "\n"))
    except SystemError as e:
        print(f"bitchr: {e}.\nAvvia prima rnsd o MeshChatX (shared instance).", file=sys.stderr)
        raise SystemExit(2) from None

    identity = load_identity(RNS, a.identity)
    room = p.normalize_room(a.room)
    ui = None
    session = Session(identity.hash, a.nick, lambda ev: ui.post(ev))
    ui = BitchRApp(session, room)
    link = HubLink(RNS, identity, a.hub_hash, session, ui.post, rooms=lambda: [room])
    ui.link = link
    link.start()
    try:
        ui.run()
    finally:
        link.stop()
