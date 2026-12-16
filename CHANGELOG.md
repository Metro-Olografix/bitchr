# Changelog

## 1.5.0 — 2026-12-16

- BitchR can announce a destination with its identity: `[server] announce =
  <hours>` or `--announce <hours>`, off by default (0). At start and then
  every that many hours it announces `bitchr.client` with the nick as app
  data, and keeps it registered while it runs, so the shared instance keeps
  a path to it. A hub can then ask its Reticulum instance which interface the
  client comes in on instead of guessing from the round trip time: the
  Metro Olografix rrcd 0.6.2 does, and showed BitchR as "direct" instead of
  local or TCP. Each announce also goes out on the radios (well under a
  second of airtime); the shortest interval is 0.25 hours

## 1.4.0 — 2026-12-08

Delivery confirmation with a hub that offers it (the Metro Olografix rrcd,
0.6 and later). With any other hub nothing changes.

- A room message the hub does not confirm is sent once more, with the same
  id, and if that is not confirmed either you are told: `non confermato
  dall'hub, forse non è arrivato: «…»`. Until now a message lost on the air
  was lost in silence (BitchR asks the hub not to echo its messages back).
  The wait is six link round trips, between 4 and 25 seconds
- BitchR confirms the room messages it receives, so the hub can send again
  the ones that did not arrive; a second copy of a message already shown is
  dropped by its id, as before
- A confirmation is a Reticulum packet proof, about 115 bytes on the air for
  each message sent or received. `[lora] confirm = false` in the config turns
  both off: BitchR then neither asks nor confirms
- `/help hub` lists the hub's new `/whois <nick>` and `/history [n]`;
  `/history` takes the room of the window, or `/history #room 20`

## 1.3.4 — 2026-12-07

No change to the client: it now also comes as a standalone binary.

- Every release carries a `bitchr` executable with Python and all its
  dependencies inside, for Linux x86_64, Linux arm64 (Raspberry Pi) and macOS
  on Apple Silicon: download, unpack, run (see Install in the README). Linux
  needs glibc 2.35 or newer; the macOS binary is not signed
- Each binary is tried against a running `rnsd` before it is published

## 1.3.3 — 2026-12-07

No change to the client: how BitchR is built, checked and released.

- Releases are made by CI: pushing a tag `vX.Y.Z` on `main` checks it against
  `__version__`, this file and the README, runs the whole CI and publishes a
  GitHub Release with these notes, the sdist, the wheel and `SHA256SUMS`
  (see `RELEASING.md`)
- CI lints with ruff, installs the built wheel in a clean venv and runs it,
  pins its actions by commit; Dependabot keeps them and the dependencies current
- A test of long messages sent in pieces waited a fixed half second and
  failed on slow macOS runners; it now waits for the pieces

## 1.3.2 — 2026-12-06

- The status bar named the wrong interface when the hub is reachable over
  two of them (here: LoRa at 1 hop and a TCP hub at 2). The hops were read
  once, as the link was opened; the interface was asked again every 10 s
  from the path table, and the path is not the link: an announce whose TCP
  copy arrives before the radio one moves the path to TCP, while the link
  stays on the radio. The bar then said `1hop LAN`, and with it the `[Air]`
  figure disappeared, the duty-cycle queue stopped holding messages and
  `split = auto` stopped cutting them. Now the interface is read together
  with the hops, as the link is opened, and kept until the next link; the
  10 s reading only refreshes that interface's statistics. If that
  interface disappears the bar shows no name instead of `LAN`.

## 1.3.1 — 2026-12-05

- BitchR checks that a shared instance is listening **before** it starts
  Reticulum, and exits with status 2 if none is. It already refused to run
  without one, but RNS binds the shared-instance listener before it checks:
  a BitchR restarted in a loop (the Telegram bridge does that) held the
  endpoint for a moment each time, and a restarting RNS app could find the
  port taken and come back as a client, without its radios.

## 1.3.0 — 2026-12-02

- **`/logo save`**: makes the logo last shown (at start or by `/logo`) the
  one BitchR starts with; `/logo save <name>`, `/logo save random`,
  `/logo save auto`, `/logo save classic|wide|none` or a file set it directly.
  It is the first thing BitchR writes to your config after creating it:
  only the `logo` line of `[ui]` is rewritten (or added, under the commented
  example), the rest of the file stays byte for byte, comments included; the
  result is parsed back before the file is replaced, atomically
  (`config.set_ui_logo`)
- **`/help hub`**: the hub's commands as they are typed in BitchR, by who may
  use them (everyone, room operators, hub operators), with the forms of
  `/ban`, `/invite`, `/kline` and the room modes. `/help` stays short and
  points to it. Local text, nothing is asked of the hub; what exists only on
  the Metro Olografix rrcd (`/announce`, the reason of `/kick`) is marked
- A random logo now remembers which one it drew (`logo.random_pick`,
  `logo.shown_spec`)

## 1.2.2 — 2026-12-02

- Changed: HELLO declares `CAP_NO_ECHO` (64, rrcd fork): the hub no longer
  sends our own room messages back, which BitchR dropped anyway by id. Over
  LoRa it is one packet less on the air for every message written. Other hubs
  ignore the capability.

## 1.2.1 — 2026-12-02

- Fixed: the window label left of the input line (`[#olografix]`) is now a
  window of its own, fixed on the left. It was drawn inside the input line,
  which scrolls sideways with text longer than the terminal, and stayed
  scrolled after sending: only its tail (`ix]`) was left. Common since 1.2.0
  allows messages of up to 1050 bytes.

## 1.2.0 — 2026-12-02

- Added: long messages in pieces of one LoRa frame (`bitchr/rrc/split.py`).
  Over a radio a message that does not fit one frame (175 bytes of envelope,
  about 100 of text) is cut at spaces, all pieces but the last end with `…`,
  and they leave one round-trip time apart (1 to 4 s); you see it once, whole.
  A packet of two frames is lost if either is, and packets sent at once were
  mostly lost: the rrcd fork measured it on 2 Dec 2026 with `/stats`.
- Added: `[lora] split` and `--split`: `auto` (default, over a radio),
  `always` (a bridge next to the hub), `off`.
- Changed: with splitting on, a message may be up to three times the hub's
  limit; the status bar shows that limit, the number of pieces and the time on
  the air of all of them.
- Headless: a message in pieces answers `ok` once the last piece has left, with
  `ids` of all of them besides `id`.

## 1.1.3 — 2026-12-02

- Added: kick and ban announced by the rrcd fork to the whole room
  ("mic (4ddece029796) was kicked from olografix by NeURo: reason", also
  "was banned from" and "was unbanned from") take the person out of the
  [Users] list and of the `[O/ N/ V/]` counts; the line shows as any hub
  notice.
- Note: `/stats` gave no answer because its reply, about 680 bytes, did not
  fit one packet on a LoRa link (431) and the hub dropped it. Fixed in the
  rrcd fork, which now splits long notices; nothing changes in BitchR.

## 1.1.2 — 2026-12-01

- Changed: 25 BitchX logos instead of 32. Left out the copies of others
  (32 = 19, 27 = 09, 30 = 11, 26 = 08, 31 = 12 save a few colours) and two
  copies whose backslashes were lost or doubled (25 of 04, 20 of 05). The
  other logos keep their numbers, so `bx:<n>` settings still work; 10 and 28
  stay both, they draw the R differently.

## 1.1.1 — 2026-12-01

- Changed: BitchR starts on the status window, with the logo and the
  connection lines, and moves to the first room only when the hub confirms
  the join; before, it opened on the room window at once and the logo was
  never seen. If you already moved to another window it leaves you there,
  and a reconnect never moves you.

## 1.1.0 — 2026-12-01

- Added: the BitchX logos. The 32 ANSI and ASCII start-up logos of BitchX,
  redrawn to read "BitchR" by kNt (shapeless), ship in `bitchr/logos/`.
  As in BitchX, one is shown at random at every start (`logo = "random"`,
  the new default), only among those that fit the terminal with the status
  bars and the prompt; BitchR's own logo when none fits. A caption under it
  gives the version and the logo's name.
- Added: `logo = "bx:<name>"` (by number, name or a unique part of it),
  `bitchr --logos` to list them, `/logo [name]` to show one in the current
  window.
- Added: `bitchr/logos/CREDITS.md` with their origin (BitchX `source/art.c`
  and `doc/misc/`) and BitchX's BSD licence notice, which they keep; README
  section with a picture of all of them (`docs/logo_gallery.py`).
- Changed: an ANSI logo file with Windows line ends is read correctly.

## 1.0.8 — 2026-12-01

- Fixed: the status bars were unreadable with pastel terminal themes (seen
  in kitty with Catppuccin Mocha): `bg:ansiblue fg:ansiwhite` asks for the
  palette's blue and white, which there are a light blue and a pale grey.
  The bars, the mention marks and the airtime warnings now use exact colours,
  the classic BitchX dark blue with white and yellow text, the same in every
  palette. A theme file can still override them.

## 1.0.7 — 2026-11-30

- Added: the nick at the left of the status bar carries our own mode in the room
  on screen, `[@NeURo]` as an operator, `[+NeURo]` with voice, plain otherwise,
  and follows the hub's mode notices.

## 1.0.6 — 2026-11-30

- Added: room operators and voice are shown, IRC style. `/who` answers with
  `@nick` and `+nick` (rrcd fork), so the [Users] block shows them and the
  status bar counts them in `[O/ N/ V/]`, which were always 0. The hub's
  `mode for <room> is now: +o ...` notices keep the marks current; both the
  fork's format (nick and author) and upstream's (bare hash) are read. In
  headless mode the `who` event carries `marks`.

## 1.0.5 — 2026-11-29

- Changed: clock and version swapped on the right edge: the clock on the first
  bar, the version below it on the second. README screenshots retaken.

## 1.0.4 — 2026-11-29

- Changed: the status bars keep the clock and the version on the right edge, the
  version on the first bar and the clock right below it on the second; the
  fields stay on the left. On a narrow terminal the fields are cut, not the
  clock.

## 1.0.3 — 2026-11-29

- Fixed: the status bar could show an absurd lag (2054 s seen on 29 Nov). A PING
  lost on the air never got its PONG and stayed in the table, so the next PONG
  was matched to it and the lag counted from then. Now the PING carries its own
  id in the body, the hub echoes it in the PONG and the match is exact; pings
  unanswered after 120 s are forgotten. A hub that does not echo still works
  (oldest live ping).

## 1.0.2 — 2026-11-28

- Fixed: with two or more rooms in the configuration, every connection showed
  "has joined" two or three times in the rooms. The JOINs left 0.4 s apart and,
  over half-duplex LoRa, collided with the hub's answers, so they were lost and
  repeated. Now one JOIN is in the air at a time: the next room waits for the
  previous JOINED, or for its retries to run out.

## 1.0.1 — 2026-11-28

- Fixed: after a hub or rnsd restart BitchR could open two or three links in a
  row and leave the healthy ones open, so the hub saw the same nick several
  times and every JOIN again. The close notice of an abandoned link, which RNS
  often delivers much later, was taken for the close of the current link. Now
  only the current link's close counts, and a still-open previous link is
  closed before a new one is opened.

## 1.0.0 — 2026-11-28 (M6: release)

- README for people outside the project: screenshot, requirements, install,
  configuration, keys and commands, LoRa, headless mode, compatibility with
  rrcd and the MeshChatX hub, security, known limitations.
- LICENSE file (MIT); package metadata (keywords, classifiers).
- GitHub Actions: unit tests on Linux and macOS with Python 3.11-3.14, and a
  package build (sdist + wheel); nothing is published to PyPI yet.
- `tests/integration/ui_lab.py`: the screen in a pseudo-terminal against a real
  hub, checked on Linux (Kali) and macOS.

## 0.5.0 — 2026-11-28 (M5: headless mode)

- **`bitchr --headless`**: BitchR for programs. One JSON object per line on
  stdout for every event (welcome, joined, join, part, msg, action, notice,
  private, hub, who, status, disconnected, error, lag, ok, state) and one per
  line on stdin for every command (say, action, private, join, part, who, hub,
  nick, ping, state, quit); an optional `ref` comes back in `ok` / `error`.
  Nothing else ever reaches stdout. Same config file, identity, reconnection,
  re-HELLO/JOIN and duplicate rules as the screen version: repeated text is
  delivered, our own echo is not.
- Messages carry their envelope `id`; `ok` answers a send with the id of the
  envelope it sent, so a bridge can tell its own messages apart.
- `tests/integration/headless_lab.py`: two headless processes through rrcd and
  the MeshChatX hub.

## 0.4.1 — 2026-11-28

- **Measure, do not stop.** The duty-cycle queue is now off by default
  (`[lora] max_airtime = 0`): BitchR keeps measuring and showing the airtime,
  and says in the hub window when our radio goes over 1% of the last hour and
  when it comes back under (once each way, with 0.1 points of hysteresis).
  `[Air]` is coloured against the legal 1% whatever the queue setting. Set
  `max_airtime` to hold messages as in 0.4.0.

## 0.4.0 — 2026-11-28 (M4: LoRa in the status bar)

- **The radio towards the hub**, read from the shared instance over its RPC
  (the calls rnstatus and rnpath use, nothing extra to install): next-hop
  interface, bitrate, airtime over ~15 s and ~1 h, channel load, noise floor.
  `[Hub: RRC 1hop HeltecV3]`, or `LAN` when no radio is involved.
- `[Air 0.84%/1%]`: our radio's airtime over the last hour against the legal
  1% (EU 868 MHz), yellow from two thirds of the limit, red at the limit.
- `[Byte 27/350 ~0.3s]`: while typing, the time on the air of that message as
  one RNS link packet at the radio's bitrate.
- **Duty-cycle queue:** while the airtime is at `[lora] max_airtime` (0.9% by
  default, 0 disables) room and private messages are held, shown as `[coda]`,
  and leave one every 2 s once it drops 0.1 points below; `[coda n]` in the bar;
  `/coda` lists, `/coda forza` sends anyway, `/coda svuota` drops. Readings older
  than 60 s, or a hub reached without a radio, never hold anything.

## 0.3.1 — 2026-11-28

- **Lost packets over LoRa.** Single packets on an RNS link are not
  retransmitted; on the first real connection over the air the hub's WELCOME
  was lost (its greeting arrived) and BitchR threw the link away after 30 s.
  Now HELLO is repeated on the same link (up to 3 times, every max(6 s, 4×RTT))
  and a JOIN without answer is repeated after 15 s (up to 3 times). A second
  JOINED for a room we are already in is ignored instead of showing a bogus
  "? has joined".

## 0.3.0 — 2026-11-28 (M3: windows and commands)

- **Windows, BitchX style.** Window 1 is the hub; every room and every private
  chat has its own. Alt+1…9, Ctrl-N / Ctrl-P (or Alt+arrows) switch; `[Act: 3,4]`
  lists windows with news, a mention in yellow; the bell rings on mentions and
  private messages (`[ui] bell`).
- **Commands:** `/join`, `/part`, `/close`, `/msg`, `/query`, `/me`, `/topic`,
  `/who` `/names`, `/kick` `/op` `/deop` `/voice` `/devoice` `/ban` `/invite`
  `/mode` (the current room is added, or give `#room` IRC-style), `/nick`,
  `/window`, `/ping`, `/clear`, `/help`, `/quit`; anything else goes to the hub.
- **Private messages** over rrcd's direct NOTICE (capability 2): they need the
  peer's full identity, learnt when they speak or join while you are there.
- **Tab** completes nicks of the room (cycles on repeat; `nick: ` at the start
  of the line, `@nick` kept); **PageUp/PageDown** scroll back, `[-- MORE --]`
  while reading, and new lines do not move the view.
- **`~/.bitchr/config.toml`** (template written on first run): hub, nick, rooms
  joined at start and after every reconnect, Reticulum config dir, identity,
  logo, theme, bell. Command-line flags win; `--room` is repeatable.
- **Themes and logos from files:** `[ui] theme` points to a TOML `[colors]`
  table (validated on load); `[ui] logo` is auto / classic / wide / none or a
  text file with ANSI colours.

## 0.2.0 — 2026-11-28 (M2: protocol hardening)

- **Hostile input never reaches the terminal.** Text and nicks from the hub or
  other users lose control characters (ESC sequences, BEL, backspace) and
  invisible format characters (bidi overrides, zero-width spaces; the emoji
  joiner is kept); text is capped at 4000 characters and nicks at 32.
- Several envelopes in one packet are all handled; an envelope with another
  protocol version is ignored instead of guessed at.
- **Large payloads over `RNS.Resource`** (rrcd sends a long MOTD this way): only
  resources announced by a `RESOURCE_ENVELOPE` are accepted (by size, at the
  advertisement), and they are kept only if their SHA-256 matches; at most 8
  offers, 60 s each, 64 KiB. Multi-line hub notices (`/stats`) are split into
  one line each.
- Client-side rate limit at 80% of the hub's announced messages per minute.
- Link watchdog: after 5 minutes with nothing from the hub BitchR sends one
  PING (silent: it only updates the lag); no answer in 60 s closes the link and
  the reconnect loop takes over.
- `Session.direct_notice()` for private notices (rrcd capability 2); the UI
  command comes in M3.
- Integration tests against real hubs (`tests/integration/`): rrcd 0.3.2 and
  the MeshChatX 4.10 hub on an isolated shared instance, plus a reconnect check
  (clean stop, `kill -9`, frozen process).

## 0.1.0 — 2026-11-28 (M1: prototype)

- BitchX-style terminal UI, one room, messages, actions, `/who`, `/ping`,
  hub commands; classic and wide ANSI logo.
