---
name: add-command
description: Add a command to shelf's command line. Use when asked for a new shelf command or option.
---

# Add a command

1. Write the logic as a pure function in `shelf/store.py`, with a test in `tests/test_store.py`.
2. Add a function to `shelf/cli.py` that parses its arguments and calls it; its docstring is its usage line.
3. Register it in `COMMANDS` in `shelf/cli.py`.
4. Try it: `python3 -m shelf.cli <command> ...` in a temporary folder, so the real `shelf.json` is untouched.
