# BitchR

A terminal client for **Reticulum Relay Chat** (RRC), with the look and feel of
the old ircII client BitchX: black screen, 16 ANSI colours, two blue status bars
and a command line. *BitchR* is a tribute to BitchX: the R stands for Reticulum.

Status: **0.1.0, prototype (M1)** — one room, messages, actions, hub commands.

## Run

BitchR is only ever a client of a Reticulum shared instance that is already
running (`rnsd`, MeshChatX...). It never opens a radio itself: without a shared
instance it refuses to start.

```
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/bitchr --hub <rrc.hub destination hash> --room <room> [--nick <nick>]
```

The identity is created on first run in `~/.bitchr/identity` (mode 600); RNS's
own log goes to `~/.bitchr/rns.log` so it never draws over the screen.

## Commands

| Command | |
|---|---|
| text | message to the room |
| `/me <action>` | action in the third person |
| `/who` | who is in the room |
| `/ping` | lag to the hub (PING/PONG) |
| `/clear`, `/help`, `/quit` | |
| `/<anything else>` | sent to the hub as a command (`/topic`, `/list`, `/stats`, `/mode`...) |

Ctrl-C or Ctrl-D quits, Ctrl-L redraws.

## Design notes

- Duplicates are recognised **only by envelope id**. A message that repeats the
  text of an earlier one ("good morning" said twice) is always shown.
- Your own messages appear at once; the hub's echo has the same id and is dropped.
- Message size is checked locally against the limit the hub announces in WELCOME.
- `bitchr/rrc/` (protocol and session) never imports the UI and is tested
  without a network; `bitchr/rrc/link.py` is the only piece that talks to RNS.

## Roadmap

M2 protocol hardening · M3 windows and full command set · M4 LoRa data
(airtime, lag, byte budget) · M5 headless mode · M6 release.

## License

MIT. BitchX is its own project; BitchR shares no code or artwork with it.
