"""The legal example's image and how its README says to build it, read as text: no test builds an image."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "legal-bench"


def dockerfile() -> str:
    """The Dockerfile's instructions, one per line, without its comments."""
    text = re.sub(r"^\s*#.*\n", "", (EXAMPLE / "Dockerfile").read_text(), flags=re.MULTILINE)
    return re.sub(r"\\\n\s*", " ", text)


def test_the_image_installs_the_honed_of_this_checkout_unless_told_otherwise():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert re.findall(r"^ARG HONED=(\S+)$", dockerfile(), re.MULTILINE) == [f"honed=={version}"]
    assert re.search(r'^RUN .*pip3? install .*"\$HONED"', dockerfile(), re.MULTILINE)


def test_claude_code_and_pandoc_are_pinned_releases():
    text = dockerfile()
    pins = re.findall(r"@anthropic-ai/claude-code(\S*)", text)
    assert len(pins) == 1 and re.fullmatch(r"@\d+\.\d+\.\d+", pins[0])
    pandoc = re.search(r"^ARG PANDOC=(\d+)\.(\d+)\S*$", text, re.MULTILINE)
    assert pandoc and tuple(map(int, pandoc.groups())) >= (3, 5)
    assert "github.com/jgm/pandoc/releases/download/$PANDOC/" in text
    assert not re.search(r"apt-get install[^&]*\spandoc\s", text)  # The distribution's package is older.


def test_the_image_has_the_tools_the_skills_scripts_call():
    text = dockerfile()
    tools = ["libreoffice-writer", "libreoffice-calc", "libreoffice-impress", "poppler-utils", "pptxgenjs",
             "@marp-team/marp-cli", "lxml", "python-docx", "diff-match-patch", "docxtpl", "python-pptx", "defusedxml",
             "markitdown", "openpyxl", "xlcalculator"]
    assert [tool for tool in tools if tool not in text] == []


def test_the_readme_says_how_to_build_the_image():
    build = (EXAMPLE / "README.md").read_text().split("## Build the image\n")[1].split("\n## ")[0]
    assert "\ndocker build -t honed-legal examples/legal-bench\n" in build
    assert re.search(r"--build-arg HONED=git\+https://github\.com/micmurawski/honed@\S+", build)
    assert re.search(r"--build-arg HONED=\./honed-\S+\.whl", build)
    assert "compares version numbers only" in " ".join(build.split())
