"""Loading a recipe: a whole script, or one that names its ``BASE`` and holds only what differs.

    BASE = "benchmark"          # honed's own recipe; or the path of another script, from this one's folder
    REFLECT_ON = 3

    def choose_runs(evolution, runs): ...

The base is loaded anew, and the script runs inside it: a name it defines replaces the base's, and it uses the base's
other names (``WITH_SKILL``, ``REFLECT_ON``, …) as its own code would. What would silently change nothing is refused: a
public name the base lacks, and a step of its graph, which is linked when the base is loaded.
"""

from __future__ import annotations

import ast
import difflib
import hashlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

BASES = {"benchmark": Path(__file__).parent / "recipes" / "benchmark.py"}
EXTRA = ("BASE", "loop", "SCALES")  # What honed reads off a recipe that may not define it.
SOURCES = "__recipe_sources__"  # On a loaded recipe: (file name, hash), its own first, then its bases'.


def load_recipe(path: Path) -> ModuleType:
    """The recipe at ``path``, imported anew with its base; it must have a ``propose(evolution)``."""
    module = load_script(path)
    if not callable(getattr(module, "propose", None)):
        raise TypeError(f"the recipe {path} must define propose(evolution)")
    return module


def load_script(path: Path, *, _file: Path | None = None, _within: tuple[Path, ...] = ()) -> ModuleType:
    """The Python file at ``path``, imported anew, inside its ``BASE`` if it names one."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"no recipe at {path}; reinstall the evolve skill")
    if path.resolve() in _within:
        raise ValueError(f"{path} is its own BASE")
    source = path.read_text(encoding="utf-8")
    base = base_of(path)
    if base is None:
        module = _imported(path, _file or path)
        setattr(module, SOURCES, [(path.name, _hash(source))])
        return module
    packaged = base in BASES
    below = BASES[base] if packaged else path.parent / base
    if not below.is_file():
        raise ValueError(f"{path}: BASE is {base!r}, which is neither {' nor '.join(map(repr, BASES))} nor a file "
                         f"({below})")
    # honed's own recipe looks for prompts/ beside the script that builds on it.
    module = load_script(below, _file=_file or path if packaged else None, _within=(*_within, path.resolve()))
    _check(path, defined_names(path), module)
    module.__file__ = str(_file or path)
    exec(compile(source, str(path), "exec"), module.__dict__)  # noqa: S102 -- a recipe is code the user runs
    getattr(module, SOURCES).insert(0, (path.name, _hash(source)))
    return module


def base_of(path: Path) -> str | None:
    """The ``BASE`` the script at ``path`` names, read without running it."""
    for statement in ast.parse(path.read_text(encoding="utf-8"), str(path)).body:
        if isinstance(statement, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "BASE"
                                                     for target in statement.targets):
            if isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
                return statement.value.value
            raise ValueError(f"{path}: BASE must be a plain string")
    return None


def defined_names(path: Path) -> set[str]:
    """The names the script at ``path`` defines at its top level itself; what it only imports is left out."""
    found: set[str] = set()

    class Names(ast.NodeVisitor):
        def visit_FunctionDef(self, node: Any) -> None:
            found.add(node.name)  # Not its body: those names are its own.

        visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

        def visit_Name(self, node: ast.Name) -> None:
            if isinstance(node.ctx, ast.Store):
                found.add(node.id)

        def _inner(self, node: ast.AST) -> None:
            """A scope of its own."""

        visit_Lambda = visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _inner

    Names().visit(ast.parse(path.read_text(encoding="utf-8"), str(path)))
    return found


def sources(recipe: object) -> list[dict[str, str]]:
    """Which files made ``recipe``, by name and hash: what a round records. Empty for one given as a function."""
    return [{"file": name, "sha256": digest} for name, digest in getattr(recipe, SOURCES, [])]


def _check(path: Path, names: set[str], base: ModuleType) -> None:
    from honed.flow import BaseNode

    public = [name for name in vars(base) if not name.startswith("_")]
    for name in sorted(names - set(EXTRA)):
        if name.startswith("_"):
            if name in vars(base):
                raise ValueError(f"{path}: {name} is a helper of its BASE; give yours another name")
        elif name not in public:
            near = difflib.get_close_matches(name, public, 1)
            raise ValueError(f"{path}: its BASE has no {name}, so defining it would change nothing"
                             + (f". Did you mean {near[0]}?" if near else "")
                             + f" (A helper of your own starts with an underscore: _{name})")
        elif isinstance(vars(base)[name], BaseNode):
            raise ValueError(f"{path}: {name} is a step of its BASE's graph, which is linked already; to change a "
                             "step, copy the whole recipe")


def _imported(path: Path, file: Path) -> ModuleType:
    name = f"honed_recipe_{abs(hash((str(path.resolve()), str(file.resolve()))))}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None  # A Python file.
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(file)
    sys.modules[name] = module
    writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # No __pycache__ in the installed skill.
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = writes
    return module


def _hash(source: str) -> str:
    return hashlib.sha256(source.encode()).hexdigest()
