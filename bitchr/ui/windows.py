"""BitchX windows: one for the hub (status), one per room, one per private chat."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from . import theme

SCROLLBACK = 2000


@dataclass
class ChatWindow:
    kind: str  # "status" | "room" | "query"
    name: str  # "status", room name, or the peer's nick
    peer: Optional[bytes] = None  # query: the peer's full identity hash
    lines: List[theme.Line] = field(default_factory=list)
    unread: int = 0
    mention: bool = False
    scroll: int = 0  # lines hidden below the view (0 = following the bottom)

    @property
    def label(self) -> str:
        return f"#{self.name}" if self.kind == "room" else self.name

    def add(self, line: theme.Line) -> None:
        self.lines.append(line)
        if self.scroll:
            self.scroll += 1  # keep the view still while reading back
        if len(self.lines) > SCROLLBACK:
            cut = len(self.lines) - SCROLLBACK
            del self.lines[:cut]
            self.scroll = max(0, min(self.scroll, len(self.lines) - 1))

    def visible(self) -> List[theme.Line]:
        return self.lines[: len(self.lines) - self.scroll] if self.scroll else self.lines

    def page(self, rows: int, up: bool) -> None:
        step = max(1, rows - 2)
        if up:
            self.scroll = min(max(0, len(self.lines) - 1), self.scroll + step)
        else:
            self.scroll = max(0, self.scroll - step)
