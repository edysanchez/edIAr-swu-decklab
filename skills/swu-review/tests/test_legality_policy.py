#!/usr/bin/env python3
"""Unit tests for the shared Premier LegalityPolicy domain service."""

import json
import os
import subprocess
import sys
import unittest
from collections.abc import Sequence
from dataclasses import replace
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
    CopyLimitDetail,
    CountIssue,
    LegalityCheck,
    LegalityDetails,
    LegalityPolicy,
    LegalityVerdict,
    NonPremierDetail,
    SideboardZoneDetail,
    SuspendedDetail,
    WrongSlotType,
    _slot_check,
    _slot_legacy_count_issue,
    _slot_legacy_missing,
    _slot_type_check,
    _slot_type_issues,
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

    def test_evaluate_detailed_preserves_legacy_names_and_zones(self) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card(
                "Synthetic Leader", "Leader", subtitle="Prime"
            ),
            BASE: _card("Synthetic Base", "Base", subtitle="Endor"),
            UNIT_SUB: _card("Unit Card", subtitle="Engine"),
            NON_PREMIER: _card(
                "Non Premier", set_code="SOR", subtitle="Extra"
            ),
        }
        deck = dm.Deck(
            "case",
            [
                _entry("leader", LEADER, cards[LEADER]),
                _entry("base", BASE, cards[BASE]),
                _entry("main", UNIT_SUB, cards[UNIT_SUB], 4),
                _entry("main", NON_PREMIER, cards[NON_PREMIER], 2),
                _entry("sideboard", NON_PREMIER, cards[NON_PREMIER], 1),
            ],
        )
        evaluation = _policy(
            cards, suspended=(LEADER, UNIT_SUB)
        ).evaluate_detailed(deck)
        self.assertFalse(evaluation.verdict["ok"])
        self.assertEqual(
            evaluation.details,
            LegalityDetails(
                leader_missing=False,
                base_missing=False,
                leader_type_errors=(),
                base_type_errors=(),
                main_unresolved=(),
                sideboard_issues=(),
                leader_count_issue=None,
                base_count_issue=None,
                secondleader=False,
                main_zone=(),
                deck_size_failure=6,
                sideboard_size_failure=None,
                copy_limit_issues=(
                    CopyLimitDetail("Unit Card - Engine", 4),
                ),
                non_premier=(
                    NonPremierDetail(
                        NON_PREMIER, "main", "Non Premier", "SOR"
                    ),
                    NonPremierDetail(
                        NON_PREMIER, "sideboard", "Non Premier", "SOR"
                    ),
                ),
                suspended=(
                    SuspendedDetail(UNIT_SUB, "Unit Card"),
                    SuspendedDetail(LEADER, "Synthetic Leader"),
                ),
            ),
        )

    def test_canonical_and_legacy_rules_keep_documented_differences(
        self,
    ) -> None:
        cards: dict[Identity, CardData] = {
            LEADER: _card(
                "Synthetic Leader", "Leader", subtitle="Prime"
            ),
            BASE: _card("Synthetic Base", "Base", subtitle="Endor"),
            EXTRA_COPY: _card("Extra Copy"),
            EXTRA_SUSP: _card("Extra Susp"),
        }
        deck = dm.Deck(
            "case",
            [
                _entry("leader", LEADER, cards[LEADER]),
                _entry("leader", EXTRA_COPY, cards[EXTRA_COPY]),
                _entry("base", BASE, cards[BASE]),
                _entry("base", EXTRA_SUSP, cards[EXTRA_SUSP]),
                _entry("main", EXTRA_COPY, cards[EXTRA_COPY], 4),
                _entry("sideboard", EXTRA_COPY, cards[EXTRA_COPY], 1),
            ],
        )
        evaluation = _policy(
            cards, suspended=(EXTRA_SUSP,)
        ).evaluate_detailed(deck)
        verdict = evaluation.verdict
        details = evaluation.details
        self.assertTrue(_check(verdict, "sideboard_zone")["ok"])
        self.assertEqual(
            _check(verdict, "sideboard_zone")["detail"],
            "Sideboard contains no leader or base",
        )
        self.assertEqual(
            details.sideboard_issues,
            (SideboardZoneDetail(key=EXTRA_COPY),),
        )
        self.assertEqual(
            _check(verdict, "copy_limit")["detail"],
            "Extra Copy has 5 copies (max 3)",
        )
        self.assertEqual(details.copy_limit_issues, ())
        self.assertEqual(
            _check(verdict, "suspended")["detail"], "No suspended cards"
        )
        self.assertEqual(
            details.suspended,
            (SuspendedDetail(EXTRA_SUSP, "Extra Susp"),),
        )

    def test_legacy_details_fall_back_to_key_string_for_missing_cards(
        self,
    ) -> None:
        cards: dict[Identity, CardData] = {
            BASE: _card("Synthetic Base", "Base", subtitle="Endor"),
        }
        deck = dm.Deck(
            "case",
            [
                _entry(
                    "leader",
                    LEADER,
                    _card("Synthetic Leader", "Leader", subtitle="Prime"),
                ),
                _entry("base", BASE, cards[BASE]),
                _entry(
                    "main",
                    MISSING_UNIT,
                    _card("Ghost Unit"),
                    4,
                ),
            ],
        )
        details = _policy(
            cards, suspended=(LEADER, MISSING_UNIT)
        ).evaluate_detailed(deck).details
        self.assertEqual(
            details.copy_limit_issues,
            (CopyLimitDetail("('Ghost Unit', '')", 4),),
        )
        self.assertEqual(details.non_premier, ())
        self.assertEqual(
            details.suspended,
            (
                SuspendedDetail(MISSING_UNIT, "('Ghost Unit', '')"),
                SuspendedDetail(LEADER, "('Synthetic Leader', 'Prime')"),
            ),
        )

    def test_multiple_suspended_slot_keys_follow_legacy_set_order(
        self,
    ) -> None:
        script = """
import deck_model as dm
from card_resolver import Resolved
from domain.services.legality_policy import LegalityPolicy
from infrastructure.in_memory_card_repository import InMemoryCardRepository

cards = {}
entries = []
for i in range(14):
    key = (f"Card {i}", "")
    typ = "Leader" if i < 7 else "Base"
    card = {"name": key[0], "subtitle": "", "set": "HMW", "type": typ}
    cards[key] = card
    zone = "leader" if typ == "Leader" else "base"
    entries.append(
        dm.DeckEntry(
            zone,
            {"name": key[0], "subtitle": "", "count": 1},
            1,
            typ,
            Resolved(key, card, "key"),
        )
    )
deck = dm.Deck("case", entries)
evaluation = LegalityPolicy(
    InMemoryCardRepository(cards), suspended=list(cards)
).evaluate_detailed(deck)
print(",".join(detail.name for detail in evaluation.details.suspended))
"""
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = "0"
        existing_path = env.get("PYTHONPATH")
        paths = [str(SKILL_DIR), str(SCRIPTS_DIR)]
        if existing_path:
            paths.append(existing_path)
        env["PYTHONPATH"] = os.pathsep.join(paths)
        result = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(
            result.stdout.strip(),
            "Card 8,Card 5,Card 3,Card 10,Card 11,Card 2,"
            "Card 9,Card 13,Card 1,Card 0,Card 6,Card 7,"
            "Card 12,Card 4",
        )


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

    def test_slot_legacy_missing_and_count_issue(self) -> None:
        empty = _ZoneSlot.from_entries(_LEADER_RULE, [])
        unresolved = _ZoneSlot.from_entries(
            _LEADER_RULE, [self.unresolved_leader]
        )
        valid = _ZoneSlot.from_entries(
            _LEADER_RULE, [self.leader_entry]
        )
        self.assertTrue(_slot_legacy_missing(empty))
        self.assertTrue(_slot_legacy_missing(unresolved))
        self.assertFalse(_slot_legacy_missing(valid))
        self.assertEqual(
            _slot_legacy_count_issue(empty),
            CountIssue(total=0, entries=0),
        )
        self.assertIsNone(_slot_legacy_count_issue(valid))
        self.assertEqual(
            _slot_legacy_count_issue(
                _ZoneSlot.from_entries(
                    _LEADER_RULE,
                    [
                        _entry(
                            "leader", LEADER, self.leader_card, count=2
                        )
                    ],
                )
            ),
            CountIssue(total=2, entries=1),
        )
        self.assertEqual(
            _slot_legacy_count_issue(
                _ZoneSlot.from_entries(
                    _LEADER_RULE,
                    [
                        self.leader_entry,
                        _entry(
                            "leader", LEADER, self.leader_card, count=2
                        ),
                    ],
                )
            ),
            CountIssue(total=3, entries=2),
        )
        self.assertEqual(
            _slot_legacy_count_issue(
                _ZoneSlot.from_entries(
                    _BASE_RULE,
                    [
                        _entry(
                            "base", BASE, self.base_card, count=2
                        )
                    ],
                )
            ),
            CountIssue(total=2, entries=1),
        )

    def test_slot_type_issues(self) -> None:
        slot = _ZoneSlot.from_entries(
            _LEADER_RULE,
            [self.wrong_leader_entry, self.unresolved_leader],
        )
        self.assertEqual(
            _slot_type_issues(slot),
            (WrongSlotType(found_type="Unit"),),
        )
        base_slot = _ZoneSlot.from_entries(
            _BASE_RULE,
            [_entry("base", UNIT_ONE, self.unit_card)],
        )
        self.assertEqual(
            _slot_type_issues(base_slot),
            (WrongSlotType(found_type="Unit"),),
        )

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
