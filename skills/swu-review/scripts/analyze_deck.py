#!/usr/bin/env python3
"""
analyze_deck.py - Analyze SWU Premier deck
Implements docs/metrics.md (composition, aspect penalty, price)
Card database only, no meta.
"""

import json
import sys
from pathlib import Path
from collections import Counter
from decimal import Decimal
from typing import Dict, TypedDict, Tuple

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import deck_model as dm
import swu_cards as sc
from card_resolver import CardIndex
from validate_deck import calculate_aspect_penalty


class AnalyzeSummary(TypedDict):
    n: int
    curve: Dict[int, int]
    mean_cost: float
    types: Dict[str, int]
    ground: int
    space: int
    unit_slots: int
    distinct: int
    unique_slots: int
    total_penalty: int
    max_penalty: int
    total_usd: float
    priced: int
    coverage: float


def analyze_deck(
    deck_path: str | Path,
    verbose: bool = True,
    card_db_path: str | Path | None = None,
) -> AnalyzeSummary:
    try:
        card_db = sc.load_swu_cards(
            Path(card_db_path) if card_db_path is not None else None
        )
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
        print(f"Analyzing: {deck_path}")
        print("=" * 60)
    
    leader_entry = next((entry for entry in deck.leaders if entry.resolved), None)
    base_entry = next((entry for entry in deck.bases if entry.resolved), None)
    leader_key = leader_entry.identity if leader_entry else None
    base_key = base_entry.identity if base_entry else None
    
    deck_cards: Dict[Tuple[str, str], int] = {}
    for entry in deck.main:
        key = entry.identity
        if key:
            deck_cards[key] = deck_cards.get(key, 0) + entry.count
    
    N = sum(deck_cards.values())
    
    if verbose:
        print(f"\nDeck: {N} cards")
        if leader_key:
            leader = card_db.get(leader_key)
            if leader:
                print(f"Leader: {leader['name']} - {leader['subtitle']} ({leader['set']})")
        if base_key:
            b = card_db.get(base_key)
            if b:
                print(f"Base: {b['name']} - {b['subtitle']} ({b['set']})")
    
    # Curve
    curve: Counter[int] = Counter()
    no_cost = 0
    total_cost = 0
    cost_count = 0
    for key, count in deck_cards.items():
        card_data = card_db.get(key)
        if not card_data:
            continue
        cost = card_data.get('cost')
        if cost is None:
            no_cost += count
        else:
            try:
                c = int(cost)
                curve[c] += count
                total_cost += c * count
                cost_count += count
            except (ValueError, TypeError):
                no_cost += count
    
    mean_cost = total_cost / cost_count if cost_count > 0 else 0
    
    if verbose:
        print("\nCurve:")
        for cost in sorted(curve.keys()):
            pct = (curve[cost] / N * 100) if N > 0 else 0
            print(f"  {cost}: {curve[cost]} ({pct:.1f}%)")
        if no_cost > 0:
            pct = (no_cost / N * 100) if N > 0 else 0
            print(f"  -: {no_cost} ({pct:.1f}%)")
        print(f"  Mean cost: {mean_cost:.2f} (of {cost_count} cards with cost)")
    
    # Type split
    type_counts: Counter[str] = Counter()
    for key, count in deck_cards.items():
        card_data = card_db.get(key)
        if card_data:
            t = card_data.get('type') or 'Unknown'
            type_counts[t] += count
    
    if verbose:
        print("\nType split:")
        for t in ['Unit', 'Event', 'Upgrade']:
            if type_counts[t] > 0:
                pct = (type_counts[t] / N * 100) if N > 0 else 0
                print(f"  {t}: {type_counts[t]} ({pct:.1f}%)")
    
    # Arena split
    ground = 0
    space = 0
    unit_slots = 0
    for key, count in deck_cards.items():
        card_data = card_db.get(key)
        if not card_data:
            continue
        if card_data.get('type') == 'Unit':
            unit_slots += count
            arenas = card_data.get('arenas') or []
            if 'Ground' in arenas:
                ground += count
            if 'Space' in arenas:
                space += count
    
    if verbose:
        print(f"\nArena split ({unit_slots} unit slots):")
        g_pct = (ground / unit_slots * 100) if unit_slots > 0 else 0
        s_pct = (space / unit_slots * 100) if unit_slots > 0 else 0
        print(f"  Ground: {ground} ({g_pct:.1f}%)")
        print(f"  Space: {space} ({s_pct:.1f}%)")
    
    # Distinct cards
    distinct = len(deck_cards)
    
    if verbose:
        print(f"\nDistinct cards: {distinct}")
    
    # Unique-icon slots
    unique_slots = 0
    for key, count in deck_cards.items():
        card_data = card_db.get(key)
        if card_data and card_data.get('unique'):
            unique_slots += count
    
    if verbose:
        print(f"Unique-icon slots: {unique_slots}")
    
    # Aspect penalty
    total_penalty, max_penalty = calculate_aspect_penalty(leader_key, base_key, deck_cards, card_db)
    
    if verbose:
        print("\nAspect penalty:")
        print(f"  Total: {total_penalty}")
        print(f"  Max: {max_penalty}")
    
    # Price
    total_usd = Decimal('0')
    priced = 0
    for key, count in deck_cards.items():
        card_data = card_db.get(key)
        if card_data and card_data.get('marketPriceUsd'):
            try:
                price = Decimal(str(card_data['marketPriceUsd']))
                if price > 0:
                    total_usd += price * count
                    priced += count
            except (ArithmeticError, ValueError, TypeError):
                pass
    
    coverage = (priced / N * 100) if N > 0 else 0
    
    if verbose:
        print("\nPrice (USD, swu-db):")
        print(f"  Total: ${total_usd:.2f}")
        print(f"  Coverage: {priced}/{N} ({coverage:.1f}%)")
        print("=" * 60)
    
    return {
        "n": N,
        "curve": dict(curve),
        "mean_cost": mean_cost,
        "types": dict(type_counts),
        "ground": ground,
        "space": space,
        "unit_slots": unit_slots,
        "distinct": distinct,
        "unique_slots": unique_slots,
        "total_penalty": total_penalty,
        "max_penalty": max_penalty,
        "total_usd": float(total_usd),
        "priced": priced,
        "coverage": coverage
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description='Analyze SWU Premier deck')
    parser.add_argument('deck', help='Path to deck file')
    parser.add_argument('--json', action='store_true', help='Output as JSON')
    parser.add_argument(
        '--card-db',
        default=None,
        help='Path to cards_normalized.json (defaults to data/swudb/).',
    )
    args = parser.parse_args()
    
    result = analyze_deck(
        args.deck,
        verbose=not args.json,
        card_db_path=args.card_db,
    )
    
    if args.json:
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
