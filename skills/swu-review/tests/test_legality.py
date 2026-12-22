#!/usr/bin/env python3
"""Focused legality tests for the new analysis pipeline.

``deck_model.build_deck`` preserves leader/base entries and counts, so both
CLIs consume the same raw structure and enforce "exactly one leader, exactly one
base".
"""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import (  # noqa: E402
    SYNTHETIC_CARD_DB,
    SYNTHETIC_CASE_DECK,
    SYNTHETIC_TEXT_DECK,
)

SKILL_DIR = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import analysis  # noqa: E402
from analysis import AnalysisDocument  # noqa: E402
from json_types import JsonDict  # noqa: E402

CASE = SYNTHETIC_CASE_DECK
CARD_DB = SYNTHETIC_CARD_DB
FIXED_TIME = "2026-01-01T00:00:00Z"


def build_from(deck: JsonDict) -> AnalysisDocument:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "deck.json"
        path.write_text(json.dumps(deck), encoding="utf-8")
        return cast(
            AnalysisDocument,
            analysis.build_analysis(
                path,
                card_db_path=CARD_DB,
                generated_at=FIXED_TIME,
            ),
        )


def load_case() -> JsonDict:
    return cast(JsonDict, json.loads(CASE.read_text(encoding="utf-8")))


def main_deck(deck: JsonDict) -> list[JsonDict]:
    return cast(list[JsonDict], deck["mainDeck"])


def entry_of_type(deck: JsonDict, type_name: str) -> JsonDict:
    for entry in main_deck(deck):
        card = cast(JsonDict, entry["card"])
        card_type = cast(JsonDict, card["type"])
        if card_type["name"] == type_name:
            return entry
    raise AssertionError(f"no {type_name} entry")


class LegalityTest(unittest.TestCase):
    def assert_illegal(self, out: AnalysisDocument, needle: str) -> None:
        self.assertFalse(out["legality"]["ok"])
        errors = " ".join(out["legality"]["errors"]).lower()
        self.assertIn(needle, errors, out["legality"]["errors"])

    def test_canonical_legality_checks_match_exact_order_and_details(
        self,
    ) -> None:
        out = build_from(load_case())
        self.assertEqual(
            out["legality"]["checks"],
            [
                {
                    "id": "unresolved",
                    "ok": True,
                    "detail": "All card references resolved",
                },
                {
                    "id": "leader",
                    "ok": True,
                    "detail": "Exactly one leader",
                },
                {
                    "id": "base",
                    "ok": True,
                    "detail": "Exactly one base",
                },
                {
                    "id": "secondleader",
                    "ok": True,
                    "detail": "No secondleader field",
                },
                {
                    "id": "leader_type",
                    "ok": True,
                    "detail": "Leader slot contains a Leader",
                },
                {
                    "id": "base_type",
                    "ok": True,
                    "detail": "Base slot contains a Base",
                },
                {
                    "id": "main_zone",
                    "ok": True,
                    "detail": "Draw deck contains no leader or base",
                },
                {
                    "id": "sideboard_zone",
                    "ok": True,
                    "detail": "Sideboard contains no leader or base",
                },
                {
                    "id": "deck_size",
                    "ok": True,
                    "detail": "Draw deck must be at least 50 cards (found: 50)",
                },
                {
                    "id": "sideboard_size",
                    "ok": True,
                    "detail": "Sideboard must be at most 10 cards (found: 0)",
                },
                {
                    "id": "copy_limit",
                    "ok": True,
                    "detail": "All identities within 3 copies",
                },
                {
                    "id": "premier_sets",
                    "ok": True,
                    "detail": "All cards from Premier sets",
                },
                {
                    "id": "suspended",
                    "ok": True,
                    "detail": "No suspended cards",
                },
            ],
        )
        self.assertEqual(out["legality"]["errors"], [])

    def test_duplicate_leader_entry_is_illegal(self) -> None:
        deck = load_case()
        main_deck(deck).append(copy.deepcopy(entry_of_type(deck, "Leader")))
        self.assert_illegal(build_from(deck), "leader")

    def test_leader_count_two_is_illegal(self) -> None:
        deck = load_case()
        entry_of_type(deck, "Leader")["count"] = 2
        self.assert_illegal(build_from(deck), "leader")

    def test_duplicate_base_entry_is_illegal(self) -> None:
        deck = load_case()
        main_deck(deck).append(copy.deepcopy(entry_of_type(deck, "Base")))
        self.assert_illegal(build_from(deck), "base")

    def test_base_count_two_is_illegal(self) -> None:
        deck = load_case()
        entry_of_type(deck, "Base")["count"] = 2
        self.assert_illegal(build_from(deck), "base")

    def test_leader_count_two_is_not_reported_as_one_copy(self) -> None:
        deck = load_case()
        entry_of_type(deck, "Leader")["count"] = 2
        out = build_from(deck)
        leader = out["deck"]["leader"]
        assert leader is not None
        self.assertEqual(leader["count"], 2)
        sheet = next(c for c in out["cards"] if c["zone"] == "leader")
        self.assertEqual(sheet["copies"], 2)

    def test_swudb_json_duplicate_leader_is_illegal(self) -> None:
        deck: JsonDict = {
            "leader": {"id": "HMW_900", "count": 2},
            "base": {"id": "HMW_899", "count": 1},
            "deck": [{"id": "HMW_001", "count": 3}],
            "sideboard": [],
        }
        self.assert_illegal(build_from(deck), "leader")

    def test_text_format_still_loads(self) -> None:
        out = cast(
            AnalysisDocument,
            analysis.build_analysis(
                SYNTHETIC_TEXT_DECK,
                card_db_path=CARD_DB,
                generated_at=FIXED_TIME,
            ),
        )
        self.assertIn("legality", out)
        self.assertEqual(out["input"]["format"], "text")
        self.assertTrue(out["legality"]["ok"], out["legality"]["errors"])


if __name__ == "__main__":
    unittest.main()
