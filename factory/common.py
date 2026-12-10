"""Shared constants and errors for the factory CLI."""

from __future__ import annotations

import os
import re
from pathlib import Path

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
