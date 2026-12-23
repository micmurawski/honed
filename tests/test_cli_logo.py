"""``honed --help`` opens with the thersi lockup; subcommands and narrow terminals go without it."""

from click.testing import CliRunner

from honed.cli import main
from honed.logo import ART, CAPTION, SIDE_BY_SIDE, WIDTH, render


def help_text(monkeypatch, columns, *args):
    monkeypatch.setenv("COLUMNS", str(columns))
    result = CliRunner().invoke(main, [*args, "--help"], prog_name="honed")
    assert result.exit_code == 0
    return result.output


def test_top_level_help_opens_with_the_lockup(monkeypatch):
    out = help_text(monkeypatch, 80)
    assert out.startswith(ART[0].replace("*", "") + "\n")
    assert all(line in out for line in CAPTION)
    assert "\nUsage: honed" in out
    assert "\x1b[" not in out  # no colour codes when the output isn't a terminal


def test_caption_sits_beside_the_dragon_when_it_fits():
    lines = render(SIDE_BY_SIDE + 2, color=False).splitlines()
    assert len(lines) == len(ART)
    assert any(line.endswith(CAPTION[1]) for line in lines)
    assert max(len(line) for line in lines) <= SIDE_BY_SIDE


def test_caption_goes_below_the_dragon_on_a_narrower_terminal():
    lines = render(SIDE_BY_SIDE + 1, color=False).splitlines()
    assert len(lines) == len(ART) + 1 + len(CAPTION)
    assert lines[-1].strip() == CAPTION[-1].strip()
    assert max(len(line) for line in lines) <= WIDTH


def test_subcommand_help_has_no_lockup(monkeypatch):
    assert help_text(monkeypatch, 80, "sessions").startswith("Usage: honed sessions")


def test_narrow_terminal_has_no_lockup(monkeypatch):
    assert help_text(monkeypatch, WIDTH).startswith("Usage: honed")
    assert render(WIDTH + 1) == ""


def test_tail_tip_is_coloured_unless_no_color(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert "\x1b[32m" in render()
    monkeypatch.setenv("NO_COLOR", "1")
    plain = render()
    assert "\x1b[" not in plain and "*" not in plain
