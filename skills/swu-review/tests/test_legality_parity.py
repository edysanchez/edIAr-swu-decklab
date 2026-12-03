#!/usr/bin/env python3
"""Differential legality tests for the two CLIs.

Both ``validate_deck`` and ``swu_analyze`` must agree on the same Premier
rules. The cases mirror the adversarial oracle without needing real card data.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import SYNTHETIC_CARD_DB, SYNTHETIC_CASE_DECK  # noqa: E402

SCRIPTS_DIR = TESTS_DIR.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import analysis  # noqa: E402
import swu_cards  # noqa: E402
import validate_deck  # noqa: E402

FIXED_TIME = "2026-01-01T00:00:00Z"


def load_case():
    return json.loads(SYNTHETIC_CASE_DECK.read_text(encoding="utf-8"))


def synthetic_swudb_deck():
    """A legal 50-card synthetic SWUDB deck with a Leader and a Base."""
    return {
        "leader": {"id": "HMW_900", "count": 1},
        "base": {"id": "HMW_899", "count": 1},
        "deck": [
            {"id": f"HMW_{index}", "count": 3}
            for index in range(1, 17)
        ]
        + [{"id": "JTL_1", "count": 2}],
        "sideboard": [],
    }


def entry_of_type(deck, type_name):
    return next(
        entry
        for entry in deck["mainDeck"]
        if entry["card"]["type"]["name"] == type_name
    )


def write_deck(deck):
    handle = tempfile.NamedTemporaryFile(
        "w",
        suffix=".json",
        delete=False,
        encoding="utf-8",
    )
    json.dump(deck, handle)
    handle.close()
    return Path(handle.name)


class LegalityParityTest(unittest.TestCase):
    def _run_both(self, deck):
        path = write_deck(deck)
        self.addCleanup(path.unlink)
        card_db = swu_cards.load_swu_cards(SYNTHETIC_CARD_DB)
        with mock.patch.object(
            validate_deck.sc,
            "load_swu_cards",
            return_value=card_db,
        ):
            valid, errors, _ = validate_deck.validate_deck(path, verbose=False)
        result = analysis.build_analysis(
            path,
            card_db_path=SYNTHETIC_CARD_DB,
            generated_at=FIXED_TIME,
        )
        legality = result["legality"]
        return valid, errors, legality["ok"], legality["errors"]

    def assert_both_illegal(self, deck, needle):
        valid, errors, legality_ok, legality_errors = self._run_both(deck)
        self.assertFalse(valid, errors)
        self.assertFalse(legality_ok, legality_errors)
        self.assertEqual(valid, legality_ok)
        self.assertIn(needle, " ".join(errors).lower())
        self.assertIn(needle, " ".join(legality_errors).lower())

    def assert_both_legal(self, deck):
        valid, errors, legality_ok, legality_errors = self._run_both(deck)
        self.assertTrue(valid, errors)
        self.assertTrue(legality_ok, legality_errors)
        self.assertEqual(valid, legality_ok)

    def test_synthetic_swudb_deck_is_legal_in_both(self):
        self.assert_both_legal(synthetic_swudb_deck())

    def test_leader_count_two_is_illegal_in_both(self):
        deck = load_case()
        entry_of_type(deck, "Leader")["count"] = 2
        self.assert_both_illegal(deck, "leader")

    def test_unit_in_leader_slot_is_illegal_in_both(self):
        deck = synthetic_swudb_deck()
        deck["leader"] = {"id": "HMW_1", "count": 1}
        self.assert_both_illegal(deck, "leader slot")

    def test_leader_in_sideboard_is_illegal_in_both(self):
        deck = load_case()
        leader = entry_of_type(deck, "Leader")
        deck["mainDeck"].remove(leader)
        deck.setdefault("sideboard", []).append(leader)
        self.assert_both_illegal(deck, "sideboard")

    def test_secondleader_is_illegal_in_both(self):
        deck = load_case()
        deck["secondleader"] = {"id": "ASH_011"}
        self.assert_both_illegal(deck, "secondleader")


if __name__ == "__main__":
    unittest.main()
