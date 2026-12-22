#!/usr/bin/env python3
"""Unit tests for the shared Premier LegalityPolicy domain service."""

import json
import sys
import unittest
from collections.abc import Sequence
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SKILL_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import deck_model as dm  # noqa: E402
from card_resolver import CardIndex, Resolved  # noqa: E402
from domain.card_repository import CardData, Identity  # noqa: E402
from domain.services.legality_policy import (  # noqa: E402
    _BASE_RULE,
    _LEADER_RULE,
    LegalityCheck,
    LegalityPolicy,
    LegalityVerdict,
    _slot_check,
    _slot_type_check,
    _SlotRule,
    _ZoneSlot,
)
from infrastructure.in_memory_card_repository import InMemoryCardRepository  # noqa: E402
from json_types import JsonDict  # noqa: E402

LEADER = ("Synthetic Leader", "Prime")
BASE = ("Synthetic Base", "Endor")
UNIT_ONE = ("Unit One", "")
UNIT_SUB = ("Unit Card", "Engine")
NON_PREMIER = ("Non Premier", "Extra")
EXTRA_COPY = ("Extra Copy", "")
EXTRA_SUSP = ("Extra Susp", "")
MISSING_UNIT = ("Ghost Unit", "")


def _card(
    name: str,
    card_type: str = "Unit",
    set_code: str = "HMW",
    subtitle: str = "",
) -> CardData:
    return {
        "name": name,
        "subtitle": subtitle,
        "type": card_type,
        "set": set_code,
    }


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


def _policy(
    cards: dict[Identity, CardData],
    suspended: tuple[Identity, ...] = (),
) -> LegalityPolicy:
    return LegalityPolicy(
        InMemoryCardRepository(cards), suspended=suspended
    )


def _check(verdict: LegalityVerdict, check_id: str) -> LegalityCheck:
    return next(check for check in verdict["checks"] if check["id"] == check_id)



def _unresolved_entry(zone: str, count: int = 1) -> dm.DeckEntry:
    ref: JsonDict = {"name": "Missing", "subtitle": "", "count": count}
    return dm.DeckEntry(
        zone, ref, count, "Unit", None, "missing"
    )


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
        self.assertEqual(
            _check(verdict, "copy_limit")["detail"],
            "Synthetic Unit 00 has 4 copies (max 3)",
        )
        self.assertFalse(_check(verdict, "deck_size")["ok"])
        self.assertEqual(
            _check(verdict, "deck_size")["detail"],
            "Draw deck must be at least 50 cards (found: 49)",
        )
        self.assertEqual(
            verdict["errors"],
            [
                "Draw deck must be at least 50 cards (found: 49)",
                "Synthetic Unit 00 has 4 copies (max 3)",
            ],
        )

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
        self.assertEqual(
            _check(verdict, "premier_sets")["detail"],
            "Non-Premier cards: Synthetic Unit 00",
        )
        self.assertFalse(_check(verdict, "suspended")["ok"])
        self.assertEqual(
            _check(verdict, "suspended")["detail"],
            "Suspended cards: Synthetic Unit 00",
        )
        self.assertEqual(
            verdict["errors"],
            [
                "Non-Premier cards: Synthetic Unit 00",
                "Suspended cards: Synthetic Unit 00",
            ],
        )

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
        self.assertEqual(
            _check(verdict, "leader_type")["detail"],
            "Leader slot does not contain a Leader",
        )
        self.assertEqual(
            verdict["errors"], ["Leader slot does not contain a Leader"]
        )

    def test_evaluate_with_evidence_returns_neutral_facts(self) -> None:
        deck, cards = _legal_deck()
        repository = InMemoryCardRepository(cards)
        evaluation = LegalityPolicy(repository).evaluate_with_evidence(deck)
        evidence = evaluation.evidence
        self.assertTrue(evaluation.verdict["ok"])
        self.assertEqual(evidence.leader_slot.zone, "leader")
        self.assertEqual(evidence.leader_slot.expected_type, "Leader")
        self.assertEqual(evidence.leader_slot.counts, (1,))
        self.assertEqual(evidence.leader_slot.keys, frozenset({LEADER}))
        self.assertTrue(evidence.leader_slot.entries[0].is_leader_or_base)
        self.assertEqual(evidence.base_slot.expected_type, "Base")
        self.assertEqual(evidence.deck_size, 50)
        self.assertIsNone(evidence.deck_size_failure)
        self.assertIsNone(evidence.sideboard_size_failure)
        self.assertEqual(evidence.bad_sets, ())
        self.assertFalse(evidence.secondleader)
        self.assertEqual(evidence.suspended, frozenset())
        self.assertIn(LEADER, dict(evidence.cards))
        with self.assertRaises(FrozenInstanceError):
            setattr(evidence, "deck_size", 51)

    def test_evidence_records_unresolved_zone_counts_and_metadata(
        self,
    ) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card(
                "Synthetic Leader", "Leader", subtitle="Prime"
            ),
            BASE: _card("Synthetic Base", "Base", subtitle="Endor"),
            UNIT_ONE: _card("Unit One"),
            NON_PREMIER: _card(
                "Non Premier", set_code="SOR", subtitle="Extra"
            ),
        }
        unresolved = _unresolved_entry("main")
        deck = dm.Deck(
            "case",
            [
                _entry("leader", LEADER, cards[LEADER]),
                _entry("base", BASE, cards[BASE]),
                _entry("main", UNIT_ONE, cards[UNIT_ONE], 4),
                _entry("main", NON_PREMIER, cards[NON_PREMIER], 2),
                _entry("main", LEADER, cards[LEADER], 1),
                unresolved,
                _entry(
                    "sideboard", NON_PREMIER, cards[NON_PREMIER], 1
                ),
            ],
        )
        evidence = LegalityPolicy(
            InMemoryCardRepository(cards), suspended=(UNIT_ONE,)
        ).evaluate_with_evidence(deck).evidence
        self.assertEqual(evidence.main_counts[0], (UNIT_ONE, 4))
        self.assertEqual(
            dict(evidence.main_counts),
            {UNIT_ONE: 4, NON_PREMIER: 2, LEADER: 1},
        )
        self.assertEqual(
            evidence.combined_keys, (UNIT_ONE, NON_PREMIER, LEADER)
        )
        self.assertEqual(evidence.over_counts, ((UNIT_ONE, 4),))
        self.assertEqual(evidence.bad_main, (LEADER,))
        self.assertEqual(evidence.bad_sets, (NON_PREMIER,))
        self.assertEqual(evidence.deck_size, 7)
        self.assertEqual(evidence.deck_size_failure, 7)
        self.assertIsNone(evidence.sideboard_size_failure)
        last_main = evidence.main_entries[-1]
        self.assertIsNone(last_main.identity)
        self.assertFalse(last_main.resolved)
        self.assertIsNone(last_main.card_type)
        self.assertIs(last_main.ref, unresolved.ref)
        metadata = dict(evidence.cards)[NON_PREMIER]
        self.assertEqual(metadata.name, "Non Premier")
        self.assertEqual(metadata.subtitle, "Extra")
        self.assertEqual(metadata.set_code, "SOR")
        self.assertEqual(evidence.suspended, frozenset({UNIT_ONE}))


class ZoneSlotHelpersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.leader_card = _card(
            "Synthetic Leader", "Leader", subtitle="Prime"
        )
        self.base_card = _card("Synthetic Base", "Base", subtitle="Endor")
        self.unit_card = _card("Unit One")
        self.leader_entry = _entry(
            "leader", LEADER, self.leader_card
        )
        self.base_entry = _entry("base", BASE, self.base_card)
        self.wrong_leader_entry = _entry(
            "leader", UNIT_ONE, self.unit_card
        )
        self.unresolved_leader = _unresolved_entry("leader")

    def test_slot_check_table(self) -> None:
        cases: tuple[
            tuple[
                str,
                _SlotRule,
                Sequence[dm.DeckEntry],
                tuple[bool, str],
            ],
            ...,
        ] = (
            (
                "empty leader",
                _LEADER_RULE,
                [],
                (False, "No leader found or leader could not be resolved"),
            ),
            (
                "multiple leader entries",
                _LEADER_RULE,
                [self.leader_entry, self.leader_entry],
                (
                    False,
                    "Exactly one leader required (found 2 entries)",
                ),
            ),
            (
                "leader count two",
                _LEADER_RULE,
                [
                    _entry(
                        "leader", LEADER, self.leader_card, count=2
                    )
                ],
                (False, "Exactly one leader required (found count 2)"),
            ),
            (
                "leader count zero",
                _LEADER_RULE,
                [_unresolved_entry("leader", count=0)],
                (False, "Exactly one leader required (found count 0)"),
            ),
            (
                "unresolved leader",
                _LEADER_RULE,
                [self.unresolved_leader],
                (False, "Leader could not be resolved"),
            ),
            (
                "valid leader",
                _LEADER_RULE,
                [self.leader_entry],
                (True, "Exactly one leader"),
            ),
            (
                "empty base",
                _BASE_RULE,
                [],
                (False, "No base found or base could not be resolved"),
            ),
            (
                "unresolved base",
                _BASE_RULE,
                [_unresolved_entry("base")],
                (False, "Base could not be resolved"),
            ),
            (
                "valid base",
                _BASE_RULE,
                [self.base_entry],
                (True, "Exactly one base"),
            ),
        )
        for name, rule, entries, expected in cases:
            with self.subTest(name):
                slot = _ZoneSlot.from_entries(rule, entries)
                self.assertEqual(_slot_check(slot), expected)

    def test_slot_type_check_table(self) -> None:
        cases: tuple[
            tuple[
                str,
                _SlotRule,
                Sequence[dm.DeckEntry],
                tuple[bool, str],
            ],
            ...,
        ] = (
            (
                "leader ok",
                _LEADER_RULE,
                [self.leader_entry],
                (True, "Leader slot contains a Leader"),
            ),
            (
                "leader wrong type",
                _LEADER_RULE,
                [self.wrong_leader_entry],
                (False, "Leader slot does not contain a Leader"),
            ),
            (
                "leader unresolved",
                _LEADER_RULE,
                [self.unresolved_leader],
                (True, "Not checked: no leader"),
            ),
            (
                "base ok",
                _BASE_RULE,
                [self.base_entry],
                (True, "Base slot contains a Base"),
            ),
            (
                "base wrong type",
                _BASE_RULE,
                [
                    _entry(
                        "base", UNIT_ONE, self.unit_card
                    )
                ],
                (False, "Base slot does not contain a Base"),
            ),
            (
                "base unresolved",
                _BASE_RULE,
                [_unresolved_entry("base")],
                (True, "Not checked: no base"),
            ),
        )
        for name, rule, entries, expected in cases:
            with self.subTest(name):
                slot = _ZoneSlot.from_entries(rule, entries)
                self.assertEqual(_slot_type_check(slot), expected)

    def test_zone_slot_from_entries_snapshot(self) -> None:
        slot = _ZoneSlot.from_entries(
            _LEADER_RULE, [self.leader_entry]
        )
        self.assertEqual(slot.entries, (self.leader_entry,))
        self.assertEqual(slot.counts, (1,))
        self.assertEqual(slot.keys, frozenset({LEADER}))
        self.assertEqual(slot.resolved, self.leader_entry.resolved)


class DeckModelInvariantTest(unittest.TestCase):
    def test_resolved_entry_rejects_non_positive_count(self) -> None:
        card = _card("Unit One")
        resolved = Resolved(UNIT_ONE, card, "key")
        for count in (0, -1):
            with self.subTest(count=count):
                with self.assertRaisesRegex(
                    ValueError,
                    "resolved deck entries must have count >= 1",
                ):
                    dm.DeckEntry(
                        "main",
                        {"count": count},
                        count,
                        "Unit",
                        resolved,
                    )

    def test_build_deck_marks_non_positive_count_unresolved(
        self,
    ) -> None:
        cards: dict[Identity, CardData] = {
            UNIT_ONE: _card("Unit One")
        }
        deck = dm.build_deck(
            json.dumps(
                [
                    {
                        "type": "Unit",
                        "name": "Unit One",
                        "subtitle": "",
                        "count": 0,
                    }
                ]
            ),
            CardIndex(cards),
        )
        entry = deck.main[0]
        self.assertIsNone(entry.resolved)
        self.assertEqual(entry.count, 0)
        self.assertEqual(
            entry.unresolved_reason, "count must be at least 1"
        )


if __name__ == "__main__":
    unittest.main()
