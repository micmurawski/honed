"""The thersi lockup, the dragon mark and its caption in terminal half blocks, for ``honed --help``.

The dragon is sampled from the website's logo (a dragon swept along a figure eight, its mouth
closing on its own tail tip). A ``*`` before a character marks the tail tip. With colour on, the
lockup takes the design's colours: on a dark terminal a green dragon and caption with a yellow
tail tip, on a light one near-black ink with a green tail tip.
The caption is "thersi" in the 5×7 pixel font of the logo studies.
"""

import os

import click

ART = (
    "      ▄▄▄▄▄▄▄            ▄▄█ ▄▄▄",
    "    ▄█████████▄▄    ▄▄███████*▀*█▀█▄",
    "   ████▀▀  ▀▀████▄    ████████▀   ▀▄",
    "  ████        ▀███▄ ▄████▀▀        ▀█",
    " ▄███           ▀█▀ ████▀           █",
    " ████            ▄▄▄▀█▀             █",
    " ████           ████  ▄             █",
    "  ████        ▄█████ ▀██▄          ▄█",
    "  ▀████▄▄  ▄▄█████▀    ▀██▄       ▄█",
    "   ▀████████████▀        ▀███▄▄▄██▀",
    "     ▀▀█████▀▀              ▀▀▀▀",
)

CAPTION = (
    " █    █                         ▀",
    "▀█▀▀  █▄▀▀▄ ▄▀▀▀▄ █▄▀▀▄ ▄▀▀▀▀  ▀█",
    " █  ▄ █   █ █▀▀▀▀ █      ▀▀▀▄   █",
    "  ▀▀  ▀   ▀  ▀▀▀▀ ▀     ▀▀▀▀   ▀▀▀",
)

WIDTH = max(len(line.replace("*", "")) for line in ART)  # the dragon alone
GAP = 3
SIDE_BY_SIDE = WIDTH + GAP + max(len(line) for line in CAPTION)  # the caption beside the dragon
# The design's two palettes, as (truecolor, nearest of the 256 colours), ink then accent.
# Dark terminals get the website's dark spotlight: a green dragon and caption, a yellow tail tip.
# Light ones get the paper page: near-black ink, a green tail tip.
DARK = (((0x7F, 0xD8, 0x8F), 114), ((0xE8, 0xD3, 0x7A), 222))
LIGHT = (((0x18, 0x1D, 0x16), 234), ((0x1F, 0x7A, 0x33), 28))


def _light_background() -> bool:
    """Whether the terminal says its background is light (``COLORFGBG``, set by e.g. iTerm2 and
    rxvt, ends in the background colour; 7 and 15 are white). Unknown counts as dark."""
    bg = os.environ.get("COLORFGBG", "").split(";")[-1]
    return bg in ("7", "15")


def _palette() -> tuple:
    return LIGHT if _light_background() else DARK


def _paint(text: str, color: tuple[tuple[int, int, int], int], bold: bool = False) -> str:
    truecolor = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")
    return click.style(text, fg=color[0] if truecolor else color[1], bold=bold)


def _dragon(line: str, color: bool) -> str:
    parts = line.split("*")
    if not color:
        return "".join(parts)
    ink, accent_color = _palette()
    out = _paint(parts[0], ink) if parts[0] else ""
    for part in parts[1:]:  # each part after a "*" starts with the accent character
        accent, rest = part[:1], part[1:]
        out += _paint(accent, accent_color, bold=True) + (_paint(rest, ink) if rest else "")
    return out


def render(columns: int = 80, color: bool | None = None) -> str:
    """The lockup for a terminal ``columns`` wide: the caption beside the dragon when it fits,
    else below it; "" when even the dragon doesn't fit.

    ``color`` defaults to on unless ``NO_COLOR`` is set. Colour codes are removed again by
    ``click.echo`` when the output isn't a terminal.
    """
    if columns < WIDTH + 2:
        return ""
    if color is None:
        color = not os.environ.get("NO_COLOR")
    caption = [_paint(c, _palette()[0], bold=True) if color else c for c in CAPTION]
    if columns >= SIDE_BY_SIDE + 2:
        top = (len(ART) - len(CAPTION)) // 2
        lines = []
        for i, line in enumerate(ART):
            j = i - top
            pad = " " * (WIDTH - len(line.replace("*", "")) + GAP)
            lines.append(_dragon(line, color) + (pad + caption[j] if 0 <= j < len(CAPTION) else ""))
        return "\n".join(lines)
    indent = " " * ((WIDTH - max(len(c) for c in CAPTION)) // 2)
    return "\n".join([_dragon(line, color) for line in ART] + [""] + [indent + c for c in caption])
