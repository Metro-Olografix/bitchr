# BitchR

A terminal client for **[Reticulum Relay Chat](https://rrc.kc1awv.net/)** (RRC),
the IRC-like live chat that runs over [Reticulum](https://reticulum.network/), with
the look and feel of the old ircII client **BitchX**: black screen, 16 ANSI
colours, two blue status bars, a command line and windows you switch with Alt+1…9.

*BitchR* is a tribute to BitchX. The R stands for Reticulum.

![BitchR at start: the hub window with the wide logo](docs/screenshot-hub.png)

![The #olografix room in BitchR](docs/screenshot-room.png)

*Screenshots from a lab hub on the same machine, hence `0hop LAN`; over a
radio the status bar shows hops, interface and airtime, see [LoRa](#lora).*

- one window per room and per private chat, BitchX-style activity list, mentions,
  Tab completion of nicks, scrollback;
- operators and voice as on IRC: `@nick` and `+nick` in the user list, `[@you]`
  and the `[O/ N/ V/]` counters in the status bars, kicks and bans as they happen;
- the radio towards the hub in the status bar: hops, interface, airtime against
  the 1% duty cycle of 868 MHz LoRa, time on the air of what you are typing;
- built for LoRa: survives lost packets (HELLO and JOIN are repeated on the same
  link), reconnects by itself, never repeats what you did not ask for;
- a headless mode that speaks JSON lines, for bots and bridges;
- only ever a **client** of a Reticulum shared instance: it never opens a radio.

Status: **1.5.0**. In daily use on the Metro Olografix RRC hub, over LoRa, and as
the engine of its Telegram bridge.

## Requirements

- Python 3.11 or newer, macOS or Linux, a terminal with 16 colours (any modern one).
- A running Reticulum **shared instance** on the same machine: `rnsd`, or an app
  that hosts one such as MeshChatX. BitchR attaches to it; without one it refuses
  to start instead of opening the radios itself.
- An RRC hub to talk to: [rrcd](https://github.com/kc1awv/rrcd) or the hub built
  into MeshChatX.

## Install

**Binary**: from the [latest release](https://github.com/Metro-Olografix/bitchr/releases/latest)
take the archive for your system (`linux-x86_64`, `linux-arm64` for a Raspberry
Pi, `macos-arm64` for Apple Silicon); it holds one `bitchr` executable with Python
and everything inside:

```
tar xzf bitchr-*-linux-arm64.tar.gz
./bitchr-*/bitchr --hub <rrc.hub destination hash> --room <room> --nick <nick>
```

Linux needs glibc 2.35 or newer (Debian 12, Ubuntu 22.04, Raspberry Pi OS
bookworm). The macOS binary is not signed: run
`xattr -d com.apple.quarantine bitchr` once after downloading.

**From source**:

```
git clone https://github.com/Metro-Olografix/bitchr && cd bitchr
python3 -m venv .venv && .venv/bin/pip install .
.venv/bin/bitchr --hub <rrc.hub destination hash> --room <room> --nick <nick>
```

Symlink `.venv/bin/bitchr` somewhere in your `PATH` to type just `bitchr`.

On first run BitchR creates `~/.bitchr/identity` (mode 600) and a commented
`~/.bitchr/config.toml`. Reticulum's own log goes to `~/.bitchr/rns.log`, so it
never draws over the screen.

## Configuration

```toml
[server]
hub = "0123456789abcdef0123456789abcdef"   # rrc.hub destination hash
nick = "NeURo"
rooms = ["olografix", "romhack"]           # joined at start and after every reconnect
configdir = "~/.reticulum"                 # the shared instance's config directory
identity = "~/.bitchr/identity"
announce = 0                               # hours between announces of our identity (see below); 0 = never

[ui]
logo = "random"    # a BitchX logo at every start (see Logos), bx:<name>, auto, classic, wide, none, or a file
theme = "~/.bitchr/theme.toml"
bell = true        # on mentions and private messages

[lora]
max_airtime = 0    # 0 = measure and warn only; e.g. 0.9 = hold messages at 0.9% of the last hour
split = "auto"     # long messages in pieces of one LoRa frame: auto (over a radio), always, off
confirm = true     # delivery confirmation with a hub that offers it (see LoRa); false = never
interval = 10      # seconds between radio readings
```

With that file, `bitchr` alone is enough. Command-line flags win over the file:
`--hub`, `--nick`, `--room` (repeatable), `--configdir`, `--identity`, `--config`,
`--announce`.

### Announcing your identity

BitchR only opens a link to the hub, so on its own the network never hears of
its identity. A hub that wants to know how a client reaches it, like the
Metro Olografix rrcd (0.6.2 and later, which slows down only links that cross
a radio), then has to guess from the link's round trip time. With
`announce = 6` (or `--announce 6`) BitchR announces the destination
`bitchr.client` with its identity at start and every 6 hours, with the nick
as app data, and keeps it registered while it runs. Each announce also goes
out on the radios of your shared instance, well under a second of airtime;
the shortest interval is 0.25 hours. Off by default.

A theme file overrides any of `gray dark white blue bblue cyan green yellow
magenta red hilite status_bar act_mention air_warn air_bad input prompt screen`
with a prompt_toolkit style string; a wrong value is reported by name at start:

```toml
[colors]
status_bar = "bg:ansired fg:ansiwhite"
hilite = "bg:ansimagenta fg:ansiblack"
```

Text follows the terminal's palette; the status bars use exact colours
(BitchX dark blue, white text), so they stay readable with pastel themes
such as Catppuccin.

## Logos

As BitchX did, BitchR greets you with a different logo at every start. The 25
logos are BitchX's own ANSI and ASCII art, redrawn to read "BitchR" by kNt
(shapeless); BitchR picks one at random among those that fit the terminal
together with the status bars, and falls back to its own logo when none does.

![The 25 BitchX logos as BitchR draws them](docs/logos.png)

- `bitchr --logos` lists them with their size;
- `logo = "bx:22"` or `logo = "bx:lutkax"` in `[ui]` always shows that one
  (number, name, or a unique part of it);
- `/logo` shows another random one in the current window, `/logo pandur` a given one;
- `/logo save` makes the one you just saw the logo BitchR starts with; `/logo save <name>`,
  `/logo save random`, `/logo save auto`, `/logo save none` set it directly. It rewrites the
  `logo` line of `[ui]` in your config and nothing else: comments and other settings stay;
- `logo = "auto"` brings back BitchR's own logo, `logo = "none"` shows nothing.

The logos keep BitchX's BSD licence: see
[bitchr/logos/CREDITS.md](bitchr/logos/CREDITS.md). The picture is made by
`docs/logo_gallery.py`.

## Windows and keys

Window 1 is the hub; every room and every private chat gets its own window.
BitchR starts on window 1, with the logo, and moves to the first room when the
hub confirms the join.
`[Act: 3,4]` in the status bar lists the windows with news, a mention in yellow.

| Key | |
|---|---|
| Alt+1…9 (or Esc, then the digit) | go to window n |
| Ctrl-N / Ctrl-P, Alt+→ / Alt+← | next / previous window |
| PageUp / PageDown | scroll back (`[-- MORE --]` while reading) |
| Tab | complete a nick; again to cycle |
| Ctrl-L | redraw · Ctrl-C, Ctrl-D quit |

On a Mac terminal Option usually types special characters instead of acting as
Alt: use Esc then the digit, or enable "Use Option as Meta key".

## Commands

| Command | |
|---|---|
| text | message to the room, or to the person in a private window |
| `/join <room>` · `/part [room]` · `/close` | rooms and windows |
| `/msg <nick> <text>` · `/query <nick>` | private messages (the hub must support them: rrcd does) |
| `/me <action>` | action in the third person |
| `/topic [text]` · `/who` · `/names` | the room |
| `/whois <nick>` · `/history [n]` | who is behind a nick; the room's last messages (hub commands, rrcd 0.5 and 0.6 of Metro Olografix) |
| `/kick` `/op` `/deop` `/voice` `/devoice` `/ban` `/invite <nick>` · `/mode <flags>` | moderation; the current room is added, or write `#room` first |
| `/nick <new>` · `/window <n>` · `/ping` · `/clear` · `/help` · `/quit` | |
| `/logo [name]` | a BitchX logo, random or by name (see [Logos](#logos)) |
| `/logo save [value]` | make the logo last shown (or `<name>`, `random`, `auto`, `none`) the default |
| `/help hub` | the hub's commands, by who may use them: everyone, room operators, hub operators |
| `/coda` · `/coda forza` · `/coda svuota` | messages held for the duty cycle (list, send now, drop) |
| `/<anything else>` | sent to the hub as a command (`/list`, `/stats`, `/kline`...) |

A private message needs the other person's full identity: BitchR learns it when
they speak or join while you are connected (`/who` only gives a prefix).

## LoRa

When the hub is reached over a radio, BitchR reads that radio's statistics from
the shared instance (the same calls `rnstatus` and `rnpath` use) and shows them:

- `[Hub: RRC 1hop HeltecV3]`: hops and the interface towards the hub;
- `[Air 0.84%/1%]`: airtime over the last hour against the 1% legal limit on
  868 MHz in Europe, yellow from two thirds, red at the limit;
- `[Byte 27/1050 ~0.3s]`: while you type, the size against the limit and the
  time on the air of that message; `in 3` when it will leave in three pieces.

It measures and warns, it does not stop you: a line in the hub window says when
your radio goes over 1% of the last hour and when it is back under. With
`[lora] max_airtime` set, messages wait in a queue (`[coda n]`) while the radio
is at that value, and leave by themselves when it drops.

### Long messages

An RNode frame carries 255 bytes. A message that does not fit one goes on the
air as two frames and is lost if either is, and packets sent all at once mostly
get lost in the radio's queue. So over a radio BitchR cuts a long message at
spaces into pieces of one frame each (about 100 bytes of text), ending all but
the last with `…`, and sends them a second or more apart (the link's round-trip
time, 1 to 4 s). You see your message once, whole; the others see a few lines
in a row, as with long lines on IRC. A message may then be up to three times
the hub's limit (350 bytes on rrcd).

`[lora] split` (or `--split`): `auto` (default) cuts when the path to the hub is
a radio, `always` also on a LAN (a bridge next to the hub: what it writes
reaches people listening by radio), `off` never. Pieces cost more time on the
air than one packet (each carries its own envelope), but a lost piece loses
only part of the message. The cut must happen here: the hub forwards each
message as it is.

Single packets on a Reticulum link are not retransmitted, and over LoRa one gets
lost now and then: BitchR repeats HELLO on the same link if the WELCOME does not
come, repeats a JOIN without answer, and after five quiet minutes checks the
link with one PING.

### Delivery confirmation

A single packet on a Reticulum link is not sent again if it is lost, and over
LoRa some are. With a hub that offers it (the Metro Olografix rrcd, 0.6 and
later; BitchR asks in its HELLO and the hub answers in its WELCOME):

- the hub confirms each room message you send. Without a confirmation within
  six link round trips (4 to 25 s) BitchR sends it once more with the same id,
  and if that fails too it says so in the room's window;
- BitchR confirms the room messages it receives, and the hub sends again the
  ones you did not confirm.

A confirmation is a Reticulum packet proof: about 115 bytes on the air for
each message, sent or received. `confirm = false` under `[lora]` turns both
off. Commands, joins and notices are never confirmed.

## Headless mode (bots and bridges)

`bitchr --headless` opens no screen: one JSON object per line on stdout for
every event, one JSON command per line on stdin. Nothing else is ever written to
stdout. Give a bot its own `--config` and `--identity`.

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
hub nick ping state quit`; an optional `ref` comes back in `ok` / `error`, and
`ok` carries the id of the envelope it sent, so a bridge can tell its own
messages apart. The full reference is at the top of `bitchr/headless.py`.

## Compatibility

Tested against **rrcd 0.3.2** and the hub built into **MeshChatX 4.10**, side by
side with MeshChatX as a client. Notes:

- private messages use rrcd's direct NOTICE (capability 2); MeshChatX's hub and
  client do not support them;
- `@` and `+` in the answer to `/who`, kicks and bans announced to the room and
  `/announce` come from the Metro Olografix fork of rrcd; with upstream rrcd
  the marks follow the hub's mode notices only;
- with rrcd, set `include_joined_member_list = true` if MeshChatX clients are in
  the room: without the member list they do not show who joins and leaves;
- the MeshChatX client drops any message whose sender and text match one in its
  last 500 (so a repeated "good morning" never shows there); BitchR recognises
  duplicates by envelope id only.

## Security

Everything that comes from the network (text, nicks, hub replies) is cleaned of
control characters and invisible format characters (escape sequences, bidi
overrides) before it reaches your terminal. Large hub messages arrive as
`RNS.Resource` and are accepted only if a `RESOURCE_ENVELOPE` announced them and
their SHA-256 matches.

## Known limitations

- The interface speaks Italian (messages, help, status lines); commands and
  configuration are in English.
- No message history: RRC is a live chat by design, what was said while you
  were away is gone.
- One hub at a time.

## Development

`bitchr/rrc/` (protocol, session, radio) never imports the UI and is tested
without a network; `bitchr/rrc/link.py` is the only module that talks to RNS.

```
.venv/bin/pip install -e ".[dev]" && .venv/bin/pytest
```

`tests/integration/` holds checks against real hubs on a lab shared instance
(skipped unless configured, see the docstrings): two headless clients through
rrcd and the MeshChatX hub, hub restarts under a connected client, the screen in
a pseudo-terminal, and a two-hop topology over TCP. The screenshots above come
from the pseudo-terminal one, `tests/integration/ui_lab.py`.

CI runs `ruff check .`, the tests on Linux and macOS and
`tools/check_release.py`; a release is a tag on `main`, see
[RELEASING.md](RELEASING.md).

## Credits and license

MIT, see [LICENSE](LICENSE). Written by Stefano Chiccarelli (NeURo) for the
Metro Olografix Reticulum network.

BitchX, by panasync and friends, was the ircII client of a generation of IRC
users; BitchR borrows its spirit and its colours, not its code. Its start-up
logos are BitchX's own art, redrawn as BitchR by kNt (shapeless), and keep
BitchX's BSD licence ([bitchr/logos/CREDITS.md](bitchr/logos/CREDITS.md)).
RRC is by kc1awv; Reticulum by Mark Qvist.
