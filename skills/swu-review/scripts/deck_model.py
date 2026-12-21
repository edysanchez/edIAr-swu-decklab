#!/usr/bin/env python3
"""Single raw/resolved deck model shared by both CLIs.

A deck is parsed once, every entry is resolved once through ``CardIndex``, and
``validate_deck`` and ``analysis`` consume the same object. Unresolved entries
are kept explicitly instead of being dropped or skipped.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import List, Optional, Tuple, cast

from card_resolver import CardIndex, Resolved, UnresolvedCard
from json_types import JsonDict, JsonValue

Identity = Tuple[str, str]


def _format_of(data: JsonValue) -> str:
    if isinstance(data, list):
        return "flat"
    if isinstance(data, dict):
        if isinstance(data.get("mainDeck"), list):
            return "case"
        if isinstance(data.get("deck"), list):
            return "swudb_json"
    return "json"


def _count(entry: JsonValue) -> int:
    if not isinstance(entry, dict):
        return 1
    try:
        return int(cast(str | int | float | bool, entry.get("count", 1)))
    except (TypeError, ValueError):
        return 1


def _type_name(value: JsonValue) -> str:
    if isinstance(value, dict):
        return str(value.get("name", ""))
    return str(value or "")


def _exp_code(card: JsonDict) -> str:
    expansion = card.get("expansion")
    if isinstance(expansion, dict):
        return str(expansion.get("code", ""))
    return ""


@dataclass(frozen=True)
class DeckEntry:
    zone: str
    ref: JsonDict
    count: int
    declared_type: str = ""
    resolved: Optional[Resolved] = None
    unresolved_reason: str = ""

    @property
    def identity(self) -> Optional[Identity]:
        return self.resolved.key if self.resolved else None

    def __post_init__(self) -> None:
        """Reject states the deck parser can never produce."""
        if self.resolved is not None and self.count < 1:
            raise ValueError(
                "resolved deck entries must have count >= 1"
            )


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


def _case_entries(data: JsonDict) -> tuple[List[DeckEntry], bool]:
    entries: List[DeckEntry] = []
    for raw in cast(List[JsonValue], data.get("mainDeck") or []):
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
        ref: JsonDict = {
            "name": card.get("title", ""),
            "subtitle": card.get("subtitle", "") or "",
            "set": _exp_code(card),
            "number": card.get("cardNumber"),
            "count": _count(raw),
        }
        entries.append(DeckEntry(zone, ref, _count(raw), declared))

    for raw in cast(List[JsonValue], data.get("sideboard") or []):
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


def _flat_entries(data: List[JsonValue]) -> tuple[List[DeckEntry], bool]:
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
        ref: JsonDict = {
            "name": title,
            "subtitle": raw.get("subtitle") or "",
            "count": _count(raw),
        }
        code = raw.get("code")
        if code:
            ref["code"] = str(code)
        entries.append(DeckEntry(zone, ref, _count(raw), declared))
    return entries, False


def _swudb_entries(data: JsonDict) -> tuple[List[DeckEntry], bool]:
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

    for raw in cast(List[JsonValue], data.get("deck") or []):
        if isinstance(raw, dict):
            ref = dict(raw)
            ref["count"] = _count(raw)
            entries.append(DeckEntry("main", ref, _count(raw)))

    for raw in cast(List[JsonValue], data.get("sideboard") or []):
        if isinstance(raw, dict):
            ref = dict(raw)
            ref["count"] = _count(raw)
            entries.append(DeckEntry("sideboard", ref, _count(raw)))

    return entries, "secondleader" in data


def _text_line(line: str) -> tuple[int, str, str]:
    count = 1
    if "|" in line:
        parts = [part.strip() for part in line.split("|")]
        if len(parts) >= 2:
            try:
                count = int(parts[0])
                return count, parts[1], parts[2] if len(parts) > 2 else ""
            except ValueError:
                return 1, line, ""
        return 1, line, ""

    parts = line.split(None, 1)
    if len(parts) != 2:
        return 1, line, ""
    try:
        count = int(parts[0])
    except ValueError:
        return 1, line, ""
    rest = parts[1]
    if "|" in rest:
        name_parts = [part.strip() for part in rest.split("|")]
        return count, name_parts[0], name_parts[1] if len(name_parts) > 1 else ""
    return count, rest, ""


def _text_entries(content: str) -> tuple[List[DeckEntry], bool]:
    entries: List[DeckEntry] = []
    section = ""
    secondleader = False

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        lower = line.lower()
        if lower in {"leader", "leaders"}:
            section = "leader"
            continue
        if lower in {"base", "bases"}:
            section = "base"
            continue
        if lower in {"maindeck", "main deck", "main"}:
            section = "main"
            continue
        if lower in {"sideboard", "side board"}:
            section = "sideboard"
            continue
        if lower == "secondleader":
            secondleader = True
            continue
        if section not in {"leader", "base", "main", "sideboard"}:
            continue

        count, name, subtitle = _text_line(line)
        ref: JsonDict = {"name": name or line, "subtitle": subtitle, "count": count}
        entries.append(DeckEntry(section, ref, count))

    return entries, secondleader


def build_deck(content: str, index: CardIndex) -> Deck:
    """Parse and resolve a deck once.

    The returned entries preserve the zone, count, raw reference, declared type,
    resolved identity and, when resolution fails, the reason.
    """
    try:
        data = cast(JsonValue, json.loads(content))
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
        if entry.count < 1:
            resolved.append(
                replace(
                    entry,
                    resolved=None,
                    unresolved_reason="count must be at least 1",
                )
            )
            continue
        try:
            resolved_entry = index.resolve(entry.ref)
            resolved.append(replace(entry, resolved=resolved_entry))
        except UnresolvedCard as exc:
            resolved.append(
                replace(entry, resolved=None, unresolved_reason=exc.reason)
            )
    return Deck(deck_format, resolved, secondleader)
