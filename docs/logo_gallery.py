"""The BitchX logos as BitchR draws them, in one HTML page (for docs/logos.png).

    python docs/logo_gallery.py docs/logos.html
    chromium --headless --hide-scrollbars --window-size=1720,2330 \
        --screenshot=docs/logos.png file://$PWD/docs/logos.html

Each logo goes through bitchr.ui.logo, the code used at start, in an 80x25
box with the classic VGA colours.
"""
import html
import sys

from bitchr.ui.logo import ansi_file, bx_logos, bx_name, size

VGA = {"ansiblack": "#000000", "ansired": "#aa0000", "ansigreen": "#00aa00", "ansiyellow": "#aa5500",
       "ansiblue": "#0000aa", "ansimagenta": "#aa00aa", "ansicyan": "#00aaaa", "ansigray": "#aaaaaa",
       "ansibrightblack": "#555555", "ansibrightred": "#ff5555", "ansibrightgreen": "#55ff55",
       "ansibrightyellow": "#ffff55", "ansibrightblue": "#5555ff", "ansibrightmagenta": "#ff55ff",
       "ansibrightcyan": "#55ffff", "ansiwhite": "#ffffff"}


def css(style: str) -> str:
    out = []
    for token in style.split():
        if token.startswith("bg:"):
            out.append("background:" + VGA.get(token[3:], token[3:]))
        elif token.startswith("fg:"):
            out.append("color:" + VGA.get(token[3:], token[3:]))
        elif token == "bold":
            out.append("font-weight:bold")
        elif token in VGA:
            out.append("color:" + VGA[token])
    return ";".join(out)


def main(path: str) -> None:
    cells = []
    for logo in bx_logos():
        lines = ansi_file(logo)
        w, h = size(lines)
        body = "\n".join("".join(f'<span style="{css(s)}">{html.escape(t)}</span>' for s, t in line)
                         for line in lines)
        cells.append(f'<figure><figcaption>bx:{bx_name(logo).split("-")[0]} · {bx_name(logo)} · {w}x{h}'
                     f'</figcaption><pre>{body}</pre></figure>')
    page = ('<!doctype html><meta charset="utf-8"><title>BitchR logos</title><style>'
            'body{margin:0;padding:10px;background:#1a1a1a;display:grid;grid-template-columns:repeat(4,auto);gap:12px}'
            'figure{margin:0}figcaption{font:12px sans-serif;color:#ddd;margin-bottom:3px}'
            "pre{margin:0;padding:4px;width:80ch;height:25em;overflow:hidden;background:#000;color:#aaa;"
            "font:8px/9px 'DejaVu Sans Mono',monospace;border:1px solid #444}"
            '</style>' + "".join(cells))
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs/logos.html")
