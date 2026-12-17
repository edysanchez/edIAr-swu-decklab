#!/usr/bin/env python3
"""Regression tests for strict card resolution."""

import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
from support import SYNTHETIC_CARD_DB  # noqa: E402

SKILL_DIR = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import swu_cards as sc  # noqa: E402
from card_resolver import CardIndex, UnresolvedCard  # noqa: E402
from infrastructure.card_repository import CardData, Identity  # noqa: E402


class CardResolverTest(unittest.TestCase):
    db: dict[Identity, CardData]
    index: CardIndex

    @classmethod
    def setUpClass(cls) -> None:
        cls.db = sc.load_swu_cards(SYNTHETIC_CARD_DB)
        cls.index = CardIndex(cls.db)

    def test_padded_unpadded_and_lowercase_ids_resolve_to_same_identity(self) -> None:
        padded = self.index.resolve({"id": "HMW_001"})
        unpadded = self.index.resolve({"id": "HMW_1"})
        lowercase = self.index.resolve({"id": "hmw_1"})

        self.assertEqual(padded.key, unpadded.key)
        self.assertEqual(padded.key, lowercase.key)
        self.assertEqual(padded.key, ("Synthetic Unit 01", ""))
        self.assertEqual(padded.resolved_by, "id")

    def test_one_digit_numbers_are_normalised(self) -> None:
        by_short = self.index.resolve({"id": "HMW_1"})
        by_padded = self.index.resolve({"id": "HMW_001"})
        self.assertEqual(by_short.key, by_padded.key)

    def test_base_with_empty_subtitle_falls_back_to_unique_name(self) -> None:
        resolved = self.index.resolve({"name": "Synthetic Base", "subtitle": ""})
        self.assertEqual(resolved.key, ("Synthetic Base", "Endor"))
        self.assertEqual(resolved.resolved_by, "name")

    def test_set_and_number_resolves_before_name_fallback(self) -> None:
        resolved = self.index.resolve({
            "name": "Synthetic Base",
            "subtitle": "",
            "set": "HMW",
            "number": 899,
        })
        self.assertEqual(resolved.key, ("Synthetic Base", "Endor"))
        self.assertEqual(resolved.resolved_by, "set_number")

    def test_unknown_card_raises(self) -> None:
        with self.assertRaises(UnresolvedCard) as ctx:
            self.index.resolve({"name": "Totally Fake Card"})
        self.assertEqual(ctx.exception.reason, "no matching card in database")

    def test_set_number_mismatch_raises(self) -> None:
        with self.assertRaises(UnresolvedCard) as ctx:
            self.index.resolve({
                "name": "Synthetic Unit 01",
                "set": "HMW",
                "number": 899,
            })
        self.assertIn("points to", ctx.exception.reason)

    def test_ambiguous_name_raises(self) -> None:
        ambiguous = next(
            name for name, keys in self.index.by_name.items()
            if len(keys) > 1 and all(subtitle for _, subtitle in keys)
        )
        with self.assertRaises(UnresolvedCard) as ctx:
            self.index.resolve({"name": ambiguous, "subtitle": ""})
        self.assertIn("ambiguous", ctx.exception.reason)

    def test_explicit_key_resolves(self) -> None:
        resolved = self.index.resolve({"key": ["Synthetic Unit 01", ""]})
        self.assertEqual(resolved.key, ("Synthetic Unit 01", ""))
        self.assertEqual(resolved.resolved_by, "key")

    def test_missing_explicit_key_raises(self) -> None:
        with self.assertRaises(UnresolvedCard) as ctx:
            self.index.resolve({"key": ["Totally Fake Card", ""]})
        self.assertEqual(ctx.exception.reason, "identity not in card database")

    def test_malformed_key_raises(self) -> None:
        for bad_key in ([], ["Synthetic Unit 01", "", "extra"], ["Synthetic Unit 01", 1]):
            with self.subTest(key=bad_key):
                with self.assertRaises(UnresolvedCard) as ctx:
                    self.index.resolve({"key": bad_key})
                self.assertEqual(
                    ctx.exception.reason,
                    "key must be a one- or two-element list of strings",
                )


if __name__ == "__main__":
    unittest.main()
