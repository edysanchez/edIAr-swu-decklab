#!/usr/bin/env python3
"""Lock legacy ``validate_deck`` diagnostics through the shared policy."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SKILL_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import constants as C  # noqa: E402
import swu_cards  # noqa: E402
import validate_deck  # noqa: E402
from domain.card_repository import CardData, Identity  # noqa: E402
from json_types import JsonDict  # noqa: E402

LEADER: Identity = ("Synthetic Leader", "Prime")
BASE: Identity = ("Synthetic Base", "Endor")
UNIT_ENGINE: Identity = ("Unit Card", "Engine")
NON_PREMIER: Identity = ("Non Premier", "Extra")
WRONG_LEADER: Identity = ("Wrong Leader", "")
WRONG_BASE: Identity = ("Wrong Base", "")
UNIT_ONE: Identity = ("Unit One", "")
UNIT_TWO: Identity = ("Unit Two", "")
UNIT_TWO_SUB: Identity = ("Unit Two", "Sub")
UNIT_THREE: Identity = ("Unit Three", "")


def _card(
    name: str,
    *,
    card_type: str = "Unit",
    set_code: str = "HMW",
    subtitle: str = "",
) -> CardData:
    return {
        "name": name,
        "subtitle": subtitle,
        "set": set_code,
        "type": card_type,
        "number": "1",
    }


def _entry(
    card_type: str,
    name: str,
    subtitle: str = "",
    count: int = 1,
) -> JsonDict:
    return {
        "type": card_type,
        "name": name,
        "subtitle": subtitle,
        "count": count,
    }


def _validate(
    deck: list[JsonDict] | str,
    cards: dict[Identity, CardData],
    suspended: frozenset[Identity] = frozenset(),
) -> tuple[bool, list[str]]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "deck.json"
        content = deck if isinstance(deck, str) else json.dumps(deck)
        path.write_text(content, encoding="utf-8")
        with (
            mock.patch.object(
                swu_cards, "load_swu_cards", return_value=cards
            ),
            mock.patch.object(C, "SUSPENDED", suspended),
        ):
            valid, errors, _ = validate_deck.validate_deck(
                path, verbose=False
            )
    if valid != (not errors):
        raise AssertionError(f"valid={valid!r}, errors={errors!r}")
    return valid, errors


class ValidateDeckDiagnosticsTest(unittest.TestCase):
    def test_diagnostic_details_order_and_duplicates(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card("Synthetic Leader", card_type="Leader", subtitle="Prime"),
            BASE: _card("Synthetic Base", card_type="Base", subtitle="Endor"),
            UNIT_ENGINE: _card(
                "Unit Card", subtitle="Engine"
            ),
            NON_PREMIER: _card(
                "Non Premier", set_code="SOR", subtitle="Extra"
            ),
        }
        deck = [
            _entry("Leader", "Synthetic Leader", "Prime"),
            _entry("Base", "Synthetic Base", "Endor"),
            _entry("Unit", "Unit Card", "Engine", 4),
            _entry("Unit", "Non Premier", "Extra", 2),
            _entry("Unit", "Fake Main", "", 1),
            _entry("Sideboard", "Fake Side", "", 1),
            _entry("Sideboard", "Synthetic Leader", "Prime", 1),
            _entry("Sideboard", "Non Premier", "Extra", 1),
        ]
        valid, errors = _validate(deck, cards)
        self.assertFalse(valid)
        self.assertEqual(
            errors,
            [
                "Could not resolve card in deck: "
                "{'name': 'Fake Main', 'subtitle': '', 'count': 1}",
                "Could not resolve card in sideboard: "
                "{'name': 'Fake Side', 'subtitle': '', 'count': 1}",
                "Leader or base cannot be in sideboard: "
                "('Synthetic Leader', 'Prime')",
                "Draw deck must be at least 50 cards (found: 6)",
                "Too many copies of Unit Card - Engine: 4 (max 3)",
                "Card Non Premier is from non-Premier set SOR",
                "Sideboard card Non Premier is from non-Premier set SOR",
            ],
        )

    def test_wrong_slot_types_and_leader_count(self) -> None:
        cards: dict[Identity, CardData] = {
            WRONG_LEADER: _card("Wrong Leader", card_type="Unit"),
            WRONG_BASE: _card("Wrong Base", card_type="Unit"),
            UNIT_ONE: _card("Unit One"),
        }
        deck = [
            _entry("Leader", "Wrong Leader", "", 2),
            _entry("Base", "Wrong Base", "", 1),
            _entry("Unit", "Unit One", "", 1),
        ]
        valid, errors = _validate(deck, cards)
        self.assertFalse(valid)
        self.assertEqual(
            errors,
            [
                "Leader slot must contain a Leader card (found: Unit)",
                "Base slot must contain a Base card (found: Unit)",
                "Must have exactly 1 leader (found: 2 in 1 entries)",
                "Draw deck must be at least 50 cards (found: 1)",
            ],
        )

    def test_missing_leader_and_base(self) -> None:
        cards: dict[Identity, CardData] = {
            UNIT_ONE: _card("Unit One"),
        }
        valid, errors = _validate(
            [_entry("Unit", "Unit One", "", 1)], cards
        )
        self.assertFalse(valid)
        self.assertEqual(
            errors,
            [
                "No leader found or leader could not be resolved",
                "No base found or base could not be resolved",
                "Must have exactly 1 leader (found: 0 in 0 entries)",
                "Must have exactly 1 base (found: 0 in 0 entries)",
                "Draw deck must be at least 50 cards (found: 1)",
            ],
        )

    def test_suspended_order_matches_legacy(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card("Synthetic Leader", card_type="Leader", subtitle="Prime"),
            BASE: _card("Synthetic Base", card_type="Base", subtitle="Endor"),
            UNIT_ONE: _card("Unit One"),
            UNIT_TWO: _card("Unit Two"),
            UNIT_THREE: _card("Unit Three"),
        }
        deck = [
            _entry("Leader", "Synthetic Leader", "Prime"),
            _entry("Base", "Synthetic Base", "Endor"),
            _entry("Unit", "Unit One", "", 1),
            _entry("Unit", "Unit Two", "", 1),
            _entry("Sideboard", "Unit Three", "", 1),
        ]
        valid, errors = _validate(
            deck,
            cards,
            suspended=frozenset({UNIT_THREE, UNIT_ONE, UNIT_TWO}),
        )
        self.assertFalse(valid)
        self.assertEqual(
            errors,
            [
                "Draw deck must be at least 50 cards (found: 2)",
                "Card Unit One is suspended",
                "Card Unit Two is suspended",
                "Card Unit Three is suspended",
            ],
        )

    def test_duplicate_unresolved_entries_match_legacy_order(self) -> None:
        cards: dict[Identity, CardData] = {UNIT_ONE: _card("Unit One")}
        deck = "\n".join(
            [
                "leader",
                "1|Fake Leader",
                "1|Fake Leader",
                "base",
                "1|Fake Base",
                "main",
                "1|Fake Main",
                "1|Fake Main",
                "1|Unit One",
                "sideboard",
                "1|Fake Side",
                "1|Fake Side",
            ]
        )
        valid, errors = _validate(deck, cards)
        self.assertFalse(valid)
        self.assertEqual(
            errors,
            [
                "No leader found or leader could not be resolved",
                "No base found or base could not be resolved",
                "Could not resolve card in deck: "
                "{'name': 'Fake Main', 'subtitle': '', 'count': 1}",
                "Could not resolve card in deck: "
                "{'name': 'Fake Main', 'subtitle': '', 'count': 1}",
                "Could not resolve card in sideboard: "
                "{'name': 'Fake Side', 'subtitle': '', 'count': 1}",
                "Could not resolve card in sideboard: "
                "{'name': 'Fake Side', 'subtitle': '', 'count': 1}",
                "Must have exactly 1 leader (found: 2 in 2 entries)",
                "Draw deck must be at least 50 cards (found: 1)",
            ],
        )

    def test_structure_and_sizes_match_legacy_order(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card("Synthetic Leader", card_type="Leader", subtitle="Prime"),
            BASE: _card("Synthetic Base", card_type="Base", subtitle="Endor"),
            UNIT_ONE: _card("Unit One"),
            UNIT_TWO_SUB: _card("Unit Two", subtitle="Sub"),
        }
        deck = "\n".join(
            [
                "leader",
                "1|Synthetic Leader|Prime",
                "base",
                "1|Synthetic Base|Endor",
                "1|Synthetic Base|Endor",
                "main",
                "4|Synthetic Leader|Prime",
                "3|Unit One",
                "sideboard",
                "1|Unit One",
                "11|Unit Two|Sub",
                "1|Synthetic Leader|Prime",
                "1|Synthetic Leader|Prime",
                "secondleader",
            ]
        )
        valid, errors = _validate(deck, cards)
        self.assertFalse(valid)
        self.assertEqual(
            errors,
            [
                "Leader or base cannot be in sideboard: "
                "('Synthetic Leader', 'Prime')",
                "Leader or base cannot be in sideboard: "
                "('Synthetic Leader', 'Prime')",
                "Must have exactly 1 base (found: 2 in 2 entries)",
                "secondleader is not legal in Premier",
                "Leader or base cannot be in draw deck: "
                "('Synthetic Leader', 'Prime')",
                "Draw deck must be at least 50 cards (found: 7)",
                "Sideboard must be at most 10 cards (found: 14)",
                "Too many copies of Unit One: 4 (max 3)",
                "Too many copies of Unit Two - Sub: 11 (max 3)",
            ],
        )

    def test_suspended_leader_and_base_use_legacy_names(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card("Synthetic Leader", card_type="Leader", subtitle="Prime"),
            BASE: _card("Synthetic Base", card_type="Base", subtitle="Endor"),
            UNIT_ONE: _card("Unit One"),
        }
        deck = "\n".join(
            [
                "leader",
                "1|Synthetic Leader|Prime",
                "base",
                "1|Synthetic Base|Endor",
                "main",
                "1|Unit One",
            ]
        )
        for suspended, expected_name in (
            (LEADER, "Synthetic Leader"),
            (BASE, "Synthetic Base"),
        ):
            with self.subTest(suspended=suspended):
                valid, errors = _validate(
                    deck, cards, suspended=frozenset({suspended})
                )
                self.assertFalse(valid)
                self.assertEqual(
                    errors,
                    [
                        "Draw deck must be at least 50 cards (found: 1)",
                        f"Card {expected_name} is suspended",
                    ],
                )

    def test_valid_follows_rendered_legacy_errors(self) -> None:
        cards = {UNIT_ONE: _card("Unit One")}
        with mock.patch.object(
            validate_deck, "render_legacy_errors", return_value=[]
        ):
            valid, errors = _validate(
                [_entry("Unit", "Unit One")], cards
            )
        self.assertEqual(errors, [])
        self.assertTrue(valid)

    def _run_cli(
        self,
        deck: list[JsonDict],
        cards: dict[Identity, CardData],
        args: list[str],
    ) -> tuple[int, str, str]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "deck.json"
            path.write_text(json.dumps(deck), encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()
            argv = ["validate_deck.py", str(path), *args]
            with (
                mock.patch.object(
                    swu_cards, "load_swu_cards", return_value=cards
                ),
                mock.patch.object(C, "SUSPENDED", frozenset()),
                mock.patch.object(sys, "argv", argv),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                with self.assertRaises(SystemExit) as raised:
                    validate_deck.main()
            code = (
                raised.exception.code
                if isinstance(raised.exception.code, int)
                else -1
            )
            return code, stdout.getvalue(), stderr.getvalue()

    def test_cli_json_output_and_exit_code(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card(
                "Synthetic Leader", card_type="Leader", subtitle="Prime"
            ),
            BASE: _card(
                "Synthetic Base", card_type="Base", subtitle="Endor"
            ),
            UNIT_ONE: _card("Unit One"),
        }
        deck = [
            _entry("Leader", "Synthetic Leader", "Prime"),
            _entry("Base", "Synthetic Base", "Endor"),
            _entry("Unit", "Unit One"),
        ]
        code, stdout, stderr = self._run_cli(
            deck, cards, ["--json", "--quiet"]
        )
        expected = {
            "valid": False,
            "errors": ["Draw deck must be at least 50 cards (found: 1)"],
            "warnings": [],
        }
        self.assertEqual(code, 1)
        self.assertEqual(stdout, json.dumps(expected, indent=2) + "\n")
        self.assertEqual(stderr, "")

    def test_cli_verbose_output_and_exit_code(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card(
                "Synthetic Leader", card_type="Leader", subtitle="Prime"
            ),
            BASE: _card(
                "Synthetic Base", card_type="Base", subtitle="Endor"
            ),
            UNIT_ONE: _card("Unit One"),
        }
        deck = [
            _entry("Leader", "Synthetic Leader", "Prime"),
            _entry("Base", "Synthetic Base", "Endor"),
            _entry("Unit", "Unit One"),
        ]
        code, stdout, stderr = self._run_cli(deck, cards, [])
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        self.assertIn(
            "  Draw deck: 1 cards\n  Sideboard: 0 cards\n", stdout
        )
        self.assertIn(
            "  ❌ ILLEGAL (1 error(s))\n"
            "     - Draw deck must be at least 50 cards (found: 1)\n",
            stdout,
        )
        self.assertIn("  Leader: Synthetic Leader - Prime (HMW 1)", stdout)
        self.assertIn("  Base: Synthetic Base - Endor (HMW 1)", stdout)


if __name__ == "__main__":
    unittest.main()
