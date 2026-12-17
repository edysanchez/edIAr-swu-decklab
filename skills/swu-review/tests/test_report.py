#!/usr/bin/env python3
"""Tests for the Markdown renderer.

The renderer is a pure view over ``analysis.json``. These tests pin two
properties that matter more than layout:

1. every section exists, in a fixed order;
2. no number is recomputed — mutating the JSON must change the report.
"""

import copy
import json
import sys
import unittest
from pathlib import Path
from typing import cast

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import SYNTHETIC_CARD_DB, SYNTHETIC_DECK  # noqa: E402

SKILL_DIR = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import analysis  # noqa: E402
import render_report  # noqa: E402  (fails first: RED)
from analysis import AnalysisDocument  # noqa: E402
from json_types import JsonDict  # noqa: E402

CASE = SYNTHETIC_DECK
CARD_DB = SYNTHETIC_CARD_DB
FIXED_TIME = "2026-01-01T00:00:00Z"

SECTIONS = [
    "## Provenance",
    "## Legality",
    "## Composition snapshot",
    "## Card sheets",
    "## Draw odds",
    "## Findings",
    "## Limitations",
]


def build() -> AnalysisDocument:
    return cast(
        AnalysisDocument,
        analysis.build_analysis(
            CASE,
            card_db_path=CARD_DB,
            generated_at=FIXED_TIME,
        ),
    )


def render(doc: AnalysisDocument) -> str:
    return render_report.render_report(cast(JsonDict, doc))


class ReportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.analysis = build()
        self.report = render(self.analysis)

    def test_sections_appear_in_order(self) -> None:
        positions = [self.report.index(heading) for heading in SECTIONS]
        self.assertEqual(positions, sorted(positions), positions)

    def test_title_names_the_leader(self) -> None:
        self.assertIn("# SWU Review", self.report)
        self.assertIn("Synthetic Leader", self.report)

    def test_provenance_is_reported_verbatim(self) -> None:
        self.assertIn(self.analysis["generated_at"], self.report)
        self.assertIn(self.analysis["db"]["data_as_of"], self.report)
        self.assertIn(self.analysis["db"]["schema_hash"], self.report)
        self.assertIn(self.analysis["input"]["sha256"], self.report)
        self.assertIn(self.analysis["rules_version"], self.report)

    def test_legality_errors_are_listed(self) -> None:
        broken = copy.deepcopy(self.analysis)
        broken["legality"]["ok"] = False
        broken["legality"]["errors"] = ["Draw deck must be at least 50 cards (found: 49)"]
        report = render(broken)
        self.assertIn("Draw deck must be at least 50 cards (found: 49)", report)

    def test_composition_numbers_come_from_json(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        mutated["composition"]["n"] = 49
        mutated["composition"]["arenas"]["space_pct"] = 12.3
        mutated["composition"]["price"]["total"] = 99.99
        report = render(mutated)

        self.assertIn("| Main deck | 49 |", report)
        self.assertIn("12.3", report)
        self.assertIn("99.99", report)

    def test_curve_uses_json_percentages(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        mutated["composition"]["curve_pct"]["2"] = 36.0
        report = render(mutated)
        self.assertIn("36.0", report)

    def test_card_sheets_include_names_and_flags(self) -> None:
        self.assertIn("Synthetic Leader", self.report)
        self.assertIn("Synthetic Base", self.report)
        self.assertIn("Synthetic Unit 01", self.report)

        sheet = next(c for c in self.analysis["cards"] if c["identity"] == "Synthetic Unit 01")
        self.assertIn("flags", sheet)

    def test_missing_text_is_explicit_and_never_invented(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        card = next(c for c in mutated["cards"] if c["zone"] == "main")
        card["text"] = None
        card["text_status"] = "missing"
        report = render(mutated)

        self.assertIn("Text missing from local database", report)
        self.assertNotIn("frontText", report)

    def test_empty_text_is_explicit(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        card = next(c for c in mutated["cards"] if c["zone"] == "main")
        card["text"] = ""
        card["text_status"] = "present"
        report = render(mutated)

        self.assertIn("No card text in local database", report)
        self.assertNotIn("> \n", report)

    def test_card_sheets_nest_under_zone_headings(self) -> None:
        self.assertIn("### Leader", self.report)
        self.assertIn("#### Synthetic Leader", self.report)
        self.assertIn("#### Synthetic Unit 01", self.report)

    def test_missing_numeric_stats_render_as_dash(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        base = next(c for c in mutated["cards"] if c["zone"] == "base")
        base["cost"] = None
        base["power"] = None
        report = render(mutated)
        self.assertIn("| Cost | — |", report)
        self.assertIn("| Power | — |", report)

    def test_draw_odds_table_uses_json_values(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        mutated["draw_odds"]["per_card"][0]["p"][0] = 11.1
        report = render(mutated)
        self.assertIn("11.1", report)

    def test_finding_evidence_is_rendered(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        mutated["findings"] = [{
            "id": "arena-imbalance",
            "severity": "warning",
            "category": "composition",
            "statement": "Synthetic finding.",
            "evidence": {
                "metric_path": "composition.arenas.space_pct",
                "value": 2,
                "denominator": 39,
                "pct": 5.1,
                "threshold": {"op": "<", "value": 15, "unit": "pct_of_unit_slots"},
                "cards": [{"identity": "Synthetic Unit 01", "copies": 2}],
            },
            "source": {
                "kind": "threshold",
                "registry": "reference/findings.md#arena-imbalance",
                "version": "1",
            },
        }]
        report = render(mutated)
        self.assertIn("arena-imbalance", report)
        self.assertIn("Synthetic Unit 01", report)
        self.assertIn("5.1", report)

    def test_limitations_section_lists_every_id(self) -> None:
        for limitation in self.analysis["limitations"]:
            self.assertIn(limitation["id"], self.report)

    def test_out_of_scope_is_listed(self) -> None:
        self.assertIn("## Out of scope", self.report)
        for item in self.analysis["out_of_scope"]:
            self.assertIn(item["id"], self.report)

    def test_data_health_banner_precedes_sections(self) -> None:
        self.assertIn("Data health", self.report)
        self.assertLess(self.report.index("Data health"), self.report.index("## Provenance"))

    def test_blocking_limitation_is_called_out(self) -> None:
        mutated = copy.deepcopy(self.analysis)
        mutated["limitations"].append({
            "id": "synthetic-blocker",
            "category": "data",
            "impact": "blocking",
            "statement": "Synthetic blocking limitation.",
            "affects": ["composition"],
            "detail": "",
            "mitigation": "",
        })
        report = render(mutated)
        self.assertIn("synthetic-blocker", report)
        self.assertIn("blocking", report)

    def test_render_is_deterministic(self) -> None:
        first = render(self.analysis)
        second = render(copy.deepcopy(self.analysis))
        self.assertEqual(first, second)

    def test_render_does_not_mutate_input(self) -> None:
        before = json.dumps(self.analysis, sort_keys=True)
        render(self.analysis)
        after = json.dumps(self.analysis, sort_keys=True)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
