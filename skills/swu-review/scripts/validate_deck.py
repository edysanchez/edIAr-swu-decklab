#!/usr/bin/env python3
"""
validate_deck.py - Validate SWU Premier deck legality
Implements docs/rules.md
"""

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import deck_model as dm
import swu_cards as sc
from card_resolver import CardIndex, UnresolvedCard
from domain.services.aspect_penalty_service import AspectPenaltyService
from infrastructure.card_db_repository import CardDBRepository
from infrastructure.card_repository import CardData, Identity

PREMIER_SETS = {"JTL", "LOF", "IBH", "SEC", "LAW", "ASH", "HMW"}
SUSPENDED: frozenset[Identity] = frozenset()  # None as of 2026-10-26


def resolve_card(
    card_ref: Any,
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
    errors: List[str] = []
    warnings: List[str] = []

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
    leader_keys = {
        entry.identity for entry in leader_entries if entry.identity is not None
    }
    base_keys = {
        entry.identity for entry in base_entries if entry.identity is not None
    }

    if not leader_entries or not leader_keys:
        errors.append("No leader found or leader could not be resolved")
    if not base_entries or not base_keys:
        errors.append("No base found or base could not be resolved")

    for entry in leader_entries:
        if entry.resolved and entry.resolved.card.get("type") != "Leader":
            errors.append(
                "Leader slot must contain a Leader card "
                f"(found: {entry.resolved.card.get('type')})"
            )
    for entry in base_entries:
        if entry.resolved and entry.resolved.card.get("type") != "Base":
            errors.append(
                "Base slot must contain a Base card "
                f"(found: {entry.resolved.card.get('type')})"
            )

    deck_cards: Dict[Identity, int] = {}
    all_identities: Dict[Identity, int] = {}
    for entry in deck.main:
        key = entry.identity
        if key is None:
            errors.append(f"Could not resolve card in deck: {entry.ref}")
            continue
        deck_cards[key] = deck_cards.get(key, 0) + entry.count
        all_identities[key] = all_identities.get(key, 0) + entry.count

    sideboard_cards: Dict[Identity, int] = {}
    for entry in deck.sideboard:
        key = entry.identity
        if key is None:
            errors.append(f"Could not resolve card in sideboard: {entry.ref}")
            continue
        card_data = entry.resolved.card if entry.resolved else {}
        if key in leader_keys or key in base_keys or card_data.get("type") in (
            "Leader",
            "Base",
        ):
            errors.append(f"Leader or base cannot be in sideboard: {key}")
        sideboard_cards[key] = sideboard_cards.get(key, 0) + entry.count
        all_identities[key] = all_identities.get(key, 0) + entry.count

    leader_counts = [entry.count for entry in leader_entries]
    base_counts = [entry.count for entry in base_entries]
    if len(leader_counts) != 1 or leader_counts[0] != 1:
        errors.append(
            "Must have exactly 1 leader "
            f"(found: {sum(leader_counts)} in {len(leader_counts)} entries)"
        )
    if len(base_counts) != 1 or base_counts[0] != 1:
        errors.append(
            "Must have exactly 1 base "
            f"(found: {sum(base_counts)} in {len(base_counts)} entries)"
        )
    if deck.secondleader:
        errors.append("secondleader is not legal in Premier")

    for key in deck_cards:
        card_row = card_db.get(key)
        if card_row and card_row.get("type") in ("Leader", "Base"):
            errors.append(f"Leader or base cannot be in draw deck: {key}")

    for key in leader_keys | base_keys:
        all_identities.setdefault(key, 0)

    deck_size = sum(deck_cards.values())
    if deck_size < 50:
        errors.append(f"Draw deck must be at least 50 cards (found: {deck_size})")

    sideboard_size = sum(sideboard_cards.values())
    if sideboard_size > 10:
        errors.append(f"Sideboard must be at most 10 cards (found: {sideboard_size})")

    excluded = leader_keys | base_keys
    for key, count in all_identities.items():
        if key in excluded:
            continue
        if count > 3:
            card_row = card_db.get(key)
            if card_row:
                name = (
                    f"{card_row['name']} - {card_row['subtitle']}"
                    if card_row.get("subtitle")
                    else card_row["name"]
                )
            else:
                name = str(key)
            errors.append(f"Too many copies of {name}: {count} (max 3)")

    for key in deck_cards:
        card_row = card_db.get(key)
        if card_row and card_row["set"] not in PREMIER_SETS:
            errors.append(
                f"Card {card_row['name']} is from non-Premier set {card_row['set']}"
            )

    for key in sideboard_cards:
        card_row = card_db.get(key)
        if card_row and card_row["set"] not in PREMIER_SETS:
            errors.append(
                f"Sideboard card {card_row['name']} is from non-Premier set "
                f"{card_row['set']}"
            )

    for key in all_identities:
        if key in SUSPENDED:
            card_row = card_db.get(key)
            name = card_row["name"] if card_row else str(key)
            errors.append(f"Card {name} is suspended")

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

    return len(errors) == 0, errors, warnings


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
