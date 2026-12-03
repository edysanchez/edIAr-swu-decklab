#!/usr/bin/env python3
"""Single raw/resolved deck model shared by both CLIs.

A deck is parsed once, every entry is resolved once through ``CardIndex``, and
``validate_deck`` and ``analysis`` consume the same object. Unresolved entries
are kept explicitly instead of being dropped or skipped.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Tuple

import swu_cards as sc
from card_resolver import CardIndex, Resolved, UnresolvedCard

Identity = Tuple[str, str]


def _format_of(data: Any) -> str:
    if isinstance(data, list):
        return "flat"
    if isinstance(data, dict):
        if isinstance(data.get("mainDeck"), list):
            return "case"
        if isinstance(data.get("deck"), list):
            return "swudb_json"
    return "json"


def _count(entry: Any) -> int:
    if not isinstance(entry, dict):
        return 1
    try:
        return int(entry.get("count", 1))
    except (TypeError, ValueError):
        return 1


def _type_name(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("name", ""))
    return str(value or "")


def _exp_code(card: Dict[str, Any]) -> str:
    expansion = card.get("expansion")
    if isinstance(expansion, dict):
        return str(expansion.get("code", ""))
    return ""


@dataclass(frozen=True)
class DeckEntry:
    zone: str
    ref: Dict[str, Any]
    count: int
    declared_type: str = ""
    resolved: Optional[Resolved] = None
    unresolved_reason: str = ""

    @property
    def identity(self) -> Optional[Identity]:
        return self.resolved.key if self.resolved else None


@dataclass(frozen=True)
class Deck:
    format: str
    entries: List[DeckEntry]
    secondleader: bool = False

    def zone(self, name: str) -> List[DeckEntry]:
        return [entry for entry in self.entries if entry.zone == name]

    @property
    def leaders(self) -> List[DeckEntry]:
        return self.zone("leader")

    @property
    def bases(self) -> List[DeckEntry]:
        return self.zone("base")

    @property
    def main(self) -> List[DeckEntry]:
        return self.zone("main")

    @property
    def sideboard(self) -> List[DeckEntry]:
        return self.zone("sideboard")

    @property
    def unresolved(self) -> List[DeckEntry]:
        return [entry for entry in self.entries if entry.resolved is None]

    def total(self, zone: str) -> int:
        return sum(entry.count for entry in self.zone(zone))


def _case_entries(data: Dict[str, Any]) -> tuple[List[DeckEntry], bool]:
    entries: List[DeckEntry] = []
    for raw in data.get("mainDeck") or []:
        if not isinstance(raw, dict):
            continue
        card = raw.get("card") or {}
        if not isinstance(card, dict):
            card = {}
        declared = _type_name(card.get("type"))
        if declared == "Leader":
            zone = "leader"
        elif declared == "Base":
            zone = "base"
        else:
            zone = "main"
        ref = {
            "name": card.get("title", ""),
            "subtitle": card.get("subtitle", "") or "",
            "set": _exp_code(card),
            "number": card.get("cardNumber"),
            "count": _count(raw),
        }
        entries.append(DeckEntry(zone, ref, _count(raw), declared))

    for raw in data.get("sideboard") or []:
        if not isinstance(raw, dict):
            continue
        card = raw.get("card") or {}
        if not isinstance(card, dict):
            card = {}
        ref = {
            "name": card.get("title", ""),
            "subtitle": card.get("subtitle", "") or "",
            "set": _exp_code(card),
            "number": card.get("cardNumber"),
            "count": _count(raw),
        }
        entries.append(
            DeckEntry("sideboard", ref, _count(raw), _type_name(card.get("type")))
        )
    return entries, "secondleader" in data


def _flat_entries(data: List[Any]) -> tuple[List[DeckEntry], bool]:
    entries: List[DeckEntry] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        declared = _type_name(raw.get("type")) or "Unit"
        if declared in ("Leader", "leaders"):
            zone = "leader"
        elif declared in ("Base", "bases"):
            zone = "base"
        elif declared in ("Sideboard",):
            zone = "sideboard"
        else:
            zone = "main"
        title = raw.get("title") or raw.get("name") or raw.get("cardName") or ""
        ref = {
            "name": title,
            "subtitle": raw.get("subtitle") or "",
            "count": _count(raw),
        }
        code = raw.get("code")
        if code:
            ref["code"] = str(code)
        entries.append(DeckEntry(zone, ref, _count(raw), declared))
    return entries, False


def _swudb_entries(data: Dict[str, Any]) -> tuple[List[DeckEntry], bool]:
    entries: List[DeckEntry] = []

    leader = data.get("leader")
    if isinstance(leader, dict):
        ref = dict(leader)
        ref["count"] = _count(leader)
        entries.append(DeckEntry("leader", ref, _count(leader)))

    base = data.get("base")
    if isinstance(base, dict):
        ref = dict(base)
        ref["count"] = _count(base)
        entries.append(DeckEntry("base", ref, _count(base)))

    for raw in data.get("deck") or []:
        if isinstance(raw, dict):
            ref = dict(raw)
            ref["count"] = _count(raw)
            entries.append(DeckEntry("main", ref, _count(raw)))

    for raw in data.get("sideboard") or []:
        if isinstance(raw, dict):
            ref = dict(raw)
            ref["count"] = _count(raw)
            entries.append(DeckEntry("sideboard", ref, _count(raw)))

    return entries, "secondleader" in data


def _text_entries(content: str) -> tuple[List[DeckEntry], bool]:
    parsed = sc.parse_deck_swu_text(content)
    entries: List[DeckEntry] = []

    for zone, key in (
        ("leader", "leader"),
        ("base", "base"),
    ):
        value = parsed.get(key)
        if isinstance(value, dict):
            entries.append(DeckEntry(zone, dict(value), _count(value)))

    for zone, key in (("main", "deck"), ("sideboard", "sideboard")):
        raw_entries = parsed.get(key)
        if not isinstance(raw_entries, list):
            continue
        for value in raw_entries:
            if isinstance(value, dict):
                entries.append(DeckEntry(zone, dict(value), _count(value)))

    secondleader = any(
        line.strip().lower() == "secondleader" for line in content.splitlines()
    )
    return entries, secondleader


def build_deck(content: str, index: CardIndex) -> Deck:
    """Parse and resolve a deck once.

    The returned entries preserve the zone, count, raw reference, declared type,
    resolved identity and, when resolution fails, the reason.
    """
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        deck_format = "text"
        entries, secondleader = _text_entries(content)
    else:
        deck_format = _format_of(data)
        if deck_format == "case" and isinstance(data, dict):
            entries, secondleader = _case_entries(data)
        elif deck_format == "flat" and isinstance(data, list):
            entries, secondleader = _flat_entries(data)
        elif isinstance(data, dict):
            entries, secondleader = _swudb_entries(data)
        else:
            entries, secondleader = [], False

    resolved: List[DeckEntry] = []
    for entry in entries:
        try:
            resolved_entry = index.resolve(entry.ref)
            resolved.append(replace(entry, resolved=resolved_entry))
        except UnresolvedCard as exc:
            resolved.append(
                replace(entry, resolved=None, unresolved_reason=exc.reason)
            )
    return Deck(deck_format, resolved, secondleader)
