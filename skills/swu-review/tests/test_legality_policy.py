#!/usr/bin/env python3
"""Unit tests for the shared Premier LegalityPolicy domain service."""

import sys
import unittest
from dataclasses import replace
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SKILL_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import deck_model as dm  # noqa: E402
from card_resolver import Resolved  # noqa: E402
from domain.card_repository import CardData, Identity  # noqa: E402
from domain.services.legality_policy import (  # noqa: E402
    LegalityCheck,
    LegalityPolicy,
    LegalityVerdict,
)
from infrastructure.in_memory_card_repository import InMemoryCardRepository  # noqa: E402
from json_types import JsonDict  # noqa: E402

LEADER = ("Synthetic Leader", "Prime")
BASE = ("Synthetic Base", "Endor")


def _card(
    name: str,
    card_type: str = "Unit",
    set_code: str = "HMW",
) -> CardData:
    return {"name": name, "subtitle": "", "type": card_type, "set": set_code}


def _entry(
    zone: str,
    key: Identity,
    card: CardData,
    count: int = 1,
) -> dm.DeckEntry:
    ref: JsonDict = {"count": count}
    return dm.DeckEntry(
        zone,
        ref,
        count,
        str(card.get("type", "")),
        Resolved(key, card, "key"),
    )


def _legal_deck() -> tuple[dm.Deck, dict[Identity, CardData]]:
    cards: dict[Identity, CardData] = {
        LEADER: _card("Synthetic Leader", "Leader"),
        BASE: _card("Synthetic Base", "Base"),
    }
    entries = [
        _entry("leader", LEADER, cards[LEADER]),
        _entry("base", BASE, cards[BASE]),
    ]
    for index in range(16):
        key: Identity = (f"Synthetic Unit {index:02d}", "")
        cards[key] = _card(key[0])
        entries.append(_entry("main", key, cards[key], 3))
    extra_key: Identity = ("Synthetic Unit 17", "")
    cards[extra_key] = _card(extra_key[0])
    entries.append(_entry("main", extra_key, cards[extra_key], 2))
    return dm.Deck("case", entries), cards


def _policy(cards: dict[Identity, CardData]) -> LegalityPolicy:
    return LegalityPolicy(InMemoryCardRepository(cards))


def _check(verdict: LegalityVerdict, check_id: str) -> LegalityCheck:
    return next(check for check in verdict["checks"] if check["id"] == check_id)


class LegalityPolicyTest(unittest.TestCase):
    def test_legal_deck_passes_all_checks(self) -> None:
        deck, cards = _legal_deck()
        verdict = _policy(cards).evaluate(deck)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["errors"], [])
        self.assertEqual(
            [check["id"] for check in verdict["checks"]],
            [
                "unresolved",
                "leader",
                "base",
                "secondleader",
                "leader_type",
                "base_type",
                "main_zone",
                "sideboard_zone",
                "deck_size",
                "sideboard_size",
                "copy_limit",
                "premier_sets",
                "suspended",
            ],
        )
        self.assertTrue(all(check["ok"] for check in verdict["checks"]))

    def test_copy_limit_and_deck_size_are_enforced(self) -> None:
        deck, cards = _legal_deck()
        entries = list(deck.entries)
        unit_index = next(
            index for index, entry in enumerate(entries) if entry.zone == "main"
        )
        entries[unit_index] = replace(entries[unit_index], count=4)
        short_deck = dm.Deck("case", entries[:-1])
        verdict = _policy(cards).evaluate(short_deck)
        self.assertFalse(verdict["ok"])
        self.assertFalse(_check(verdict, "copy_limit")["ok"])
        self.assertIn("has 4 copies", _check(verdict, "copy_limit")["detail"])
        self.assertFalse(_check(verdict, "deck_size")["ok"])
        self.assertIn("found: 49", _check(verdict, "deck_size")["detail"])

    def test_non_premier_and_suspended_cards_fail(self) -> None:
        deck, cards = _legal_deck()
        entries = list(deck.entries)
        unit_index = next(
            index for index, entry in enumerate(entries) if entry.zone == "main"
        )
        unit = entries[unit_index]
        unit_key = unit.identity
        assert unit_key is not None
        cards[unit_key] = _card(unit_key[0], set_code="SOR")
        entries[unit_index] = replace(
            unit,
            resolved=Resolved(unit_key, cards[unit_key], "key"),
        )
        updated_deck = dm.Deck("case", entries)
        verdict = LegalityPolicy(
            InMemoryCardRepository(cards),
            suspended=[unit_key],
        ).evaluate(updated_deck)
        self.assertFalse(_check(verdict, "premier_sets")["ok"])
        self.assertIn("Non-Premier cards", _check(verdict, "premier_sets")["detail"])
        self.assertFalse(_check(verdict, "suspended")["ok"])
        self.assertIn("Suspended cards", _check(verdict, "suspended")["detail"])

    def test_wrong_leader_type_fails(self) -> None:
        deck, cards = _legal_deck()
        entries = list(deck.entries)
        leader_index = next(
            index for index, entry in enumerate(entries) if entry.zone == "leader"
        )
        cards[LEADER] = _card("Synthetic Leader", "Unit")
        entries[leader_index] = replace(
            entries[leader_index],
            resolved=Resolved(LEADER, cards[LEADER], "key"),
        )
        verdict = _policy(cards).evaluate(dm.Deck("case", entries))
        self.assertFalse(_check(verdict, "leader_type")["ok"])
        self.assertIn("Leader slot", _check(verdict, "leader_type")["detail"])


if __name__ == "__main__":
    unittest.main()
