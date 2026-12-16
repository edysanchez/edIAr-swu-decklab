#!/usr/bin/env python3
"""Render ``analysis.json`` as a human-readable Markdown report.

This module is a pure view. It never recomputes a metric: every number in the
report is read from the analysis dict. If a value is wrong, the fix belongs in
``analysis.py``, not here.

Usage (library)::

    from render_report import render_report
    markdown = render_report(analysis_dict)
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Iterable, List, Optional, Sequence, cast

if TYPE_CHECKING:
    from analysis import JsonDict, JsonValue


def _object(value: JsonValue) -> JsonDict:
    return cast("JsonDict", value or {})


def _objects(value: JsonValue) -> List[JsonDict]:
    return cast("List[JsonDict]", value or [])


def _values(value: JsonValue) -> List[JsonValue]:
    return cast("List[JsonValue]", value or [])


def _strings(value: JsonValue) -> List[str]:
    return cast(List[str], value or [])


def _fmt(value: JsonValue, places: Optional[int] = None) -> str:
    if value is None:
        return "—"
    if places is not None:
        return f"{cast(float, value):.{places}f}"
    return str(value)


def _pct(value: JsonValue) -> str:
    return "—" if value is None else f"{cast(float, value):.1f}%"


def _escape(text: JsonValue) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _table(headers: List[str], rows: Iterable[Sequence[JsonValue]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _data_health(analysis: JsonDict) -> str:
    limitations = _objects(analysis.get("limitations"))
    counts = Counter(item.get("impact", "info") for item in limitations)
    blocking = [item for item in limitations if item.get("impact") == "blocking"]
    degraded = [item for item in limitations if item.get("impact") == "degraded"]

    if not blocking and not degraded:
        return ""

    parts = [
        f"{counts.get('blocking', 0)} blocking",
        f"{counts.get('degraded', 0)} degraded",
        f"{counts.get('info', 0)} info",
    ]
    if blocking:
        ids = ", ".join(
            cast(str, item.get("id", "?")) for item in blocking
        )
        parts.append(f"blocking ids: {ids}")

    return (
        "> **Data health:** " + "; ".join(parts) + ".\n"
        "> Read the affected numbers with the caveats in "
        "[Limitations](#limitations).\n"
    )


def _title(analysis: JsonDict) -> str:
    deck = _object(analysis.get("deck"))
    leader = deck.get("leader")
    leader_name = cast(str, _object(leader)["name"]) if leader else "unknown leader"
    lines = [f"# SWU Review — {leader_name}", ""]

    base = deck.get("base")
    if base:
        base_data = _object(base)
        base_text = cast(str, base_data["name"])
        if base_data.get("subtitle"):
            base_text += f" — {cast(str, base_data['subtitle'])}"
        lines.append(f"**Leader:** {leader_name}  ")
        lines.append(f"**Base:** {base_text}")
    else:
        lines.append(f"**Leader:** {leader_name}")
    lines.append("")
    return "\n".join(lines)


def _provenance(analysis: JsonDict) -> str:
    db = _object(analysis.get("db"))
    source = _object(analysis.get("input"))
    lines = ["## Provenance", ""]
    rows = [
        ("Generated at", analysis.get("generated_at")),
        ("Tool version", analysis.get("tool_version")),
        ("Rules version", analysis.get("rules_version")),
        ("Schema version", analysis.get("schema_version")),
        ("Input path", source.get("path")),
        ("Input SHA-256", source.get("sha256")),
        ("Input format", source.get("format")),
        ("Card DB source", db.get("source")),
        ("Card DB snapshot", db.get("data_as_of")),
        ("Card DB sets", ", ".join(_strings(db.get("sets")))),
        ("Card DB cards", db.get("cards")),
        ("Card DB schema hash", db.get("schema_hash")),
    ]
    lines.append(_table(["Field", "Value"], rows))
    lines.append("")
    return "\n".join(lines)


def _legality(analysis: JsonDict) -> str:
    legality = _object(analysis.get("legality"))
    lines = ["## Legality", ""]
    if legality.get("ok"):
        lines.append("**Result:** legal according to the local rules version.")
    else:
        lines.append("**Result:** illegal. The errors below block the deck.")
    lines.append("")

    errors = _strings(legality.get("errors"))
    if errors:
        lines.append("### Errors")
        lines.append("")
        for error in errors:
            lines.append(f"- {error}")
        lines.append("")

    warnings = _strings(legality.get("warnings"))
    if warnings:
        lines.append("### Warnings")
        lines.append("")
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")

    checks = _objects(legality.get("checks"))
    if checks:
        lines.append("### Checks")
        lines.append("")
        lines.append(_table(
            ["Check", "Result", "Detail"],
            [
                (
                    check.get("id"),
                    "pass" if check.get("ok") else "fail",
                    _escape(check.get("detail", "")),
                )
                for check in checks
            ],
        ))
        lines.append("")

    penalty = _object(legality.get("aspect_penalty"))
    per_card = _objects(penalty.get("per_card"))
    n = cast(int, _object(analysis.get("composition")).get("n") or 0)
    total = cast(float, penalty.get("total", 0))
    affected_value = penalty.get("affected_slots")
    if affected_value is None:
        affected_value = sum(cast(int, item.get("copies", 0)) for item in per_card)
    affected = cast(int, affected_value)
    total_per_slot_value = penalty.get("total_per_slot")
    if total_per_slot_value is None:
        total_per_slot = round(total / n, 2) if n else 0.0
    else:
        total_per_slot = cast(float, total_per_slot_value)
    affected_pct = (affected / n * 100) if n else 0.0

    lines.append("### Aspect penalty")
    lines.append("")
    lines.append(
        f"Total if every copy is played at full cost: **{total}**; "
        f"worst single card: **{penalty.get('max', 0)}**; "
        f"affected slots: **{affected}** of {n} ({affected_pct:.1f}%); "
        f"per-slot burden: **{total_per_slot:.2f}**."
    )
    lines.append("")
    if per_card:
        lines.append(_table(
            ["Card", "Copies", "Penalty", "Missing aspects"],
            [
                (
                    _escape(item.get("identity", "")),
                    item.get("copies"),
                    item.get("penalty"),
                    ", ".join(_strings(item.get("missing_aspects"))) or "—",
                )
                for item in per_card
            ],
        ))
        lines.append("")
    return "\n".join(lines)


def _composition(analysis: JsonDict) -> str:
    comp = _object(analysis.get("composition"))
    arenas = _object(comp.get("arenas"))
    price = _object(comp.get("price"))
    price_eur = _object(comp.get("price_eur"))
    mean = _object(comp.get("mean_cost"))

    rows = [
        ("Main deck", comp.get("n")),
        ("Distinct cards", comp.get("distinct")),
        ("Unique slots", comp.get("unique_slots")),
        (
            "Mean cost",
            f"{_fmt(mean.get('value'), 2)} "
            f"(denominator {mean.get('denominator')})",
        ),
        (
            "Ground units",
            f"{arenas.get('ground')} / {arenas.get('unit_slots')} "
            f"({_pct(arenas.get('ground_pct'))})",
        ),
        (
            "Space units",
            f"{arenas.get('space')} / {arenas.get('unit_slots')} "
            f"({_pct(arenas.get('space_pct'))})",
        ),
        (
            "Both arenas",
            f"{arenas.get('both')} / {arenas.get('unit_slots')}",
        ),
        (
            f"Deck price ({price.get('currency')})",
            f"{_fmt(price.get('total'), 2)} "
            f"({price.get('priced_slots')}/{comp.get('n')} slots, "
            f"{_pct(price.get('coverage_pct'))})",
        ),
    ]
    if price_eur:
        rows.append((
            f"Deck price ({price_eur.get('currency')})",
            f"{_fmt(price_eur.get('total'), 2)} "
            f"({price_eur.get('priced_slots')}/{comp.get('n')} slots, "
            f"{_pct(price_eur.get('coverage_pct'))}; "
            f"{price_eur.get('source')}, {price_eur.get('snapshot')})",
        ))

    lines = ["## Composition snapshot", ""]
    lines.append(_table(
        ["Metric", "Value"],
        rows,
    ))
    lines.append("")

    curve = _object(comp.get("curve"))
    curve_pct = _object(comp.get("curve_pct"))
    if curve:
        lines.append("### Cost curve")
        lines.append("")
        lines.append(_table(
            ["Cost", "Cards", "% of N"],
            [
                (cost, curve.get(cost), _pct(curve_pct.get(cost)))
                for cost in sorted(curve, key=lambda value: int(value))
            ],
        ))
        lines.append("")

    types = _object(comp.get("types"))
    type_pct = _object(comp.get("type_pct"))
    if types:
        lines.append("### Types")
        lines.append("")
        lines.append(_table(
            ["Type", "Slots", "% of N"],
            [
                (card_type, types[card_type], _pct(type_pct.get(card_type)))
                for card_type in sorted(types)
            ],
        ))
        lines.append("")

    return "\n".join(lines)


def _card_sheet(card: JsonDict) -> str:
    name = card.get("name", "Unknown")
    subtitle = card.get("subtitle") or ""
    heading = f"#### {name}" + (f" — {subtitle}" if subtitle else "")
    lines = [heading, ""]

    facts = [
        ("Code", _fmt(card.get("code"))),
        ("Copies", _fmt(card.get("copies"))),
        ("Type", _fmt(card.get("type"))),
        ("Cost", _fmt(card.get("cost"))),
        ("Power", _fmt(card.get("power"))),
        ("HP", _fmt(card.get("hp"))),
        ("Arenas", ", ".join(_strings(card.get("arenas"))) or "—"),
        ("Aspects", ", ".join(_strings(card.get("aspects"))) or "—"),
        ("Traits", ", ".join(_strings(card.get("traits"))) or "—"),
        ("Keywords", ", ".join(_strings(card.get("keywords"))) or "—"),
        ("Rarity", _fmt(card.get("rarity"))),
        ("Unique", "yes" if card.get("unique") else "no"),
    ]
    lines.append(_table(["Field", "Value"], facts))
    lines.append("")

    text = card.get("text")
    if text is None or card.get("text_status") == "missing":
        lines.append("_Text missing from local database._")
    elif str(text).strip() == "":
        lines.append("_No card text in local database._")
    else:
        lines.append("> " + str(text).replace("\n", "\n> "))
    lines.append("")

    flags = _object(card.get("flags"))
    notes = []
    if flags.get("off_aspect"):
        notes.append("off-aspect")
    if flags.get("no_price"):
        notes.append("no price")
    if flags.get("unresolved_text"):
        notes.append("text missing")
    if notes:
        lines.append(f"**Flags:** {', '.join(notes)}")
        lines.append("")

    tags = _strings(card.get("derived_tags"))
    if tags:
        lines.append(f"**Derived tags:** {', '.join(tags)}")
        lines.append("")
    return "\n".join(lines)


def _cards(analysis: JsonDict) -> str:
    cards = _objects(analysis.get("cards"))
    lines = ["## Card sheets", ""]
    if not cards:
        lines.append("No card sheets available.")
        lines.append("")
        return "\n".join(lines)

    zones = {"leader": "Leader", "base": "Base", "main": "Main deck"}
    current = None
    for card in cards:
        zone = cast(str, card.get("zone", "main"))
        if zone != current:
            current = zone
            lines.append(f"### {zones.get(zone, zone.title())}")
            lines.append("")
        lines.append(_card_sheet(card))
    return "\n".join(lines)


def _draw_odds(analysis: JsonDict) -> str:
    odds = _object(analysis.get("draw_odds"))
    rounds = _values(odds.get("rounds"))
    per_card = _objects(odds.get("per_card"))

    lines = ["## Draw odds", ""]
    lines.append(
        f"Model: `{odds.get('model')}`. Population {odds.get('n')} cards; "
        f"opening hand {odds.get('hand')}; "
        f"+{odds.get('draw_per_regroup')} per regroup; "
        f"mulligan: {'yes' if odds.get('mulligan') else 'no'}."
    )
    lines.append("")

    assumptions = _strings(odds.get("assumptions"))
    if assumptions:
        lines.append("### Assumptions")
        lines.append("")
        for assumption in assumptions:
            lines.append(f"- {assumption}")
        lines.append("")

    if per_card:
        lines.append("### Probability of seeing at least one copy")
        lines.append("")
        headers = ["Card", "Copies"] + [f"R{round_number}" for round_number in rounds]
        rows: List[List[JsonValue]] = []
        for card in per_card:
            probabilities = _values(card.get("p"))
            rows.append(
                [_escape(card.get("name", "")), card.get("copies")]
                + [_pct(value) for value in probabilities]
            )
        lines.append(_table(headers, rows))
        lines.append("")

        lines.append("### Expected copies drawn")
        lines.append("")
        rows = []
        for card in per_card:
            expected = _values(card.get("expected_copies"))
            rows.append(
                [_escape(card.get("name", "")), card.get("copies")]
                + [_fmt(value, 2) for value in expected]
            )
        lines.append(_table(headers, rows))
        lines.append("")
    return "\n".join(lines)


def _findings(analysis: JsonDict) -> str:
    findings = _objects(analysis.get("findings"))
    lines = ["## Findings", ""]
    if not findings:
        lines.append("No finding crossed a documented threshold.")
        lines.append("")
        return "\n".join(lines)

    for finding in findings:
        evidence = _object(finding.get("evidence"))
        threshold = _object(evidence.get("threshold"))
        source = _object(finding.get("source"))
        lines.append(f"### `{finding.get('id')}` ({finding.get('severity')})")
        lines.append("")
        lines.append(cast(str, finding.get("statement", "")))
        lines.append("")
        lines.append(_table(
            ["Field", "Value"],
            [
                ("Category", finding.get("category")),
                ("Metric", evidence.get("metric_path")),
                ("Value", evidence.get("value")),
                ("Denominator", evidence.get("denominator")),
                ("Percentage", _pct(evidence.get("pct"))),
                (
                    "Threshold",
                    f"{threshold.get('op')} {threshold.get('value')} "
                    f"({threshold.get('unit')})",
                ),
                ("Registry", source.get("registry")),
                ("Registry version", source.get("version")),
            ],
        ))
        lines.append("")

        cards = _objects(evidence.get("cards"))
        if cards:
            lines.append(_table(
                ["Card", "Copies"],
                [
                    (_escape(card.get("identity", "")), card.get("copies"))
                    for card in cards
                ],
            ))
            lines.append("")
    return "\n".join(lines)


def _limitations(analysis: JsonDict) -> str:
    limitations = _objects(analysis.get("limitations"))
    lines = ["## Limitations", ""]
    if not limitations:
        lines.append("No relevant limitation.")
        lines.append("")
        return "\n".join(lines)

    lines.append(_table(
        ["ID", "Impact", "Category", "Statement"],
        [
            (
                f"`{item.get('id')}`",
                item.get("impact"),
                item.get("category"),
                _escape(item.get("statement", "")),
            )
            for item in limitations
        ],
    ))
    lines.append("")

    for item in limitations:
        affects = _strings(item.get("affects"))
        detail = item.get("detail") or ""
        mitigation = item.get("mitigation") or ""
        if not (affects or detail or mitigation):
            continue
        lines.append(f"- **`{item.get('id')}`**")
        if affects:
            lines.append(f"  - Affects: {', '.join(affects)}")
        if detail:
            lines.append(f"  - Detail: {detail}")
        if mitigation:
            lines.append(f"  - Mitigation: {mitigation}")
    lines.append("")
    return "\n".join(lines)


def _out_of_scope(analysis: JsonDict) -> str:
    items = _objects(analysis.get("out_of_scope"))
    lines = ["## Out of scope", ""]
    if not items:
        lines.append("No explicit exclusions recorded.")
        lines.append("")
        return "\n".join(lines)
    lines.append(_table(
        ["ID", "Statement"],
        [
            (f"`{item.get('id')}`", _escape(item.get("statement", "")))
            for item in items
        ],
    ))
    lines.append("")
    return "\n".join(lines)


def render_report(analysis: JsonDict) -> str:
    """Render an analysis dict as Markdown. Does not mutate the input."""
    blocks = [
        _title(analysis),
        _data_health(analysis),
        _provenance(analysis),
        _legality(analysis),
        _composition(analysis),
        _cards(analysis),
        _draw_odds(analysis),
        _findings(analysis),
        _limitations(analysis),
        _out_of_scope(analysis),
    ]
    return "\n".join(block for block in blocks if block).rstrip() + "\n"


if __name__ == "__main__":
    import json
    import sys

    with open(sys.argv[1], "r", encoding="utf-8") as handle:
        print(render_report(json.load(handle)), end="")
