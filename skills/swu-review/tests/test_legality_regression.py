#!/usr/bin/env python3
"""Prove-red regression for P0-2 slot resolution.

A Unit placed in the Base slot with an omitted subtitle must be illegal in both
CLIs. The test imports only modules that exist on the base revision, so
``factory prove-red`` can copy it there and observe a behavioural failure rather
than an import error.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import SYNTHETIC_CARD_DB, SYNTHETIC_CASE_DECK  # noqa: E402

SCRIPTS_DIR = TESTS_DIR.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import analysis  # noqa: E402
import swu_cards  # noqa: E402
import validate_deck  # noqa: E402
from analysis import AnalysisDocument  # noqa: E402

FIXED_TIME = "2026-01-01T00:00:00Z"


class SlotResolutionRegressionTest(unittest.TestCase):
    def test_unit_in_base_slot_with_empty_subtitle_is_illegal_in_both(self) -> None:
        deck = json.loads(SYNTHETIC_CASE_DECK.read_text(encoding="utf-8"))
        base = next(
            entry
            for entry in deck["mainDeck"]
            if entry["card"]["type"]["name"] == "Base"
        )
        base["card"] = {
            "title": "Synthetic Twin",
            "subtitle": "",
            "expansion": {"code": "HMW"},
            "cardNumber": 20,
            "type": {"name": "Base"},
        }

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deck.json"
            path.write_text(json.dumps(deck), encoding="utf-8")
            card_db = swu_cards.load_swu_cards(SYNTHETIC_CARD_DB)
            with mock.patch.object(
                swu_cards,
                "load_swu_cards",
                return_value=card_db,
            ):
                valid, errors, _ = validate_deck.validate_deck(
                    path, verbose=False
                )
            out = cast(
                AnalysisDocument,
                analysis.build_analysis(
                    path,
                    card_db_path=SYNTHETIC_CARD_DB,
                    generated_at=FIXED_TIME,
                ),
            )

        self.assertFalse(valid, errors)
        self.assertFalse(out["legality"]["ok"], out["legality"]["errors"])
        self.assertIn("base slot", " ".join(errors).lower())
        self.assertIn("base slot", " ".join(out["legality"]["errors"]).lower())


if __name__ == "__main__":
    unittest.main()
