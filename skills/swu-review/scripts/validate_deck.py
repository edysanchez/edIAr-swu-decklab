#!/usr/bin/env python3
"""
validate_deck.py - Validate SWU Premier deck legality
Implements docs/rules.md
"""

import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import constants as C
import deck_model as dm
import swu_cards as sc
from card_resolver import CardIndex, UnresolvedCard
from domain.card_repository import CardData, Identity
from domain.services.aspect_penalty_service import AspectPenaltyService
from domain.services.legality_policy import LegalityPolicy
from infrastructure.card_db_repository import CardDBRepository
from legality_presenter import render_legacy_errors


def resolve_card(
    card_ref: object,
    card_db: Dict[Identity, CardData],
    index: Optional[CardIndex] = None,
) -> Optional[Identity]:
    """Resolve a card reference through the shared ``CardIndex``."""
    if index is None:
        index = CardIndex(card_db)
    try:
        return index.resolve(card_ref).key
    except UnresolvedCard:
        return None


def _single_identity(entries: List[dm.DeckEntry]) -> Optional[Identity]:
    if len(entries) == 1 and entries[0].resolved:
        return entries[0].identity
    return None


def calculate_aspect_penalty(
    leader_key: Optional[Identity],
    base_key: Optional[Identity],
    deck_cards: Dict[Identity, int],
    card_db: Dict[Identity, CardData],
) -> Tuple[int, int]:
    """Calculate aspect penalty (not a legality check)."""
    if not leader_key or not base_key:
        return 0, 0
    if leader_key not in card_db or base_key not in card_db:
        return 0, 0

    service = AspectPenaltyService(CardDBRepository(card_db))
    result = service.calculate_penalty(leader_key, base_key, deck_cards)
    return result["total"], result["max"]


def validate_deck(
    deck_path: str | Path,
    verbose: bool = True,
) -> Tuple[bool, List[str], List[str]]:
    try:
        card_db = sc.load_swu_cards()
    except FileNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    index = CardIndex(card_db)

    try:
        content = Path(deck_path).read_text(encoding="utf-8")
        deck = dm.build_deck(content, index)
    except Exception as e:
        print(f"ERROR: Failed to load deck: {e}", file=sys.stderr)
        sys.exit(1)

    if verbose:
        print(f"Validating: {deck_path}")
        print("=" * 60)

    leader_entries = deck.leaders
    base_entries = deck.bases
    deck_cards: Dict[Identity, int] = {}
    for entry in deck.main:
        key = entry.identity
        if key is not None:
            deck_cards[key] = deck_cards.get(key, 0) + entry.count
    sideboard_size = sum(
        entry.count for entry in deck.sideboard if entry.identity is not None
    )

    repository = CardDBRepository(card_db)
    policy = LegalityPolicy(
        repository,
        premier_sets=C.PREMIER_SETS,
        suspended=C.SUSPENDED,
    )
    evaluation = policy.evaluate_with_evidence(deck)
    verdict = evaluation.verdict
    errors = render_legacy_errors(evaluation, repository)
    warnings = verdict["warnings"]
    valid = len(errors) == 0
    deck_size = sum(deck_cards.values())

    leader_key = _single_identity(leader_entries)
    base_key = _single_identity(base_entries)
    total_penalty, max_penalty = calculate_aspect_penalty(
        leader_key, base_key, deck_cards, card_db
    )

    if verbose:
        print("\nDeck structure:")
        leader = leader_entries[0].resolved if leader_entries else None
        base = base_entries[0].resolved if base_entries else None
        if leader:
            card = leader.card
            print(
                f"  Leader: {card['name']} - {card['subtitle']} "
                f"({card['set']} {card['number']})"
            )
        if base:
            card = base.card
            print(
                f"  Base: {card['name']} - {card['subtitle']} "
                f"({card['set']} {card['number']})"
            )
        print(f"  Draw deck: {deck_size} cards")
        print(f"  Sideboard: {sideboard_size} cards")
        print(f"  Distinct cards (main deck): {len(deck_cards)}")

        print("\nAspect penalty (not a legality issue):")
        print(f"  Total penalty: {total_penalty}")
        print(f"  Max penalty: {max_penalty}")

        print("\nValidation:")
        if errors:
            print(f"  ❌ ILLEGAL ({len(errors)} error(s))")
            for err in errors:
                print(f"     - {err}")
        else:
            print("  ✅ LEGAL")
        print("=" * 60)

    return valid, errors, warnings


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Validate SWU Premier deck legality")
    parser.add_argument("deck", help="Path to deck file (SWUDB JSON or text)")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--quiet", action="store_true", help="Only output result")
    args = parser.parse_args()

    valid, errors, warnings = validate_deck(args.deck, verbose=not args.quiet)

    if args.json:
        import json

        result = {"valid": valid, "errors": errors, "warnings": warnings}
        print(json.dumps(result, indent=2))

    sys.exit(0 if valid else 1)


if __name__ == "__main__":
    main()
