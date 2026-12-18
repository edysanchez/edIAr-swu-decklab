"""Domain service for SWU Premier deck legality rules.

Both ``validate_deck`` and ``analysis`` consume this single policy. The policy
depends only on the domain ``CardRepository`` port and a structural deck view,
so it does not import infrastructure adapters or script-level modules.
"""

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from typing import List, Optional, Protocol, TypedDict

from domain.card_repository import CardData, CardRepository, Identity

PREMIER_SETS: frozenset[str] = frozenset(
    {"JTL", "LOF", "IBH", "SEC", "LAW", "ASH", "HMW"}
)
SUSPENDED: frozenset[Identity] = frozenset()  # None as of 2026-10-26


class LegalityCheck(TypedDict):
    id: str
    ok: bool
    detail: str


class LegalityVerdict(TypedDict):
    ok: bool
    errors: List[str]
    warnings: List[str]
    checks: List[LegalityCheck]


class ResolvedCardView(Protocol):
    @property
    def key(self) -> Identity: ...

    @property
    def card(self) -> CardData: ...


class DeckEntryView(Protocol):
    @property
    def count(self) -> int: ...

    @property
    def identity(self) -> Optional[Identity]: ...

    @property
    def resolved(self) -> Optional[ResolvedCardView]: ...


class DeckView(Protocol):
    @property
    def leaders(self) -> Sequence[DeckEntryView]: ...

    @property
    def bases(self) -> Sequence[DeckEntryView]: ...

    @property
    def main(self) -> Sequence[DeckEntryView]: ...

    @property
    def sideboard(self) -> Sequence[DeckEntryView]: ...

    @property
    def unresolved(self) -> Sequence[DeckEntryView]: ...

    @property
    def secondleader(self) -> bool: ...


def _identity(key: Identity) -> str:
    name, subtitle = key
    return f"{name}|{subtitle}" if subtitle else name


def _zone_check(
    zone: str,
    resolved: Optional[ResolvedCardView],
    counts: List[int],
) -> tuple[bool, str]:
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


def _resolved_card(entries: Sequence[DeckEntryView]) -> Optional[ResolvedCardView]:
    for entry in entries:
        if entry.resolved is not None:
            return entry.resolved
    return None


def _zone_counts(entries: Sequence[DeckEntryView]) -> Counter[Identity]:
    counts: Counter[Identity] = Counter()
    for entry in entries:
        key = entry.identity
        if key is not None:
            counts[key] += max(1, entry.count)
    return counts


class LegalityPolicy:
    """Shared Premier legality policy for validation and analysis entry points."""

    def __init__(
        self,
        card_repository: CardRepository,
        *,
        premier_sets: Collection[str] = PREMIER_SETS,
        suspended: Collection[Identity] = SUSPENDED,
    ) -> None:
        self.card_repository = card_repository
        self.premier_sets = frozenset(premier_sets)
        self.suspended = frozenset(suspended)

    def _card(self, key: Identity) -> CardData:
        return self.card_repository.get_card(key) or {}

    def _check_leader_base(
        self,
        deck: DeckView,
        check: Callable[[str, bool, str], None],
    ) -> tuple[Optional[ResolvedCardView], Optional[ResolvedCardView]]:
        leader = _resolved_card(deck.leaders)
        base = _resolved_card(deck.bases)
        leader_ok, leader_detail = _zone_check(
            "leader", leader, [entry.count for entry in deck.leaders]
        )
        base_ok, base_detail = _zone_check(
            "base", base, [entry.count for entry in deck.bases]
        )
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
            leader_type_ok, leader_type_detail = True, "Not checked: no leader"
        elif leader.card.get("type") == "Leader":
            leader_type_ok, leader_type_detail = (
                True,
                "Leader slot contains a Leader",
            )
        else:
            leader_type_ok, leader_type_detail = (
                False,
                "Leader slot does not contain a Leader",
            )
        check("leader_type", leader_type_ok, leader_type_detail)
        if base is None:
            base_type_ok, base_type_detail = True, "Not checked: no base"
        elif base.card.get("type") == "Base":
            base_type_ok, base_type_detail = True, "Base slot contains a Base"
        else:
            base_type_ok, base_type_detail = (
                False,
                "Base slot does not contain a Base",
            )
        check("base_type", base_type_ok, base_type_detail)
        return leader, base

    def evaluate(self, deck: DeckView) -> LegalityVerdict:
        errors: List[str] = []
        warnings: List[str] = []
        checks: List[LegalityCheck] = []

        def check(check_id: str, ok: bool, detail: str) -> None:
            checks.append({"id": check_id, "ok": ok, "detail": detail})
            if not ok:
                errors.append(detail)

        unresolved = deck.unresolved
        check(
            "unresolved",
            len(unresolved) == 0,
            f"{len(unresolved)} unresolved card reference(s)"
            if unresolved
            else "All card references resolved",
        )
        leader, base = self._check_leader_base(deck, check)

        main_counts = _zone_counts(deck.main)
        side_counts = _zone_counts(deck.sideboard)
        bad_main = [
            key
            for key in main_counts
            if self._card(key).get("type") in ("Leader", "Base")
        ]
        check(
            "main_zone",
            not bad_main,
            "Draw deck contains no leader or base"
            if not bad_main
            else f"Leader or base in draw deck: {', '.join(_identity(k) for k in bad_main)}",
        )

        bad_side = [
            key
            for key in side_counts
            if self._card(key).get("type") in ("Leader", "Base")
        ]
        check(
            "sideboard_zone",
            not bad_side,
            "Sideboard contains no leader or base"
            if not bad_side
            else f"Leader or base in sideboard: {', '.join(_identity(k) for k in bad_side)}",
        )

        n = sum(main_counts.values())
        side_n = sum(side_counts.values())
        check(
            "deck_size",
            n >= 50,
            f"Draw deck must be at least 50 cards (found: {n})",
        )
        check(
            "sideboard_size",
            side_n <= 10,
            f"Sideboard must be at most 10 cards (found: {side_n})",
        )

        leader_key = leader.key if leader else None
        base_key = base.key if base else None
        combined = Counter(main_counts)
        combined.update(side_counts)
        over = [
            (key, count)
            for key, count in combined.items()
            if key not in (leader_key, base_key) and count > 3
        ]
        check(
            "copy_limit",
            not over,
            "All identities within 3 copies"
            if not over
            else "; ".join(
                f"{_identity(k)} has {c} copies (max 3)" for k, c in sorted(over)
            ),
        )

        bad_sets = [
            key
            for key in combined
            if self._card(key).get("set") not in self.premier_sets
        ]
        check(
            "premier_sets",
            not bad_sets,
            "All cards from Premier sets"
            if not bad_sets
            else f"Non-Premier cards: {', '.join(_identity(k) for k in bad_sets)}",
        )

        suspended_keys = set(combined)
        if leader:
            suspended_keys.add(leader.key)
        if base:
            suspended_keys.add(base.key)
        suspended = [key for key in suspended_keys if key in self.suspended]
        check(
            "suspended",
            not suspended,
            "No suspended cards"
            if not suspended
            else f"Suspended cards: {', '.join(_identity(k) for k in suspended)}",
        )

        return {
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
        }
