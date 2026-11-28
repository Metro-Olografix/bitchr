# BitchR

A terminal client for **Reticulum Relay Chat** (RRC), with the look and feel of
the old ircII client BitchX: black screen, 16 ANSI colours, two blue status bars
and a command line. *BitchR* is a tribute to BitchX: the R stands for Reticulum.

Status: **0.5.0 (M5)** — windows, full command set, config and themes, the radio's
duty cycle in the status bar, and a headless mode for bots and bridges.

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

## Configuration

`~/.bitchr/config.toml` is written, commented, on first run:

```toml
[server]
hub = "7039005a0c3de945a5e6be383cdc3c60"
nick = "NeURo"
rooms = ["olografix", "romhack"]
configdir = "~/.reticulum"

[ui]
logo = "auto"            # auto, classic, wide, none, or a file with ANSI colours
theme = "~/.bitchr/theme.toml"
bell = true
```

With that, `bitchr` alone is enough. Flags win over the file: `--hub`, `--nick`,
`--room` (repeatable), `--configdir`, `--identity`, `--config`.

A theme file overrides any of `gray dark white blue bblue cyan green yellow
magenta red hilite status_bar act_mention input prompt screen` with a
prompt_toolkit style string:

```toml
[colors]
status_bar = "bg:ansired fg:ansiwhite"
hilite = "bg:ansimagenta fg:ansiblack"
```

## LoRa

When the hub is reached over a radio, BitchR reads that radio's statistics from
the shared instance (no extra tool needed) and shows them:

- `[Hub: RRC 1hop HeltecV3]` — hops and the interface used (`LAN` without radio);
- `[Air 0.84%/1%]` — airtime over the last hour against the 1% legal limit on
  868 MHz in Europe, yellow from two thirds, red at the limit;
- `[Byte 27/350 ~0.3s]` — while you type: size and time on the air of the message.

BitchR measures and warns, it does not stop you: a line in the hub window says
when your radio goes over 1% of the last hour and when it is back under. If you
want it to hold messages instead, set `[lora] max_airtime` (for example 0.9):
messages then wait in a queue (`[coda n]`) and leave by themselves when the
airtime drops; `/coda`, `/coda forza`, `/coda svuota`.

```toml
[lora]
max_airtime = 0      # 0 = measure and warn only (default)
interval = 10
```

## Windows and keys

Window 1 is the hub; each room and each private chat gets its own window.
`[Act: 3,4]` in the status bar lists windows with news (a mention in yellow).

| Key | |
|---|---|
| Alt+1…9 | go to window n |
| Ctrl-N / Ctrl-P, Alt+→ / Alt+← | next / previous window |
| PageUp / PageDown | scroll back (`[-- MORE --]` while reading) |
| Tab | complete a nick; again to cycle |
| Ctrl-L | redraw · Ctrl-C, Ctrl-D quit |

## Commands

| Command | |
|---|---|
| text | message to the room, or to the person in a private window |
| `/join <room>` · `/part [room]` · `/close` | rooms and windows |
| `/msg <nick> <text>` · `/query <nick>` | private messages (hub must support them: rrcd does) |
| `/me <action>` | action in the third person |
| `/topic [text]` · `/who` · `/names` | the room |
| `/kick` `/op` `/deop` `/voice` `/devoice` `/ban` `/invite <nick>` · `/mode <flags>` | moderation; the current room is added, or write `#room` first |
| `/nick <new>` · `/window <n>` · `/ping` · `/clear` · `/help` · `/quit` | |
| `/coda` · `/coda forza` · `/coda svuota` | messages held for the radio's duty cycle |
| `/<anything else>` | sent to the hub as a command (`/list`, `/stats`, `/kline`...) |

A private message needs the other person's full identity: BitchR learns it
when they speak or join while you are connected (`/who` only gives a prefix).

## Headless mode (bots and bridges)

`bitchr --headless` opens no screen: it writes one JSON object per line on
stdout for every event and reads one JSON command per line on stdin. It uses the
same config file and identity rules, so give a bot its own `--config` and
`--identity`.

```
$ bitchr --headless --config ~/.bitchr-bot/config.toml --identity ~/.bitchr-bot/identity
{"event":"welcome","hub":"RRC","version":"0.3.2","max_bytes":350,"private":true,"ts":1795849401.2}
{"event":"joined","room":"olografix","ts":1795849403.8}
{"event":"msg","room":"olografix","nick":"bob","src":"bb17…","text":"ngiorno","id":"6f1c…","mention":false,"ts":…}
{"cmd":"say","room":"olografix","text":"[tg] Stefano: ciao","ref":1}
{"event":"ok","cmd":"say","ref":1,"id":"a90e…","ts":…}
```

Events: `welcome joined parted join part msg action notice private hub who status
disconnected error lag ok state`. Commands: `say action private join part who
hub nick ping state quit`. The full list, with fields, is at the top of
`bitchr/headless.py`. The process ends on `{"cmd":"quit"}` or when stdin closes.

## Design notes

- Duplicates are recognised **only by envelope id**. A message that repeats the
  text of an earlier one ("good morning" said twice) is always shown.
- Your own messages appear at once; the hub's echo has the same id and is dropped.
- Message size is checked locally against the limit the hub announces in WELCOME.
- Text from the network is cleaned of control and invisible format characters
  before it is drawn: nobody can send escape sequences to your terminal.
- Large hub messages arrive as `RNS.Resource`; only announced ones are accepted
  and only if their SHA-256 matches.
- `bitchr/rrc/` (protocol and session) never imports the UI and is tested
  without a network; `bitchr/rrc/link.py` is the only piece that talks to RNS.

## Tests

`pytest` runs the unit tests. `tests/integration/` runs two headless clients
against real hubs on a lab shared instance (see the docstring of
`test_hubs.py`); `reconnect_lab.py` restarts the hubs under a connected client.

## Roadmap

~~M2 protocol hardening~~ · ~~M3 windows and full command set~~ · ~~M4 LoRa data~~
(airtime, lag, byte budget) · ~~M5 headless mode~~ · M6 release.

## License

MIT. BitchX is its own project; BitchR shares no code or artwork with it.
