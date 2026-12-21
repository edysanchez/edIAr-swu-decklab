"""Domain service for SWU Premier deck legality rules.

Both ``validate_deck`` and ``analysis`` consume this single policy. The policy
depends only on the domain ``CardRepository`` port and a structural deck view,
so it does not import infrastructure adapters or script-level modules.
"""

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import List, Optional, Protocol, TypeAlias, TypedDict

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


def _resolved_keys(entries: Sequence[DeckEntryView]) -> set[Identity]:
    keys: set[Identity] = set()
    for entry in entries:
        key = entry.identity
        if key is not None:
            keys.add(key)
    return keys


def _zone_counts(entries: Sequence[DeckEntryView]) -> Counter[Identity]:
    counts: Counter[Identity] = Counter()
    for entry in entries:
        key = entry.identity
        if key is not None:
            counts[key] += max(1, entry.count)
    return counts


def _card_is_leader_or_base(card: CardData) -> bool:
    return card.get("type") in ("Leader", "Base")


def _count_issue(counts: List[int]) -> Optional[CountIssue]:
    if len(counts) != 1 or counts[0] != 1:
        return CountIssue(total=sum(counts), entries=len(counts))
    return None


def _type_issues(
    entries: Sequence[DeckEntryView],
    expected: str,
) -> tuple[WrongSlotType, ...]:
    issues: List[WrongSlotType] = []
    for entry in entries:
        resolved = entry.resolved
        if resolved is not None and resolved.card.get("type") != expected:
            issues.append(WrongSlotType(found_type=resolved.card.get("type")))
    return tuple(issues)


def _legacy_name(card: CardData) -> str:
    return str(card.get("name", ""))


def _legacy_set(card: CardData) -> str:
    return str(card.get("set", ""))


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
    leader_entries: Sequence[DeckEntryView]
    base_entries: Sequence[DeckEntryView]
    leader_keys: set[Identity]
    base_keys: set[Identity]
    leader_counts: List[int]
    base_counts: List[int]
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
        leader_entries: Sequence[DeckEntryView],
        base_entries: Sequence[DeckEntryView],
        check: Callable[[str, bool, str], None],
    ) -> tuple[
        Optional[ResolvedCardView],
        Optional[ResolvedCardView],
        set[Identity],
        set[Identity],
        List[int],
        List[int],
    ]:
        leader_counts = [entry.count for entry in leader_entries]
        base_counts = [entry.count for entry in base_entries]
        leader = _resolved_card(leader_entries)
        base = _resolved_card(base_entries)
        leader_keys = _resolved_keys(leader_entries)
        base_keys = _resolved_keys(base_entries)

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
        return leader, base, leader_keys, base_keys, leader_counts, base_counts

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

        leader_entries = deck.leaders
        base_entries = deck.bases
        (
            leader,
            base,
            leader_keys,
            base_keys,
            leader_counts,
            base_counts,
        ) = self._check_leader_base(
            deck, leader_entries, base_entries, check
        )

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
            leader_entries=leader_entries,
            base_entries=base_entries,
            leader_keys=leader_keys,
            base_keys=base_keys,
            leader_counts=leader_counts,
            base_counts=base_counts,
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
        leader_keys: set[Identity],
        base_keys: set[Identity],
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
        leader_keys: set[Identity],
        base_keys: set[Identity],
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
        leader_keys: set[Identity],
        base_keys: set[Identity],
    ) -> tuple[SuspendedDetail, ...]:
        # Legacy validate_deck covers combined identities plus every
        # leader/base slot key; canonical analysis only adds the first resolved
        # leader/base pair.
        all_identities: dict[Identity, None] = {}
        for key in combined_keys:
            all_identities.setdefault(key, None)
        for key in leader_keys | base_keys:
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
        main_unresolved, sideboard_issues = self._entry_details(
            facts.deck, facts.leader_keys, facts.base_keys
        )
        return LegalityDetails(
            leader_missing=(
                len(facts.leader_entries) == 0
                or len(facts.leader_keys) == 0
            ),
            base_missing=(
                len(facts.base_entries) == 0
                or len(facts.base_keys) == 0
            ),
            leader_type_errors=_type_issues(
                facts.leader_entries, "Leader"
            ),
            base_type_errors=_type_issues(facts.base_entries, "Base"),
            main_unresolved=main_unresolved,
            sideboard_issues=sideboard_issues,
            leader_count_issue=_count_issue(facts.leader_counts),
            base_count_issue=_count_issue(facts.base_counts),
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
                facts.over_counts, facts.leader_keys, facts.base_keys
            ),
            non_premier=self._legacy_non_premier_details(
                facts.main_counts, facts.side_counts, facts.bad_sets
            ),
            suspended=self._legacy_suspended_details(
                facts.combined_keys,
                facts.leader_keys,
                facts.base_keys,
            ),
        )
