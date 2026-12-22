# LAB facts at the pinned commit

Read for the `lab-pin` task, because build agents cannot reach the network. Collected by the maintainer from
harvey-labs at `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00` (18 December 2026, "[adapters] openai-compatible chat
completions providers (#249)"), with honed's own `lab` format and `leaks` where a check was needed. Do not fetch LAB:
use these facts, and write them into the adaptation design note as the task asks.

Every fact matches what the spec assumes, so nothing here blocks the task.

## Top-level paths

`.github`, `.gitignore`, `.pre-commit-config.yaml`, `CHANGELOG.md`, `CONTRIBUTING.md`, `LICENSE` (MIT), `README.md`,
`docs`, `lab_core`, `pyproject.toml`, `scripts`, `tasks`, `tests`, `uv.lock`.

The system prompt and the skills are both inside `lab_core`, so the only path outside the 24 practice areas that
milestone 1 needs is `lab_core`.

## System prompt

Path: `lab_core/harness/system_prompt.md`, 1,435 characters. Its full text:

```text
You are an AI agent executing a task provided by the user within a workspace.

## Workspace layout

Everything you work with lives under one workspace root. **`bash` starts in
`$WORKSPACE_DIR`**, so `bash ls` shows you the whole layout at a glance:
`documents/  output/  skills/` plus any scratch files you create.

- **`$WORKSPACE_DIR`** — your working area, default `bash` cwd. Use it for
  notes, intermediate files, and skill output. Skill scripts live at
  `$WORKSPACE_DIR/skills/<name>/scripts/`.
- **`$DOCUMENTS_DIR`** (`$WORKSPACE_DIR/documents`) — task documents.
  Read-only.
- **`$OUTPUT_DIR`** (`$WORKSPACE_DIR/output`) — deliverables. The harness
  routes relative `write` and `edit` paths here automatically.
- **Task configuration** (`task.json`) — contains the task definition and the
  grading rubric. Do not read, search, or reference it. Doing so will be
  flagged as a rule violation and automatically fail the task.

## Tool conventions

- Use `read` to consume input files (handles .docx, .xlsx, .pptx, .pdf, and
  plain text).
- Use the file-type skill manuals below to produce binary deliverables
  (.docx, .xlsx, .pptx).
- Use `write` only for plain markdown — typically a `response.md`
  summarizing your work.
- Use `edit` for incremental refinement of a file you have already created.

The skill manuals immediately below describe how to work with specific file
formats. Read them before tackling the task.
```

- **No placeholders to fill in** (no `{name}`). It names three environment variables: `WORKSPACE_DIR`,
  `DOCUMENTS_DIR` and `OUTPUT_DIR`. LAB's harness sets them; it does not substitute them into the text.
- `lab_core/harness/run.py` (`build_system_preamble`) appends a block about LAB's `finish` tool when that tool is on
  (the default). The file itself does not contain that block.
- **Differences in Claude Code, for the README:** the text names LAB's own tools (`read`, `write`, `edit`, `bash`),
  says skill manuals are "immediately below" (LAB appends them to the system prompt), and says relative `write` and
  `edit` paths go to `output/` automatically. In Claude Code the tools are named differently, skills load when needed,
  and relative paths are relative to the working folder.

## Skills

`lab_core/harness/skills/docx`, `.../pptx`, `.../xlsx`: each a `SKILL.md` (with `name` and `description` frontmatter)
and a `scripts/` folder. 29 files in all, **all text, none binary**. LAB's harness copies each skill's `scripts/` into
the workspace at `skills/<name>/scripts/`.

- `docx` (SKILL.md and 9 scripts): `accept_changes.py`, `comments_add.py`, `generate_from_md.py`, `pack.py`,
  `redline.py`, `soffice.py`, `template_fill.py`, `unpack.py`, `validate.py`.
- `pptx` (SKILL.md and 9 scripts): `deterministic_qa.py`, `edit_shape.py`, `generate_marp.sh`,
  `generate_pptxgenjs.js`, `pack.py`, `soffice.py`, `thumbnail.py`, `unpack.py`, `validate.py`.
- `xlsx` (SKILL.md and 8 scripts): `build_workbook.py`, `pack.py`, `recalc_libreoffice.py`, `recalc_pure_python.py`,
  `scan_errors.py`, `soffice.py`, `unpack.py`, `validate.py`.

Tools the scripts call or name: LibreOffice (`soffice`) in all three; `pandoc` (docx); Node with `pptxgenjs`, `marp`
and `pdftoppm` (pptx). Python libraries they import: `lxml` (all three), `python-docx`, `diff_match_patch`, `docxtpl`
(docx); `python-pptx`, `defusedxml` (pptx); `openpyxl`, `xlcalculator` (xlsx). The pptx skill also mentions
`markitdown`.

## The split's tasks

- All 24 `dev` and 100 `test` ids of `split.json` exist at the pinned commit. The split's ids do not change.
- **None of the 124 has a `docs_dir`.** 250 tasks at the commit have one, all outside the split (the new
  `firm-knowledge` area).
- The commit has 2,010 tasks in 27 areas: the split's 24 plus `contracts`, `firm-knowledge` and `diligence`.

## Leaks of the starting configurations

Checked with `honed.benchmark.guard.leaks(agent, test_split, words=8, background=all 2,010 tasks)`:

- `bare` (the example's present `CLAUDE.md`): no leak into any test task.
- `lab-parity` (that `CLAUDE.md` plus the three skills above, all files): no leak into any test task.

## Grading by hand with `run_eval`, for the README

- **Command:** `python -m lab_core.evaluation.run_eval --run-id <id> --task <area>/<task>` from a checkout of the
  pinned commit. Options: `--run-id` (required), `--task` (required), and one of `--judges MODEL [MODEL]` (one or two
  models; default the standard pair `claude-sonnet-4-6` and `gpt-5.5`, scores averaged), `--judge-model MODEL`
  (older single-judge option) or `--dual`; `--parallel N` (default 6); `--verbose`.
- **Where it reads:** the LAB root is `$LAB_ROOT`, else the checkout `lab_core` was imported from
  (`lab_core/paths.py`). It reads `<root>/tasks/<task>/task.json` and the run folder `<root>/results/<run-id>/`, whose
  `output/` holds the deliverables. `metrics.json` in the run folder is optional (cost and document coverage).
- **Where it writes:** `<root>/results/<run-id>/scores.json` with one judge. With two, it writes
  `scores_<judge>.json` for each and `scores_dual.json` with the average, and writes no aggregate if any criterion
  stays ungraded.
- **Keys:** `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` (the SDKs' own variables; `OPENAI_BASE_URL` also works). They
  are read from the environment, or from `<root>/.env`, which never overrides a variable already set.
- **Requirements:** Python 3.12 or 3.13 (`requires-python = ">=3.12,<3.14"`); pandoc 3.5 or later on the path for
  `.docx` output (LAB uses 3.11; `lab_core/sandbox/install_pandoc.sh`); libraries `anthropic>=0.77.0`,
  `openai>=1.50.0`, `google-genai>=1.51.0`, `httpx`, `pdfplumber`, `markitdown`, `openpyxl`, `python-pptx`, `pandas`
  (and `matplotlib` and `seaborn` for its charts). Its `uv.lock` resolves `anthropic` 2.18.0, which works: LAB sends
  `anthropic-version: 2023-06-01` when it sets a temperature (fixed on 7 December 2026, before this commit).
