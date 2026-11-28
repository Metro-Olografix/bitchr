"""Two `bitchr --headless` processes talk through a real hub, over JSON lines.

    python headless_lab.py <reticulum configdir> <hub identity file> [<hub identity file> ...]

For each hub: alice and bob start as separate processes with their own
identities, join a fresh room, exchange a message, the same text twice, an
action and a private message (when the hub supports it); then both quit.
"""
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time

import RNS

CONFIGDIR = os.path.expanduser(sys.argv[1])
HUB_IDS = sys.argv[2:]


def hub_hash(path):
    return RNS.Destination.hash(RNS.Identity.from_file(os.path.expanduser(path)), "rrc", "hub").hex()


class Bot:
    def __init__(self, nick, hub, room, home):
        self.nick, self.q, self.events = nick, queue.Queue(), []
        self.p = subprocess.Popen(
            [sys.executable, "-m", "bitchr", "--headless", "--hub", hub, "--room", room, "--nick", nick,
             "--configdir", CONFIGDIR, "--identity", os.path.join(home, nick), "--config", os.path.join(home, "none.toml")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            obj = json.loads(line)  # anything that is not JSON fails the run
            self.events.append(obj)
            self.q.put(obj)

    def cmd(self, **c):
        self.p.stdin.write(json.dumps(c) + "\n")
        self.p.stdin.flush()

    def wait(self, pred, timeout=30):
        end = time.time() + timeout
        for e in self.events:
            if pred(e):
                return e
        while time.time() < end:
            try:
                e = self.q.get(timeout=end - time.time())
            except queue.Empty:
                break
            if pred(e):
                return e
        raise AssertionError(f"{self.nick}: timeout; last events {self.events[-6:]}")

    def quit(self):
        self.cmd(cmd="quit")
        self.p.wait(timeout=15)
        return self.p.returncode


def run(hub_id):
    hub = hub_hash(hub_id)
    room = "m5-" + os.urandom(3).hex()
    with tempfile.TemporaryDirectory() as home:
        a = Bot("alice", hub, room, home)
        w = a.wait(lambda e: e["event"] == "welcome")
        a.wait(lambda e: e["event"] == "joined")
        b = Bot("bob", hub, room, home)
        b.wait(lambda e: e["event"] == "joined")
        a.wait(lambda e: e["event"] == "join" and e["nick"] == "bob")
        a.cmd(cmd="say", room=room, text="ngiorno", ref=1)
        ok = a.wait(lambda e: e["event"] == "ok" and e.get("ref") == 1)
        got = b.wait(lambda e: e["event"] == "msg" and e["text"] == "ngiorno")
        assert got["id"] == ok["id"] and got["nick"] == "alice"
        a.cmd(cmd="say", room=room, text="ngiorno")
        b.wait(lambda e: e["event"] == "msg" and e["text"] == "ngiorno" and e["id"] != ok["id"])
        b.cmd(cmd="action", room=room, text="saluta @alice")
        assert a.wait(lambda e: e["event"] == "action")["mention"] is True
        if w["private"]:
            b.cmd(cmd="private", to="alice", text="solo per te")
            assert a.wait(lambda e: e["event"] == "private")["text"] == "solo per te"
        a.cmd(cmd="state", ref="s")
        st = a.wait(lambda e: e["event"] == "state")
        rc = (a.quit(), b.quit())
        name = os.path.basename(os.path.dirname(os.path.expanduser(hub_id)))
        print(f"{name}: hub {w['hub']} {w['version']} · private {w['private']} · "
              f"room {room} · members {st['members'].get(room)} · exit codes {rc} · "
              f"events alice {len(a.events)}, bob {len(b.events)}")
        assert rc == (0, 0)


RNS.Reticulum(configdir=CONFIGDIR, require_shared_instance=True, loglevel=RNS.LOG_WARNING)
for hid in HUB_IDS:
    run(hid)
print("ok")
