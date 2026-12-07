"""BitchR's screen in a pseudo-terminal, against a real hub, with a headless peer talking.

    python ui_lab.py <reticulum configdir> <hub identity file> <out prefix> [cols rows]

BITCHR_UI_ROOM=<room> uses that room instead of a random one (README screenshots).
BITCHR_UI_HOME=<dir> keeps the two identities there between runs (to make one a hub
operator); BITCHR_UI_LOGO=<value> sets [ui] logo instead of a random logo.

Starts `bitchr` in a pty (pyte renders the screen), a `bitchr --headless` peer
in the same room, exchanges a few lines, switches windows, and writes
<out>.txt (plain screen) and <out>.html (coloured). Exits non-zero if the
screen does not show what was said.
"""
import html
import json
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import time
import fcntl
import termios

import pyte
import RNS

CONFIGDIR, HUB_ID, OUT = os.path.expanduser(sys.argv[1]), os.path.expanduser(sys.argv[2]), sys.argv[3]
COLS = int(sys.argv[4]) if len(sys.argv) > 4 else 120
ROWS = int(sys.argv[5]) if len(sys.argv) > 5 else 34
BIN = os.path.join(os.path.dirname(sys.executable), "bitchr")
HUB = RNS.Destination.hash(RNS.Identity.from_file(HUB_ID), "rrc", "hub").hex()
ROOM = os.environ.get("BITCHR_UI_ROOM") or "ui-" + os.urandom(2).hex()  # a fixed name for README screenshots
home = os.environ.get("BITCHR_UI_HOME") or tempfile.mkdtemp()  # a fixed one keeps the identities between runs
if os.environ.get("BITCHR_UI_LOGO"):  # e.g. auto: the README shows BitchR's own wide logo, not a random one
    with open(f"{home}/none.toml", "w") as f:
        f.write('[ui]\nlogo = "%s"\n' % os.environ["BITCHR_UI_LOGO"])

peer = subprocess.Popen([BIN, "--headless", "--hub", HUB, "--room", ROOM, "--nick", "bob",
                         "--identity", f"{home}/bob", "--config", f"{home}/none.toml", "--configdir", CONFIGDIR],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)


def peer_wait(event, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        line = peer.stdout.readline()
        if line and json.loads(line).get("event") == event:
            return
    raise SystemExit(f"peer: no {event}")


def peer_cmd(**c):
    peer.stdin.write(json.dumps(c) + "\n")
    peer.stdin.flush()


peer_wait("joined")

screen = pyte.Screen(COLS, ROWS)
stream = pyte.ByteStream(screen)
pid, fd = pty.fork()
if pid == 0:
    os.environ["TERM"] = "xterm-256color"
    os.execv(BIN, [BIN, "--hub", HUB, "--room", ROOM, "--nick", "NeURo", "--identity", f"{home}/me",
                   "--config", f"{home}/none.toml", "--configdir", CONFIGDIR])
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                stream.feed(os.read(fd, 65536))
            except OSError:
                return


def typ(text):
    for ch in text:
        os.write(fd, ch.encode())
        pump(0.01)
    os.write(fd, b"\r")
    pump(1.5)


pump(10)
typ("hello from BitchR on " + sys.platform)
peer_cmd(cmd="say", room=ROOM, text="hi NeURo, bob here")
pump(3)
peer_cmd(cmd="action", room=ROOM, text="waves at @NeURo")
pump(3)
typ("/me waves back")
for line in ("anyone tried the new solar relay on the terrace?", "it held through the night, 3.52 V at dawn"):
    peer_cmd(cmd="say", room=ROOM, text=line)
    pump(2.5)
typ("nice, and the hub answers at 1 hop over LoRa")
peer_cmd(cmd="say", room=ROOM, text="ngiorno")
pump(2.5)
peer_cmd(cmd="say", room=ROOM, text="ngiorno")
pump(2.5)
for ch in "typing a line":
    os.write(fd, ch.encode())
pump(2)

COL = {"default": None, "black": "#000", "red": "#c33", "green": "#3c3", "brown": "#cc3", "blue": "#33c",
       "magenta": "#c3c", "cyan": "#3cc", "white": "#ccc", "brightblack": "#666", "brightred": "#f55",
       "brightgreen": "#5f5", "brightbrown": "#ff5", "brightblue": "#55f", "brightmagenta": "#f5f",
       "brightcyan": "#5ff", "brightwhite": "#fff"}


def col(c, d):
    return (COL.get(c) or d) if c in COL else ("#" + c if isinstance(c, str) and len(c) == 6 else d)


def capture(out):
    rows, plain = [], []
    for y in range(ROWS):
        line, parts, run, key, txt = screen.buffer[y], [], "", None, ""
        for x in range(COLS):
            ch = line[x]
            fg, bg = col(ch.fg, "#aaa"), col(ch.bg, "#000")
            if ch.reverse:
                fg, bg = bg, fg
            k = (fg, bg, ch.bold)
            if k != key and run:
                parts.append(f'<span style="color:{key[0]};background:{key[1]};{"font-weight:bold;" if key[2] else ""}">{html.escape(run)}</span>')
                run = ""
            key, run, txt = k, run + (ch.data or " "), txt + (ch.data or " ")
        if run:
            parts.append(f'<span style="color:{key[0]};background:{key[1]};{"font-weight:bold;" if key[2] else ""}">{html.escape(run)}</span>')
        rows.append("".join(parts))
        plain.append(txt.rstrip())
    open(out + ".txt", "w").write("\n".join(plain))
    open(out + ".html", "w").write(
        '<!doctype html><meta charset="utf-8"><title>BitchR</title><body style="margin:0;background:#000">'
        '<div style="font-family:Menlo,DejaVu Sans Mono,monospace;font-size:13px;line-height:1.2;background:#000;'
        'padding:10px;white-space:pre;display:inline-block">' + "\n".join(rows) + "</div>")
    return "\n".join(plain)


text = capture(OUT + "-room")
os.write(fd, b"\x1b1")  # Esc 1: the hub window
pump(1.5)
capture(OUT + "-hub")
os.write(fd, b"\x03")
pump(1)
peer_cmd(cmd="quit")
missing = [s for s in ("hello from BitchR", "<bob> hi NeURo, bob here", "* bob waves at @NeURo", "* NeURo waves back")
           if s not in text]
print(text)
print("missing:", missing or "nothing")
sys.exit(1 if missing else 0)
