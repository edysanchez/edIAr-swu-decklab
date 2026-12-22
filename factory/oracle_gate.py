"""Oracle case discovery and gate integration."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import common
from common import EXIT_ERROR, EXIT_FAIL, EXIT_NOT_RUN, EXIT_PASS
from gitutil import ensure_control, require_worktree, resolve_worktree, run


def oracle_cases_path() -> Path:
    env = os.environ.get("FACTORY_ORACLE_CASES")
    return Path(env).expanduser() if env else common.ORACLE_CASES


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
    runner = common.FACTORY_DIR / "oracle.py"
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
    proc = run(cmd, cwd=common.ROOT)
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
    item: Mapping[str, object],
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
    runner = common.FACTORY_DIR / "oracle.py"
    cases = oracle_cases_path()
    if not runner.exists() or not cases.exists():
        return {"status": "not installed", "detail": "no oracle integration"}
    meta = oracle_cases_meta(cases)
    if meta is None:
        return {"status": "error", "detail": "cannot read the oracle cases"}
    available, frozen_by = meta
    declared = {
        str(case) for case in cast(list[object], item.get("oracle", []))
    }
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
        cwd=common.ROOT,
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
