"""CLI presentation for legality diagnostics.

The domain policy returns canonical verdicts and neutral immutable evidence.
This module owns structured diagnostics, display names/fallbacks, ordering,
duplicates and the legacy compatibility projections consumed by
``validate_deck``.
"""

from dataclasses import dataclass
from typing import List, Optional, Sequence, TypeAlias

from domain.card_repository import CardData, CardRepository, Identity
from domain.services.legality_policy import (
    LegalityEvaluation,
    LegalityEvidence,
    SlotEvidence,
)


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


def _legacy_name(card: CardData) -> str:
    return str(card.get("name", ""))


def _legacy_set(card: CardData) -> str:
    return str(card.get("set", ""))


def _copy_limit_name(key: Identity, card_repository: CardRepository) -> str:
    card = card_repository.get_card(key)
    if not card:
        return str(key)
    name = _legacy_name(card)
    subtitle = card.get("subtitle")
    return f"{name} - {subtitle}" if subtitle else name


def _suspended_name(key: Identity, card_repository: CardRepository) -> str:
    card = card_repository.get_card(key)
    return _legacy_name(card) if card else str(key)


def _count_issue(counts: Sequence[int]) -> Optional[CountIssue]:
    if len(counts) != 1 or counts[0] != 1:
        return CountIssue(total=sum(counts), entries=len(counts))
    return None


def _slot_legacy_missing(slot: SlotEvidence) -> bool:
    return not slot.entries or not slot.keys


def _slot_legacy_keys(slot: SlotEvidence) -> set[Identity]:
    """Rebuild slot keys with the legacy ordered set construction."""
    keys: set[Identity] = set()
    for entry in slot.entries:
        key = entry.identity
        if key is not None:
            keys.add(key)
    return keys


def _slot_legacy_count_issue(slot: SlotEvidence) -> Optional[CountIssue]:
    return _count_issue(slot.counts)


def _slot_type_issues(slot: SlotEvidence) -> tuple[WrongSlotType, ...]:
    issues: List[WrongSlotType] = []
    for entry in slot.entries:
        if entry.resolved and entry.card_type != slot.expected_type:
            issues.append(WrongSlotType(found_type=entry.card_type))
    return tuple(issues)


def _entry_details(
    evidence: LegalityEvidence,
    leader_keys: frozenset[Identity],
    base_keys: frozenset[Identity],
) -> tuple[
    tuple[UnresolvedDetail, ...],
    tuple[SideboardIssue, ...],
]:
    main_unresolved = tuple(
        UnresolvedDetail(zone="main", ref=entry.ref)
        for entry in evidence.main_entries
        if entry.identity is None
    )
    sideboard_issues: List[SideboardIssue] = []
    for entry in evidence.sideboard_entries:
        key = entry.identity
        if key is None:
            sideboard_issues.append(
                UnresolvedDetail(zone="sideboard", ref=entry.ref)
            )
            continue
        # Legacy validate_deck rule: per entry, also treat identities that
        # occupy a leader/base slot as illegal in the sideboard even when
        # their catalogue card is not a Leader/Base.
        if (
            key in leader_keys
            or key in base_keys
            or entry.card_type in ("Leader", "Base")
        ):
            sideboard_issues.append(SideboardZoneDetail(key=key))
    return main_unresolved, tuple(sideboard_issues)


def _legacy_copy_details(
    evidence: LegalityEvidence,
    card_repository: CardRepository,
) -> tuple[CopyLimitDetail, ...]:
    # Legacy validate_deck excludes every leader/base slot key, whereas the
    # canonical analysis check excludes only the first resolved pair.
    excluded = evidence.leader_slot.keys | evidence.base_slot.keys
    return tuple(
        CopyLimitDetail(
            name=_copy_limit_name(key, card_repository),
            count=count,
        )
        for key, count in evidence.over_counts
        if key not in excluded
    )


def _legacy_non_premier_details(
    evidence: LegalityEvidence,
    card_repository: CardRepository,
) -> tuple[NonPremierDetail, ...]:
    bad_set_keys = set(evidence.bad_sets)
    non_premier: List[NonPremierDetail] = []
    for zone, counts in (
        ("main", evidence.main_counts),
        ("sideboard", evidence.side_counts),
    ):
        for key, _count in counts:
            if key not in bad_set_keys:
                continue
            card = card_repository.get_card(key)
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
    evidence: LegalityEvidence,
    card_repository: CardRepository,
) -> tuple[SuspendedDetail, ...]:
    # Legacy validate_deck covers combined identities plus every leader/base
    # slot key; canonical analysis only adds the first resolved pair. Rebuild
    # plain sets from the ordered slot entries so the legacy set-union
    # iteration order stays identical.
    all_identities: dict[Identity, None] = {}
    for key in evidence.combined_keys:
        all_identities.setdefault(key, None)
    legacy_slot_keys = _slot_legacy_keys(
        evidence.leader_slot
    ) | _slot_legacy_keys(evidence.base_slot)
    for key in legacy_slot_keys:
        all_identities.setdefault(key, None)
    return tuple(
        SuspendedDetail(
            key=key,
            name=_suspended_name(key, card_repository),
        )
        for key in all_identities
        if key in evidence.suspended
    )


def build_legality_details(
    evaluation: LegalityEvaluation,
    card_repository: CardRepository,
) -> LegalityDetails:
    evidence = evaluation.evidence
    leader_slot = evidence.leader_slot
    base_slot = evidence.base_slot
    leader_keys = leader_slot.keys
    base_keys = base_slot.keys

    main_unresolved, sideboard_issues = _entry_details(
        evidence, leader_keys, base_keys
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
        secondleader=evidence.secondleader,
        main_zone=evidence.bad_main,
        deck_size_failure=(
            evidence.deck_size if evidence.deck_size < 50 else None
        ),
        sideboard_size_failure=(
            evidence.sideboard_size
            if evidence.sideboard_size > 10
            else None
        ),
        copy_limit_issues=_legacy_copy_details(evidence, card_repository),
        non_premier=_legacy_non_premier_details(evidence, card_repository),
        suspended=_legacy_suspended_details(evidence, card_repository),
    )


def _leader_base_errors(details: LegalityDetails) -> List[str]:
    errors: List[str] = []
    if details.leader_missing:
        errors.append("No leader found or leader could not be resolved")
    if details.base_missing:
        errors.append("No base found or base could not be resolved")
    for type_issue in details.leader_type_errors:
        errors.append(
            "Leader slot must contain a Leader card "
            f"(found: {type_issue.found_type})"
        )
    for type_issue in details.base_type_errors:
        errors.append(
            f"Base slot must contain a Base card (found: {type_issue.found_type})"
        )
    return errors


def _entry_errors(details: LegalityDetails) -> List[str]:
    errors: List[str] = []
    for unresolved in details.main_unresolved:
        errors.append(f"Could not resolve card in deck: {unresolved.ref}")
    for sideboard_issue in details.sideboard_issues:
        if isinstance(sideboard_issue, UnresolvedDetail):
            errors.append(
                f"Could not resolve card in sideboard: {sideboard_issue.ref}"
            )
        else:
            errors.append(
                f"Leader or base cannot be in sideboard: {sideboard_issue.key}"
            )
    return errors


def _structure_errors(details: LegalityDetails) -> List[str]:
    errors: List[str] = []
    if details.leader_count_issue is not None:
        leader_count = details.leader_count_issue
        errors.append(
            "Must have exactly 1 leader "
            f"(found: {leader_count.total} in {leader_count.entries} entries)"
        )
    if details.base_count_issue is not None:
        base_count = details.base_count_issue
        errors.append(
            "Must have exactly 1 base "
            f"(found: {base_count.total} in {base_count.entries} entries)"
        )
    if details.secondleader:
        errors.append("secondleader is not legal in Premier")
    for key in details.main_zone:
        errors.append(f"Leader or base cannot be in draw deck: {key}")
    if details.deck_size_failure is not None:
        errors.append(
            f"Draw deck must be at least 50 cards "
            f"(found: {details.deck_size_failure})"
        )
    if details.sideboard_size_failure is not None:
        errors.append(
            f"Sideboard must be at most 10 cards "
            f"(found: {details.sideboard_size_failure})"
        )
    for copy_issue in details.copy_limit_issues:
        errors.append(
            f"Too many copies of {copy_issue.name}: {copy_issue.count} (max 3)"
        )
    return errors


def _card_errors(details: LegalityDetails) -> List[str]:
    errors: List[str] = []
    for set_issue in details.non_premier:
        if set_issue.zone == "main":
            errors.append(
                f"Card {set_issue.name} is from non-Premier set {set_issue.set_code}"
            )
        else:
            errors.append(
                "Sideboard card "
                f"{set_issue.name} is from non-Premier set {set_issue.set_code}"
            )
    for suspended in details.suspended:
        errors.append(f"Card {suspended.name} is suspended")
    return errors


def render_legacy_errors(
    evaluation: LegalityEvaluation,
    card_repository: CardRepository,
) -> List[str]:
    """Render policy evidence with the legacy ``validate_deck`` diagnostics."""
    details = build_legality_details(evaluation, card_repository)
    return [
        *_leader_base_errors(details),
        *_entry_errors(details),
        *_structure_errors(details),
        *_card_errors(details),
    ]
