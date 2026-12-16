#!/usr/bin/env python3
"""
swu_cards.py - Shared helpers for SWU card data.

Loads card data from data/, parses decklists in SWUDB formats,
provides name+subtitle identity lookups.
"""

import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple, TypedDict, cast

sys.path.insert(0, str(Path(__file__).parent.parent))

from infrastructure.card_normalizer import normalize_card_data  # noqa: E402
from infrastructure.card_repository import CardData, Identity  # noqa: E402
from json_types import JsonDict, JsonValue  # noqa: E402


class DeckEntry(TypedDict, total=False):
    name: str
    subtitle: str
    count: int
    set: str
    number: str
    id: str
    code: str
    key: Identity


class ParsedDeck(TypedDict, total=False):
    leader: Optional[DeckEntry]
    base: Optional[DeckEntry]
    deck: List[DeckEntry]
    sideboard: List[DeckEntry]


class ResolvedEntry(TypedDict):
    key: Identity
    count: int


class ResolvedDeck(TypedDict):
    leader: Optional[Identity]
    base: Optional[Identity]
    deck: List[ResolvedEntry]
    sideboard: List[ResolvedEntry]
    unresolved: List[Tuple[str, Identity]]


def get_data_dir() -> Path:
    """Get the data directory for card/price caches."""
    # Look for data/ relative to script location or cwd
    cwd = Path.cwd()
    if (cwd / "data").exists():
        return cwd / "data"
    # Look relative to this file
    here = Path(__file__).parent
    for p in [here / ".." / ".." / "data", here / ".." / "data"]:
        if p.exists():
            return p.resolve()
    return cwd / "data"


def load_swu_cards(card_db_path: Optional[Path] = None) -> Dict[Identity, CardData]:
    """
    Load and normalize card database.
    Returns dict keyed by (name, subtitle) with card data.
    Only includes VariantType == 'Normal' and excludes tokens.
    """
    if card_db_path is None:
        data_dir = get_data_dir()
        card_db_path = data_dir / "swudb" / "cards_normalized.json"
    
    if not card_db_path.exists():
        raise FileNotFoundError(f"Card database not found: {card_db_path}. Run fetch_cards.py first.")
    
    with open(card_db_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    # Convert string keys back to tuples and canonicalise the row values.
    cards: Dict[Identity, CardData] = {}
    for k, v in data.items():
        # Key is stored as "Name|Subtitle" or just "Name"
        if '|' in k:
            name, subtitle = k.split('|', 1)
        else:
            name, subtitle = k, ""
        cards[(name, subtitle)] = normalize_card_data(v)
    
    return cards


def card_identity_key(name: str, subtitle: str = "") -> Tuple[str, str]:
    """Get canonical card identity key (name, subtitle)."""
    return (name.strip(), (subtitle or "").strip())


def parse_deck_swu_json(deck_data: JsonDict) -> ParsedDeck:
    """
    Parse SWUDB JSON format.
    Returns dict with leader, base, deck, sideboard (all as identity keys).
    """
    result: ParsedDeck = {
        "leader": None,
        "base": None,
        "deck": [],
        "sideboard": []
    }
    
    # Leader
    if "leader" in deck_data and deck_data["leader"]:
        leader = deck_data["leader"]
        if isinstance(leader, dict):
            leader_data = leader
            leader_id = cast(str, leader_data.get("id", ""))
            # Parse SET_NUMBER format
            if "_" in leader_id:
                set_code, num = leader_id.split("_", 1)
                result["leader"] = {"set": set_code, "number": num, "id": leader_id}
    
    # Base
    if "base" in deck_data and deck_data["base"]:
        base = deck_data["base"]
        if isinstance(base, dict):
            base_data = base
            base_id = cast(str, base_data.get("id", ""))
            if "_" in base_id:
                set_code, num = base_id.split("_", 1)
                result["base"] = {"set": set_code, "number": num, "id": base_id}
    
    # Deck
    for card in cast(List[JsonValue], deck_data.get("deck", [])):
        if isinstance(card, dict):
            card_data = card
            card_id = cast(str, card_data.get("id", ""))
            count = cast(int, card_data.get("count", 1))
            if "_" in card_id:
                set_code, num = card_id.split("_", 1)
                result["deck"].append({
                    "set": set_code, 
                    "number": num, 
                    "id": card_id, 
                    "count": count
                })
    
    # Sideboard
    for card in cast(List[JsonValue], deck_data.get("sideboard", [])):
        if isinstance(card, dict):
            card_data = card
            card_id = cast(str, card_data.get("id", ""))
            count = cast(int, card_data.get("count", 1))
            if "_" in card_id:
                set_code, num = card_id.split("_", 1)
                result["sideboard"].append({
                    "set": set_code, 
                    "number": num, 
                    "id": card_id, 
                    "count": count
                })
    
    return result


def parse_deck_swu_text(text: str) -> ParsedDeck:
    """
    Parse SWUDB text format (Melee/Picklist style).
    Sections: Leader, Base, MainDeck, Sideboard
    Lines like: "3 | Card Name | Subtitle" or "1 | Card Name"
    """
    result: ParsedDeck = {
        "leader": None,
        "base": None,
        "deck": [],
        "sideboard": []
    }
    
    lines = text.strip().split('\n')
    current_section = None
    
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        # Check for section headers
        if line.lower() in ['leader', 'leaders']:
            current_section = 'leader'
            continue
        elif line.lower() in ['base', 'bases']:
            current_section = 'base'
            continue
        elif line.lower() in ['maindeck', 'main deck', 'main']:
            current_section = 'deck'
            continue
        elif line.lower() in ['sideboard', 'side board']:
            current_section = 'sideboard'
            continue
        
        # Parse card line
        # Try to split by |
        if '|' in line:
            parts = [p.strip() for p in line.split('|')]
            if len(parts) >= 2:
                try:
                    count = int(parts[0])
                    name = parts[1]
                    subtitle = parts[2] if len(parts) > 2 else ""
                except ValueError:
                    continue
            else:
                continue
        else:
            # Try to parse "3 Card Name"
            parts = line.split(None, 1)
            if len(parts) == 2:
                try:
                    count = int(parts[0])
                    rest = parts[1]
                    # Could be "Name | Subtitle" or just "Name"
                    if '|' in rest:
                        name_parts = [p.strip() for p in rest.split('|')]
                        name = name_parts[0]
                        subtitle = name_parts[1] if len(name_parts) > 1 else ""
                    else:
                        name = rest
                        subtitle = ""
                except ValueError:
                    continue
            else:
                continue
        
        card_entry = cast(
            DeckEntry,
            {"name": name, "subtitle": subtitle, "count": count},
        )
        
        if current_section == 'leader':
            result["leader"] = card_entry
        elif current_section == 'base':
            result["base"] = card_entry
        elif current_section == 'deck':
            result["deck"].append(card_entry)
        elif current_section == 'sideboard':
            result["sideboard"].append(card_entry)
    
    return result


def resolve_deck_to_identities(
    deck_parsed: ParsedDeck,
    card_db: Dict[Identity, CardData],
) -> ResolvedDeck:
    """
    Resolve parsed deck to card identities using the card database.
    Returns deck with resolved card identities.
    """
    result: ResolvedDeck = {
        "leader": None,
        "base": None,
        "deck": [],
        "sideboard": [],
        "unresolved": []
    }
    
    # Try to resolve by ID first if available
    if deck_parsed.get("leader") and isinstance(deck_parsed["leader"], dict) and "id" in deck_parsed["leader"]:
        # Would need reverse lookup by set/number - for now skip
        pass
    elif deck_parsed.get("leader") and isinstance(deck_parsed["leader"], dict) and "name" in deck_parsed["leader"]:
        key = card_identity_key(deck_parsed["leader"]["name"], deck_parsed["leader"].get("subtitle", ""))
        if key in card_db:
            result["leader"] = key
        else:
            result["unresolved"].append(("leader", key))
    
    if deck_parsed.get("base") and isinstance(deck_parsed["base"], dict) and "name" in deck_parsed["base"]:
        key = card_identity_key(deck_parsed["base"]["name"], deck_parsed["base"].get("subtitle", ""))
        if key in card_db:
            result["base"] = key
        else:
            result["unresolved"].append(("base", key))
    
    for card in deck_parsed.get("deck", []):
        if isinstance(card, dict) and "name" in card:
            key = card_identity_key(card["name"], card.get("subtitle", ""))
            if key in card_db:
                result["deck"].append({"key": key, "count": card["count"]})
            else:
                result["unresolved"].append(("deck", key))
    
    for card in deck_parsed.get("sideboard", []):
        if isinstance(card, dict) and "name" in card:
            key = card_identity_key(card["name"], card.get("subtitle", ""))
            if key in card_db:
                result["sideboard"].append({"key": key, "count": card["count"]})
            else:
                result["unresolved"].append(("sideboard", key))
    
    return result
