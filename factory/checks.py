"""Deterministic check bundle and gate results."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast

import quality
from common import (
    EXIT_ERROR,
    EXIT_FAIL,
    EXIT_NOT_RUN,
    EXIT_PASS,
    LINK_RE,
)
from config import ConfigError, load_config
from gitutil import require_worktree, resolve_worktree, run


def module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        return False


def run_check(
    name: str, cmd: list[str], cwd: Path, timeout: int = 300
) -> dict[str, str]:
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


def check_data_guard(cwd: Path) -> dict[str, str]:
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


def check_links(cwd: Path) -> dict[str, str]:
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


def collect_checks(cwd: Path) -> list[dict[str, str]]:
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
    checks: list[dict[str, str]] = []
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
            targets = sorted(
                str(path.relative_to(cwd))
                for path in (cwd / "factory").glob("*.py")
            )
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
    checks.append(quality.check_advisory(cwd, config))
    return checks


def gate_result(
    checks: Sequence[Mapping[str, object]], allow_skip: bool = False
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


def gate_counts(
    checks: Sequence[Mapping[str, object]]
) -> tuple[int, int, int, int]:
    statuses = [str(check.get("status", "")) for check in checks]
    passed = statuses.count("PASS")
    failed = statuses.count("FAIL")
    skipped = statuses.count("SKIP")
    return (passed, failed, skipped, len(statuses) - passed - failed - skipped)


def gate_summary(
    checks: Sequence[Mapping[str, object]], allow_skip: bool = False
) -> str:
    code, label = gate_result(checks, allow_skip)
    passed, failed, skipped, errors = gate_counts(checks)
    return (
        f"{passed} PASS, {failed} FAIL, {skipped} SKIP, {errors} ERROR — "
        f"{label} (exit {code})"
    )


def print_checks(
    checks: Sequence[Mapping[str, object]], show_output: bool = False
) -> None:
    print(f"{'CHECK':<18} {'STATUS':<6} DETAIL")
    for check in checks:
        print(
            f"{cast(str, check['name']):<18} "
            f"{cast(str, check['status']):<6} "
            f"{check['detail']}"
        )
        if show_output and check["status"] == "FAIL" and check["output"]:
            print()
            print(cast(str, check["output"]))
            print()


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
