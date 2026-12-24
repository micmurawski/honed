"""The documentation, read as text: what it must not say."""

import re
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"

# `anthropic<2`, `anthropic below 2`, and `anthropic` with "below 2.0" after it, also over a line's end.
BELOW_2 = re.compile(r"anthropic[`\"']*\s*(?:<|below)\s*2(?![\d]|\.[1-9])", re.IGNORECASE)


def test_no_document_says_that_labs_grader_needs_anthropic_below_2():
    """The pinned commit of LAB supports `anthropic` 2."""
    for claim in ("anthropic<2", "anthropic below 2", "with `anthropic` below 2.0. v1.4.0", "`anthropic`\n  below 2"):
        assert BELOW_2.search(claim)
    files = [path for path in DOCS.rglob("*") if path.is_file()]
    assert files
    assert [str(path.relative_to(DOCS)) for path in files
            if BELOW_2.search(path.read_text(encoding="utf-8", errors="ignore"))] == []
