"""Advisory-count ratchet shared by factory check and CI.

The gate is total-only; import-sorting and complexity counts are informational.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from common import EXIT_ERROR, EXIT_FAIL, EXIT_NOT_RUN, EXIT_PASS
from config import FactoryConfig, load_config
from gitutil import run


class QualityError(ValueError):
    """Invalid quality baseline."""


@dataclass(frozen=True)
class Baseline:
    total: int
    import_sorting: int
    complexity: int


def load_baseline(path: Path) -> Baseline:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise QualityError(f"{path}: cannot read baseline: {exc}") from exc
    if not isinstance(payload, dict):
        raise QualityError(f"{path}: baseline must be an object")
    values: dict[str, int] = {}
    for key in ("total", "import_sorting", "complexity"):
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise QualityError(f"{path}: {key} must be a non-negative integer")
        values[key] = value
    if values["total"] != values["import_sorting"] + values["complexity"]:
        raise QualityError(
            f"{path}: total must equal import_sorting + complexity"
        )
    return Baseline(**values)


def summarize(findings: list[dict[str, Any]]) -> dict[str, int]:
    imports = sum(1 for finding in findings if finding.get("code") == "I001")
    return {
        "total": len(findings),
        "import_sorting": imports,
        "complexity": len(findings) - imports,
    }


def evaluate(summary: dict[str, int], baseline: Baseline) -> dict[str, str]:
    detail = (
        f"{summary['total']} total "
        f"({summary['import_sorting']} import-sorting, "
        f"{summary['complexity']} complexity); baseline {baseline.total}"
    )
    if summary["total"] > baseline.total:
        return {
            "status": "FAIL",
            "detail": f"advisory increased: {detail}",
        }
    if summary["total"] < baseline.total:
        return {
            "status": "PASS",
            "detail": f"advisory decreased: {detail}; update the baseline",
        }
    return {"status": "PASS", "detail": f"advisory unchanged: {detail}"}


def _result(status: str, detail: str, output: str = "") -> dict[str, Any]:
    return {
        "name": "quality-advisory",
        "status": status,
        "detail": detail,
        "output": output,
    }


def _run_advisory(
    command: tuple[str, ...], cwd: Path
) -> tuple[subprocess.CompletedProcess[str] | None, dict[str, Any] | None]:
    try:
        return run(list(command), cwd=cwd), None
    except FileNotFoundError:
        return None, _result(
            "SKIP", "advisory command not available; install .[dev]"
        )
    except subprocess.TimeoutExpired:
        return None, _result("ERROR", "advisory command timed out")
    except OSError as exc:
        return None, _result("ERROR", f"cannot run advisory command: {exc}")


def check_advisory(cwd: Path, config: FactoryConfig) -> dict[str, Any]:
    quality = config.quality
    if not quality.advisory_command or not quality.baseline:
        return _result("SKIP", "no quality advisory configured")
    try:
        baseline = load_baseline(cwd / quality.baseline)
    except QualityError as exc:
        return _result("ERROR", str(exc))
    proc, error = _run_advisory(quality.advisory_command, cwd)
    if error is not None:
        return error
    assert proc is not None
    output = (proc.stdout + "\n" + proc.stderr).strip()
    missing_module = (
        proc.returncode == 1
        and not proc.stdout.strip()
        and "No module named" in proc.stderr
    )
    if proc.returncode not in {0, 1} or missing_module:
        status = "SKIP" if missing_module else "ERROR"
        detail = (
            "advisory command not available; install .[dev]"
            if missing_module
            else f"advisory command exited {proc.returncode}"
        )
        return _result(status, detail, output)
    try:
        findings = json.loads(proc.stdout)
        if not isinstance(findings, list) or not all(
            isinstance(finding, dict) for finding in findings
        ):
            raise ValueError("advisory output must be a list of findings")
    except (json.JSONDecodeError, ValueError) as exc:
        return _result("ERROR", f"invalid advisory output: {exc}", output)
    verdict = evaluate(summarize(findings), baseline)
    return _result(verdict["status"], verdict["detail"], output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the advisory baseline")
    parser.add_argument("--check", action="store_true", help="run the advisory check")
    parser.add_argument("--worktree", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    cwd = Path(args.worktree).expanduser().resolve() if args.worktree else Path.cwd()
    try:
        result = check_advisory(cwd, load_config(cwd))
    except ValueError as exc:
        print(exc)
        return EXIT_ERROR
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['name']}: {result['status']} — {result['detail']}")
        if result["status"] in {"FAIL", "ERROR"} and result["output"]:
            print(result["output"])
    return {
        "PASS": EXIT_PASS,
        "FAIL": EXIT_FAIL,
        "SKIP": EXIT_NOT_RUN,
        "ERROR": EXIT_ERROR,
    }.get(result["status"], EXIT_ERROR)


if __name__ == "__main__":
    raise SystemExit(main())
