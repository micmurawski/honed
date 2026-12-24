"""Where honed runs a harness: on this machine, or in a throwaway container.

    reflector = Reflector("claude", sandbox=Docker("honed-agent", env_file="~/.config/honed/claude.env"))

Reflectors, curators and mergers already run with their harness's read-only or edit-only tools. A sandbox adds a wall
around the whole process: in a ``Docker`` container a harness sees its workspace (read-only unless it edits), a home
directory of its own, and the few files honed hands it, and nothing else of this machine. Paths are the same inside
and outside (the home too), so prompts, configurations and session files need no rewriting; only tool URLs
change host, to reach honed's tool server from inside.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import uuid
from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

UNKNOWN = "unknown"  # Stands for a fact about a run that applies, but that honed cannot tell.


class SandboxError(RuntimeError):
    """The sandbox cannot be used as configured."""


@dataclass(frozen=True)
class Room:
    """What one harness process may see.

    ``workspace`` is mounted writable only with ``writable``. ``cwd`` is where the process starts: the workspace, or a
    folder in ``read_only`` (Claude continues a handed-off session in the folder it was recorded in). ``home`` becomes
    the process's home directory, where the harness keeps its sessions; ``None`` leaves it as it is.
    """

    workspace: Path
    writable: bool = False
    cwd: Path | None = None
    home: Path | None = None
    read_only: tuple[Path, ...] = ()


class Sandbox(ABC):
    """Wraps a harness command so that it runs isolated."""

    @property
    def isolated(self) -> bool:
        return True

    @property
    def tool_host(self) -> str:
        """The host name under which a process inside reaches honed's tool server on this machine."""
        return "127.0.0.1"

    def describe(self) -> str:
        """A short name for where things ran, as recorded with a verification (e.g. ``docker:honed-agent``)."""
        return type(self).__name__.lower()

    def image_id(self) -> str | None:
        """Which image things run in: ``None`` without one, ``"unknown"`` when it cannot be told."""
        return UNKNOWN

    def check(self) -> None:
        """Raise ``SandboxError`` if the sandbox cannot work, before anything runs in it."""

    def prepare_home(self, home: Path) -> None:
        """Fill a new home directory (credentials, harness settings) before its first run."""

    def client_env(self) -> Mapping[str, str]:
        """Variables the wrapping command runs with: values ``wrap`` names but keeps off the command line, where any
        user of this machine could read them."""
        return {}

    @abstractmethod
    def wrap(self, command: Sequence[str], room: Room, *, env: Mapping[str, str], name: str) -> list[str]:
        """The command that runs ``command`` in ``room`` with the variables ``env``, under ``name``."""

    def stop(self, name: str) -> None:
        """End whatever still runs under ``name`` after its command was killed (a container outlives its client)."""


@dataclass(frozen=True)
class Host(Sandbox):
    """No isolation: the harness runs on this machine, as before sandboxes existed."""

    @property
    def isolated(self) -> bool:
        return False

    def image_id(self) -> str | None:
        return None

    def wrap(self, command: Sequence[str], room: Room, *, env: Mapping[str, str], name: str) -> list[str]:
        return list(command)


def _mount(source: Path, target: Path | str | None = None, *, read_only: bool) -> str:
    target = target or source
    if any(char in f"{source}{target}" for char in ',"'):
        raise SandboxError(f"Docker cannot mount a path that contains a comma or a quote: {source}")
    return f"--mount=type=bind,src={source},dst={target}" + (",readonly" if read_only else "")


_CHECKED: set[str] = set()  # Images found usable in this process.


@dataclass(frozen=True)
class Docker(Sandbox):
    """One container per harness turn, removed when the turn ends.

    image      must exist locally and contain the harness (``claude``, ``codex``, ``pi`` or ``opencode``)
    env_file   the harness's credentials, in ``docker --env-file`` format (e.g. ``CLAUDE_CODE_OAUTH_TOKEN=…``)
    home       a folder copied into each new home: harness settings, or credential files such as ``.codex/auth.json``
    read_only  more host paths to show the harness, read-only
    network    ``bridge`` (default), ``none``, ``host`` or a network you made. The harness needs its API; honed's tool
               server is reached at ``host.docker.internal``, or at 127.0.0.1 with ``host`` (use that on Linux, where
               a server on this machine's loopback is not reachable from a bridge network)
    """

    image: str
    env_file: str | Path | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    home: str | Path | None = None
    read_only: Sequence[str | Path] = ()
    network: str = "bridge"
    memory: str | None = "4g"
    cpus: float | None = None
    extra_args: Sequence[str] = ()

    @property
    def tool_host(self) -> str:
        return "127.0.0.1" if self.network == "host" else "host.docker.internal"

    def describe(self) -> str:
        return f"docker:{self.image}" + ("" if self.network == "bridge" else f" network={self.network}")

    def image_id(self) -> str | None:
        """The local image's ID: an image built on this machine has no registry digest."""
        try:
            result = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", self.image],
                                    capture_output=True, text=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return UNKNOWN
        return (result.stdout.strip() if result.returncode == 0 else "") or UNKNOWN

    def check(self) -> None:
        for path in (self.env_file, self.home, *self.read_only):
            if path is not None and not Path(path).expanduser().exists():
                raise SandboxError(f"Docker: {path} does not exist")
        if self.image in _CHECKED:
            return
        if shutil.which("docker") is None:
            raise SandboxError("Docker: the docker command is not on PATH")
        # Start it: `docker image inspect` can miss images that `docker run` finds. 125 means Docker itself failed.
        try:
            result = subprocess.run(
                ["docker", "run", "--rm", "--pull=never", "--network=none", "--entrypoint=true", self.image],
                capture_output=True, text=True, timeout=120, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SandboxError("Docker is not responding") from exc
        if result.returncode:
            raise SandboxError(f"Docker: cannot use image {self.image!r}: {result.stderr.strip()[-300:]}")
        _CHECKED.add(self.image)

    def prepare_home(self, home: Path) -> None:
        if self.home is not None:
            shutil.copytree(Path(self.home).expanduser(), home, dirs_exist_ok=True)

    def wrap(self, command: Sequence[str], room: Room, *, env: Mapping[str, str], name: str) -> list[str]:
        args = ["docker", "run", "--rm", "--init", "--interactive", "--pull=never", f"--name={name}"]
        args += ["--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=1024"]
        args += [f"--network={self.network}", f"--user={os.getuid()}:{os.getgid()}"]
        if self.network not in {"host", "none"}:
            args.append("--add-host=host.docker.internal:host-gateway")  # Docker Desktop has it; Linux needs it.
        if self.memory:
            args.append(f"--memory={self.memory}")
        if self.cpus:
            args.append(f"--cpus={self.cpus}")
        workspace = room.workspace.resolve()
        args.append(_mount(workspace, read_only=not room.writable))
        if room.writable and (workspace / ".git").exists():  # honed commits there afterwards, on this machine.
            args.append(_mount(workspace / ".git", read_only=True))
        if room.home is not None:
            args.append(_mount(room.home.resolve(), read_only=False))
        shown = {workspace, *([room.home.resolve()] if room.home is not None else [])}
        for path in (*room.read_only, *(Path(p).expanduser() for p in self.read_only)):
            if (path := path.resolve()) not in shown and not any(path.is_relative_to(s) for s in shown):
                shown.add(path)
                args.append(_mount(path, read_only=True))
        home = {"HOME": str(room.home.resolve())} if room.home is not None else {}
        variables = {**home, "TERM": "dumb", **self.env, **env}
        # The values of ``env=`` (credentials) come from the docker client's environment: see ``client_env``.
        args += [f"--env={key}" if key in self.env and key not in env else f"--env={key}={value}"
                 for key, value in variables.items()]
        if self.env_file is not None:
            args.append(f"--env-file={Path(self.env_file).expanduser().resolve()}")
        cwd = (room.cwd or workspace).resolve()
        return [*args, f"--workdir={cwd}", *self.extra_args, self.image, *command]

    def client_env(self) -> Mapping[str, str]:
        return dict(self.env)

    def stop(self, name: str) -> None:
        subprocess.run(["docker", "rm", "--force", name], capture_output=True, timeout=60, check=False)


def run_name() -> str:
    return f"honed-{uuid.uuid4().hex[:12]}"


@contextmanager
def home_for(sandbox: Sandbox, home: Path | None = None) -> Iterator[Path | None]:
    """The home directory a sandboxed conversation keeps across its turns: ``home`` if given (a handed-off session is
    installed there), else a new one, removed afterwards. Unsandboxed runs keep the user's own home: ``None``."""
    if not sandbox.isolated:
        yield None
        return
    if home is not None:
        sandbox.prepare_home(home)
        yield home
        return
    with tempfile.TemporaryDirectory(prefix="honed-home-") as directory:
        sandbox.prepare_home(Path(directory))
        yield Path(directory)
