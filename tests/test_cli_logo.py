"""``honed --help`` opens with the dragon mark; subcommands and narrow terminals go without it."""

from click.testing import CliRunner

from honed.cli import main
from honed.logo import ART, WIDTH, render


def test_top_level_help_opens_with_the_mark(monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    result = CliRunner().invoke(main, ["--help"], prog_name="honed")
    assert result.exit_code == 0
    assert result.output.startswith(ART[0].replace("*", "") + "\n")
    assert "\nUsage: honed" in result.output
    assert "\x1b[" not in result.output  # no colour codes when the output isn't a terminal


def test_subcommand_help_has_no_mark(monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    result = CliRunner().invoke(main, ["sessions", "--help"], prog_name="honed")
    assert result.output.startswith("Usage: honed sessions")


def test_narrow_terminal_has_no_mark(monkeypatch):
    monkeypatch.setenv("COLUMNS", str(WIDTH))
    result = CliRunner().invoke(main, ["--help"], prog_name="honed")
    assert result.output.startswith("Usage: honed")


def test_tail_tip_is_coloured_unless_no_color(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert "\x1b[32m" in render()
    monkeypatch.setenv("NO_COLOR", "1")
    plain = render()
    assert "\x1b[" not in plain and "*" not in plain
    assert plain.splitlines() == [line.replace("*", "") for line in ART]
