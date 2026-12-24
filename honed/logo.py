"""The thersi lockup, the dragon mark and its caption in terminal half blocks, for ``honed --help``.

The dragon's body is sampled from the website's logo (a dragon swept along a figure eight, its
mouth closing on its own tail tip). The head is redrawn by hand, since at this size sampling
loses it: a horn, an eye notch, and open jaws holding the tail tip. A ``*`` before a character
marks the tail tip, drawn in the accent colour when colour is on. The caption is "thersi" in the
5×7 pixel font of the logo studies.
"""

import os

import click

ART = (
    "      ▄▄▄▄▄▄▄          ▀█▄▄▄▄▄▄▄▄",
    "    ▄█████████▄▄     ▄███████▄▄████▄▄",
    "   ████▀▀  ▀▀████▄  ▀████████▄▄*▀*▀▀▀▀▀▀▄",
    "  ████        ▀███▄ █████▀▀▀▀       ▄▀▀",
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
ACCENT = "green"


def _dragon(line: str, color: bool) -> str:
    parts = line.split("*")
    out = parts[0]
    for part in parts[1:]:  # each part after a "*" starts with the accent character
        accent, rest = part[:1], part[1:]
        out += (click.style(accent, fg=ACCENT, bold=True) if color else accent) + rest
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
    caption = [click.style(c, bold=True) if color else c for c in CAPTION]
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
