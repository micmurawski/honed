"""Reusable pictures. Each returns a Figure: one SVG that is written as an HTML page or as a PNG.

``strings`` draws one line per session across a few columns; a line drops where the session left the main road.
``shares`` draws one row per step, with straight bars for the share of sessions that took it.
``outlook`` draws one line per session over its steps; height is how good things look.
"""


# ruff: noqa: E501  (lines of SVG, HTML and CSS)

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Any

LIGHT = {
    "p": "#257de0",
    "f": "#f47230",
    "u": "#8a9099",
    "ink": "#14161a",
    "soft": "#5a5f68",
    "box": "#eef0f3",
    "bg": "#ffffff",
    "rule": "#dfe1e5",
}
DARK = {
    "p": "#338ced",
    "f": "#e76624",
    "u": "#8a9099",
    "ink": "#f0f0ee",
    "soft": "#a9adb4",
    "box": "#262a30",
    "bg": "#15171a",
    "rule": "#34383e",
}
WORD = {True: "passed", False: "failed", None: "no outcome"}
KEY = {True: "p", False: "f", None: "u"}
FONT = "Helvetica, Arial, sans-serif"


def _css(c: dict[str, str]) -> str:
    lines = " ".join(f".{k}{{stroke:{c[k]}}}" for k in "pfu")
    return f"body{{background:{c['bg']};color:{c['ink']}}} {lines} .ink{{fill:{c['ink']}}} .soft{{fill:{c['soft']}}} .box{{fill:{c['box']}}} .bg{{fill:{c['bg']}}} .rule{{stroke:{c['rule']}}} td,th{{border-color:{c['rule']}}} .lede,summary,th{{color:{c['soft']}}}"


@dataclass
class Figure:
    title: str
    subtitle: str
    body: str  # SVG elements, drawn from y = 0
    width: int
    height: int
    table: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def svg(self) -> str:
        """A complete picture on its own: title, drawing and notes."""
        lines = _wrap(self.title, 58)[:3]
        sub = _wrap(self.subtitle, 125)
        top = 32 + 32 * len(lines) + 20 * len(sub) + 14
        notes = [w for n in self.notes for w in _wrap(n, 150)]
        height = top + self.height + 18 * len(notes) + 16
        head = "".join(_text(24, 42 + 32 * i, t, "ink", 26, bold=True) for i, t in enumerate(lines))
        head += "".join(_text(24, 38 + 32 * len(lines) + 20 * i, t, "soft", 15) for i, t in enumerate(sub))
        foot = "".join(_text(24, top + self.height + 14 + 18 * i, t, "soft", 13) for i, t in enumerate(notes))
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width}" height="{height}" viewBox="0 0 {self.width} {height}">'
            f'<rect class="bg" width="100%" height="100%" fill="{LIGHT["bg"]}"/>{head}<g transform="translate(0 {top})">{self.body}</g>{foot}</svg>'
        )

    def html(self, path: str | Path | None = None) -> str:
        """A self-contained page: light and dark, names on hover, and the numbers as a table."""
        table = ""
        if self.table:
            keys = list(self.table[0])
            cells = lambda row: "".join(f"<td>{escape(str(row.get(k, '')))}</td>" for k in keys)
            table = (
                "<details><summary>Show the numbers</summary><div class=scroll><table><thead><tr>"
                + "".join(f"<th>{escape(k.replace('_', ' '))}</th>" for k in keys)
                + "</tr></thead><tbody>"
                + "".join(f"<tr>{cells(r)}</tr>" for r in self.table)
                + "</tbody></table></div></details>"
            )
        page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(self.title)}</title><style>
:root{{color-scheme:light dark}}body{{margin:0;padding:36px 24px 60px;font:16px/1.5 {FONT}}}
h1{{font-size:32px;line-height:1.15;letter-spacing:-.01em;max-width:24em;margin:0 0 8px;text-wrap:balance}}p{{max-width:44em;margin:0 0 12px}}
.scroll{{overflow-x:auto;margin:20px -24px;padding:0 24px}}svg{{display:block}}.run{{cursor:default}}svg:has(.run:hover) .run{{opacity:.14}}svg .run:hover{{opacity:1}}
summary{{cursor:pointer;padding:10px 0}}table{{border-collapse:collapse;font-size:14px}}td,th{{text-align:left;vertical-align:top;border-bottom:1px solid;padding:7px 18px 7px 0;font-variant-numeric:tabular-nums}}
{_css(LIGHT)} @media(prefers-color-scheme:dark){{{_css(DARK)}}}
</style></head><body><h1>{escape(self.title)}</h1><p class="lede">{escape(self.subtitle)}</p>
<div class="scroll" tabindex="0"><svg width="{self.width}" height="{self.height}" viewBox="0 0 {self.width} {self.height}" role="img" aria-label="{escape(self.title, quote=True)}">{self.body}</svg></div>
{"".join(f'<p class="lede">{escape(n)}</p>' for n in self.notes)}{table}</body></html>"""
        if path:
            Path(path).write_text(page, encoding="utf-8")
        return page

    def png(self, path: str | Path, scale: int = 2) -> None:
        try:
            import resvg_py
        except ImportError as e:
            raise ImportError("PNG files need: pip install 'honed[representations]'") from e
        data = resvg_py.svg_to_bytes(svg_string=self.svg(), zoom=scale)
        Path(path).write_bytes(bytes(data))


def _wrap(text: str, width: int) -> list[str]:
    out: list[str] = []
    for word in str(text).split():
        while len(word) > width:  # a long command or path
            out.append(word[: width - 1] + "…")
            word = ""
        if not word:
            continue
        if out and len(out[-1]) + len(word) < width and not out[-1].endswith("…"):
            out[-1] += " " + word
        else:
            out.append(word)
    return out


def _text(x: float, y: float, text: str, tone: str, size: int, bold: bool = False, anchor: str = "start") -> str:
    weight = ' font-weight="700"' if bold else ""
    return f'<text class="{tone}" x="{x:.0f}" y="{y:.0f}" fill="{LIGHT[tone]}" font-family="{FONT}" font-size="{size}"{weight} text-anchor="{anchor}">{escape(text)}</text>'


def _line(path: str, outcome: bool | None, width: float, name: str) -> str:
    k = KEY[outcome]
    return f'<g class="run"><title>{escape(name)}</title><path class="{k}" d="{path}" fill="none" stroke="{LIGHT[k]}" stroke-width="{width}"/><path d="{path}" fill="none" stroke="#000" stroke-opacity="0" stroke-width="8"/></g>'


def strings(
    title: str,
    subtitle: str,
    columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    notes: Iterable[str] = (),
    off_word: str = "left the road",
    width: int = 1240,
) -> Figure:
    """columns: [{label, sub}]. rows: [{name, outcome, on: [True, False or None per column]}].

    A session runs straight while ``on`` is True, drops at a column where it is False, and passes through on None.
    """
    n = len(columns)
    if not n or not rows:
        raise ValueError("strings needs at least one column and one session")
    rank = {True: 0, False: 1, None: 2}
    rows = sorted(
        rows, key=lambda r: (rank[r["outcome"]], sum(v is False for v in r["on"]), [v is False for v in r["on"]])
    )
    gap = max(3.5, min(8, 420 / len(rows)))
    labels = [_wrap(c["label"], max(16, int((width - 190) / n / 7.4)))[:4] for c in columns]
    top = 17 * max(map(len, labels)) + 40
    lane: dict[str, float] = {}
    groups: list[list[Any]] = []
    y: float = top
    last: Any = "start"
    for r in rows:
        if r["outcome"] != last and last != "start":
            y += 14
        if r["outcome"] != last:
            groups.append([r["outcome"], y, 0])
        last = r["outcome"]
        groups[-1][2] += 1
        lane[r["name"]] = y
        y += gap
    bottom = y
    low = bottom + 34
    left, right = 118, width - 30
    step = (right - left) / n
    x = [left + step * (i + 0.5) for i in range(n)]
    half = min(step * 0.2, 46)
    off = [[r["name"] for r in rows if r["on"][i] is False] for i in range(n)]
    body = ""
    for i, c in enumerate(columns):
        body += f'<rect class="box" x="{x[i] - half:.0f}" y="{top - 8}" width="{2 * half:.0f}" height="{bottom - top + 10:.0f}" rx="8" fill="{LIGHT["box"]}"/>'
        for j, t in enumerate(labels[i]):
            body += _text(x[i], top - 34 - 17 * (len(labels[i]) - 1 - j), t, "ink", 13, True, "middle")
        body += _text(x[i], top - 15, c.get("sub", ""), "soft", 13, anchor="middle")
        if off[i]:
            tall = len(off[i]) * gap
            body += f'<rect class="box" x="{x[i] - half:.0f}" y="{low - 7:.0f}" width="{2 * half:.0f}" height="{tall + 10:.0f}" rx="8" fill="{LIGHT["box"]}"/>'
            body += _text(x[i], low + tall + 20, f"{len(off[i])} {off_word}", "soft", 13, anchor="middle")
    for r in rows:
        here = lane[r["name"]]
        px, py, d = float(left - 8), here, f"M{left - 8} {here:.1f}"
        for i in range(n):
            y = low + off[i].index(r["name"]) * gap if r["on"][i] is False else here
            back = r["on"][i] is False and (i == n - 1 or r["on"][i + 1] is not False)
            for tx, ty in ((x[i] - half, y), (x[i] + half, y)) + (((x[i] + step / 2, here),) if back else ()):
                m = (px + tx) / 2
                d += f"H{tx:.1f}" if ty == py else f"C{m:.1f} {py:.1f} {m:.1f} {ty:.1f} {tx:.1f} {ty:.1f}"
                px, py = tx, ty
        d += f"H{right}"
        body += _line(d, r["outcome"], min(2.5, gap * 0.5), f"{r['name']} ({WORD[r['outcome']]})")
    for outcome, gy, count in groups:
        body += _text(
            24, gy + 5, f"{count} {WORD[outcome]}" if outcome is not None else f"{count} sessions", "ink", 13, True
        )
    height = int(low + max(len(o) for o in off) * gap + 40)
    table = [
        {
            "session": r["name"],
            "outcome": WORD[r["outcome"]],
            **{
                f"{i + 1}. {c['label']}": {True: "yes", False: "no", None: "does not apply"}[r["on"][i]]
                for i, c in enumerate(columns)
            },
        }
        for r in rows
    ]
    return Figure(title, subtitle, body, width, height, table, list(notes))


def shares(
    title: str, subtitle: str, rows: list[dict[str, Any]], notes: Iterable[str] = (), width: int = 1240
) -> Figure:
    """rows: [{label, note, bars: [(outcome, how many did, out of)]}], drawn in the given order."""
    left, right, y, body = 24, width - 150, 34, ""
    mid = 560
    kinds = list(dict.fromkeys(o for r in rows for o, _, _ in r["bars"]))
    for i, o in enumerate(kinds):
        total = next(n for r in rows for k, _, n in r["bars"] if k == o)
        body += (
            f'<path class="{KEY[o]}" d="M{mid + 210 * i} 10h22" stroke="{LIGHT[KEY[o]]}" stroke-width="8"/>'
            + _text(
                mid + 210 * i + 32, 15, f"{total} {WORD[o]}" if o is not None else f"{total} sessions", "ink", 14, True
            )
        )
    for r in rows:
        lines = _wrap(r["label"], 68)[:2]
        tall = max(20 * len(lines) + (18 if r.get("note") else 0), 20 * len(r["bars"]))
        body += f'<path class="rule" d="M{left} {y}H{width - 24}" stroke="{LIGHT["rule"]}"/><g><title>{escape(r["label"])}</title>'
        for i, t in enumerate(lines):
            body += _text(left, y + 24 + 20 * i, t, "ink", 14)
        if r.get("note"):
            body += _text(left, y + 24 + 20 * len(lines), r["note"], "soft", 13, True)
        for i, (o, k, n) in enumerate(r["bars"]):
            by = y + 19 + 20 * i
            body += f'<path class="rule" d="M{mid} {by}H{right}" stroke="{LIGHT["rule"]}"/>'
            if k:
                body += f'<path class="{KEY[o]}" d="M{mid} {by}H{mid + (right - mid) * k / n:.0f}" stroke="{LIGHT[KEY[o]]}" stroke-width="8"/>'
            body += _text(right + 12, by + 5, f"{k} of {n}", "soft", 13)
        body += "</g>"
        y += tall + 20
    table = [
        {"step": r["label"], **{WORD[o]: f"{k} of {n}" for o, k, n in r["bars"]}, "note": r.get("note", "")}
        for r in rows
    ]
    return Figure(title, subtitle, body, width, y + 6, table, list(notes))


def outlook(
    title: str,
    subtitle: str,
    curves: list[dict[str, Any]],
    accuracy: list[float],
    notes: Iterable[str] = (),
    width: int = 1240,
) -> Figure:
    """curves: [{name, outcome, values: 0..1 per step}]. accuracy: AUROC per step, drawn as its own panel below."""
    left, right, top, tall, low, small = 74, width - 120, 24, 330, 424, 110
    steps = max(len(accuracy), 2)
    x = lambda t: left + (right - left) * t / (steps - 1)
    yy = lambda v: top + tall * (1 - v)
    body = "".join(
        f'<path class="rule" d="M{left} {yy(v):.0f}H{right}" stroke="{LIGHT["rule"]}"/>'
        + _text(left - 10, yy(v) + 5, f"{v:.0%}", "soft", 13, anchor="end")
        for v in (0, 0.5, 1)
    )
    ends: dict[bool, list[float]] = {True: [], False: []}
    for c in sorted(curves, key=lambda c: c["outcome"] is False):
        v = c["values"][:steps]
        d = "M" + "L".join(f"{x(t):.1f} {yy(a):.1f}" for t, a in enumerate(v))
        body += _line(d if len(v) > 1 else d + "h4", c["outcome"], 1.6, f"{c['name']} ({WORD[c['outcome']]})")
        if c["outcome"] is not None:
            ends[c["outcome"]].append(yy(v[-1]))
    mark = {o: sum(e) / len(e) for o, e in ends.items() if e}
    if len(mark) == 2 and abs(mark[True] - mark[False]) < 20:
        mid = (mark[True] + mark[False]) / 2
        up = mark[True] <= mark[False]
        mark = {True: mid - 10 if up else mid + 10, False: mid + 10 if up else mid - 10}
    for o, y in mark.items():
        body += (
            f'<path class="{KEY[o]}" d="M{right + 12} {y:.0f}h16" stroke="{LIGHT[KEY[o]]}" stroke-width="3"/>'
            + _text(right + 34, y + 5, WORD[o], "ink", 14, True)
        )
    ay: Callable[[float], float] = lambda v: low + small * (1 - max(0, min(1, (v - 0.4) / 0.6)))
    body += _text(left, low - 14, "How well this step's scores rank passes above failures", "ink", 14, True)
    for v, name in ((0.5, "0.5 guess"), (1.0, "1.0")):
        body += f'<path class="rule" d="M{left} {ay(v):.0f}H{right}" stroke="{LIGHT["rule"]}"/>' + _text(
            left - 8, ay(v) + 5, name, "soft", 12, anchor="end"
        )
    d = "M" + "L".join(f"{x(t):.1f} {ay(a):.1f}" for t, a in enumerate(accuracy))
    body += f'<path class="u" d="{d}" fill="none" stroke="{LIGHT["u"]}" stroke-width="2.5"/>'
    every = max(1, round((steps - 1) / 8))
    for t in range(0, steps, every):
        body += _text(x(t), low + small + 24, str(t + 1), "soft", 13, anchor="middle")
    body += _text((left + right) / 2, low + small + 46, "step", "soft", 13, anchor="middle")
    table = [
        {
            "step": t + 1,
            "ranking_auroc": round(a, 3),
            "sessions_still_running": sum(len(c["values"]) > t for c in curves),
        }
        for t, a in enumerate(accuracy)
    ]
    return Figure(title, subtitle, body, width, low + small + 62, table, list(notes))
