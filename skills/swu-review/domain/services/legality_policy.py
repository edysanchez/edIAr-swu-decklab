"""Domain service for SWU Premier deck legality rules.

Both ``validate_deck`` and ``analysis`` consume this single policy. The policy
returns the canonical legality verdict plus neutral immutable evidence facts;
CLI presentation and diagnostic compatibility live outside the domain.
"""

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import List, Literal, Optional, Protocol, TypedDict

from domain.card_repository import CardData, CardRepository, Identity

PREMIER_SETS: frozenset[str] = frozenset(
    {"JTL", "LOF", "IBH", "SEC", "LAW", "ASH", "HMW"}
)
SUSPENDED: frozenset[Identity] = frozenset()  # None as of 2026-10-26
MIN_DECK_SIZE = 50
MAX_SIDEBOARD_SIZE = 10


def card_type_matches(found_type: object, expected_type: str) -> bool:
    return found_type == expected_type


def is_leader_or_base_type(card_type: object) -> bool:
    return card_type in ("Leader", "Base")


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
    def zone(self) -> str: ...

    @property
    def ref(self) -> object: ...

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


@dataclass(frozen=True)
class CardMetadata:
    name: str
    subtitle: object
    set_code: str


@dataclass(frozen=True)
class EntryEvidence:
    ref: object
    count: int
    identity: Optional[Identity]
    resolved: bool
    card_type: object

    @property
    def is_leader_or_base(self) -> bool:
        return is_leader_or_base_type(self.card_type)


@dataclass(frozen=True)
class SlotEvidence:
    zone: Literal["leader", "base"]
    expected_type: Literal["Leader", "Base"]
    entries: tuple[EntryEvidence, ...]
    counts: tuple[int, ...]
    keys: frozenset[Identity]


@dataclass(frozen=True)
class LegalityEvidence:
    leader_slot: SlotEvidence
    base_slot: SlotEvidence
    secondleader: bool
    main_entries: tuple[EntryEvidence, ...]
    sideboard_entries: tuple[EntryEvidence, ...]
    main_counts: tuple[tuple[Identity, int], ...]
    side_counts: tuple[tuple[Identity, int], ...]
    combined_keys: tuple[Identity, ...]
    over_counts: tuple[tuple[Identity, int], ...]
    bad_main: tuple[Identity, ...]
    bad_sets: tuple[Identity, ...]
    deck_size: int
    sideboard_size: int
    deck_size_failure: Optional[int]
    sideboard_size_failure: Optional[int]
    suspended: frozenset[Identity]
    cards: tuple[tuple[Identity, CardMetadata], ...]


@dataclass(frozen=True)
class LegalityEvaluation:
    verdict: LegalityVerdict
    evidence: LegalityEvidence


def _identity(key: Identity) -> str:
    name, subtitle = key
    return f"{name}|{subtitle}" if subtitle else name


def _resolved_card(entries: Sequence[DeckEntryView]) -> Optional[ResolvedCardView]:
    for entry in entries:
        if entry.resolved is not None:
            return entry.resolved
    return None


def _resolved_keys(entries: Sequence[DeckEntryView]) -> frozenset[Identity]:
    keys: set[Identity] = set()
    for entry in entries:
        key = entry.identity
        if key is not None:
            keys.add(key)
    return frozenset(keys)


def _zone_counts(entries: Sequence[DeckEntryView]) -> Counter[Identity]:
    counts: Counter[Identity] = Counter()
    for entry in entries:
        key = entry.identity
        if key is not None:
            counts[key] += entry.count
    return counts


def _card_is_leader_or_base(card: CardData) -> bool:
    return is_leader_or_base_type(card.get("type"))


def _card_metadata(card: CardData) -> CardMetadata:
    return CardMetadata(
        name=str(card.get("name", "")),
        subtitle=card.get("subtitle"),
        set_code=str(card.get("set", "")),
    )


def _entry_evidence(entry: DeckEntryView) -> EntryEvidence:
    resolved = entry.resolved
    return EntryEvidence(
        ref=entry.ref,
        count=entry.count,
        identity=entry.identity,
        resolved=resolved is not None,
        card_type=resolved.card.get("type") if resolved is not None else None,
    )


@dataclass(frozen=True)
class _SlotRule:
    zone: Literal["leader", "base"]
    expected_type: Literal["Leader", "Base"]


_LEADER_RULE = _SlotRule(zone="leader", expected_type="Leader")
_BASE_RULE = _SlotRule(zone="base", expected_type="Base")


@dataclass(frozen=True)
class _ZoneSlot:
    rule: _SlotRule
    entries: tuple[DeckEntryView, ...]
    counts: tuple[int, ...]
    keys: frozenset[Identity]
    resolved: Optional[ResolvedCardView]

    @classmethod
    def from_entries(
        cls,
        rule: _SlotRule,
        entries: Sequence[DeckEntryView],
    ) -> "_ZoneSlot":
        return cls(
            rule=rule,
            entries=tuple(entries),
            counts=tuple(entry.count for entry in entries),
            keys=_resolved_keys(entries),
            resolved=_resolved_card(entries),
        )


def _slot_evidence(slot: _ZoneSlot) -> SlotEvidence:
    return SlotEvidence(
        zone=slot.rule.zone,
        expected_type=slot.rule.expected_type,
        entries=tuple(_entry_evidence(entry) for entry in slot.entries),
        counts=slot.counts,
        keys=slot.keys,
    )


def _slot_check(slot: _ZoneSlot) -> tuple[bool, str]:
    """Return (ok, detail) for one leader/base slot with count 1."""
    rule = slot.rule
    if not slot.counts:
        return False, f"No {rule.zone} found or {rule.zone} could not be resolved"
    if len(slot.counts) > 1:
        return (
            False,
            f"Exactly one {rule.zone} required "
            f"(found {len(slot.counts)} entries)",
        )
    if slot.counts[0] != 1:
        return (
            False,
            f"Exactly one {rule.zone} required "
            f"(found count {slot.counts[0]})",
        )
    if slot.resolved is None:
        return False, f"{rule.expected_type} could not be resolved"
    return True, f"Exactly one {rule.zone}"


def _slot_type_check(slot: _ZoneSlot) -> tuple[bool, str]:
    expected = slot.rule.expected_type
    resolved = slot.resolved
    if resolved is None:
        return True, f"Not checked: no {slot.rule.zone}"
    if card_type_matches(resolved.card.get("type"), expected):
        return True, f"{expected} slot contains a {expected}"
    return False, f"{expected} slot does not contain a {expected}"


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

    def evaluate(self, deck: DeckView) -> LegalityVerdict:
        return self.evaluate_with_evidence(deck).verdict

    def _check_leader_base(
        self,
        deck: DeckView,
        check: Callable[[str, bool, str], None],
    ) -> tuple[_ZoneSlot, _ZoneSlot]:
        leader_slot = _ZoneSlot.from_entries(_LEADER_RULE, deck.leaders)
        base_slot = _ZoneSlot.from_entries(_BASE_RULE, deck.bases)

        check(leader_slot.rule.zone, *_slot_check(leader_slot))
        check(base_slot.rule.zone, *_slot_check(base_slot))
        check(
            "secondleader",
            not deck.secondleader,
            "No secondleader field"
            if not deck.secondleader
            else "secondleader is not legal in Premier",
        )
        check(
            f"{leader_slot.rule.zone}_type",
            *_slot_type_check(leader_slot),
        )
        check(
            f"{base_slot.rule.zone}_type",
            *_slot_type_check(base_slot),
        )
        return leader_slot, base_slot

    def evaluate_with_evidence(self, deck: DeckView) -> LegalityEvaluation:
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

        leader_slot, base_slot = self._check_leader_base(deck, check)
        leader = leader_slot.resolved
        base = base_slot.resolved

        main_zone = deck.main
        sideboard_zone = deck.sideboard
        main_counts = _zone_counts(main_zone)
        side_counts = _zone_counts(sideboard_zone)
        combined = Counter(main_counts)
        combined.update(side_counts)
        combined_keys = tuple(combined)
        bad_main = [
            key for key in main_counts if _card_is_leader_or_base(self._card(key))
        ]
        check(
            "main_zone",
            not bad_main,
            "Draw deck contains no leader or base"
            if not bad_main
            else f"Leader or base in draw deck: {', '.join(_identity(k) for k in bad_main)}",
        )
        # Canonical analysis check: catalogue card type for unique identities.
        bad_side = [
            key for key in side_counts if _card_is_leader_or_base(self._card(key))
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
        deck_size_failure = n if n < MIN_DECK_SIZE else None
        sideboard_size_failure = (
            side_n if side_n > MAX_SIDEBOARD_SIZE else None
        )
        check(
            "deck_size",
            deck_size_failure is None,
            f"Draw deck must be at least 50 cards (found: {n})",
        )
        check(
            "sideboard_size",
            sideboard_size_failure is None,
            f"Sideboard must be at most 10 cards (found: {side_n})",
        )

        leader_key = leader.key if leader else None
        base_key = base.key if base else None
        over_counts = [
            (key, count) for key, count in combined.items() if count > 3
        ]
        canonical_excluded = {
            key for key in (leader_key, base_key) if key is not None
        }
        over = [
            (key, count)
            for key, count in over_counts
            if key not in canonical_excluded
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

        # Canonical analysis check: combined identities plus the first resolved
        # leader/base only.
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

        card_keys: dict[Identity, None] = {
            key: None for key in combined_keys
        }
        for key in leader_slot.keys | base_slot.keys:
            card_keys.setdefault(key, None)
        card_metadata: List[tuple[Identity, CardMetadata]] = []
        for key in card_keys:
            card = self.card_repository.get_card(key)
            if card:
                card_metadata.append((key, _card_metadata(card)))
        evidence = LegalityEvidence(
            leader_slot=_slot_evidence(leader_slot),
            base_slot=_slot_evidence(base_slot),
            secondleader=deck.secondleader,
            main_entries=tuple(_entry_evidence(entry) for entry in main_zone),
            sideboard_entries=tuple(
                _entry_evidence(entry) for entry in sideboard_zone
            ),
            main_counts=tuple(main_counts.items()),
            side_counts=tuple(side_counts.items()),
            combined_keys=combined_keys,
            over_counts=tuple(over_counts),
            bad_main=tuple(bad_main),
            bad_sets=tuple(bad_sets),
            deck_size=n,
            sideboard_size=side_n,
            deck_size_failure=deck_size_failure,
            sideboard_size_failure=sideboard_size_failure,
            suspended=self.suspended,
            cards=tuple(card_metadata),
        )
        verdict: LegalityVerdict = {
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
        }
        return LegalityEvaluation(verdict=verdict, evidence=evidence)
