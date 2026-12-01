#!/usr/bin/env python3
"""
validate_deck.py - Validate SWU Premier deck legality
Implements docs/rules.md
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, cast

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import deck_structure as ds
import swu_cards as sc
from domain.services.aspect_penalty_service import AspectPenaltyService
from infrastructure.card_db_repository import CardDBRepository
from infrastructure.card_repository import CardData, Identity

PREMIER_SETS = {"JTL", "LOF", "IBH", "SEC", "LAW", "ASH", "HMW"}
SUSPENDED: frozenset[Identity] = frozenset()  # None as of 2026-10-26


def load_deck(deck_path: str | Path) -> "sc.ParsedDeck":
    path = Path(deck_path)
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Try JSON first
    try:
        data = json.loads(content)
        if isinstance(data, list):
            return parse_flat_list(data)
        if isinstance(data, dict):
            # Case format: mainDeck/sideboard with card objects
            if 'mainDeck' in data and isinstance(data['mainDeck'], list):
                return parse_case_format(data)
            if 'deck' in data and isinstance(data['deck'], list):
                if data['deck'] and isinstance(data['deck'][0], dict):
                    if 'id' in data['deck'][0]:
                        return sc.parse_deck_swu_json(data)
                    elif 'key' in data['deck'][0]:
                        return cast(sc.ParsedDeck, data)
                # could be list of dicts without id
                return sc.parse_deck_swu_json(data)
            # maybe top-level leader/base/deck as dicts
            if 'leader' in data or 'base' in data:
                return sc.parse_deck_swu_json(data)
            return sc.parse_deck_swu_json(data)
    except json.JSONDecodeError:
        pass

    # Try text format
    return sc.parse_deck_swu_text(content)


def parse_flat_list(data: List[Any]) -> "sc.ParsedDeck":
    """Parse flat list format."""
    result: sc.ParsedDeck = {"leader": None, "base": None, "deck": [], "sideboard": []}
    for e in data:
        if not isinstance(e, dict):
            continue
        t = e.get("type", "Unit")
        if isinstance(t, dict):
            t = t.get("name", "Unit")
        count = int(e.get("count", 1))
        title = e.get("title") or e.get("name") or e.get("cardName") or ""
        subtitle = e.get("subtitle") or ""
        entry = cast(
            sc.DeckEntry,
            {"name": title, "subtitle": subtitle, "count": count},
        )
        code = e.get("code")
        if code:
            entry["code"] = str(code)
        if t in ("Leader", "leaders"):
            if result["leader"] is None:
                result["leader"] = entry
            continue
        if t in ("Base", "bases"):
            if result["base"] is None:
                result["base"] = entry
            continue
        if t in ("Sideboard",):
            result["sideboard"].append(entry)
            continue
        result["deck"].append(entry)
    return result


def parse_case_format(data: Dict[str, Any]) -> "sc.ParsedDeck":
    """Parse the case study format (mainDeck/sideboard with nested card objects)."""
    result: sc.ParsedDeck = {"leader": None, "base": None, "deck": [], "sideboard": []}
    
    for card_entry in data.get('mainDeck', []):
        card = card_entry.get('card', {})
        count = card_entry.get('count', 1)
        card_type = card.get('type', {}).get('name', '') if isinstance(card.get('type'), dict) else ''
        code = card.get('expansion', {}).get('code', '') if isinstance(card.get('expansion'), dict) else ''
        number = card.get('cardNumber')
        title = card.get('title', '')
        subtitle = card.get('subtitle', '') or ''
        
        entry = cast(
            sc.DeckEntry,
            {
                'name': title,
                'subtitle': subtitle,
                'count': count,
                'set': code,
                'number': number
            },
        )
        
        if card_type == 'Leader':
            result['leader'] = entry
        elif card_type == 'Base':
            result['base'] = entry
        else:
            result['deck'].append(entry)
    
    for card_entry in data.get('sideboard', []):
        card = card_entry.get('card', {})
        count = card_entry.get('count', 1)
        code = card.get('expansion', {}).get('code', '') if isinstance(card.get('expansion'), dict) else ''
        number = card.get('cardNumber')
        title = card.get('title', '')
        subtitle = card.get('subtitle', '') or ''
        
        entry = cast(
            sc.DeckEntry,
            {
                'name': title,
                'subtitle': subtitle,
                'count': count,
                'set': code,
                'number': number
            },
        )
        result['sideboard'].append(entry)
    
    return result


def resolve_card(
    card_ref: Any,
    card_db: Dict[Identity, CardData],
) -> Optional[Identity]:
    """Resolve a card reference to its identity."""
    if isinstance(card_ref, dict):
        if 'key' in card_ref:
            key = card_ref['key']
            if (
                isinstance(key, (list, tuple))
                and len(key) == 2
                and all(isinstance(part, str) for part in key)
            ):
                return (key[0], key[1])
            return None
        if 'name' in card_ref:
            key = sc.card_identity_key(card_ref['name'], card_ref.get('subtitle', ''))
            return key
        if 'id' in card_ref:
            set_code = card_ref.get('set', '')
            number = card_ref.get('number', '')
            for (name, subtitle), card in card_db.items():
                if card.get('set') == set_code and card.get('number') == number:
                    return (name, subtitle)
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
    
    try:
        content = Path(deck_path).read_text(encoding="utf-8")
        structure = ds.parse_structure(content)
        deck = load_deck(deck_path)
    except Exception as e:
        print(f"ERROR: Failed to load deck: {e}", file=sys.stderr)
        sys.exit(1)
    
    if verbose:
        print(f"Validating: {deck_path}")
        print("=" * 60)
    
    all_identities: Dict[Identity, int] = {}
    
    leader_key = resolve_card(deck.get('leader'), card_db)
    if leader_key:
        all_identities[leader_key] = all_identities.get(leader_key, 0) + 1
    else:
        errors.append("No leader found or leader could not be resolved")
    
    base_key = resolve_card(deck.get('base'), card_db)
    if base_key:
        all_identities[base_key] = all_identities.get(base_key, 0) + 1
    else:
        errors.append("No base found or base could not be resolved")

    if leader_key:
        leader_data = card_db.get(leader_key)
        if leader_data and leader_data.get("type") != "Leader":
            errors.append(
                "Leader slot must contain a Leader card "
                f"(found: {leader_data.get('type')})"
            )
    if base_key:
        base_data = card_db.get(base_key)
        if base_data and base_data.get("type") != "Base":
            errors.append(
                "Base slot must contain a Base card "
                f"(found: {base_data.get('type')})"
            )

    deck_cards: Dict[Identity, int] = {}
    for card in deck.get('deck', []):
        key = resolve_card(card, card_db)
        if key:
            count = card.get('count', 1) if isinstance(card, dict) else 1
            deck_cards[key] = deck_cards.get(key, 0) + count
            all_identities[key] = all_identities.get(key, 0) + count
        else:
            errors.append(f"Could not resolve card in deck: {card}")
    
    sideboard_cards: Dict[Identity, int] = {}
    for card in deck.get('sideboard', []):
        key = resolve_card(card, card_db)
        if key:
            count = card.get('count', 1) if isinstance(card, dict) else 1
            card_data = card_db.get(key)
            if (
                key in (leader_key, base_key)
                or (card_data and card_data.get("type") in ("Leader", "Base"))
            ):
                errors.append(f"Leader or base cannot be in sideboard: {key}")
            sideboard_cards[key] = sideboard_cards.get(key, 0) + count
            all_identities[key] = all_identities.get(key, 0) + count
        else:
            errors.append(f"Could not resolve card in sideboard: {card}")
    
    leader_counts = [entry.count for entry in structure.leaders]
    base_counts = [entry.count for entry in structure.bases]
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
    if structure.secondleader:
        errors.append("secondleader is not legal in Premier")

    for key in deck_cards:
        card_data = card_db.get(key)
        if card_data and card_data.get("type") in ("Leader", "Base"):
            errors.append(f"Leader or base cannot be in draw deck: {key}")

    deck_size = sum(deck_cards.values())
    if deck_size < 50:
        errors.append(f"Draw deck must be at least 50 cards (found: {deck_size})")
    
    sideboard_size = sum(sideboard_cards.values())
    if sideboard_size > 10:
        errors.append(f"Sideboard must be at most 10 cards (found: {sideboard_size})")
    
    for key, count in all_identities.items():
        if key == leader_key or key == base_key:
            continue
        if count > 3:
            card_data = card_db.get(key)
            if card_data:
                name = (
                    f"{card_data['name']} - {card_data['subtitle']}"
                    if card_data.get('subtitle')
                    else card_data['name']
                )
            else:
                name = str(key)
            errors.append(f"Too many copies of {name}: {count} (max 3)")
    
    for key in deck_cards:
        card_data = card_db.get(key)
        if card_data and card_data['set'] not in PREMIER_SETS:
            errors.append(
                f"Card {card_data['name']} is from non-Premier set {card_data['set']}"
            )
    
    for key in sideboard_cards:
        card_data = card_db.get(key)
        if card_data and card_data['set'] not in PREMIER_SETS:
            errors.append(
                f"Sideboard card {card_data['name']} is from non-Premier set {card_data['set']}"
            )
    
    for key in all_identities:
        if key in SUSPENDED:
            card_data = card_db.get(key)
            name = card_data['name'] if card_data else str(key)
            errors.append(f"Card {name} is suspended")
    
    total_penalty, max_penalty = calculate_aspect_penalty(leader_key, base_key, deck_cards, card_db)
    
    if verbose:
        print("\nDeck structure:")
        if leader_key:
            leader = card_db.get(leader_key)
            if leader:
                print(f"  Leader: {leader['name']} - {leader['subtitle']} ({leader['set']} {leader['number']})")
        if base_key:
            b = card_db.get(base_key)
            if b:
                print(f"  Base: {b['name']} - {b['subtitle']} ({b['set']} {b['number']})")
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
    parser = argparse.ArgumentParser(description='Validate SWU Premier deck legality')
    parser.add_argument('deck', help='Path to deck file (SWUDB JSON or text)')
    parser.add_argument('--json', action='store_true', help='Output as JSON')
    parser.add_argument('--quiet', action='store_true', help='Only output result')
    args = parser.parse_args()
    
    valid, errors, warnings = validate_deck(args.deck, verbose=not args.quiet)
    
    if args.json:
        result = {"valid": valid, "errors": errors, "warnings": warnings}
        print(json.dumps(result, indent=2))
    
    sys.exit(0 if valid else 1)


if __name__ == '__main__':
    main()
