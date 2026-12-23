"""The dragon mark, drawn in terminal half blocks, for the top of ``honed --help``.

The art is sampled from the website's logo (a dragon swept along a figure eight, its mouth
closing on its own tail tip). A ``*`` before a character marks the tail tip, drawn in the
accent colour when colour is on.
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

WIDTH = max(len(line.replace("*", "")) for line in ART)
ACCENT = "green"


def render(color: bool | None = None) -> str:
    """The mark as text. ``color`` defaults to on unless ``NO_COLOR`` is set.

    Colour codes are removed again by ``click.echo`` when the output isn't a terminal.
    """
    if color is None:
        color = not os.environ.get("NO_COLOR")
    lines = []
    for line in ART:
        parts = line.split("*")
        out = parts[0]
        for part in parts[1:]:  # each part after a "*" starts with the accent character
            accent, rest = part[:1], part[1:]
            out += (click.style(accent, fg=ACCENT, bold=True) if color else accent) + rest
        lines.append(out)
    return "\n".join(lines)
