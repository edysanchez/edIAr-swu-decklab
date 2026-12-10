#!/usr/bin/env python3
"""Tiny software-factory CLI for edIAr-swu-decklab.

This is a spike. It implements the smallest useful loop:

    tracked backlog -> worktree -> failing test -> verification -> packet -> human merge

There is no orchestrator, no LLM call and no auto-merge. The control plane stays
in the source worktree; item worktrees are clean checkouts for product changes.
"""

from __future__ import annotations

import argparse
import contextlib
import copy
from datetime import datetime, timezone
import fcntl
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Iterator, NoReturn, cast

from config import ConfigError, load_config

ROOT = Path(__file__).resolve().parents[1]
FACTORY_DIR = ROOT / "factory"
ORACLE_CASES = FACTORY_DIR / "oracle_cases" / "legality.json"
EXIT_PASS = 0
EXIT_FAIL = 1
EXIT_NOT_RUN = 2
EXIT_ERROR = 3
GATE_LABELS = {
    EXIT_PASS: "PASS",
    EXIT_FAIL: "FAIL",
    EXIT_NOT_RUN: "NOT RUN",
    EXIT_ERROR: "ERROR",
}
DEFAULT_WORKTREES = Path(
    os.environ.get("FACTORY_WORKTREES") or "/tmp/opencode/factory-worktrees"
)
RISKS = ("T0", "T1", "T2", "T3", "T4")
STATUSES = ("ready", "doing", "review", "done")
PRIORITIES = {"now": 0, "next": 1, "later": 2}
MILESTONES = {
    "functional-core": "functional core (F1)",
    "shareable": "shareable (F2)",
    "distributable": "distributable (F3)",
    "optional-extensions": "optional extensions (F4)",
}
GATES: dict[str, dict[str, object]] = {
    "T0": {"label": "quick review"},
    "T1": {"label": "quick review"},
    "T2": {"label": "council + differential tests", "council": True},
    "T3": {
        "label": "domain sign-off",
        "council": True,
        "oracle": True,
        "signoff": True,
    },
    "T4": {"label": "human-led design", "council": True, "signoff": True},
}
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


class FactoryError(Exception):
    """A recoverable factory error; the CLI reports it with exit 3."""


# ---------------------------------------------------------------------------
# backlog
# ---------------------------------------------------------------------------


def backlog_path() -> Path:
    """Resolve the queue.

    Priority:
    1. FACTORY_BACKLOG, for a private or alternate queue.
    2. factory/backlog.json, the project integration.
    3. factory/backlog.example.json, the public core example.
    """
    env = os.environ.get("FACTORY_BACKLOG")
    if env:
        return Path(env).expanduser()
    local = FACTORY_DIR / "backlog.json"
    if local.exists():
        return local
    return FACTORY_DIR / "backlog.example.json"


def backlog_target() -> Path:
    """Resolve the queue target once, so aliases share one lock and one file."""
    return backlog_path().resolve()


def metrics_path() -> Path:
    env = os.environ.get("FACTORY_METRICS")
    return Path(env).expanduser() if env else FACTORY_DIR / "metrics.log"


def validate_backlog(data: object, name: str = "backlog") -> dict[str, Any]:
    if not isinstance(data, dict):
        raise FactoryError(f"{name}: top-level object required")
    payload = cast(dict[str, Any], data)
    items = payload.get("items")
    if not isinstance(items, list):
        raise FactoryError(f"{name}: 'items' must be a list")
    wip_limit = payload.get("wip_limit", 1)
    if isinstance(wip_limit, bool) or not isinstance(wip_limit, int) or wip_limit < 1:
        raise FactoryError(f"{name}: wip_limit must be an integer >= 1")
    seen: dict[str, str] = {}
    for index, raw_item in enumerate(items):
        if not isinstance(raw_item, dict):
            raise FactoryError(f"{name}: item {index} must be an object")
        item = cast(dict[str, Any], raw_item)
        item_id = item.get("id")
        if not isinstance(item_id, str) or not ID_RE.fullmatch(item_id):
            raise FactoryError(f"{name}: invalid id at item {index}: {item_id!r}")
        key = item_id.lower()
        if key in seen:
            raise FactoryError(f"{name}: duplicate id {item_id!r} (also {seen[key]})")
        seen[key] = item_id
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            raise FactoryError(f"{name}: {item_id} needs a non-empty title")
        if item.get("status") not in STATUSES:
            raise FactoryError(
                f"{name}: {item_id} has invalid status {item.get('status')!r}"
            )
        if item.get("priority") not in PRIORITIES:
            raise FactoryError(
                f"{name}: {item_id} has invalid priority {item.get('priority')!r}"
            )
        if item.get("risk") not in RISKS:
            raise FactoryError(f"{name}: {item_id} has invalid risk {item.get('risk')!r}")
        milestone = item.get("milestone")
        if milestone is not None and milestone not in MILESTONES:
            raise FactoryError(
                f"{name}: {item_id} has invalid milestone {milestone!r}"
            )
        data_touch = item.get("data_touch", False)
        if not isinstance(data_touch, bool):
            raise FactoryError(f"{name}: {item_id} data_touch must be a boolean")
        for field in ("acceptance", "oracle"):
            value = item.get(field, [])
            if not isinstance(value, list) or not all(
                isinstance(entry, str) for entry in value
            ):
                raise FactoryError(f"{name}: {item_id} {field} must be a list of strings")
        for field in ("scope", "source", "notes"):
            value = item.get(field)
            if value is not None and not isinstance(value, str):
                raise FactoryError(f"{name}: {item_id} {field} must be a string")
    return payload


def backlog_warnings(data: dict[str, Any]) -> list[str]:
    warnings = []
    for item in data["items"]:
        if (
            item.get("risk") == "T3"
            and item.get("status") == "ready"
            and not item.get("oracle")
        ):
            warnings.append(f"{item['id']}: T3 ready without oracle cases")
    return warnings


def load_backlog() -> dict[str, Any]:
    path = backlog_path()
    if not path.exists():
        raise FactoryError(f"backlog not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FactoryError(f"{path}: cannot read backlog: {exc}") from exc
    data = validate_backlog(raw, path.name)
    for warning in backlog_warnings(data):
        print(f"warning: {warning}", file=sys.stderr)
    return data


def save_backlog(data: dict[str, Any]) -> None:
    path = backlog_path()
    target = backlog_target()
    tmp: Path | None = None
    try:
        mode = target.stat().st_mode & 0o777 if target.exists() else 0o644
        with tempfile.NamedTemporaryFile(
            "w",
            dir=target.parent,
            prefix=f".{target.name}.",
            delete=False,
            encoding="utf-8",
        ) as handle:
            tmp = Path(handle.name)
            handle.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, target)
        tmp = None
        try:
            dir_fd = os.open(target.parent, os.O_RDONLY)
        except OSError:
            dir_fd = -1
        if dir_fd >= 0:
            try:
                try:
                    os.fsync(dir_fd)
                except OSError:
                    pass
            finally:
                os.close(dir_fd)
    except OSError as exc:
        if tmp is not None and tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise FactoryError(f"{path}: cannot save backlog: {exc}") from exc


def find_item(data: dict[str, Any], item_id: str) -> dict[str, Any]:
    items = data["items"]
    for item in items:
        if item["id"] == item_id:
            return cast(dict[str, Any], item)
    lowered = item_id.lower()
    for item in items:
        if item["id"].lower() == lowered:
            return cast(dict[str, Any], item)
    raise FactoryError(f"unknown item: {item_id}")


def wip_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for item in data["items"]
        if item.get("status") in {"doing", "review"}
    ]


def process_label(item: dict[str, Any]) -> str:
    risk = str(item.get("risk", ""))
    label = str(GATES.get(risk, {}).get("label", "unknown"))
    text = f"{label} ({risk})"
    if item.get("data_touch"):
        text += " + data"
    return text


def milestone_label(item: dict[str, Any]) -> str:
    milestone = item.get("milestone")
    return MILESTONES.get(milestone, "—") if milestone else "—"


def render_list(data: dict[str, Any], show_all: bool = False) -> str:
    items = data["items"]
    if not show_all:
        items = [item for item in items if item.get("status") == "ready"]
    ordered = sorted(
        items,
        key=lambda item: (PRIORITIES.get(item.get("priority"), 99), item["id"]),
    )
    headers = ["ID", "STATUS", "PRIORITY", "PROCESS", "MILESTONE", "TITLE"]
    rows = [
        [
            item["id"],
            str(item.get("status", "")),
            str(item.get("priority", "")),
            process_label(item),
            milestone_label(item),
            str(item.get("title", "")),
        ]
        for item in ordered
    ]
    widths = [
        max([len(headers[column])] + [len(row[column]) for row in rows])
        for column in range(5)
    ]
    lines = [
        "  ".join(headers[column].ljust(widths[column]) for column in range(5))
        + "  "
        + headers[5]
    ]
    for row in rows:
        lines.append(
            "  ".join(row[column].ljust(widths[column]) for column in range(5))
            + "  "
            + row[5]
        )
    wip = wip_items(data)
    lines += ["", f"WIP: {len(wip)}/{data.get('wip_limit', 1)}"]
    return "\n".join(lines)


def render_item(item: dict[str, Any]) -> str:
    lines = [
        f"## {item['id']} — {item['title']}",
        "",
        f"- Status: {item.get('status')}",
        f"- Priority: {item.get('priority')}",
        f"- Process: {process_label(item)}",
        f"- Milestone: {milestone_label(item)}",
    ]
    if item.get("data_touch"):
        lines.append("- Data: yes")
    lines += [
        f"- Source: {item.get('source', '—')}",
        "",
        "### Scope",
        "",
        str(item.get("scope", "—")),
        "",
        "### Acceptance",
        "",
    ]
    for entry in item.get("acceptance", []):
        lines.append(f"- [ ] {entry}")
    oracle = item.get("oracle", [])
    if oracle:
        lines += ["", "### Oracle cases", ""]
        lines += [f"- `{case}`" for case in oracle]
    if item.get("notes"):
        lines += ["", "### Notes", "", str(item["notes"])]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------


def run(cmd: list[str], cwd: Path = ROOT, timeout: int = 300) -> subprocess.CompletedProcess[str]:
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
    return Path(value).expanduser().resolve() if value else ROOT


def packet_worktree(item: dict[str, Any], value: str | None) -> Path:
    """Resolve the tree the packet takes evidence from.

    Without --worktree, use the factory-owned worktree for the item. Never fall
    back to the control worktree: that produces green evidence for other code.
    """
    if value:
        return Path(value).expanduser().resolve()
    item_id = str(item["id"]).lower()
    worktree = DEFAULT_WORKTREES.expanduser().resolve() / item_id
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
    proc = run(["git", "worktree", "list", "--porcelain"], cwd=ROOT)
    if proc.returncode != 0:
        raise FactoryError(f"cannot list worktrees from {ROOT}")
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            return Path(line[len("worktree ") :]).resolve()
    raise FactoryError(f"no worktree found for {ROOT}")


def ensure_control() -> Path:
    """Refuse queue commands outside the control worktree."""
    control = control_root()
    if ROOT.resolve() != control:
        raise FactoryError(f"not the control worktree; run from {control}")
    return control


def module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


def run_check(
    name: str, cmd: list[str], cwd: Path, timeout: int = 300
) -> dict[str, Any]:
    try:
        proc = run(cmd, cwd=cwd, timeout=timeout)
    except FileNotFoundError:
        return {"name": name, "status": "SKIP", "detail": "command not found", "output": ""}
    except subprocess.TimeoutExpired:
        return {"name": name, "status": "FAIL", "detail": "timeout", "output": ""}
    output = (proc.stdout + "\n" + proc.stderr).strip()
    detail = f"exit {proc.returncode}"
    skipped = re.search(r"skipped=(\d+)", output) or re.search(
        r"(\d+) skipped", output
    )
    skipped_count = int(skipped.group(1)) if skipped else 0
    if skipped_count:
        detail += f", {skipped_count} skipped"
    if proc.returncode != 0:
        status = "FAIL"
    elif skipped_count:
        status = "SKIP"
    else:
        status = "PASS"
    return {
        "name": name,
        "status": status,
        "detail": detail,
        "output": output,
    }


def check_data_guard(cwd: Path) -> dict[str, Any]:
    proc = run(["git", "ls-files", "data", "skills/data"], cwd=cwd)
    if proc.returncode != 0:
        return {
            "name": "data-guard",
            "status": "FAIL",
            "detail": "git ls-files failed",
            "output": proc.stderr.strip(),
        }
    tracked = proc.stdout.strip()
    return {
        "name": "data-guard",
        "status": "PASS" if not tracked else "FAIL",
        "detail": "no tracked data" if not tracked else "tracked card data found",
        "output": tracked,
    }


FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
REFERENCE_RE = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.MULTILINE)


def markdown_targets(text: str) -> list[str]:
    """Return local link targets, ignoring fenced and inline code."""
    text = FENCE_RE.sub("", text)
    text = INLINE_CODE_RE.sub("", text)
    return LINK_RE.findall(text) + REFERENCE_RE.findall(text)


def fenced_block(text: str) -> list[str]:
    """Return a Markdown text fence that cannot be closed by the content."""
    fence = "```"
    while fence in text:
        fence += "`"
    return [f"{fence}text", text, fence]


def check_links(cwd: Path) -> dict[str, Any]:
    proc = run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.md"],
        cwd=cwd,
    )
    if proc.returncode != 0:
        return {
            "name": "links",
            "status": "FAIL",
            "detail": "git ls-files failed",
            "output": proc.stderr.strip(),
        }
    paths = [Path(line) for line in proc.stdout.splitlines() if line.strip()]
    missing: list[str] = []
    for path in paths:
        try:
            text = (cwd / path).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            missing.append(f"{path}: cannot read ({exc})")
            continue
        for raw_target in markdown_targets(text):
            target = raw_target.strip().strip("<>")
            if not target or target.startswith(("#", "http://", "https://", "mailto:", "tel:")):
                continue
            target = target.split('"', 1)[0].strip()
            target = target.split("#", 1)[0].split("?", 1)[0]
            if not target:
                continue
            try:
                exists = (cwd / path.parent / target).resolve().exists()
            except (OSError, RuntimeError):
                exists = False
            if not exists:
                missing.append(f"{path}: {target}")
    return {
        "name": "links",
        "status": "PASS" if not missing else "FAIL",
        "detail": "all local links resolve" if not missing else f"{len(missing)} broken",
        "output": "\n".join(missing),
    }


def collect_checks(cwd: Path) -> list[dict[str, Any]]:
    try:
        config = load_config(cwd)
    except ConfigError as exc:
        return [
            {
                "name": "config",
                "status": "ERROR",
                "detail": str(exc),
                "output": "",
            }
        ]
    checks: list[dict[str, Any]] = []
    if config.product.tests:
        checks.append(
            run_check(
                "tests",
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "discover",
                    "-s",
                    config.product.tests,
                ],
                cwd,
            )
        )
    else:
        checks.append(
            {
                "name": "tests",
                "status": "SKIP",
                "detail": (
                    "no product tests configured"
                    if config.source is not None
                    else ".factory.toml missing; copy it from the control worktree"
                ),
                "output": "",
            }
        )
    checks.append(check_data_guard(cwd))
    if (cwd / "factory/tests").is_dir():
        checks.append(
            run_check(
                "tooling-tests",
                [sys.executable, "-m", "unittest", "discover", "-s", "factory/tests"],
                cwd,
            )
        )
    else:
        checks.append(
            {
                "name": "tooling-tests",
                "status": "SKIP",
                "detail": "factory tests not present in this worktree",
                "output": "",
            }
        )
    if module_available("ruff"):
        checks.append(run_check("ruff", [sys.executable, "-m", "ruff", "check", "."], cwd))
    else:
        checks.append(
            {
                "name": "ruff",
                "status": "SKIP",
                "detail": "python -m ruff not available; install .[dev]",
                "output": "",
            }
        )
    if module_available("mypy"):
        checks.append(run_check("mypy-core", [sys.executable, "-m", "mypy"], cwd))
        if config.product.scripts:
            checks.append(
                run_check(
                    "mypy-scripts",
                    [sys.executable, "-m", "mypy", config.product.scripts],
                    cwd,
                )
            )
        else:
            checks.append(
                {
                    "name": "mypy-scripts",
                    "status": "SKIP",
                    "detail": (
                        "no product scripts configured"
                        if config.source is not None
                        else ".factory.toml missing; copy it from the control worktree"
                    ),
                    "output": "",
                }
            )
        if (cwd / "factory/factory.py").is_file():
            targets = ["factory/factory.py"]
            if (cwd / "factory/oracle.py").is_file():
                targets.append("factory/oracle.py")
            if (cwd / "factory/config.py").is_file():
                targets.append("factory/config.py")
            checks.append(
                run_check(
                    "mypy-factory",
                    [sys.executable, "-m", "mypy", *targets],
                    cwd,
                )
            )
        else:
            checks.append(
                {
                    "name": "mypy-factory",
                    "status": "SKIP",
                    "detail": "factory code not present in this worktree",
                    "output": "",
                }
            )
    else:
        for name in ("mypy-core", "mypy-scripts", "mypy-factory"):
            checks.append(
                {
                    "name": name,
                    "status": "SKIP",
                    "detail": "python -m mypy not available; install .[dev]",
                    "output": "",
                }
            )
    checks.append(check_links(cwd))
    return checks


def gate_result(
    checks: list[dict[str, Any]], allow_skip: bool = False
) -> tuple[int, str]:
    if not checks:
        return EXIT_NOT_RUN, "NOT RUN"
    statuses = [str(check.get("status", "")) for check in checks]
    if any(status not in {"PASS", "FAIL", "SKIP"} for status in statuses):
        return EXIT_ERROR, "ERROR"
    if "FAIL" in statuses:
        return EXIT_FAIL, "FAIL"
    if "SKIP" in statuses:
        if allow_skip:
            return EXIT_PASS, "PASS WITH WAIVER"
        return EXIT_NOT_RUN, "NOT RUN"
    return EXIT_PASS, "PASS"


_GATE_SEVERITY = {EXIT_PASS: 0, EXIT_NOT_RUN: 1, EXIT_FAIL: 2, EXIT_ERROR: 3}


def strictest_gate(*codes: int) -> int:
    return max(codes, key=lambda code: _GATE_SEVERITY.get(code, 3))


def gate_counts(checks: list[dict[str, Any]]) -> tuple[int, int, int, int]:
    statuses = [str(check.get("status", "")) for check in checks]
    passed = statuses.count("PASS")
    failed = statuses.count("FAIL")
    skipped = statuses.count("SKIP")
    return (passed, failed, skipped, len(statuses) - passed - failed - skipped)


def gate_summary(checks: list[dict[str, Any]], allow_skip: bool = False) -> str:
    code, label = gate_result(checks, allow_skip)
    passed, failed, skipped, errors = gate_counts(checks)
    return (
        f"{passed} PASS, {failed} FAIL, {skipped} SKIP, {errors} ERROR — "
        f"{label} (exit {code})"
    )


def print_checks(checks: list[dict[str, Any]], show_output: bool = False) -> None:
    print(f"{'CHECK':<14} {'STATUS':<6} DETAIL")
    for check in checks:
        print(f"{check['name']:<14} {check['status']:<6} {check['detail']}")
        if show_output and check["status"] == "FAIL" and check["output"]:
            print()
            print(check["output"])
            print()


def cmd_list(args: argparse.Namespace) -> int:
    ensure_control()
    data = load_backlog()
    print(f"Backlog: {backlog_path()}")
    print(render_list(data, show_all=args.all))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    ensure_control()
    data = load_backlog()
    print(f"Backlog: {backlog_path()}")
    print(render_item(find_item(data, args.item)))
    return 0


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
    proc = run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=ROOT)
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    raise FactoryError(proc.stderr.strip() or f"cannot check branch {branch}")


def worktree_for_branch(branch: str) -> Path | None:
    proc = run(["git", "worktree", "list", "--porcelain"], cwd=ROOT)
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


def resolve_base(base: str, cwd: Path = ROOT) -> str:
    proc = run(["git", "rev-parse", "--verify", f"{base}^{{commit}}"], cwd=cwd)
    if proc.returncode != 0:
        raise FactoryError(proc.stderr.strip() or f"unknown base: {base}")
    return proc.stdout.strip()


def ensure_mutable_backlog() -> None:
    example = (FACTORY_DIR / "backlog.example.json").resolve()
    if backlog_target() == example:
        raise FactoryError(
            "factory/backlog.example.json is a template; "
            "copy it to factory/backlog.json or set FACTORY_BACKLOG"
        )


def ensure_backlog_writable() -> None:
    path = backlog_target()
    if not path.parent.exists() or not os.access(path.parent, os.W_OK):
        raise FactoryError(f"backlog directory is not writable: {path.parent}")
    if path.exists() and not os.access(path, os.W_OK):
        raise FactoryError(f"backlog is not writable: {path}")


@contextlib.contextmanager
def backlog_lock() -> Iterator[None]:
    lock_path = backlog_target().parent / ".factory-backlog.lock"
    with lock_path.open("a+", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("waiting for backlog lock...", file=sys.stderr)
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def rollback_new(
    worktree: Path,
    branch: str,
    original: dict[str, Any],
    data_link_created: bool,
    worktree_created: bool,
    branch_created: bool,
) -> list[str]:
    errors: list[str] = []
    if worktree_created and worktree.exists():
        proc = run(["git", "worktree", "remove", "--force", str(worktree)], cwd=ROOT)
        if proc.returncode != 0 and worktree.exists():
            shutil.rmtree(worktree, ignore_errors=True)
        if worktree.exists():
            errors.append(f"cannot remove worktree {worktree}")
    try:
        if branch_created and branch_exists(branch):
            proc = run(["git", "branch", "-D", branch], cwd=ROOT)
            if proc.returncode != 0:
                errors.append(f"cannot delete branch {branch}")
    except FactoryError as exc:
        errors.append(str(exc))
    if data_link_created:
        link = worktree / "data"
        if link.is_symlink():
            try:
                link.unlink()
            except OSError as exc:
                errors.append(f"cannot remove data link: {exc}")
    try:
        save_backlog(original)
    except Exception as exc:  # noqa: BLE001 - rollback reports, never hides
        errors.append(f"cannot restore backlog: {exc}")
    return errors


def cmd_new(args: argparse.Namespace) -> int:
    ensure_control()
    ensure_backlog_writable()
    with backlog_lock():
        ensure_mutable_backlog()
        ensure_backlog_writable()
        return _cmd_new_locked(args)


def _cmd_new_locked(args: argparse.Namespace) -> int:
    data = load_backlog()
    item = find_item(data, args.item)
    if item.get("status") != "ready":
        raise FactoryError(f"{item['id']} is {item.get('status')!r}, not 'ready'")
    wip = wip_items(data)
    if len(wip) >= data.get("wip_limit", 1) and not args.force:
        raise FactoryError(
            f"WIP limit reached: {wip[0]['id']} is {wip[0].get('status')!r}. "
            "Finish it or pass --force."
        )

    base = args.base
    if args.fetch:
        proc = run(["git", "fetch", "origin"], cwd=ROOT)
        if proc.returncode != 0:
            raise FactoryError(proc.stderr.strip() or "git fetch failed")

    base_sha = resolve_base(base, ROOT)
    branch = f"factory/{item['id'].lower()}"
    worktree = Path(args.worktree_dir).expanduser().resolve() / item["id"].lower()
    if worktree.exists():
        raise FactoryError(f"worktree already exists: {worktree}")
    if branch_exists(branch):
        raise FactoryError(f"branch already exists: {branch}")

    original = copy.deepcopy(data)
    data_link_created = False
    worktree_created = False
    branch_created = False
    try:
        proc = run(
            ["git", "worktree", "add", "-b", branch, str(worktree), base_sha],
            cwd=ROOT,
        )
        if proc.returncode != 0:
            raise FactoryError(proc.stderr.strip() or "git worktree add failed")
        worktree_created = True
        branch_created = True

        data_source = ROOT / "data"
        data_link = worktree / "data"
        if not args.no_data_link and data_source.exists() and not data_link.exists():
            data_link.symlink_to(data_source, target_is_directory=True)
            data_link_created = True
            ignore_data_link(worktree)

        item["status"] = "doing"
        save_backlog(data)
    except Exception as exc:  # noqa: BLE001 - rollback, then re-raise clearly
        errors = rollback_new(
            worktree,
            branch,
            original,
            data_link_created,
            worktree_created,
            branch_created,
        )
        message = f"new failed: {exc}"
        if errors:
            message += "\nrollback errors:\n" + "\n".join(f"- {error}" for error in errors)
            message += (
                "\nrecovery: git worktree remove --force "
                f"{shlex.quote(str(worktree))}; "
                f"git branch -D {shlex.quote(branch)}"
            )
        raise FactoryError(message) from exc

    print(f"Backlog:  {backlog_path()}")
    print(f"Worktree: {worktree}")
    print(f"Branch:   {branch}")
    print(f"Base:     {base}")
    print()
    python = shlex.quote(sys.executable)
    script = shlex.quote(str(ROOT / "factory" / "factory.py"))
    target = shlex.quote(str(worktree))
    base = shlex.quote(args.base)
    print("Next:")
    print(f"  cd {target}")
    print(f"  {python} {script} check --worktree {target}")
    print(f"  {python} {script} oracle --worktree {target}")
    print(
        f"  {python} {script} packet {item['id']} "
        f"--base {base} --worktree {target}"
    )
    print("  # add --allow-skip to check/packet when data/ is missing")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    ensure_control()
    with backlog_lock():
        data = load_backlog()
        item = find_item(data, args.item)
        if item.get("status") != "doing":
            raise FactoryError(
                f"{item['id']} is {item.get('status')!r}, not 'doing'"
            )
        item["status"] = "review"
        save_backlog(data)
    try:
        target = str(packet_worktree(item, None))
    except FactoryError:
        target = "<item worktree>"
    print(f"{item['id']}: doing -> review")
    print(
        "Next: "
        f"{sys.executable} {ROOT / 'factory' / 'factory.py'} packet "
        f"{item['id']} --worktree {target}"
    )
    if getattr(args, "packet", False):
        return cmd_packet(
            argparse.Namespace(
                item=item["id"],
                worktree=None,
                base="origin/main",
                out=str(
                    Path(tempfile.gettempdir())
                    / f"{item['id']}-packet.md"
                ),
                no_check=False,
                no_oracle=False,
                allow_skip=False,
                allow_unfrozen=False,
            )
        )
    return 0


def cmd_done(args: argparse.Namespace) -> int:
    ensure_control()
    with backlog_lock():
        data = load_backlog()
        item = find_item(data, args.item)
        if item.get("status") != "review":
            raise FactoryError(
                f"{item['id']} is {item.get('status')!r}, not 'review'"
            )
        branch = f"factory/{item['id'].lower()}"
        worktree = (
            Path(args.worktree).expanduser().resolve()
            if args.worktree
            else worktree_for_branch(branch)
        )
        if worktree is not None and worktree.resolve() == ROOT.resolve():
            raise FactoryError("refusing to remove the control worktree")
        if worktree is not None and worktree.exists():
            proc = run(
                ["git", "worktree", "remove", "--force", str(worktree)],
                cwd=ROOT,
            )
            if proc.returncode != 0 and worktree.exists():
                raise FactoryError(
                    proc.stderr.strip() or f"cannot remove worktree {worktree}"
                )
        if branch_exists(branch):
            proc = run(["git", "branch", "-D", branch], cwd=ROOT)
            if proc.returncode != 0:
                raise FactoryError(
                    proc.stderr.strip() or f"cannot delete branch {branch}"
                )
        item["status"] = "done"
        save_backlog(data)
        today = datetime.now(timezone.utc).date().isoformat()
        line = (
            f"{today} | {item['id']} | {item.get('risk', '?')} | "
            "? | ? | ? | ? | ? | ?"
        )
        metrics = metrics_path()
        metrics.parent.mkdir(parents=True, exist_ok=True)
        with metrics.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    print(f"{item['id']}: review -> done")
    print(f"Metrics: {line}")
    return 0


def cmd_prove_red(args: argparse.Namespace) -> int:
    ensure_control()
    branch = f"factory/{args.item.lower()}"
    worktree = (
        Path(args.worktree).expanduser().resolve()
        if args.worktree
        else worktree_for_branch(branch)
    )
    if worktree is None or not worktree.is_dir():
        raise FactoryError(f"no worktree for {args.item}; pass --worktree")
    test_path = Path(args.test)
    if test_path.is_absolute() or ".." in test_path.parts:
        raise FactoryError("--test must be a relative path inside the item worktree")
    source = worktree / test_path
    if not source.is_file():
        raise FactoryError(f"test not found: {source}")
    base_sha = resolve_base(args.base, ROOT)
    tmp = Path(tempfile.mkdtemp(prefix="factory-red-"))
    temp_worktree = tmp / "worktree"
    try:
        proc = run(
            ["git", "worktree", "add", "--detach", str(temp_worktree), base_sha],
            cwd=ROOT,
        )
        if proc.returncode != 0:
            raise FactoryError(
                proc.stderr.strip() or "cannot create the base worktree"
            )
        target = temp_worktree / test_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        data_source = ROOT / "data"
        if data_source.exists():
            (temp_worktree / "data").symlink_to(
                data_source, target_is_directory=True
            )
            ignore_data_link(temp_worktree)
        result = run([sys.executable, str(target)], cwd=temp_worktree)
        output = (result.stdout + "\n" + result.stderr).strip()
        if output:
            print(output)
        if result.returncode == 0:
            print(
                f"FAIL: {test_path} passes on base {base_sha[:12]}",
                file=sys.stderr,
            )
            return EXIT_FAIL
        print(f"RED on base {base_sha[:12]}: {test_path}")
        return EXIT_PASS
    finally:
        if temp_worktree.exists():
            proc = run(
                ["git", "worktree", "remove", "--force", str(temp_worktree)],
                cwd=ROOT,
            )
            if proc.returncode != 0 and temp_worktree.exists():
                shutil.rmtree(temp_worktree, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_status(args: argparse.Namespace) -> int:
    cwd = resolve_worktree(args.worktree)
    require_worktree(cwd)
    branch = git_output(["branch", "--show-current"], cwd) or "(detached)"
    head = git_output(["rev-parse", "--short", "HEAD"], cwd) or "unknown"
    behind_raw = git_output(["rev-list", "--count", "HEAD..origin/main"], cwd)
    behind: int | None = int(behind_raw) if behind_raw and behind_raw.isdigit() else None
    dirty = git_output(["status", "--short"], cwd, strip=False)
    if dirty is None:
        raise FactoryError(f"git status failed in {cwd}")
    data = (cwd / "data").exists()
    payload = {
        "worktree": str(cwd),
        "branch": branch,
        "head": head,
        "behind_origin_main": behind,
        "dirty": bool(dirty),
        "data": data,
        "status": dirty.splitlines(),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    behind_text = f"{behind} commit(s)" if behind is not None else "unknown"
    print(f"Worktree:  {cwd}")
    print(f"Branch:    {branch} @ {head}")
    print(f"Behind:    {behind_text} behind origin/main")
    print(f"Data:      {'present' if data else 'missing'}")
    print(f"Dirty:     {'yes' if dirty else 'no'}")
    if dirty:
        print(dirty)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    cwd = resolve_worktree(args.worktree)
    require_worktree(cwd)
    checks = collect_checks(cwd)
    code, label = gate_result(checks, allow_skip=args.allow_skip)
    passed, failed, skipped, errors = gate_counts(checks)
    if args.json:
        print(
            json.dumps(
                {
                    "checks": checks,
                    "summary": {
                        "status": label,
                        "exit_code": code,
                        "passed": passed,
                        "failed": failed,
                        "skipped": skipped,
                        "errors": errors,
                    },
                },
                indent=2,
            )
        )
    else:
        print_checks(checks, show_output=args.show_output)
        print()
        print(f"Summary: {gate_summary(checks, allow_skip=args.allow_skip)}")
    return code


def oracle_cases_path() -> Path:
    env = os.environ.get("FACTORY_ORACLE_CASES")
    return Path(env).expanduser() if env else ORACLE_CASES


def oracle_cases_meta(cases: Path) -> tuple[set[str], str] | None:
    try:
        data = json.loads(cases.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    raw_cases = data.get("cases", [])
    ids = {
        str(case["id"])
        for case in raw_cases
        if isinstance(case, dict) and case.get("id")
    }
    return ids, str(data.get("frozen_by", ""))


def oracle_unavailable(message: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"status": "not installed", "reason": message}))
    else:
        print(message)
    return EXIT_NOT_RUN


def oracle_summary(payload: object) -> dict[str, str]:
    """Normalize the runner's JSON into a gate status."""
    if not isinstance(payload, dict):
        return {"status": "error", "detail": "oracle result is not an object"}
    if payload.get("status") == "skip":
        return {"status": "not run", "detail": str(payload.get("reason", ""))}
    results = payload.get("results")
    if not isinstance(results, list):
        return {"status": "error", "detail": "oracle result is not a list"}
    if not results:
        return {"status": "not run", "detail": "oracle returned no results"}
    if not all(isinstance(result, dict) for result in results):
        return {"status": "error", "detail": "oracle result entry is not an object"}
    statuses = [str(result.get("status", "")) for result in results]
    unknown = [status for status in statuses if status not in {"PASS", "FAIL", "ERROR"}]
    if unknown:
        return {
            "status": "error",
            "detail": f"unknown oracle status: {', '.join(unknown)}",
        }
    passed = statuses.count("PASS")
    failed = statuses.count("FAIL")
    errors = statuses.count("ERROR")
    detail = f"{passed} passed, {failed} failed, {errors} errors"
    if errors:
        return {"status": "error", "detail": detail}
    if failed:
        return {"status": "fail", "detail": detail}
    return {"status": "pass", "detail": detail}


def oracle_exit_code(payload: object) -> int:
    return {
        "pass": EXIT_PASS,
        "fail": EXIT_FAIL,
        "not run": EXIT_NOT_RUN,
        "error": EXIT_ERROR,
    }.get(oracle_summary(payload)["status"], EXIT_ERROR)


def cmd_oracle(args: argparse.Namespace) -> int:
    ensure_control()
    cwd = resolve_worktree(args.worktree)
    require_worktree(cwd)
    cases = oracle_cases_path()
    runner = FACTORY_DIR / "oracle.py"
    if not runner.exists() or not cases.exists():
        return oracle_unavailable(
            "No oracle integration installed. "
            "Set FACTORY_ORACLE_CASES and add the project-specific runner.",
            args.json,
        )
    cmd = [
        sys.executable,
        str(runner),
        "--worktree",
        str(cwd),
        "--cases",
        str(cases),
    ]
    if args.json:
        cmd.append("--json")
    proc = run(cmd, cwd=ROOT)
    if args.json:
        try:
            payload = json.loads(proc.stdout)
        except json.JSONDecodeError:
            print(
                json.dumps(
                    {
                        "status": "error",
                        "reason": "oracle returned non-JSON output",
                    }
                )
            )
            return EXIT_ERROR
        code = oracle_exit_code(payload)
        if proc.returncode != 0 and code == EXIT_PASS:
            print(
                json.dumps(
                    {
                        "status": "error",
                        "reason": (
                            f"oracle exited {proc.returncode} but reported pass"
                        ),
                    }
                )
            )
            return EXIT_ERROR
        print(json.dumps(payload, indent=2))
        return code
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="", file=sys.stderr)
    if proc.returncode not in {EXIT_PASS, EXIT_FAIL, EXIT_NOT_RUN, EXIT_ERROR}:
        return EXIT_ERROR
    return proc.returncode


def oracle_status(
    cwd: Path,
    item: dict[str, Any],
    requested: bool = True,
    allow_unfrozen: bool = False,
) -> dict[str, str]:
    if not requested:
        return {"status": "not requested", "detail": "verification skipped"}
    if not item.get("oracle"):
        return {
            "status": "not run",
            "detail": "no oracle cases declared for this item",
        }
    runner = FACTORY_DIR / "oracle.py"
    cases = oracle_cases_path()
    if not runner.exists() or not cases.exists():
        return {"status": "not installed", "detail": "no oracle integration"}
    meta = oracle_cases_meta(cases)
    if meta is None:
        return {"status": "error", "detail": "cannot read the oracle cases"}
    available, frozen_by = meta
    declared = {str(case) for case in item.get("oracle", [])}
    missing = sorted(declared - available)
    if missing:
        return {
            "status": "error",
            "detail": f"oracle cases missing: {', '.join(missing)}",
        }
    proc = run(
        [
            sys.executable,
            str(runner),
            "--worktree",
            str(cwd),
            "--cases",
            str(cases),
            "--json",
        ],
        cwd=ROOT,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        detail = "oracle returned non-JSON output"
        if proc.stderr.strip():
            detail += f": {proc.stderr.strip()[:200]}"
        return {"status": "error", "detail": detail}
    summary = oracle_summary(payload)
    if proc.returncode != 0 and summary["status"] == "pass":
        return {
            "status": "error",
            "detail": f"oracle exited {proc.returncode} but reported pass",
        }
    frozen = bool(frozen_by) and not frozen_by.lower().startswith("proposed")
    if (
        summary["status"] == "pass"
        and item.get("risk") == "T3"
        and not frozen
        and not allow_unfrozen
    ):
        return {
            "status": "not run",
            "detail": (
                "oracle is not frozen "
                f"(frozen_by: {frozen_by or 'missing'})"
            ),
        }
    return summary


def cmd_packet(args: argparse.Namespace) -> int:
    ensure_control()
    data = load_backlog()
    item = find_item(data, args.item)
    cwd = packet_worktree(item, args.worktree)
    require_worktree(cwd)
    branch = git_output(["branch", "--show-current"], cwd) or "(detached)"
    expected_branch = f"factory/{item['id'].lower()}"
    foreign_worktree = branch != expected_branch
    checks = [] if args.no_check else collect_checks(cwd)
    if args.no_check:
        gate_code = EXIT_NOT_RUN
        gate_line = "Gate: not run (no checks requested)"
    else:
        gate_code, _ = gate_result(checks, allow_skip=args.allow_skip)

    oracle_required = item.get("risk") == "T3" or bool(item.get("oracle"))
    oracle = oracle_status(
        cwd,
        item,
        requested=not args.no_check and not args.no_oracle,
        allow_unfrozen=args.allow_unfrozen,
    )
    if not args.no_check:
        if oracle["status"] == "error":
            gate_code = strictest_gate(gate_code, EXIT_ERROR)
        elif oracle["status"] == "fail":
            gate_code = strictest_gate(gate_code, EXIT_FAIL)
        elif oracle_required and oracle["status"] in {
            "not run",
            "not installed",
            "not requested",
        }:
            gate_code = strictest_gate(gate_code, EXIT_NOT_RUN)

    if foreign_worktree:
        gate_code = strictest_gate(gate_code, EXIT_NOT_RUN)

    if not args.no_check:
        passed, failed, skipped, errors = gate_counts(checks)
        check_label = gate_result(checks, allow_skip=args.allow_skip)[1]
        gate_line = (
            f"Gate: {passed} PASS, {failed} FAIL, {skipped} SKIP, "
            f"{errors} ERROR — checks {check_label}; "
            f"oracle {oracle['status']} (exit {gate_code})"
        )

    base_ref = args.base
    base_sha = resolve_base(base_ref, cwd)
    head = required_git_output(["rev-parse", "HEAD"], cwd, "HEAD")
    merge_base = required_git_output(
        ["merge-base", base_ref, "HEAD"], cwd, "merge base"
    )
    commits = (
        required_git_output(
            ["log", "--oneline", f"{base_ref}..HEAD"], cwd, "commits"
        )
        or "(no commits)"
    )
    committed = (
        required_git_output(
            ["diff", "--stat", f"{base_ref}...HEAD"], cwd, "committed diff"
        )
        or "(no committed diff)"
    )
    status = git_output(["status", "--short"], cwd, strip=False)
    if status is None:
        raise FactoryError(f"git status failed in {cwd}")
    uncommitted = (
        required_git_output(
            ["diff", "--stat", "HEAD"], cwd, "uncommitted diff"
        )
        or "(no uncommitted diff)"
    )

    lines = [
        f"# Review packet — {item['id']}",
        "",
        f"- Backlog: `{backlog_path()}`",
        f"- Worktree: `{cwd}`",
        f"- Branch: `{branch}`"
        + (" — NOT THE ITEM WORKTREE" if foreign_worktree else ""),
        f"- Expected branch: `{expected_branch}`",
        f"- HEAD: `{head}`",
        f"- Base: `{base_ref}` @ `{base_sha[:12]}`",
        f"- Merge base: `{merge_base[:12]}`",
        "",
        render_item(item),
        "",
        "## Verification",
        "",
    ]
    if foreign_worktree:
        lines += [
            f"WARNING: NOT THE ITEM WORKTREE — expected branch `{expected_branch}`. "
            f"The packet is not valid item evidence; final gate: "
            f"{GATE_LABELS.get(gate_code, 'ERROR')} ({gate_code}).",
            "",
        ]
    if checks:
        lines += ["| Check | Status | Detail |", "|---|---|---|"]
        for check in checks:
            lines.append(f"| `{check['name']}` | {check['status']} | {check['detail']} |")
        failures = [check for check in checks if check["status"] == "FAIL"]
        for check in failures:
            lines += [
                "",
                f"<details><summary>{check['name']} output</summary>",
                "",
                *fenced_block(check["output"][-4000:] or "(no output)"),
                "",
                "</details>",
            ]
    else:
        lines.append("Not run (`--no-check`).")
    lines += [
        "",
        gate_line,
        "Oracle: "
        f"{oracle['status']} — {' '.join(oracle['detail'].splitlines())}",
        "",
        "## Commits",
        "",
        *fenced_block(commits),
        "",
        "## Committed diff",
        "",
        *fenced_block(committed),
        "",
        "## Working tree",
        "",
        *fenced_block(status or "(clean)"),
        "",
        "### Uncommitted diff",
        "",
        *fenced_block(uncommitted),
        "",
        "## Human gates",
        "",
        "- [ ] The design and the scope were approved before implementation.",
        "- [ ] Expected values for rules/legality were frozen by a human.",
        "- [ ] `check` is green, or every skip is explained.",
        "- [ ] The council ran if this is a T2/T3/T4 item.",
        "- [ ] A human merges; there is no auto-merge.",
        "",
        "## Council triggers",
        "",
        "- Legality, rules, schema, cross-cutting or scope changes.",
        "- Any failure in the adversarial oracle.",
        "- Any new dependency, public output or data source.",
    ]
    body = "\n".join(lines)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body + "\n", encoding="utf-8")
        print(out)
    else:
        print(body)
    return gate_code


class FactoryArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = FactoryArgumentParser(description="Tiny software-factory CLI (spike)")
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="list the tracked backlog")
    list_cmd.add_argument("--all", action="store_true", help="include non-ready items")
    list_cmd.set_defaults(func=cmd_list)

    show = sub.add_parser("show", help="show one backlog item")
    show.add_argument("item")
    show.set_defaults(func=cmd_show)

    new = sub.add_parser("new", help="create a worktree for a ready item")
    new.add_argument("item")
    new.add_argument("--base", default="origin/main", help="git revision to base on")
    new.add_argument(
        "--worktree-dir",
        default=str(DEFAULT_WORKTREES),
        help="parent directory for worktrees (default: %(default)s)",
    )
    new.add_argument("--fetch", action="store_true", help="run git fetch origin first")
    new.add_argument("--no-data-link", action="store_true", help="do not symlink data/")
    new.add_argument("--force", action="store_true", help="ignore the WIP limit")
    new.set_defaults(func=cmd_new)

    review = sub.add_parser("review", help="move a doing item to review")
    review.add_argument("item")
    review.add_argument(
        "--packet",
        action="store_true",
        help="generate the review packet after the transition",
    )
    review.set_defaults(func=cmd_review)

    done = sub.add_parser("done", help="close a reviewed item and record metrics")
    done.add_argument("item")
    done.add_argument("--worktree")
    done.set_defaults(func=cmd_done)

    prove = sub.add_parser(
        "prove-red", help="prove a test fails on the base revision"
    )
    prove.add_argument("item")
    prove.add_argument(
        "--test", required=True, help="test path relative to the item worktree"
    )
    prove.add_argument("--base", default="origin/main")
    prove.add_argument("--worktree")
    prove.set_defaults(func=cmd_prove_red)

    status = sub.add_parser("status", help="show worktree state")
    status.add_argument("--worktree")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=cmd_status)

    check = sub.add_parser("check", help="run the local verification bundle")
    check.add_argument("--worktree")
    check.add_argument("--json", action="store_true")
    check.add_argument("--show-output", action="store_true", help="print failing output")
    check.add_argument(
        "--allow-skip",
        action="store_true",
        help="exit 0 when the only non-pass results are SKIPs",
    )
    check.set_defaults(func=cmd_check)

    oracle = sub.add_parser("oracle", help="run the adversarial legality oracle")
    oracle.add_argument("--worktree")
    oracle.add_argument("--json", action="store_true")
    oracle.set_defaults(func=cmd_oracle)

    packet = sub.add_parser("packet", help="build a review packet")
    packet.add_argument("item")
    packet.add_argument("--worktree")
    packet.add_argument("--base", default="origin/main", help="base revision for evidence")
    packet.add_argument("--out", help="write the packet to a file")
    packet.add_argument("--no-check", action="store_true", help="skip verification")
    packet.add_argument("--no-oracle", action="store_true", help="skip the oracle")
    packet.add_argument(
        "--allow-skip",
        action="store_true",
        help="exit 0 when the only non-pass results are SKIPs",
    )
    packet.add_argument(
        "--allow-unfrozen",
        action="store_true",
        help="accept a T3 oracle whose frozen_by is still a proposal",
    )
    packet.set_defaults(func=cmd_packet)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FactoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 - the CLI reports, never hides
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
