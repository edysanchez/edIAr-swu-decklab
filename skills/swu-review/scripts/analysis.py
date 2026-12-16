#!/usr/bin/env python3
"""Build the deterministic card-analysis JSON for a SWU Premier deck.

The output is the contract described by ``analysis.schema.json``. It covers
legality, main-deck composition, card sheets (leader, base and main deck),
draw odds, findings and limitations. Meta, matchups, strategy and recommendations
are deliberately out of scope.

Usage (library):

    from analysis import build_analysis
    data = build_analysis("deck.json")

The CLI lives in ``swu_analyze.py``.
"""

import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import (
    Dict,
    List,
    NotRequired,
    Optional,
    Tuple,
    TypeAlias,
    TypedDict,
    Union,
    cast,
)

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import constants as C
import deck_model as dm
import swu_cards as sc
from card_resolver import CardIndex, Resolved
from cardmarket import CardmarketIndex, PriceDeck
from draw_odds import p_at_least_one
from domain.services.aspect_penalty_service import AspectPenaltyResult, AspectPenaltyService
from infrastructure.card_db_repository import CardDBRepository
from infrastructure.card_repository import CardData, CardRepository


ZONE_ORDER = {"leader": 0, "base": 1, "main": 2}
TYPE_ORDER = {"Unit": 0, "Event": 1, "Upgrade": 2}

JsonValue: TypeAlias = Union[
    None, bool, int, float, str, List["JsonValue"], Dict[str, "JsonValue"]
]
JsonDict: TypeAlias = Dict[str, JsonValue]


class _RawMeta(TypedDict, total=False):
    """Expected shape of the card-DB meta.json (not runtime-validated)."""

    fetched_at: str
    source: str
    sets: List[str]


class DbMeta(TypedDict):
    source: str
    data_as_of: str
    sets: List[str]
    schema_hash: str
    cards: int


class InputMeta(TypedDict):
    path: str
    sha256: str
    format: str
    n: int


class CardRef(TypedDict):
    identity: str
    name: str
    subtitle: str
    set: str
    number: str
    code: str
    count: int
    resolved_by: str


class DeckEntryOut(TypedDict):
    identity: str
    name: str
    subtitle: str
    copies: int


class UnresolvedEntry(TypedDict):
    zone: str
    ref: JsonDict
    reason: str


class CardFlags(TypedDict):
    off_aspect: bool
    no_price: bool
    unresolved_text: bool


class CardSheet(TypedDict):
    identity: str
    name: str
    subtitle: str
    set: str
    number: str
    code: str
    copies: int
    zone: str
    type: str
    cost: Optional[int]
    power: Optional[int]
    hp: Optional[int]
    upgrade_power: Optional[int]
    upgrade_hp: Optional[int]
    arenas: List[str]
    aspects: List[str]
    traits: List[str]
    keywords: List[str]
    unique: bool
    rarity: str
    text: Optional[str]
    text_status: str
    derived_tags: List[str]
    epic_action: Optional[str]
    double_sided: bool
    flags: CardFlags


class LegalityCheck(TypedDict):
    id: str
    ok: bool
    detail: str


class LegalityDraft(TypedDict):
    ok: bool
    errors: List[str]
    warnings: List[str]
    checks: List[LegalityCheck]


class LegalityResult(LegalityDraft):
    aspect_penalty: AspectPenaltyResult


class MeanCostBlock(TypedDict):
    value: float
    denominator: int


class ArenasBlock(TypedDict):
    ground: int
    space: int
    both: int
    unit_slots: int
    ground_pct: float
    space_pct: float


class PriceBlock(TypedDict):
    currency: str
    total: float
    priced_slots: int
    coverage_pct: float
    source: str
    snapshot: str


class Composition(TypedDict):
    n: int
    curve: Dict[str, int]
    curve_pct: Dict[str, float]
    mean_cost: MeanCostBlock
    types: Dict[str, int]
    type_pct: Dict[str, float]
    arenas: ArenasBlock
    distinct: int
    unique_slots: int
    price: PriceBlock
    no_cost_slots: int
    price_eur: NotRequired[PriceDeck]


class FindingCard(TypedDict):
    identity: str
    copies: int


class FindingThreshold(TypedDict):
    op: str
    value: Union[int, float]
    unit: str


class FindingEvidence(TypedDict):
    metric_path: str
    value: Union[int, float]
    denominator: Optional[int]
    pct: Optional[float]
    threshold: FindingThreshold
    cards: List[FindingCard]


class FindingSource(TypedDict):
    kind: str
    registry: str
    version: str


class Finding(TypedDict):
    id: str
    severity: str
    category: str
    statement: str
    evidence: FindingEvidence
    source: FindingSource


class Limitation(TypedDict):
    id: str
    category: str
    impact: str
    statement: str
    affects: List[str]
    detail: str
    mitigation: str


class OutOfScope(TypedDict):
    id: str
    statement: str


class PerCardOdds(TypedDict):
    identity: str
    name: str
    copies: int
    p: List[float]
    expected_copies: List[float]


class DrawOdds(TypedDict):
    model: str
    assumptions: List[str]
    n: int
    hand: int
    draw_per_regroup: int
    mulligan: bool
    rounds: List[int]
    per_card: List[PerCardOdds]


class DeckOutput(TypedDict):
    leader: Optional[CardRef]
    base: Optional[CardRef]
    main_deck: List[DeckEntryOut]
    sideboard: List[DeckEntryOut]
    unresolved: List[UnresolvedEntry]


class AnalysisDocument(TypedDict):
    schema_version: str
    generated_at: str
    tool_version: str
    rules_version: str
    db: DbMeta
    input: InputMeta
    deck: DeckOutput
    legality: LegalityResult
    composition: Composition
    cards: List[CardSheet]
    draw_odds: DrawOdds
    findings: List[Finding]
    limitations: List[Limitation]
    out_of_scope: List[OutOfScope]


def _round1(value: object) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _round2(value: object) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _to_int(value: object) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _identity(key: Tuple[str, str]) -> str:
    name, subtitle = key
    return f"{name}|{subtitle}" if subtitle else name


def _display_name(card: CardData) -> str:
    name = card.get("name", "")
    subtitle = card.get("subtitle", "") or ""
    return f"{name} - {subtitle}" if subtitle else name


def _code(card: CardData) -> str:
    return f"{card.get('set', '')}{card.get('number', '')}"


def _db_meta(
    card_db_path: Path,
    card_db: Dict[Tuple[str, str], CardData],
) -> DbMeta:
    meta_path = card_db_path.parent / "meta.json"
    if meta_path.exists():
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = cast(_RawMeta, json.load(f))
        data_as_of = str(meta.get("fetched_at", ""))[:10] or "unknown"
        source = meta.get("source", "unknown")
        sets = meta.get("sets") or sorted(
            {c.get("set", "") for c in card_db.values()}
        )
    else:
        data_as_of = "unknown"
        source = "unknown"
        sets = sorted({c.get("set", "") for c in card_db.values() if c.get("set")})

    canonical = json.dumps(
        [[list(key), card] for key, card in sorted(card_db.items())],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return {
        "source": source,
        "data_as_of": data_as_of,
        "sets": list(sets),
        "schema_hash": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "cards": len(card_db),
    }


def _card_ref(
    resolved: Optional[Resolved],
    count: int = 1,
) -> Optional[CardRef]:
    if resolved is None:
        return None
    key, card = resolved.key, resolved.card
    return {
        "identity": _identity(key),
        "name": key[0],
        "subtitle": key[1],
        "set": card.get("set", ""),
        "number": str(card.get("number", "")),
        "code": _code(card),
        "count": max(1, count),
        "resolved_by": resolved.resolved_by,
    }


def _deck_entry(
    key: Tuple[str, str],
    card: CardData,
    copies: int,
) -> DeckEntryOut:
    return {
        "identity": _identity(key),
        "name": key[0],
        "subtitle": key[1],
        "copies": copies,
    }


def _sheet(
    key: Tuple[str, str],
    card: CardData,
    zone: str,
    copies: int,
    provided_aspects: "Counter[str]",
) -> CardSheet:
    text = card.get("frontText")
    text = None if text is None else str(text)

    arenas = list(card.get("arenas") or [])
    aspects = list(card.get("aspects") or [])
    traits = list(card.get("traits") or [])
    keywords = list(card.get("keywords") or [])
    required_aspects = Counter(aspects)

    tags: List[str] = []
    tags.append(f"type:{card.get('type', 'Unknown')}")
    tags.extend(f"arena:{a}" for a in arenas)
    tags.extend(f"aspect:{a}" for a in aspects)
    tags.extend(f"trait:{t}" for t in traits)
    tags.extend(f"keyword:{k}" for k in keywords)
    if card.get("unique"):
        tags.append("unique")

    price = card.get("marketPriceUsd")
    try:
        has_price = price is not None and Decimal(str(price)) > 0
    except Exception:
        has_price = False

    return {
        "identity": _identity(key),
        "name": key[0],
        "subtitle": key[1],
        "set": card.get("set", ""),
        "number": str(card.get("number", "")),
        "code": _code(card),
        "copies": copies,
        "zone": zone,
        "type": card.get("type", "Unknown"),
        "cost": _to_int(card.get("cost")),
        "power": _to_int(card.get("power")),
        "hp": _to_int(card.get("hp")),
        "upgrade_power": _to_int(card.get("upgradePower")),
        "upgrade_hp": _to_int(card.get("upgradeHp")),
        "arenas": arenas,
        "aspects": aspects,
        "traits": traits,
        "keywords": keywords,
        "unique": bool(card.get("unique")),
        "rarity": card.get("rarity", ""),
        "text": text,
        "text_status": "present" if text is not None else "missing",
        "derived_tags": sorted(set(tags)),
        "epic_action": card.get("epicAction"),
        "double_sided": bool(card.get("doubleSided")),
        "flags": {
            "off_aspect": any(
                required_aspects[a] > provided_aspects[a]
                for a in required_aspects
            ),
            "no_price": not has_price,
            "unresolved_text": text is None,
        },
    }


def _zone_check(
    zone: str,
    resolved: Optional[Resolved],
    counts: List[int],
) -> Tuple[bool, str]:
    """Return (ok, detail) for "exactly one leader/base, count 1"."""
    if not counts:
        return False, f"No {zone} found or {zone} could not be resolved"
    if len(counts) > 1:
        return False, f"Exactly one {zone} required (found {len(counts)} entries)"
    if counts[0] != 1:
        return False, f"Exactly one {zone} required (found count {counts[0]})"
    if resolved is None:
        return False, f"{zone.capitalize()} could not be resolved"
    return True, f"Exactly one {zone}"


def _legality(
    leader: Optional[Resolved],
    base: Optional[Resolved],
    main_counts: "Counter[Tuple[str, str]]",
    side_counts: "Counter[Tuple[str, str]]",
    unresolved: List[UnresolvedEntry],
    card_db: Dict[Tuple[str, str], CardData],
    deck: dm.Deck,
) -> LegalityDraft:
    errors: List[str] = []
    warnings: List[str] = []
    checks: List[LegalityCheck] = []

    def check(check_id: str, ok: bool, detail: str) -> None:
        checks.append({"id": check_id, "ok": ok, "detail": detail})
        if not ok:
            errors.append(detail)

    check(
        "unresolved",
        not unresolved,
        f"{len(unresolved)} unresolved card reference(s)" if unresolved else "All card references resolved",
    )

    leader_counts = [entry.count for entry in deck.leaders]
    base_counts = [entry.count for entry in deck.bases]
    leader_ok, leader_detail = _zone_check("leader", leader, leader_counts)
    base_ok, base_detail = _zone_check("base", base, base_counts)
    check("leader", leader_ok, leader_detail)
    check("base", base_ok, base_detail)
    check(
        "secondleader",
        not deck.secondleader,
        "No secondleader field"
        if not deck.secondleader
        else "secondleader is not legal in Premier",
    )
    if leader is None:
        leader_type_ok = True
        leader_type_detail = "Not checked: no leader"
    elif leader.card.get("type") == "Leader":
        leader_type_ok = True
        leader_type_detail = "Leader slot contains a Leader"
    else:
        leader_type_ok = False
        leader_type_detail = "Leader slot does not contain a Leader"
    check("leader_type", leader_type_ok, leader_type_detail)

    if base is None:
        base_type_ok = True
        base_type_detail = "Not checked: no base"
    elif base.card.get("type") == "Base":
        base_type_ok = True
        base_type_detail = "Base slot contains a Base"
    else:
        base_type_ok = False
        base_type_detail = "Base slot does not contain a Base"
    check("base_type", base_type_ok, base_type_detail)

    bad_main = [key for key in main_counts if card_db[key].get("type") in ("Leader", "Base")]
    check(
        "main_zone",
        not bad_main,
        "Draw deck contains no leader or base" if not bad_main
        else f"Leader or base in draw deck: {', '.join(_identity(k) for k in bad_main)}",
    )

    bad_side = [key for key in side_counts if card_db[key].get("type") in ("Leader", "Base")]
    check(
        "sideboard_zone",
        not bad_side,
        "Sideboard contains no leader or base" if not bad_side
        else f"Leader or base in sideboard: {', '.join(_identity(k) for k in bad_side)}",
    )

    n = sum(main_counts.values())
    side_n = sum(side_counts.values())
    check("deck_size", n >= 50, f"Draw deck must be at least 50 cards (found: {n})")
    check("sideboard_size", side_n <= 10, f"Sideboard must be at most 10 cards (found: {side_n})")

    leader_key = leader.key if leader else None
    base_key = base.key if base else None
    combined = Counter(main_counts)
    combined.update(side_counts)
    over = [
        (key, count) for key, count in combined.items()
        if key not in (leader_key, base_key) and count > 3
    ]
    check(
        "copy_limit",
        not over,
        "All identities within 3 copies" if not over
        else "; ".join(f"{_identity(k)} has {c} copies (max 3)" for k, c in sorted(over)),
    )

    bad_sets = [
        key for key in combined
        if card_db[key].get("set") not in C.PREMIER_SETS
    ]
    check(
        "premier_sets",
        not bad_sets,
        "All cards from Premier sets" if not bad_sets
        else f"Non-Premier cards: {', '.join(_identity(k) for k in bad_sets)}",
    )

    suspended_keys = set(combined)
    if leader:
        suspended_keys.add(leader.key)
    if base:
        suspended_keys.add(base.key)
    suspended = [key for key in suspended_keys if key in C.SUSPENDED]
    check(
        "suspended",
        not suspended,
        "No suspended cards" if not suspended
        else f"Suspended cards: {', '.join(_identity(k) for k in suspended)}",
    )

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }


def _aspect_penalty(
    leader: Optional[Resolved],
    base: Optional[Resolved],
    main_counts: "Counter[Tuple[str, str]]",
    card_repository: CardRepository,
) -> AspectPenaltyResult:
    """Calculate aspect penalty using the domain service.

    Args:
        leader: Resolved leader card entity or None
        base: Resolved base card entity or None
        main_counts: Dictionary mapping card identities to copy counts
        card_repository: CardRepository implementation for data access

    Returns:
        Dictionary with aspect penalty information
    """
    # Create the domain service with injected repository
    penalty_service = AspectPenaltyService(card_repository)

    # Keys are the same (name, subtitle) tuples used by the card database
    leader_key = leader.key if leader is not None else None
    base_key = base.key if base is not None else None

    # Calculate penalty using the domain service
    return penalty_service.calculate_penalty(
        leader_key=leader_key,
        base_key=base_key,
        main_counts=main_counts
    )


def _composition(
    main_counts: "Counter[Tuple[str, str]]",
    card_db: Dict[Tuple[str, str], CardData],
    data_as_of: str,
    cm_index: Optional[CardmarketIndex] = None,
) -> Composition:
    n = sum(main_counts.values())
    curve: Counter[int] = Counter()
    no_cost = 0
    total_cost = 0
    cost_count = 0

    for key, copies in main_counts.items():
        cost = _to_int(card_db[key].get("cost"))
        if cost is None:
            no_cost += copies
        else:
            curve[cost] += copies
            total_cost += cost * copies
            cost_count += copies

    type_counts: Counter[str] = Counter()
    for key, copies in main_counts.items():
        type_counts[card_db[key].get("type", "Unknown")] += copies

    ground = 0
    space = 0
    both = 0
    unit_slots = 0
    for key, copies in main_counts.items():
        card = card_db[key]
        if card.get("type") != "Unit":
            continue
        unit_slots += copies
        arenas = card.get("arenas") or []
        is_ground = "Ground" in arenas
        is_space = "Space" in arenas
        if is_ground:
            ground += copies
        if is_space:
            space += copies
        if is_ground and is_space:
            both += copies

    unique_slots = sum(
        copies for key, copies in main_counts.items() if card_db[key].get("unique")
    )

    total_usd = Decimal("0")
    priced = 0
    for key, copies in main_counts.items():
        price = card_db[key].get("marketPriceUsd")
        if price is None:
            continue
        try:
            value = Decimal(str(price))
        except Exception:
            continue
        if value > 0:
            total_usd += value * copies
            priced += copies

    composition: Composition = {
        "n": n,
        "curve": {str(cost): curve[cost] for cost in sorted(curve)},
        "curve_pct": {
            str(cost): _round1(curve[cost] / n * 100) if n else 0.0
            for cost in sorted(curve)
        },
        "mean_cost": {
            "value": _round2(total_cost / cost_count) if cost_count else 0.0,
            "denominator": cost_count,
        },
        "types": dict(sorted(type_counts.items())),
        "type_pct": {
            key: _round1(count / n * 100) if n else 0.0
            for key, count in sorted(type_counts.items())
        },
        "arenas": {
            "ground": ground,
            "space": space,
            "both": both,
            "unit_slots": unit_slots,
            "ground_pct": _round1(ground / unit_slots * 100) if unit_slots else 0.0,
            "space_pct": _round1(space / unit_slots * 100) if unit_slots else 0.0,
        },
        "distinct": len(main_counts),
        "unique_slots": unique_slots,
        "price": {
            "currency": C.PRICE_CURRENCY,
            "total": _round2(total_usd),
            "priced_slots": priced,
            "coverage_pct": _round1(priced / n * 100) if n else 0.0,
            "source": C.PRICE_SOURCE,
            "snapshot": data_as_of,
        },
        "no_cost_slots": no_cost,
    }

    # Optional Cardmarket EUR block. Kept separate from the USD total: the two
    # currencies are never summed or compared in the output.
    if cm_index is not None:
        composition["price_eur"] = cm_index.price_deck(main_counts, card_db)

    return composition


def _findings(
    composition: Composition,
    main_counts: "Counter[Tuple[str, str]]",
    card_db: Dict[Tuple[str, str], CardData],
    unresolved: List[UnresolvedEntry],
) -> List[Finding]:
    findings: List[Finding] = []
    if unresolved or composition["n"] == 0:
        return findings

    arenas = composition["arenas"]
    if arenas["unit_slots"] > 0 and arenas["space_pct"] < 15.0:
        space_cards: List[FindingCard] = [
            {"identity": _identity(key), "copies": copies}
            for key, copies in sorted(main_counts.items())
            if "Space" in (card_db[key].get("arenas") or [])
        ]
        verb = "is" if arenas["space"] == 1 else "are"
        findings.append({
            "id": "arena-imbalance",
            "severity": "warning",
            "category": "composition",
            "statement": (
                f"Only {arenas['space']} of {arenas['unit_slots']} unit slots "
                f"{verb} Space ({arenas['space_pct']}%)."
            ),
            "evidence": {
                "metric_path": "composition.arenas.space",
                "value": arenas["space"],
                "denominator": arenas["unit_slots"],
                "pct": arenas["space_pct"],
                "threshold": {"op": "<", "value": 15, "unit": "pct_of_unit_slots"},
                "cards": space_cards,
            },
            "source": {
                "kind": "threshold",
                "registry": "reference/findings.md#arena-imbalance",
                "version": "1",
            },
        })

    price = composition["price"]
    if price["coverage_pct"] < 100.0:
        unpriced: List[FindingCard] = [
            {"identity": _identity(key), "copies": copies}
            for key, copies in sorted(main_counts.items())
            if card_db[key].get("marketPriceUsd") in (None, "", "0", "0.00")
        ]
        findings.append({
            "id": "price-coverage",
            "severity": "warning",
            "category": "composition",
            "statement": (
                f"{price['priced_slots']} of {composition['n']} main-deck slots "
                f"have a market price ({price['coverage_pct']}%)."
            ),
            "evidence": {
                "metric_path": "composition.price.coverage_pct",
                "value": price["priced_slots"],
                "denominator": composition["n"],
                "pct": price["coverage_pct"],
                "threshold": {"op": "<", "value": 100, "unit": "pct_of_main_deck_slots"},
                "cards": unpriced,
            },
            "source": {
                "kind": "threshold",
                "registry": "reference/findings.md#price-coverage",
                "version": "1",
            },
        })

    return sorted(findings, key=lambda f: f["id"])


def _limitations(
    db: DbMeta,
    composition: Composition,
    unresolved: List[UnresolvedEntry],
    findings: List[Finding],
) -> List[Limitation]:
    price = composition["price"]
    items: List[Limitation] = [
        {
            "id": "data-snapshot",
            "category": "data",
            "impact": "info",
            "statement": (
                f"Card data snapshot: {db['data_as_of']} from {db['source']} "
                f"({len(db['sets'])} sets, {db['cards']} cards)."
            ),
            "affects": ["legality", "composition", "cards", "draw_odds"],
            "detail": "Any set released after the snapshot is invisible to this analysis.",
            "mitigation": "Re-run fetch_cards.py and check db.data_as_of.",
        },
        {
            "id": "premier-only-db",
            "category": "data",
            "impact": "degraded",
            "statement": "Only Premier sets are fetched; older printings are not in the local DB.",
            "affects": ["legality", "cards"],
            "detail": (
                "Reprint legality by card version cannot be verified. An old printing "
                "may be reported as unresolved even when a Premier reprint exists."
            ),
            "mitigation": "Resolve by name+subtitle or add non-Premier printings to the DB.",
        },
    ]

    if unresolved:
        items.append({
            "id": "unresolved-identity",
            "category": "data",
            "impact": "blocking",
            "statement": f"{len(unresolved)} card reference(s) could not be resolved.",
            "affects": ["legality", "composition", "cards", "draw_odds"],
            "detail": (
                "Unresolved cards are excluded from composition and draw odds. "
                "Totals may not sum to N and composition findings are suppressed."
            ),
            "mitigation": "Fix the deck reference or refresh the card database.",
        })

    items.extend([
        {
            "id": "price-snapshot",
            "category": "data",
            "impact": "info" if price["coverage_pct"] == 100.0 else "degraded",
            "statement": (
                f"Prices are market {price['currency']} from {price['source']}, "
                f"snapshot {price['snapshot']}, coverage {price['coverage_pct']}%."
            ),
            "affects": ["composition.price"],
            "detail": "No foil, EUR, shipping or seller variation. Not an appraisal.",
            "mitigation": "Read the total as an estimate with the stated coverage.",
        },
        {
            "id": "draw-goldfish",
            "category": "model",
            "impact": "degraded",
            "statement": "Draw odds use a goldfish model.",
            "affects": ["draw_odds"],
            "detail": (
                "Opening hand 6, +2 per regroup, no mulligan, no other draw, "
                "no thinning, no recursion, no opponent interaction."
            ),
            "mitigation": "Read as an upper bound on seeing a card, not on playing it.",
        },
        {
            "id": "no-rules-engine",
            "category": "model",
            "impact": "info",
            "statement": "Card text is reproduced from the DB, not interpreted.",
            "affects": ["cards", "findings"],
            "detail": "Keywords are listed, not simulated. Draw, removal and ramp are not classified.",
            "mitigation": "Use the card sheets for manual reading.",
        },
        {
            "id": "rules-version",
            "category": "rules",
            "impact": "info",
            "statement": f"Legality follows the local rules verified on {C.RULES_VERSION}.",
            "affects": ["legality"],
            "detail": "Errata, suspensions or event-specific rules after that date are not included.",
            "mitigation": "Check the official Comprehensive Event Guide.",
        },
        {
            "id": "sideboard-legal-only",
            "category": "scope",
            "impact": "info",
            "statement": "The sideboard is used for legality only.",
            "affects": ["composition", "cards", "draw_odds"],
            "detail": "Sideboard cards get no composition slots, no card sheets and no draw odds.",
            "mitigation": "Analyse the sideboard separately if needed.",
        },
        {
            "id": "heuristic-thresholds",
            "category": "heuristic",
            "impact": "degraded" if findings else "info",
            "statement": "Findings use versioned heuristic thresholds, not rules of the game.",
            "affects": ["findings"],
            "detail": "A threshold crossing is an observation, not a verdict.",
            "mitigation": "Read reference/findings.md for the rationale.",
        },
        {
            "id": "text-semantics-not-analyzed",
            "category": "scope",
            "impact": "degraded",
            "statement": "Draw, removal and ramp are not classified in this version.",
            "affects": ["findings", "cards"],
            "detail": (
                "The absence of a finding is not a claim that the deck lacks an effect. "
                "A curated taxonomy is planned for v0.2."
            ),
            "mitigation": "Read card text manually.",
        },
    ])

    eur = composition.get("price_eur")
    if eur:
        items.append({
            "id": "price-eur-snapshot",
            "category": "data",
            "impact": "info" if eur["coverage_pct"] == 100.0 else "degraded",
            "statement": (
                f"EUR prices come from {eur['source']}, snapshot "
                f"{eur['snapshot']}, coverage {eur['coverage_pct']}% "
                f"({eur['basis']})."
            ),
            "affects": ["composition.price_eur"],
            "detail": (
                "One cheapest non-foil quote per card identity; foil, shipping, "
                "seller variation and currency conversion are not included. "
                "Never mix this total with the USD total."
            ),
            "mitigation": "Read the total as an estimate with the stated coverage.",
        })

    return items


def _out_of_scope() -> List[OutOfScope]:
    return [
        {"id": "meta", "statement": "Meta share, staple density and archetype data."},
        {"id": "matchups", "statement": "Matchup win rates and sideboard plans."},
        {"id": "strategy", "statement": "Play lines, target lines and scenarios."},
        {"id": "cuts_adds", "statement": "Recommended cuts or additions."},
        {"id": "council", "statement": "Multi-perspective council review."},
        {"id": "subjective_grades", "statement": "Card or deck quality scores without a rubric."},
        {"id": "price_speculation", "statement": "Price forecasts or investment advice."},
    ]


def _draw_odds(
    main_counts: "Counter[Tuple[str, str]]",
    card_db: Dict[Tuple[str, str], CardData],
    n: int,
    max_round: int,
) -> DrawOdds:
    rounds = list(range(0, max_round + 1))
    per_card: List[PerCardOdds] = []
    for key, copies in sorted(main_counts.items()):
        probabilities: List[float] = []
        expected: List[float] = []
        for round_number in rounds:
            drawn = C.DRAW_HAND + round_number * C.DRAW_PER_REGROUP
            probabilities.append(_round1(p_at_least_one(n, copies, drawn) * 100))
            expected.append(_round2(drawn * copies / n) if n else 0.0)
        per_card.append({
            "identity": _identity(key),
            "name": _display_name(card_db[key]),
            "copies": copies,
            "p": probabilities,
            "expected_copies": expected,
        })

    return {
        "model": "hypergeometric_goldfish",
        "assumptions": [
            f"Population: {n} main-deck cards; leader and base are not drawn.",
            f"Opening hand: {C.DRAW_HAND} cards.",
            f"After each round, during the regroup phase, the player draws {C.DRAW_PER_REGROUP} cards.",
            "No mulligan, no other card draw, no thinning, no recursion, no opponent interaction.",
            "P(at least one by n draws) = 1 - C(N-K, n) / C(N, n).",
            "Expected copies by n draws = n * K / N.",
            "P(see) is not P(play): resources and playability are not modelled.",
        ],
        "n": n,
        "hand": C.DRAW_HAND,
        "draw_per_regroup": C.DRAW_PER_REGROUP,
        "mulligan": False,
        "rounds": rounds,
        "per_card": per_card,
    }


def build_analysis(
    deck_path: str | Path,
    card_db_path: Optional[str | Path] = None,
    generated_at: Optional[str] = None,
    max_round: Optional[int] = None,
    cm_index: Optional[CardmarketIndex] = None,
) -> JsonDict:
    """Build the full analysis dict for a deck file.

    ``cm_index`` is an optional :class:`cardmarket.CardmarketIndex`. When given,
    ``composition.price_eur`` is added next to the USD block; when omitted, the
    output is unchanged. The document is modelled as ``AnalysisDocument``
    internally and exposed as ``JsonDict`` at the shared JSON boundary.
    """
    deck_path = Path(deck_path)
    content = deck_path.read_text(encoding="utf-8")
    input_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()

    if card_db_path is None:
        card_db_path = C.CARD_DB_PATH
    card_db_path = Path(card_db_path)
    card_db = sc.load_swu_cards(card_db_path)
    card_repository = CardDBRepository(card_db)
    index = CardIndex(card_db)

    model = dm.build_deck(content, index)
    deck_format = model.format
    unresolved: List[UnresolvedEntry] = [
        {
            "zone": entry.zone,
            "ref": cast(JsonDict, entry.ref),
            "reason": entry.unresolved_reason,
        }
        for entry in model.unresolved
    ]

    leader_entry = next((entry for entry in model.leaders if entry.resolved), None)
    base_entry = next((entry for entry in model.bases if entry.resolved), None)
    leader = leader_entry.resolved if leader_entry else None
    base = base_entry.resolved if base_entry else None

    main_counts: Counter[Tuple[str, str]] = Counter()
    for entry in model.main:
        key = entry.resolved.key if entry.resolved else None
        if key:
            main_counts[key] += max(1, entry.count)

    side_counts: Counter[Tuple[str, str]] = Counter()
    for entry in model.sideboard:
        key = entry.resolved.key if entry.resolved else None
        if key:
            side_counts[key] += max(1, entry.count)

    n = sum(main_counts.values())
    db = _db_meta(card_db_path, card_db)
    legality: LegalityResult = {
        **_legality(
            leader, base, main_counts, side_counts, unresolved, card_db, model
        ),
        "aspect_penalty": _aspect_penalty(
            leader, base, main_counts, card_repository
        ),
    }
    composition = _composition(main_counts, card_db, db["data_as_of"], cm_index)
    findings = _findings(composition, main_counts, card_db, unresolved)
    limitations = _limitations(db, composition, unresolved, findings)

    provided_aspects: Counter[str] = Counter()
    if leader:
        provided_aspects.update(leader.card.get("aspects") or [])
    if base:
        provided_aspects.update(base.card.get("aspects") or [])

    cards: List[CardSheet] = []
    if leader and leader_entry:
        cards.append(_sheet(
            leader.key, leader.card, "leader",
            max(1, leader_entry.count), provided_aspects,
        ))
    if base and base_entry:
        cards.append(_sheet(
            base.key, base.card, "base",
            max(1, base_entry.count), provided_aspects,
        ))
    for key, copies in main_counts.items():
        cards.append(_sheet(key, card_db[key], "main", copies, provided_aspects))
    cards.sort(key=lambda c: (
        ZONE_ORDER.get(c["zone"], 9),
        TYPE_ORDER.get(c["type"], 9),
        c["cost"] if c["cost"] is not None else 999,
        c["name"],
        c["subtitle"],
    ))

    if generated_at is None:
        generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if max_round is None:
        max_round = C.DRAW_MAX_ROUND

    document: AnalysisDocument = {
        "schema_version": C.SCHEMA_VERSION,
        "generated_at": generated_at,
        "tool_version": C.TOOL_VERSION,
        "rules_version": C.RULES_VERSION,
        "db": db,
        "input": {
            "path": str(deck_path),
            "sha256": input_sha256,
            "format": deck_format,
            "n": n,
        },
        "deck": {
            "leader": _card_ref(leader, leader_entry.count if leader_entry else 1),
            "base": _card_ref(base, base_entry.count if base_entry else 1),
            "main_deck": [
                _deck_entry(key, card_db[key], copies)
                for key, copies in sorted(main_counts.items())
            ],
            "sideboard": [
                _deck_entry(key, card_db[key], copies)
                for key, copies in sorted(side_counts.items())
            ],
            "unresolved": unresolved,
        },
        "legality": legality,
        "composition": composition,
        "cards": cards,
        "draw_odds": _draw_odds(main_counts, card_db, n, max_round),
        "findings": findings,
        "limitations": limitations,
        "out_of_scope": _out_of_scope(),
    }
    return cast(JsonDict, document)
