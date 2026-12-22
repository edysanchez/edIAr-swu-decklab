"""Advisory-count ratchet shared by factory check and CI.

The ratchet is per-category: any category above its baseline fails, even when
the total falls. The ratchet treats uncategorised codes as ERROR, never
complexity; ``--findings`` renders them as ``other``.
``--findings <path>`` renders the CI findings file; ``--summary-line <path>``
renders the one-line CI summary; the ratchet stays a separate gate.
``{python}`` in the configured command resolves to the running interpreter.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from common import EXIT_ERROR, EXIT_FAIL, EXIT_NOT_RUN, EXIT_PASS
from config import FactoryConfig, load_config
from gitutil import run

IMPORT_CODES = frozenset({"I001", "I002"})
COMPLEXITY_CODES = frozenset(
    {"C901", "PLR0911", "PLR0912", "PLR0913", "PLR0915"}
)
KNOWN_CODES = IMPORT_CODES | COMPLEXITY_CODES
MISSING_CODE = "<missing>"
PYTHON_TOKEN = "{python}"
SUMMARY_PREFIX = "# ruff-advisory-summary: "
EXIT_CODES = {
    "PASS": EXIT_PASS,
    "FAIL": EXIT_FAIL,
    "SKIP": EXIT_NOT_RUN,
    "ERROR": EXIT_ERROR,
}


class QualityError(ValueError):
    """Invalid quality baseline or advisory command."""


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


def classify(code: object) -> str:
    if isinstance(code, str):
        if code in IMPORT_CODES:
            return "import_sorting"
        if code in COMPLEXITY_CODES:
            return "complexity"
    return "other"


def _code_label(code: object) -> str:
    if code is None or code == "":
        return MISSING_CODE
    if isinstance(code, str):
        return code
    return repr(code)


def unknown_codes(findings: Sequence[Mapping[str, object]]) -> list[str]:
    labels: dict[str, str] = {}
    for finding in findings:
        code = finding.get("code")
        if classify(code) != "other":
            continue
        label = _code_label(code)
        location = finding.get("location")
        if not isinstance(location, dict):
            location = {}
        filename = finding.get("filename")
        row = location.get("row")
        if isinstance(filename, str) and isinstance(row, int):
            labels.setdefault(label, f"{label} at {filename}:{row}")
        else:
            labels.setdefault(label, label)
    return sorted(labels.values())


def summarize(findings: Sequence[Mapping[str, object]]) -> dict[str, int]:
    summary = {
        "total": len(findings),
        "import_sorting": 0,
        "complexity": 0,
        "other": 0,
    }
    for finding in findings:
        summary[classify(finding.get("code"))] += 1
    return summary


def evaluate(summary: dict[str, int], baseline: Baseline) -> dict[str, str]:
    other = summary.get("other", 0)
    if other:
        return {
            "status": "ERROR",
            "detail": (
                f"{other} uncategorised findings; "
                "the ratchet needs a classification"
            ),
        }
    detail = (
        f"{summary['total']} total "
        f"({summary['import_sorting']} import-sorting, "
        f"{summary['complexity']} complexity); "
        f"baseline {baseline.total}"
    )
    failures = []
    if summary["import_sorting"] > baseline.import_sorting:
        failures.append(
            f"import-sorting {summary['import_sorting']} > "
            f"{baseline.import_sorting}"
        )
    if summary["complexity"] > baseline.complexity:
        failures.append(
            f"complexity {summary['complexity']} > {baseline.complexity}"
        )
    if failures:
        return {
            "status": "FAIL",
            "detail": f"category above baseline: {', '.join(failures)}; {detail}",
        }
    if summary["total"] > baseline.total:
        return {
            "status": "FAIL",
            "detail": f"advisory total {summary['total']} > {baseline.total}",
        }
    if summary["total"] < baseline.total:
        return {
            "status": "PASS",
            "detail": f"advisory decreased: {detail}; update the baseline",
        }
    return {"status": "PASS", "detail": f"advisory unchanged: {detail}"}


def resolve_command(command: tuple[str, ...]) -> tuple[str, ...]:
    resolved: list[str] = []
    for part in command:
        if part == PYTHON_TOKEN:
            resolved.append(sys.executable)
        elif part.startswith("{") and part.endswith("}"):
            raise QualityError(f"unknown command placeholder: {part}")
        else:
            resolved.append(part)
    return tuple(resolved)


def render_summary_line(summary: dict[str, int]) -> str:
    return (
        f"**{summary['import_sorting']}** import-sorting · "
        f"**{summary['complexity']}** complexity · "
        f"**{summary.get('other', 0)}** other"
    )


def read_summary(path: Path) -> dict[str, int]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise QualityError(f"{path}: cannot read findings: {exc}") from exc
    line = next(
        (line for line in text.splitlines() if line.startswith(SUMMARY_PREFIX)),
        None,
    )
    if line is None:
        raise QualityError(f"{path}: missing {SUMMARY_PREFIX.strip()}")
    try:
        payload = json.loads(line[len(SUMMARY_PREFIX):])
    except json.JSONDecodeError as exc:
        raise QualityError(f"{path}: invalid summary: {exc}") from exc
    if not isinstance(payload, dict):
        raise QualityError(f"{path}: summary must be an object")
    values: dict[str, int] = {}
    for key in ("total", "import_sorting", "complexity"):
        value = payload.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise QualityError(f"{path}: {key} must be a non-negative integer")
        values[key] = value
    other = payload.get("other", 0)
    if isinstance(other, bool) or not isinstance(other, int) or other < 0:
        raise QualityError(f"{path}: other must be a non-negative integer")
    values["other"] = other
    return values


def render_findings(
    findings: Sequence[Mapping[str, object]],
    summary: dict[str, int],
    cwd: Path | None = None,
) -> str:
    header = SUMMARY_PREFIX + json.dumps(summary, sort_keys=True)
    lines = [header, ""]
    for finding in findings:
        filename = finding.get("filename", "?")
        if (
            cwd is not None
            and isinstance(filename, str)
            and os.path.isabs(filename)
        ):
            try:
                filename = os.path.relpath(filename, cwd)
            except ValueError:
                pass
        location = finding.get("location")
        if not isinstance(location, dict):
            location = {}
        lines.append(
            f"{filename}:"
            f"{location.get('row', 0)}:{location.get('column', 0)}: "
            f"{_code_label(finding.get('code'))} "
            f"{finding.get('message', '')}"
        )
    return "\n".join(lines).rstrip() + "\n"


def _result(status: str, detail: str, output: str = "") -> dict[str, str]:
    return {
        "name": "quality-advisory",
        "status": status,
        "detail": detail,
        "output": output,
    }


def _run_advisory(
    command: tuple[str, ...], cwd: Path
) -> tuple[subprocess.CompletedProcess[str] | None, dict[str, str] | None]:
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


def collect_findings(
    cwd: Path, config: FactoryConfig
) -> tuple[list[Mapping[str, object]] | None, str, dict[str, str] | None]:
    quality = config.quality
    if not quality.advisory_command:
        return None, "", _result("SKIP", "no quality advisory configured")
    try:
        command = resolve_command(quality.advisory_command)
    except QualityError as exc:
        return None, "", _result("ERROR", str(exc))
    proc, error = _run_advisory(command, cwd)
    if error is not None:
        return None, "", error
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
        return None, output, _result(status, detail, output)
    try:
        parsed = cast(object, json.loads(proc.stdout))
        if not isinstance(parsed, list) or not all(
            isinstance(finding, dict)
            for finding in cast(list[object], parsed)
        ):
            raise ValueError("advisory output must be a list of findings")
        findings = cast(list[Mapping[str, object]], parsed)
    except (json.JSONDecodeError, ValueError) as exc:
        return None, output, _result(
            "ERROR", f"invalid advisory output: {exc}", output
        )
    return findings, output, None


def check_advisory(cwd: Path, config: FactoryConfig) -> dict[str, str]:
    quality = config.quality
    if not quality.advisory_command or not quality.baseline:
        return _result("SKIP", "no quality advisory configured")
    try:
        baseline = load_baseline(cwd / quality.baseline)
    except QualityError as exc:
        return _result("ERROR", str(exc))
    findings, output, error = collect_findings(cwd, config)
    if error is not None:
        return error
    assert findings is not None
    unknown = unknown_codes(findings)
    if unknown:
        return _result(
            "ERROR",
            f"uncategorised advisory codes: {', '.join(unknown)}",
            output,
        )
    verdict = evaluate(summarize(findings), baseline)
    return _result(verdict["status"], verdict["detail"], output)


def _run_summary_line(cwd: Path, path: Path) -> int:
    if not path.is_absolute():
        path = cwd / path
    try:
        summary = read_summary(path)
    except QualityError as exc:
        print(exc, file=sys.stderr)
        return EXIT_ERROR
    print(render_summary_line(summary))
    return EXIT_PASS


def _run_findings(cwd: Path, config: FactoryConfig, path: Path) -> int:
    findings, _output, error = collect_findings(cwd, config)
    if error is not None:
        print(f"{error['name']}: {error['status']} — {error['detail']}")
        if error["output"]:
            print(error["output"])
        return EXIT_CODES.get(error["status"], EXIT_ERROR)
    assert findings is not None
    try:
        path.write_text(
            render_findings(findings, summarize(findings), cwd),
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"cannot write findings file: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(f"wrote {path}")
    return EXIT_PASS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the advisory baseline")
    parser.add_argument("--check", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--worktree", default=None)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--findings",
        default=None,
        metavar="PATH",
        help="write the rendered findings file and exit",
    )
    parser.add_argument(
        "--summary-line",
        default=None,
        metavar="PATH",
        help="print the one-line summary from a findings file",
    )
    args = parser.parse_args(argv)
    if args.check:
        print(
            "--check is no longer needed; run quality.py without it",
            file=sys.stderr,
        )
        return EXIT_ERROR
    cwd = Path(args.worktree).expanduser().resolve() if args.worktree else Path.cwd()
    if args.summary_line:
        return _run_summary_line(
            cwd, Path(args.summary_line).expanduser()
        )
    try:
        config = load_config(cwd)
    except ValueError as exc:
        print(exc)
        return EXIT_ERROR
    if args.findings:
        out = Path(args.findings).expanduser()
        if not out.is_absolute():
            out = cwd / out
        return _run_findings(cwd, config, out)
    try:
        result = check_advisory(cwd, config)
    except ValueError as exc:
        print(exc)
        return EXIT_ERROR
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['name']}: {result['status']} — {result['detail']}")
        if result["status"] in {"FAIL", "ERROR"} and result["output"]:
            print(result["output"])
    return EXIT_CODES.get(result["status"], EXIT_ERROR)


if __name__ == "__main__":
    raise SystemExit(main())
