#!/usr/bin/env python3
"""Differential legality tests for the two CLIs.

Both ``validate_deck`` and ``swu_analyze`` must agree on the same Premier
rules. The cases mirror the adversarial oracle without needing real card data.
"""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import (  # noqa: E402
    SYNTHETIC_CARD_DB,
    SYNTHETIC_CASE_DECK,
    SYNTHETIC_TEXT_DECK,
)

SCRIPTS_DIR = TESTS_DIR.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import analysis  # noqa: E402
import deck_model as dm  # noqa: E402
import swu_cards  # noqa: E402
import validate_deck  # noqa: E402
from analysis import AnalysisDocument  # noqa: E402
from card_resolver import CardIndex  # noqa: E402
from json_types import JsonDict  # noqa: E402

FIXED_TIME = "2026-01-01T00:00:00Z"
ParityResult = tuple[bool, list[str], bool, list[str]]


def load_case() -> JsonDict:
    return cast(JsonDict, json.loads(SYNTHETIC_CASE_DECK.read_text(encoding="utf-8")))


def synthetic_swudb_deck() -> JsonDict:
    """A legal 50-card synthetic SWUDB deck with a Leader and a Base."""
    return cast(JsonDict, {
        "leader": {"id": "HMW_900", "count": 1},
        "base": {"id": "HMW_899", "count": 1},
        "deck": [
            {"id": f"HMW_{index}", "count": 3}
            for index in range(1, 17)
        ]
        + [{"id": "JTL_1", "count": 2}],
        "sideboard": [],
    })


def synthetic_flat_deck(leader_count: int = 1) -> list[JsonDict]:
    """A legal 50-card flat list, with a configurable leader count."""
    return cast(list[JsonDict], [
        {
            "type": "Leader",
            "name": "Synthetic Leader",
            "subtitle": "Prime",
            "count": leader_count,
        },
        {
            "type": "Base",
            "name": "Synthetic Base",
            "subtitle": "Endor",
            "count": 1,
        },
        *[
            {
                "type": "Unit",
                "name": f"Synthetic Unit {index:02d}",
                "subtitle": "",
                "count": 3,
            }
            for index in range(1, 17)
        ],
        {
            "type": "Unit",
            "name": "Synthetic Villain Unit",
            "subtitle": "",
            "count": 2,
        },
    ])


def main_deck(deck: JsonDict) -> list[JsonDict]:
    return cast(list[JsonDict], deck["mainDeck"])


def entry_of_type(deck: JsonDict, type_name: str) -> JsonDict:
    for entry in main_deck(deck):
        card = cast(JsonDict, entry["card"])
        card_type = cast(JsonDict, card["type"])
        if card_type["name"] == type_name:
            return entry
    raise AssertionError(f"no {type_name} entry")


def write_deck(deck: JsonDict | list[JsonDict]) -> Path:
    handle = tempfile.NamedTemporaryFile(
        "w",
        suffix=".json",
        delete=False,
        encoding="utf-8",
    )
    json.dump(deck, handle)
    handle.close()
    return Path(handle.name)


def write_text(content: str) -> Path:
    handle = tempfile.NamedTemporaryFile(
        "w",
        suffix=".txt",
        delete=False,
        encoding="utf-8",
    )
    handle.write(content)
    handle.close()
    return Path(handle.name)


class LegalityParityTest(unittest.TestCase):
    def _run_both_path(self, path: Path) -> ParityResult:
        card_db = swu_cards.load_swu_cards(SYNTHETIC_CARD_DB)
        with mock.patch.object(
            swu_cards,
            "load_swu_cards",
            return_value=card_db,
        ):
            valid, errors, _ = validate_deck.validate_deck(path, verbose=False)
        result = cast(
            AnalysisDocument,
            analysis.build_analysis(
                path,
                card_db_path=SYNTHETIC_CARD_DB,
                generated_at=FIXED_TIME,
            ),
        )
        legality = result["legality"]
        return valid, errors, legality["ok"], legality["errors"]

    def _run_both(self, deck: JsonDict | list[JsonDict]) -> ParityResult:
        path = write_deck(deck)
        self.addCleanup(path.unlink)
        return self._run_both_path(path)

    def _assert_illegal(self, result: ParityResult, needle: str) -> None:
        valid, errors, legality_ok, legality_errors = result
        self.assertFalse(valid, errors)
        self.assertFalse(legality_ok, legality_errors)
        self.assertEqual(valid, legality_ok)
        self.assertIn(needle, " ".join(errors).lower())
        self.assertIn(needle, " ".join(legality_errors).lower())

    def _assert_legal(self, result: ParityResult) -> None:
        valid, errors, legality_ok, legality_errors = result
        self.assertTrue(valid, errors)
        self.assertTrue(legality_ok, legality_errors)
        self.assertEqual(valid, legality_ok)

    def assert_both_illegal(
        self,
        deck: JsonDict | list[JsonDict],
        needle: str,
    ) -> None:
        self._assert_illegal(self._run_both(deck), needle)

    def assert_both_illegal_path(self, path: Path, needle: str) -> None:
        self._assert_illegal(self._run_both_path(path), needle)

    def assert_both_legal(self, deck: JsonDict | list[JsonDict]) -> None:
        self._assert_legal(self._run_both(deck))

    def test_deck_model_preserves_zones_and_resolution(self) -> None:
        card_db = swu_cards.load_swu_cards(SYNTHETIC_CARD_DB)
        index = CardIndex(card_db)

        case = dm.build_deck(
            SYNTHETIC_CASE_DECK.read_text(encoding="utf-8"), index
        )
        self.assertEqual(case.format, "case")
        self.assertEqual(len(case.leaders), 1)
        self.assertEqual(len(case.bases), 1)
        self.assertFalse(case.unresolved)
        self.assertEqual(case.leaders[0].count, 1)
        self.assertEqual(case.leaders[0].identity, ("Synthetic Leader", "Prime"))

        swudb = dm.build_deck(json.dumps(synthetic_swudb_deck()), index)
        self.assertEqual(swudb.format, "swudb_json")
        self.assertEqual(swudb.leaders[0].identity, ("Synthetic Leader", "Prime"))

    def test_case_deck_is_legal_in_both(self) -> None:
        self.assert_both_legal(load_case())

    def test_synthetic_swudb_deck_is_legal_in_both(self) -> None:
        self.assert_both_legal(synthetic_swudb_deck())

    def test_flat_deck_is_legal_in_both(self) -> None:
        self.assert_both_legal(synthetic_flat_deck())

    def test_empty_subtitle_resolves_by_set_number(self) -> None:
        card_db = swu_cards.load_swu_cards(SYNTHETIC_CARD_DB)
        key = validate_deck.resolve_card(
            {
                "name": "Synthetic Base",
                "subtitle": "",
                "set": "HMW",
                "number": "899",
            },
            card_db,
        )
        self.assertEqual(key, ("Synthetic Base", "Endor"))

    def test_unit_in_base_slot_with_empty_subtitle_is_illegal_in_both(self) -> None:
        deck = load_case()
        base = entry_of_type(deck, "Base")
        base["card"] = {
            "title": "Synthetic Twin",
            "subtitle": "",
            "expansion": {"code": "HMW"},
            "cardNumber": 20,
            "type": {"name": "Base"},
        }
        self.assert_both_illegal(deck, "base slot")

    def test_leader_in_sideboard_with_empty_subtitle_is_illegal_in_both(self) -> None:
        deck = load_case()
        deck["sideboard"] = [
            {
                "count": 1,
                "card": {
                    "title": "Synthetic Leader",
                    "subtitle": "",
                    "expansion": {"code": "HMW"},
                    "cardNumber": 900,
                    "type": {"name": "Leader"},
                },
            }
        ]
        self.assert_both_illegal(deck, "sideboard")

    def test_leader_in_draw_deck_with_empty_subtitle_is_illegal_in_both(self) -> None:
        deck = load_case()
        main_deck(deck).append(
            {
                "count": 1,
                "card": {
                    "title": "Synthetic Leader",
                    "subtitle": "",
                    "expansion": {"code": "HMW"},
                    "cardNumber": 900,
                    "type": {"name": "Unit"},
                },
            }
        )
        self.assert_both_illegal(deck, "draw deck")

    def test_fake_card_is_illegal_in_both(self) -> None:
        deck = load_case()
        main_deck(deck).append(
            {
                "count": 1,
                "card": {
                    "title": "Fake Card",
                    "subtitle": "",
                    "type": {"name": "Unit"},
                },
            }
        )
        self.assert_both_illegal(deck, "resolve")

    def test_leader_count_two_is_illegal_in_both(self) -> None:
        deck = load_case()
        entry_of_type(deck, "Leader")["count"] = 2
        self.assert_both_illegal(deck, "leader")

    def test_base_count_two_is_illegal_in_both(self) -> None:
        deck = load_case()
        entry_of_type(deck, "Base")["count"] = 2
        self.assert_both_illegal(deck, "base")

    def test_text_leader_count_two_is_illegal_in_both(self) -> None:
        content = SYNTHETIC_TEXT_DECK.read_text(encoding="utf-8").replace(
            "1 | Synthetic Leader | Prime",
            "2 | Synthetic Leader | Prime",
        )
        path = write_text(content)
        self.addCleanup(path.unlink)
        self.assert_both_illegal_path(path, "leader")

    def test_text_duplicate_leader_is_illegal_in_both(self) -> None:
        content = SYNTHETIC_TEXT_DECK.read_text(encoding="utf-8").replace(
            "1 | Synthetic Leader | Prime",
            "1 | Synthetic Leader | Prime\n1 | Synthetic Leader | Prime",
            1,
        )
        path = write_text(content)
        self.addCleanup(path.unlink)
        self.assert_both_illegal_path(path, "leader")

    def test_text_duplicate_base_is_illegal_in_both(self) -> None:
        content = SYNTHETIC_TEXT_DECK.read_text(encoding="utf-8").replace(
            "1 | Synthetic Base | Endor",
            "1 | Synthetic Base | Endor\n1 | Synthetic Base | Endor",
            1,
        )
        path = write_text(content)
        self.addCleanup(path.unlink)
        self.assert_both_illegal_path(path, "base")

    def test_text_malformed_leader_is_illegal_in_both(self) -> None:
        content = SYNTHETIC_TEXT_DECK.read_text(encoding="utf-8").replace(
            "1 | Synthetic Leader | Prime",
            "1 | Totally Fake Leader | Nope\n1 | Synthetic Leader | Prime",
            1,
        )
        path = write_text(content)
        self.addCleanup(path.unlink)
        self.assert_both_illegal_path(path, "leader")

    def test_flat_leader_count_two_is_illegal_in_both(self) -> None:
        self.assert_both_illegal(synthetic_flat_deck(2), "leader")

    def test_unit_in_leader_slot_is_illegal_in_both(self) -> None:
        deck = synthetic_swudb_deck()
        deck["leader"] = {"id": "HMW_1", "count": 1}
        self.assert_both_illegal(deck, "leader slot")

    def test_leader_in_sideboard_is_illegal_in_both(self) -> None:
        deck = load_case()
        leader = entry_of_type(deck, "Leader")
        sideboard = cast(list[JsonDict], deck.setdefault("sideboard", []))
        sideboard.append(copy.deepcopy(leader))
        self.assert_both_illegal(deck, "sideboard")

    def test_secondleader_is_illegal_in_both(self) -> None:
        deck = load_case()
        deck["secondleader"] = {"id": "ASH_011"}
        self.assert_both_illegal(deck, "secondleader")

    def test_empty_secondleader_is_illegal_in_both(self) -> None:
        deck = load_case()
        deck["secondleader"] = {}
        self.assert_both_illegal(deck, "secondleader")

    def test_malformed_key_is_illegal_in_both(self) -> None:
        deck = synthetic_swudb_deck()
        deck["leader"] = {"key": None, "count": 1}
        self.assert_both_illegal(deck, "leader")

    def test_zero_count_is_illegal_in_both(self) -> None:
        deck = load_case()
        main_deck(deck)[0]["count"] = 0
        self.assert_both_illegal(deck, "resolve")


if __name__ == "__main__":
    unittest.main()
