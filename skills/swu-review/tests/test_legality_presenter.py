#!/usr/bin/env python3
"""Unit tests for the CLI legality presenter and legacy diagnostics."""

import os
import subprocess
import sys
import unittest
from collections.abc import Sequence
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
    _BASE_RULE,
    _LEADER_RULE,
    LegalityCheck,
    LegalityPolicy,
    LegalityVerdict,
    SlotEvidence,
    _slot_evidence,
    _SlotRule,
    _ZoneSlot,
)
from infrastructure.in_memory_card_repository import InMemoryCardRepository  # noqa: E402
from json_types import JsonDict  # noqa: E402
from legality_presenter import (  # noqa: E402
    CopyLimitDetail,
    CountIssue,
    LegalityDetails,
    NonPremierDetail,
    SideboardZoneDetail,
    SuspendedDetail,
    WrongSlotType,
    _slot_legacy_count_issue,
    _slot_legacy_missing,
    _slot_type_issues,
    build_legality_details,
)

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


def _unresolved_entry(zone: str, count: int = 1) -> dm.DeckEntry:
    ref: JsonDict = {"name": "Missing", "subtitle": "", "count": count}
    return dm.DeckEntry(zone, ref, count, "Unit", None, "missing")


def _slot_evidence_of(
    rule: _SlotRule,
    entries: Sequence[dm.DeckEntry],
) -> SlotEvidence:
    return _slot_evidence(_ZoneSlot.from_entries(rule, entries))


def _check(verdict: LegalityVerdict, check_id: str) -> LegalityCheck:
    return next(check for check in verdict["checks"] if check["id"] == check_id)


class LegalityPresenterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.leader_card = _card(
            "Synthetic Leader", "Leader", subtitle="Prime"
        )
        self.base_card = _card("Synthetic Base", "Base", subtitle="Endor")
        self.unit_card = _card("Unit One")
        self.leader_entry = _entry("leader", LEADER, self.leader_card)
        self.base_entry = _entry("base", BASE, self.base_card)
        self.wrong_leader_entry = _entry(
            "leader", UNIT_ONE, self.unit_card
        )
        self.unresolved_leader = _unresolved_entry("leader")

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
        repository = InMemoryCardRepository(cards)
        evaluation = LegalityPolicy(
            repository, suspended=(LEADER, UNIT_SUB)
        ).evaluate_with_evidence(deck)
        self.assertFalse(evaluation.verdict["ok"])
        self.assertEqual(
            build_legality_details(evaluation, repository),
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
        repository = InMemoryCardRepository(cards)
        evaluation = LegalityPolicy(
            repository, suspended=(EXTRA_SUSP,)
        ).evaluate_with_evidence(deck)
        verdict = evaluation.verdict
        details = build_legality_details(evaluation, repository)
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
        repository = InMemoryCardRepository(cards)
        evaluation = LegalityPolicy(
            repository, suspended=(LEADER, MISSING_UNIT)
        ).evaluate_with_evidence(deck)
        details = build_legality_details(evaluation, repository)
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
from legality_presenter import build_legality_details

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
repository = InMemoryCardRepository(cards)
evaluation = LegalityPolicy(
    repository, suspended=list(cards)
).evaluate_with_evidence(deck)
details = build_legality_details(evaluation, repository)
print(",".join(detail.name for detail in details.suspended))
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


    def test_slot_legacy_missing_and_count_issue(self) -> None:
        empty = _slot_evidence_of(_LEADER_RULE, [])
        unresolved = _slot_evidence_of(
            _LEADER_RULE, [self.unresolved_leader]
        )
        valid = _slot_evidence_of(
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
                _slot_evidence_of(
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
                _slot_evidence_of(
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
                _slot_evidence_of(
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
        slot = _slot_evidence_of(
            _LEADER_RULE,
            [self.wrong_leader_entry, self.unresolved_leader],
        )
        self.assertEqual(
            _slot_type_issues(slot),
            (WrongSlotType(found_type="Unit"),),
        )
        base_slot = _slot_evidence_of(
            _BASE_RULE,
            [_entry("base", UNIT_ONE, self.unit_card)],
        )
        self.assertEqual(
            _slot_type_issues(base_slot),
            (WrongSlotType(found_type="Unit"),),
        )



if __name__ == "__main__":
    unittest.main()
