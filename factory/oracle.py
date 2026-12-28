#!/usr/bin/env python3
"""Adversarial legality oracle for the software-factory spike.

The expected values in ``oracle_cases/legality.json`` are frozen by a human.
The runner compares both CLIs against the same input and reports disagreements;
it never regenerates the expected values from the implementation.
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import cast

from factory_types import JsonDict, JsonValue, OracleResult

DEFAULT_CASES = Path(__file__).resolve().parent / "oracle_cases" / "legality.json"
EXPECTED_KEYS = {"validate.valid", "analyze.legality.ok"}


def _json_object(value: JsonValue) -> JsonDict:
    if isinstance(value, dict):
        return value
    raise AttributeError(
        f"'{type(value).__name__}' object has no attribute 'get'"
    )


def _json_list(value: JsonValue) -> list[JsonValue]:
    if isinstance(value, list):
        return value
    raise AttributeError(
        f"'{type(value).__name__}' object has no attribute 'append'"
    )


def _iterable(value: JsonValue) -> Iterable[JsonValue]:
    if isinstance(value, Iterable):
        return value
    raise TypeError(f"'{type(value).__name__}' object is not iterable")


def _contains_main_deck(deck: JsonValue) -> bool:
    if isinstance(deck, dict):
        return "mainDeck" in deck
    if isinstance(deck, list):
        return any(item == "mainDeck" for item in deck)
    if isinstance(deck, str):
        return "mainDeck" in deck
    raise TypeError(
        f"argument of type '{type(deck).__name__}' is not iterable"
    )


def _set_deck_value(deck: JsonValue, key: str, value: JsonValue) -> JsonDict:
    if isinstance(deck, dict):
        deck[key] = value
        return deck
    if isinstance(deck, list):
        raise TypeError("list indices must be integers or slices, not str")
    raise TypeError(
        f"'{type(deck).__name__}' object does not support item assignment"
    )


def _entry_type(entry: Mapping[str, JsonValue]) -> str:
    card = _json_object(entry.get("card", {}))
    type_info = card.get("type", {})
    if isinstance(type_info, dict):
        return str(type_info.get("name", ""))
    return str(type_info)


def _find_entry(deck: JsonValue, type_name: str) -> JsonDict:
    for raw_entry in _iterable(_json_object(deck).get("mainDeck", [])):
        entry = _json_object(raw_entry)
        if _entry_type(entry) == type_name:
            return entry
    raise ValueError(f"fixture has no {type_name} entry")


def _entry_count(value: JsonValue) -> int:
    if isinstance(value, (int, float, str)):
        return int(value)
    raise TypeError(
        "int() argument must be a string, a bytes-like object or a real number, "
        f"not '{type(value).__name__}'"
    )


def apply_mutation(deck: JsonValue, mutation: Mapping[str, JsonValue]) -> JsonDict:
    kind = mutation["type"]
    if kind == "set_leader_count":
        leader = _find_entry(deck, "Leader")
        leader["count"] = _entry_count(mutation["value"])
        return _json_object(deck)
    if kind == "unit_in_leader_slot":
        if _contains_main_deck(deck):
            leader = _find_entry(deck, "Leader")
            unit = _find_entry(deck, "Unit")
            leader["card"] = unit["card"]
            leader["count"] = 1
            return _json_object(deck)
        deck_object = _json_object(deck)
        entries = [
            entry
            for entry in _iterable(deck_object.get("deck") or [])
            if isinstance(entry, dict) and entry.get("id")
        ]
        current_leader = deck_object.get("leader")
        leader_id = (
            str(current_leader.get("id"))
            if isinstance(current_leader, dict)
            else ""
        )
        entry = next(
            (
                candidate
                for candidate in entries
                if str(candidate["id"]) != leader_id
            ),
            None,
        )
        if entry is None:
            raise ValueError(
                "fixture has no non-leader deck entry for the leader slot"
            )
        deck_object["leader"] = {"id": str(entry["id"]), "count": 1}
        return deck_object
    if kind == "leader_in_sideboard":
        leader = _find_entry(deck, "Leader")
        deck_object = _json_object(deck)
        sideboard = _json_list(deck_object.setdefault("sideboard", []))
        leader_copy = copy.deepcopy(leader)
        leader_copy["count"] = 1
        sideboard.append(leader_copy)
        while sum(
            _entry_count(_json_object(entry).get("count", 1))
            for entry in sideboard
        ) > 10:
            for raw_entry in sideboard:
                entry = _json_object(raw_entry)
                if _entry_count(entry.get("count", 1)) > 1:
                    entry["count"] = _entry_count(entry["count"]) - 1
                    break
            else:
                raise ValueError("cannot keep the sideboard within 10 cards")
        return deck_object
    if kind == "add_secondleader":
        return _set_deck_value(
            deck,
            "secondleader",
            {"id": mutation.get("value", "ASH_011")},
        )
    raise ValueError(f"unknown mutation: {kind}")


def _run_json(cmd: list[str], cwd: Path) -> JsonValue:
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=300)
    try:
        parsed: JsonValue = json.loads(proc.stdout)
        return parsed
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"non-JSON output from {Path(cmd[1]).name} (exit "
            f"{proc.returncode}): "
            f"{proc.stdout[:300]!r} / {proc.stderr[:300]!r}"
        ) from exc


def _actual(deck_path: Path, root: Path) -> JsonDict:
    validate = _run_json(
        [
            sys.executable,
            str(root / "skills/swu-review/scripts/validate_deck.py"),
            str(deck_path),
            "--json",
            "--quiet",
        ],
        root,
    )
    analyze = _run_json(
        [
            sys.executable,
            str(root / "skills/swu-review/scripts/swu_analyze.py"),
            str(deck_path),
            "--json",
            "--no-eur",
        ],
        root,
    )
    return _actual_from_payloads(validate, analyze)


def _actual_from_payloads(
    validate: JsonValue, analyze: JsonValue
) -> JsonDict:
    if not isinstance(validate, dict) or not isinstance(analyze, dict):
        raise RuntimeError("oracle CLI did not return a JSON object")
    valid = validate.get("valid")
    if not isinstance(valid, bool):
        raise RuntimeError("validate_deck did not return a boolean 'valid'")
    legality = analyze.get("legality")
    if not isinstance(legality, dict):
        raise RuntimeError("swu_analyze did not return a 'legality' object")
    ok = legality.get("ok")
    if not isinstance(ok, bool):
        raise RuntimeError("swu_analyze did not return a boolean 'legality.ok'")
    return {"validate.valid": valid, "analyze.legality.ok": ok}


def _fixture_path(
    root: Path,
    cases_path: Path,
    raw_fixture: str,
    *,
    per_case: bool,
) -> Path:
    candidates = (
        [cases_path.parent / raw_fixture]
        if per_case
        else [root / raw_fixture, cases_path.parent / raw_fixture]
    )
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"fixture not found: {raw_fixture}")


def _cases_failure(message: str, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"status": "error", "reason": message}))
    else:
        print(message, file=sys.stderr)
    return 3


def run_oracle_cases(cases_path: Path, root: Path, as_json: bool = False) -> int:
    if not (root / "data/swudb/cards_normalized.json").exists():
        message = "SKIP: data/swudb/cards_normalized.json is missing"
        if as_json:
            print(json.dumps({"status": "skip", "reason": message}, indent=2))
        else:
            print(message)
        return 2

    try:
        raw_payload: JsonValue = json.loads(cases_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _cases_failure(f"cannot read oracle cases: {exc}", as_json)
    if not isinstance(raw_payload, dict):
        return _cases_failure("oracle cases must be a JSON object", as_json)
    payload = raw_payload
    raw_fixture = payload.get("fixture")
    if not isinstance(raw_fixture, str) or not raw_fixture:
        return _cases_failure("oracle cases are missing 'fixture'", as_json)
    raw_cases = payload.get("cases")
    if not isinstance(raw_cases, list):
        return _cases_failure("oracle cases are missing a 'cases' list", as_json)
    default_fixture = raw_fixture
    results: list[OracleResult] = []
    for raw_case in raw_cases:
        case: JsonDict = raw_case if isinstance(raw_case, dict) else {}
        case_id = "<missing-id>"
        description = str(case.get("description", ""))
        expected: JsonValue = case.get("expected")
        source = str(case.get("source", ""))
        try:
            raw_id = case.get("id")
            if not isinstance(raw_id, str) or not raw_id.strip():
                raise ValueError("case is missing a non-empty id")
            case_id = raw_id
            if (
                not isinstance(expected, dict)
                or set(expected) != EXPECTED_KEYS
            ):
                raise ValueError(
                    "expected must contain exactly validate.valid and "
                    "analyze.legality.ok"
                )
            if not all(
                isinstance(value, bool) for value in expected.values()
            ):
                raise ValueError("expected values must be booleans")
            mutation = case.get("mutation")
            if not isinstance(mutation, dict):
                raise ValueError("case is missing a mutation")
            raw_fixture = case.get("fixture")
            fixture = _fixture_path(
                root,
                cases_path,
                str(raw_fixture) if raw_fixture else default_fixture,
                per_case=bool(raw_fixture),
            )
            raw_deck: JsonValue = json.loads(
                fixture.read_text(encoding="utf-8")
            )
            deck = apply_mutation(raw_deck, mutation)
            with tempfile.TemporaryDirectory(prefix="factory-oracle-") as tmp:
                deck_path = Path(tmp) / "deck.json"
                deck_path.write_text(json.dumps(deck), encoding="utf-8")
                actual = _actual(deck_path, root)
                passed = all(
                    actual[key] == expected[key] for key in expected
                )
                results.append(
                    {
                        "id": case_id,
                        "description": description,
                        "expected": expected,
                        "actual": actual,
                        "status": "PASS" if passed else "FAIL",
                        "source": source,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - the oracle reports, never hides
            results.append(
                {
                    "id": case_id,
                    "description": description,
                    "expected": expected if isinstance(expected, dict) else {},
                    "actual": {},
                    "status": "ERROR",
                    "source": source,
                    "error": str(exc),
                }
            )

    if as_json:
        print(
            json.dumps(
                {
                    "frozen_by": payload.get("frozen_by"),
                    "results": results,
                },
                indent=2,
            )
        )
    else:
        print(f"Oracle: {cases_path}")
        print(f"Frozen by: {payload.get('frozen_by', 'unknown')}")
        print()
        print(f"{'CASE':<22} {'STATUS':<6} {'VALIDATE':<18} {'ANALYZE':<18} RESULT")
        for result in results:
            expected = result["expected"]
            actual = result["actual"]
            validate = f"{actual.get('validate.valid', '?')} (want {expected.get('validate.valid')})"
            analyze = (
                f"{actual.get('analyze.legality.ok', '?')} "
                f"(want {expected.get('analyze.legality.ok')})"
            )
            print(
                f"{result['id']:<22} {result['status']:<6} {validate:<18} "
                f"{analyze:<18} {result['description']}"
            )
            if result.get("error"):
                print(f"  error: {result['error']}")

    return results_exit_code(results)


def results_exit_code(results: Sequence[Mapping[str, object]]) -> int:
    if not results:
        return 2
    if any(
        cast(str, result["status"]) not in {"PASS", "FAIL", "ERROR"}
        for result in results
    ):
        return 3
    if any(cast(str, result["status"]) == "ERROR" for result in results):
        return 3
    if any(cast(str, result["status"]) == "FAIL" for result in results):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the adversarial legality oracle")
    parser.add_argument("--cases", default=str(DEFAULT_CASES))
    parser.add_argument("--worktree", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.worktree).resolve() if args.worktree else Path.cwd()
    return run_oracle_cases(Path(args.cases), root, as_json=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
