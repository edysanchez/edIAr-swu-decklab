#!/usr/bin/env python3
"""Raw deck structure shared by ``validate_deck`` and ``analysis``.

Both CLIs must enforce the same Premier structure. ``validate_deck.load_deck``
collapses leader/base entries and loses counts, so the raw input is inspected
here and both callers consume this model.
"""

import json
from dataclasses import dataclass
from typing import Any, List, Optional


@dataclass(frozen=True)
class ZoneEntry:
    count: int
    type: str = ""


@dataclass(frozen=True)
class DeckStructure:
    format: str
    leaders: List[ZoneEntry]
    bases: List[ZoneEntry]
    main: List[ZoneEntry]
    sideboard: List[ZoneEntry]
    secondleader: bool


def detect_format(content: str) -> str:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return "text"
    if isinstance(data, list):
        return "flat"
    if isinstance(data, dict):
        if isinstance(data.get("mainDeck"), list):
            return "case"
        if isinstance(data.get("deck"), list):
            return "swudb_json"
    return "json"


def _entry_count(entry: Any) -> int:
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


def _case_entry(entry: Any) -> Optional[ZoneEntry]:
    if not isinstance(entry, dict):
        return None
    card = entry.get("card") or {}
    return ZoneEntry(_entry_count(entry), _type_name(card.get("type")))


def _flat_entry(entry: Any) -> Optional[ZoneEntry]:
    if not isinstance(entry, dict):
        return None
    return ZoneEntry(_entry_count(entry), _type_name(entry.get("type")))


def _parse_text(content: str) -> DeckStructure:
    leaders: List[ZoneEntry] = []
    bases: List[ZoneEntry] = []
    main: List[ZoneEntry] = []
    sideboard: List[ZoneEntry] = []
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

        if "|" in line:
            parts = [part.strip() for part in line.split("|")]
            if len(parts) < 2:
                continue
            raw_count = parts[0]
        else:
            parts = line.split(None, 1)
            if len(parts) != 2:
                continue
            raw_count = parts[0]
        try:
            count = int(raw_count)
        except ValueError:
            continue
        entry = ZoneEntry(count)
        if section == "leader":
            leaders.append(entry)
        elif section == "base":
            bases.append(entry)
        elif section == "sideboard":
            sideboard.append(entry)
        else:
            main.append(entry)

    return DeckStructure("text", leaders, bases, main, sideboard, secondleader)


def _parse_json(content: str) -> DeckStructure:
    data = json.loads(content)
    deck_format = detect_format(content)
    leaders: List[ZoneEntry] = []
    bases: List[ZoneEntry] = []
    main: List[ZoneEntry] = []
    sideboard: List[ZoneEntry] = []
    secondleader = False

    if deck_format == "case" and isinstance(data, dict):
        secondleader = bool(data.get("secondleader"))
        for raw_entry in data.get("mainDeck") or []:
            entry = _case_entry(raw_entry)
            if entry is None:
                continue
            if entry.type == "Leader":
                leaders.append(entry)
            elif entry.type == "Base":
                bases.append(entry)
            else:
                main.append(entry)
        for raw_entry in data.get("sideboard") or []:
            entry = _case_entry(raw_entry)
            if entry is not None:
                sideboard.append(entry)
        return DeckStructure(
            "case", leaders, bases, main, sideboard, secondleader
        )

    if deck_format == "flat" and isinstance(data, list):
        for raw_entry in data:
            entry = _flat_entry(raw_entry)
            if entry is None:
                continue
            if entry.type in ("Leader", "leaders"):
                leaders.append(entry)
            elif entry.type in ("Base", "bases"):
                bases.append(entry)
            else:
                main.append(entry)
        return DeckStructure(
            "flat", leaders, bases, main, sideboard, secondleader
        )

    if isinstance(data, dict):
        secondleader = bool(data.get("secondleader"))
        leader = data.get("leader")
        base = data.get("base")
        if isinstance(leader, dict):
            leaders.append(ZoneEntry(_entry_count(leader)))
        if isinstance(base, dict):
            bases.append(ZoneEntry(_entry_count(base)))
        for raw_entry in data.get("deck") or []:
            entry = _flat_entry(raw_entry)
            if entry is not None:
                main.append(entry)
        for raw_entry in data.get("sideboard") or []:
            entry = _flat_entry(raw_entry)
            if entry is not None:
                sideboard.append(entry)
        return DeckStructure(
            deck_format, leaders, bases, main, sideboard, secondleader
        )

    return DeckStructure(deck_format, leaders, bases, main, sideboard, False)


def parse_structure(content: str) -> DeckStructure:
    deck_format = detect_format(content)
    if deck_format == "text":
        return _parse_text(content)
    return _parse_json(content)
