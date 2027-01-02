# Install

`honed` needs Python 3.11 or newer.

```sh
python -m pip install honed
```

or, for the latest unreleased changes, from a clone of the repository: `python -m pip install -e .`.

| Extra | For |
| --- | --- |
| `docs` | Building this site. |
| `dev` | Tests, `ruff`, and `mypy`. |

Agents run in the harnesses you already use. Install and sign in to the ones you want as
reflector, curator, or merger — `claude`, `codex`, `pi`, or `opencode` — and keep them on your `PATH`. See
[runtime support](../reference/runtimes.md) for what each harness can do.

Check the command line:

```sh
honed --help
```

`hnd` is a shorter name for the same command, and some pages use it.

Then set a project up: [Evolve a project with /evolve](../guides/evolve-skill.md).
