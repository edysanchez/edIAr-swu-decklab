"""Git and worktree helpers for the factory CLI."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from pathlib import Path

import common
from common import FactoryError


def run(
    cmd: list[str], cwd: Path | None = None, timeout: int = 300
) -> subprocess.CompletedProcess[str]:
    if cwd is None:
        cwd = common.ROOT
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=timeout)


def git_output(
    args: list[str], cwd: Path, *, strip: bool = True
) -> str | None:
    proc = run(["git", *args], cwd=cwd)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() if strip else proc.stdout.rstrip("\n")


def required_git_output(args: list[str], cwd: Path, what: str) -> str:
    value = git_output(args, cwd)
    if value is None:
        raise FactoryError(f"cannot read {what} in {cwd}")
    return value


def resolve_worktree(value: str | None) -> Path:
    return Path(value).expanduser().resolve() if value else common.ROOT


def packet_worktree(item: Mapping[str, object], value: str | None) -> Path:
    """Resolve the tree the packet takes evidence from.

    Without --worktree, use the factory-owned worktree for the item. Never fall
    back to the control worktree: that produces green evidence for other code.
    """
    if value:
        return Path(value).expanduser().resolve()
    item_id = str(item["id"]).lower()
    worktree = common.DEFAULT_WORKTREES.expanduser().resolve() / item_id
    if not worktree.is_dir():
        raise FactoryError(
            f"no worktree for {item_id} at {worktree}; "
            f"run 'new {item_id}' or pass --worktree"
        )
    return worktree


def require_worktree(cwd: Path) -> None:
    """Fail closed unless cwd is a git worktree root."""
    if not cwd.is_dir():
        raise FactoryError(f"not a directory: {cwd}")
    proc = run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], cwd=cwd)
    if proc.returncode != 0:
        raise FactoryError(f"not a git worktree: {cwd}")
    top = Path(proc.stdout.strip()).resolve()
    if top != cwd.resolve():
        raise FactoryError(f"not a worktree root: {cwd} (root: {top})")


def control_root() -> Path:
    """Return the control worktree.

    During the spike, set ``FACTORY_CONTROL`` to the worktree that owns the
    queue. After the factory lands on ``main``, the first entry of
    ``git worktree list --porcelain`` is the control.
    """
    env = os.environ.get("FACTORY_CONTROL")
    if env:
        return Path(env).expanduser().resolve()
    proc = run(["git", "worktree", "list", "--porcelain"], cwd=common.ROOT)
    if proc.returncode != 0:
        raise FactoryError(f"cannot list worktrees from {common.ROOT}")
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            return Path(line[len("worktree ") :]).resolve()
    raise FactoryError(f"no worktree found for {common.ROOT}")


def ensure_control() -> Path:
    """Refuse queue commands outside the control worktree."""
    control = control_root()
    if common.ROOT.resolve() != control:
        raise FactoryError(f"not the control worktree; run from {control}")
    return control


def ignore_data_link(worktree: Path) -> None:
    """Add /data to the local exclude file so a symlink is not dirty.

    The tracked .gitignore uses ``/data/`` (a directory); a symlink to a
    directory is a file to git, so it needs its own local exclude entry.
    """
    proc = run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=worktree)
    if proc.returncode != 0:
        return
    exclude = Path(proc.stdout.strip())
    if not exclude.is_absolute():
        exclude = (worktree / exclude).resolve()
    lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    if "/data" not in lines:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write("/data\n")


def branch_exists(branch: str) -> bool:
    proc = run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=common.ROOT)
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    raise FactoryError(proc.stderr.strip() or f"cannot check branch {branch}")


def worktree_for_branch(branch: str) -> Path | None:
    proc = run(["git", "worktree", "list", "--porcelain"], cwd=common.ROOT)
    if proc.returncode != 0:
        raise FactoryError(proc.stderr.strip() or "cannot list worktrees")
    current: dict[str, str] = {}
    for line in [*proc.stdout.splitlines(), ""]:
        if line.startswith("worktree "):
            current["worktree"] = line.split(" ", 1)[1]
        elif line.startswith("branch refs/heads/"):
            current["branch"] = line.split("refs/heads/", 1)[1]
        elif not line.strip():
            if current.get("branch") == branch and current.get("worktree"):
                return Path(current["worktree"])
            current = {}
    return None


def resolve_base(base: str, cwd: Path | None = None) -> str:
    if cwd is None:
        cwd = common.ROOT
    proc = run(["git", "rev-parse", "--verify", f"{base}^{{commit}}"], cwd=cwd)
    if proc.returncode != 0:
        raise FactoryError(proc.stderr.strip() or f"unknown base: {base}")
    return proc.stdout.strip()
