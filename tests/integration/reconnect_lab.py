"""Kali lab: a BitchR client survives a hub restart (clean stop, and kill -9)."""
import os
import subprocess
import sys
import time
import RNS
from bitchr.rrc.session import Session
from bitchr.rrc.link import HubLink

LAB = os.path.expanduser("~/rrc-lab")
RNS.Reticulum(configdir=f"{LAB}/rns", require_shared_instance=True, loglevel=RNS.LOG_WARNING)

HUBS = {
    "rrcd": dict(identity=f"{LAB}/rrcd-home/hub_identity",
                 pattern=f"^{LAB}/.venv/bin/python3 {LAB}/.venv/bin/rrcd$",
                 start=f"cd {LAB} && RRCD_HOME={LAB}/rrcd-home nohup {LAB}/.venv/bin/rrcd > rrcd.log 2>&1 &",
                 signal="-TERM"),
    "mcx": dict(identity=f"{LAB}/mcx-home/hub_identity",
                pattern="^python -u hub_mcx.py$",
                start=f"cd {LAB} && nohup python -u hub_mcx.py > mcx.log 2>&1 &",
                signal="-KILL"),
}


def run(name):
    cfg = HUBS[name]
    h = RNS.Destination.hash(RNS.Identity.from_file(cfg["identity"]), "rrc", "hub")
    ev = []
    ident = RNS.Identity()
    s = Session(ident.hash, "survivor", ev.append)
    link = HubLink(RNS, ident, h, s, ev.append, rooms=lambda: ["reconnect"])
    link.idle_ping = 10.0  # production: 300 s
    link.start()
    t0 = time.time()
    while not any(e.kind == "joined_self" for e in ev):
        time.sleep(0.2)
        assert time.time() - t0 < 30, "first join timed out"
    pid = subprocess.run(["pgrep", "-f", cfg["pattern"]], capture_output=True, text=True).stdout.split()
    assert len(pid) == 1, pid
    t_kill = time.time()
    subprocess.run(["kill", cfg["signal"], pid[0]])
    time.sleep(3)
    subprocess.run(cfg["start"], shell=True, env={**os.environ, "PATH": f"{LAB}/.venv/bin:" + os.environ["PATH"]})
    n = len([e for e in ev if e.kind == "joined_self"])
    while len([e for e in ev if e.kind == "joined_self"]) == n:
        time.sleep(0.5)
        if time.time() - t_kill > 180:
            print(name, "NOT reconnected", [(e.kind, e.text) for e in ev][-8:])
            link.stop()
            return False
    took = time.time() - t_kill
    trail = [(e.kind, e.text) for e in ev if e.kind in ("status", "disconnected", "welcome", "joined_self", "error")]
    print(f"{name}: kill {cfg['signal']} -> rejoined after {took:.0f}s")
    for k, t in trail[-7:]:
        print("   ", k, t)
    link.stop()
    return True


ok = all(run(n) for n in sys.argv[1:] or HUBS)
sys.exit(0 if ok else 1)
