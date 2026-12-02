"""Long messages as pieces that each fit one LoRa frame, sent a little apart.

Over LoRa an RNode frame carries 255 bytes. A link packet adds 19 bytes of
header and 48 of token (IV and HMAC) to the envelope and pads it to 16 bytes,
so an envelope of up to FRAME_BYTES makes a packet of one frame. A bigger
packet goes on the air as two frames and is lost if either is, and several
packets at once mostly get lost in the radio's queue: the rrcd fork learnt the
same on 2 Dec 2026 with /stats (one line in twelve arrived when sent at once,
all thirteen when cut to one frame and paced).

The hub forwards a message as it is to every member, so the cut has to happen
where the message is written: then every hop, the sender's radio and each
listener's, carries frames that fit.

Each piece is a message of its own for every client; all but the last end
with CONTINUES, as IRC clients do with long lines.
"""

from __future__ import annotations

from typing import Callable, List, Optional

from . import protocol as p

FRAME_BYTES = 175  # envelope bytes that make a link packet of one LoRa frame
CONTINUES = "…"
MODES = ("auto", "always", "off")
MAX_PIECES = 3  # with splitting on, a message may be up to 3 times the hub's limit
PACE = (1.0, 4.0)  # seconds between pieces: the link's RTT, within these bounds


def envelope_bytes(mtype: int, body: str, *, src: Optional[bytes], nick: Optional[str],
                   room: Optional[str] = None, dst: Optional[bytes] = None) -> int:
    """Size of the encoded envelope as Session.outgoing() will fill it in."""
    env = p.Envelope(mtype, src=src, room=room, body=body, nick=nick, dst=dst)
    return len(p.encode(env))


def split_text(text: str, fits: Callable[[str], bool]) -> List[str]:
    """Pieces of `text` that each pass `fits`, cut at spaces when possible;
    all but the last end with CONTINUES (counted in the fit)."""
    if fits(text):
        return [text]

    def fits_mid(s: str) -> bool:
        return fits(s + CONTINUES)

    pieces: List[str] = []
    cur = ""
    words = text.split(" ")
    for i, word in enumerate(words):
        cand = f"{cur} {word}" if cur else word
        rest = " ".join([cand] + words[i + 1:])
        if fits(rest):  # everything left fits as the last piece
            cur = rest
            break
        if fits_mid(cand):
            cur = cand
            continue
        if cur:
            pieces.append(cur + CONTINUES)
        cur = word
        while cur and not fits_mid(cur):  # a single word longer than a frame
            n = len(cur)
            while n > 1 and not fits_mid(cur[:n]):
                n = max(1, n * 3 // 4)
            pieces.append(cur[:n] + CONTINUES)
            cur = cur[n:]
    if cur:
        pieces.append(cur)
    return pieces


def pieces_for(mtype: int, text: str, *, src: Optional[bytes], nick: Optional[str],
               room: Optional[str] = None, dst: Optional[bytes] = None,
               budget: int = FRAME_BYTES) -> List[str]:
    """`text` as the bodies of envelopes of at most `budget` bytes."""
    return split_text(text, lambda body: envelope_bytes(
        mtype, body, src=src, nick=nick, room=room, dst=dst) <= budget)


def active(mode: str, over_radio: bool) -> bool:
    """Whether to cut: "always", or "auto" when our path to the hub is a radio."""
    return mode == "always" or (mode == "auto" and over_radio)


def pace(rtt: Optional[float]) -> float:
    """Seconds between pieces: the link's RTT within PACE. Even on a fast link
    (a bridge next to the hub) a second: the hub forwards each piece at once to
    the members listening by radio."""
    lo, hi = PACE
    return float(min(max(rtt or 0.0, lo), hi))
