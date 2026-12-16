#!/usr/bin/env python3
"""Strict resolution of deck card references against the local card database.

Resolution order:

1. explicit ``key`` (name, subtitle);
2. explicit ``set`` + ``number`` (numbers normalised to 3 digits);
3. ``id`` in ``SET_NUMBER`` form (padded or not, any case);
4. exact ``name`` + ``subtitle`` identity;
5. unique ``name`` fallback (used by the Poggle base, whose deck subtitle is empty).

Anything else raises :class:`UnresolvedCard`. The resolver never invents a card.
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, cast

from infrastructure.card_repository import CardData


class UnresolvedCard(Exception):
    """A deck reference that cannot be matched to the local card database."""

    def __init__(self, ref: object, reason: str):
        self.ref = ref
        self.reason = reason
        super().__init__(f"{reason}: {ref!r}")


@dataclass(frozen=True)
class Resolved:
    key: Tuple[str, str]
    card: CardData
    resolved_by: str


def normalize_set(value: object) -> str:
    """Normalise a set code to upper case."""
    return str(value or "").strip().upper()


def normalize_number(value: object) -> str:
    """Normalise a card number: digits are zero-padded to three places."""
    text = str(value if value is not None else "").strip()
    if text.isdigit():
        return text.zfill(3)
    return text.upper()


def parse_card_id(card_id: object) -> Optional[Tuple[str, str]]:
    """Parse ``SET_NUMBER`` into a normalised ``(set, number)`` pair."""
    if not isinstance(card_id, str) or "_" not in card_id:
        return None
    set_code, number = card_id.split("_", 1)
    return normalize_set(set_code), normalize_number(number)


class CardIndex:
    """Lookup index over the normalised card database."""

    def __init__(self, card_db: Dict[Tuple[str, str], CardData]):
        self.by_identity = dict(card_db)
        self.by_set_number: Dict[Tuple[str, str], Tuple[str, str]] = {}
        self.by_name: Dict[str, List[Tuple[str, str]]] = {}

        for key, card in self.by_identity.items():
            name, _subtitle = key
            self.by_name.setdefault(name, []).append(key)

            set_code = normalize_set(card.get("set"))
            number = normalize_number(card.get("number"))
            if set_code and number:
                self.by_set_number[(set_code, number)] = key

    def resolve(self, ref: object) -> Resolved:
        if not isinstance(ref, dict):
            raise UnresolvedCard(ref, "reference is not an object")
        data = cast(Dict[str, object], ref)

        if "key" in data:
            raw_key = data["key"]
            if (
                not isinstance(raw_key, (list, tuple))
                or len(raw_key) not in {1, 2}
            ):
                raise UnresolvedCard(
                    ref, "key must be a one- or two-element list of strings"
                )
            parts = [part for part in raw_key if isinstance(part, str)]
            if len(parts) != len(raw_key):
                raise UnresolvedCard(
                    ref, "key must be a one- or two-element list of strings"
                )
            key = (parts[0], parts[1]) if len(parts) == 2 else (parts[0], "")
            if key in self.by_identity:
                return Resolved(key, self.by_identity[key], "key")
            raise UnresolvedCard(ref, "identity not in card database")

        name = str(data.get("name", "")).strip() if "name" in data else None

        set_code = normalize_set(data.get("set"))
        number = normalize_number(data.get("number"))
        if set_code and number:
            set_number_key = self.by_set_number.get((set_code, number))
            if set_number_key:
                self._check_name(ref, set_number_key, name)
                return Resolved(set_number_key, self.by_identity[set_number_key], "set_number")

        parsed = parse_card_id(data.get("id"))
        if parsed:
            id_key = self.by_set_number.get(parsed)
            if id_key:
                self._check_name(ref, id_key, name)
                return Resolved(id_key, self.by_identity[id_key], "id")

        if name is not None:
            key = (name, str(data.get("subtitle") or "").strip())
            if key in self.by_identity:
                return Resolved(key, self.by_identity[key], "identity")

            matches = self.by_name.get(name, [])
            if len(matches) == 1:
                key = matches[0]
                return Resolved(key, self.by_identity[key], "name")
            if len(matches) > 1:
                raise UnresolvedCard(ref, "ambiguous name; add a subtitle or set/number")

        raise UnresolvedCard(ref, "no matching card in database")

    def _check_name(
        self,
        ref: object,
        key: Tuple[str, str],
        name: Optional[str],
    ) -> None:
        """Reject a set/number that points to a different card than the title."""
        if name is not None and name != key[0]:
            raise UnresolvedCard(
                ref,
                f"set/number points to {key[0]!r}, not {name!r}",
            )
