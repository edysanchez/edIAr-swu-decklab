"""Domain service for SWU Premier deck legality rules.

Both ``validate_deck`` and ``analysis`` consume this single policy. The policy
depends only on the domain ``CardRepository`` port and a structural deck view,
so it does not import infrastructure adapters or script-level modules.
"""

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import List, Literal, Optional, Protocol, TypeAlias, TypedDict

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
class WrongSlotType:
    found_type: object


@dataclass(frozen=True)
class UnresolvedDetail:
    zone: str
    ref: object


@dataclass(frozen=True)
class SideboardZoneDetail:
    key: Identity


SideboardIssue: TypeAlias = UnresolvedDetail | SideboardZoneDetail


@dataclass(frozen=True)
class CountIssue:
    total: int
    entries: int


@dataclass(frozen=True)
class CopyLimitDetail:
    name: str
    count: int


@dataclass(frozen=True)
class NonPremierDetail:
    key: Identity
    zone: str
    name: str
    set_code: str


@dataclass(frozen=True)
class SuspendedDetail:
    key: Identity
    name: str


@dataclass(frozen=True)
class LegalityDetails:
    """Structured facts needed to preserve legacy validator diagnostics."""

    leader_missing: bool
    base_missing: bool
    leader_type_errors: tuple[WrongSlotType, ...]
    base_type_errors: tuple[WrongSlotType, ...]
    main_unresolved: tuple[UnresolvedDetail, ...]
    sideboard_issues: tuple[SideboardIssue, ...]
    leader_count_issue: Optional[CountIssue]
    base_count_issue: Optional[CountIssue]
    secondleader: bool
    main_zone: tuple[Identity, ...]
    deck_size_failure: Optional[int]
    sideboard_size_failure: Optional[int]
    copy_limit_issues: tuple[CopyLimitDetail, ...]
    non_premier: tuple[NonPremierDetail, ...]
    suspended: tuple[SuspendedDetail, ...]


@dataclass(frozen=True)
class LegalityEvaluation:
    verdict: LegalityVerdict
    details: LegalityDetails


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
    return card.get("type") in ("Leader", "Base")


def _count_issue(counts: Sequence[int]) -> Optional[CountIssue]:
    if len(counts) != 1 or counts[0] != 1:
        return CountIssue(total=sum(counts), entries=len(counts))
    return None


def _legacy_name(card: CardData) -> str:
    return str(card.get("name", ""))


def _legacy_set(card: CardData) -> str:
    return str(card.get("set", ""))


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
    if resolved.card.get("type") == expected:
        return True, f"{expected} slot contains a {expected}"
    return False, f"{expected} slot does not contain a {expected}"


def _slot_legacy_missing(slot: _ZoneSlot) -> bool:
    return not slot.entries or not slot.keys


def _slot_legacy_keys(slot: _ZoneSlot) -> set[Identity]:
    """Rebuild slot keys with the legacy ordered set construction."""
    keys: set[Identity] = set()
    for entry in slot.entries:
        key = entry.identity
        if key is not None:
            keys.add(key)
    return keys


def _slot_legacy_count_issue(slot: _ZoneSlot) -> Optional[CountIssue]:
    return _count_issue(slot.counts)


def _slot_type_issues(slot: _ZoneSlot) -> tuple[WrongSlotType, ...]:
    issues: List[WrongSlotType] = []
    for entry in slot.entries:
        resolved = entry.resolved
        if (
            resolved is not None
            and resolved.card.get("type") != slot.rule.expected_type
        ):
            issues.append(WrongSlotType(found_type=resolved.card.get("type")))
    return tuple(issues)


@dataclass(frozen=True)
class _PolicyFacts:
    """Raw facts shared by canonical checks and legacy CLI details.

    The canonical ``analysis`` verdict and the legacy ``validate_deck``
    diagnostics deliberately differ for some invalid edge cases (slot keys in
    the sideboard, copy-limit exclusions and suspension coverage). Both paths
    derive from these same counts and key lists, and each compatibility rule is
    applied explicitly in its own helper.
    """

    deck: DeckView
    leader_slot: _ZoneSlot
    base_slot: _ZoneSlot
    main_counts: Counter[Identity]
    side_counts: Counter[Identity]
    combined_keys: tuple[Identity, ...]
    bad_main: List[Identity]
    bad_sets: List[Identity]
    over_counts: List[tuple[Identity, int]]
    deck_size: int
    sideboard_size: int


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

    def _legacy_copy_name(self, key: Identity) -> str:
        card = self.card_repository.get_card(key)
        if not card:
            return str(key)
        name = _legacy_name(card)
        subtitle = card.get("subtitle")
        return f"{name} - {subtitle}" if subtitle else name

    def _legacy_suspended_name(self, key: Identity) -> str:
        card = self.card_repository.get_card(key)
        return _legacy_name(card) if card else str(key)

    def evaluate(self, deck: DeckView) -> LegalityVerdict:
        return self.evaluate_detailed(deck).verdict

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

    def evaluate_detailed(self, deck: DeckView) -> LegalityEvaluation:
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

        main_counts = _zone_counts(deck.main)
        side_counts = _zone_counts(deck.sideboard)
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
        # leader/base only; legacy details cover every leader/base slot key.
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

        facts = _PolicyFacts(
            deck=deck,
            leader_slot=leader_slot,
            base_slot=base_slot,
            main_counts=main_counts,
            side_counts=side_counts,
            combined_keys=combined_keys,
            bad_main=bad_main,
            bad_sets=bad_sets,
            over_counts=over_counts,
            deck_size=n,
            sideboard_size=side_n,
        )
        details = self._build_details(facts)
        verdict: LegalityVerdict = {
            "ok": not errors,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
        }
        return LegalityEvaluation(verdict=verdict, details=details)

    def _entry_details(
        self,
        deck: DeckView,
        leader_keys: frozenset[Identity],
        base_keys: frozenset[Identity],
    ) -> tuple[
        tuple[UnresolvedDetail, ...],
        tuple[SideboardIssue, ...],
    ]:
        main_unresolved = tuple(
            UnresolvedDetail(zone="main", ref=entry.ref)
            for entry in deck.main
            if entry.identity is None
        )
        sideboard_issues: List[SideboardIssue] = []
        for entry in deck.sideboard:
            key = entry.identity
            if key is None:
                sideboard_issues.append(
                    UnresolvedDetail(zone="sideboard", ref=entry.ref)
                )
                continue
            resolved = entry.resolved
            card_data = resolved.card if resolved is not None else {}
            # Legacy validate_deck rule: per entry, also treat identities that
            # occupy a leader/base slot as illegal in the sideboard even when
            # their catalogue card is not a Leader/Base.
            if (
                key in leader_keys
                or key in base_keys
                or _card_is_leader_or_base(card_data)
            ):
                sideboard_issues.append(SideboardZoneDetail(key=key))
        return main_unresolved, tuple(sideboard_issues)

    def _legacy_copy_details(
        self,
        over_counts: List[tuple[Identity, int]],
        leader_keys: frozenset[Identity],
        base_keys: frozenset[Identity],
    ) -> tuple[CopyLimitDetail, ...]:
        # Legacy validate_deck excludes every leader/base slot key, whereas
        # the canonical analysis check excludes only the first resolved pair.
        excluded = leader_keys | base_keys
        return tuple(
            CopyLimitDetail(name=self._legacy_copy_name(key), count=count)
            for key, count in over_counts
            if key not in excluded
        )

    def _legacy_non_premier_details(
        self,
        main_counts: Counter[Identity],
        side_counts: Counter[Identity],
        bad_sets: List[Identity],
    ) -> tuple[NonPremierDetail, ...]:
        bad_set_keys = set(bad_sets)
        non_premier: List[NonPremierDetail] = []
        for zone, counts in (("main", main_counts), ("sideboard", side_counts)):
            for key in counts:
                if key not in bad_set_keys:
                    continue
                card = self.card_repository.get_card(key)
                if not card:
                    continue
                non_premier.append(
                    NonPremierDetail(
                        key=key,
                        zone=zone,
                        name=_legacy_name(card),
                        set_code=_legacy_set(card),
                    )
                )
        return tuple(non_premier)

    def _legacy_suspended_details(
        self,
        combined_keys: Sequence[Identity],
        leader_slot: _ZoneSlot,
        base_slot: _ZoneSlot,
    ) -> tuple[SuspendedDetail, ...]:
        # Legacy validate_deck covers combined identities plus every
        # leader/base slot key; canonical analysis only adds the first resolved
        # leader/base pair. Rebuild plain sets from the ordered slot entries so
        # the legacy set-union iteration order stays identical.
        all_identities: dict[Identity, None] = {}
        for key in combined_keys:
            all_identities.setdefault(key, None)
        legacy_slot_keys = _slot_legacy_keys(
            leader_slot
        ) | _slot_legacy_keys(base_slot)
        for key in legacy_slot_keys:
            all_identities.setdefault(key, None)
        return tuple(
            SuspendedDetail(
                key=key,
                name=self._legacy_suspended_name(key),
            )
            for key in all_identities
            if key in self.suspended
        )

    def _build_details(self, facts: _PolicyFacts) -> LegalityDetails:
        leader_slot = facts.leader_slot
        base_slot = facts.base_slot
        leader_keys = leader_slot.keys
        base_keys = base_slot.keys

        main_unresolved, sideboard_issues = self._entry_details(
            facts.deck, leader_keys, base_keys
        )
        return LegalityDetails(
            leader_missing=_slot_legacy_missing(leader_slot),
            base_missing=_slot_legacy_missing(base_slot),
            leader_type_errors=_slot_type_issues(leader_slot),
            base_type_errors=_slot_type_issues(base_slot),
            main_unresolved=main_unresolved,
            sideboard_issues=sideboard_issues,
            leader_count_issue=_slot_legacy_count_issue(leader_slot),
            base_count_issue=_slot_legacy_count_issue(base_slot),
            secondleader=facts.deck.secondleader,
            main_zone=tuple(facts.bad_main),
            deck_size_failure=(
                facts.deck_size if facts.deck_size < 50 else None
            ),
            sideboard_size_failure=(
                facts.sideboard_size
                if facts.sideboard_size > 10
                else None
            ),
            copy_limit_issues=self._legacy_copy_details(
                facts.over_counts, leader_keys, base_keys
            ),
            non_premier=self._legacy_non_premier_details(
                facts.main_counts, facts.side_counts, facts.bad_sets
            ),
            suspended=self._legacy_suspended_details(
                facts.combined_keys,
                leader_slot,
                base_slot,
            ),
        )
