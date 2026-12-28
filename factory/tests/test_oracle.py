from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast
from unittest import mock

FACTORY_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(FACTORY_DIR))

import oracle  # noqa: E402

if TYPE_CHECKING:
    from json_types import JsonDict, JsonValue


class OracleResult(TypedDict, total=False):
    status: str
    error: str


class OraclePayload(TypedDict, total=False):
    status: str
    results: list[OracleResult]


class OracleMutationTests(unittest.TestCase):
    def deck(self) -> JsonDict:
        return cast("JsonDict", {
            "mainDeck": [
                {"count": 1, "card": {"type": {"name": "Leader"}}},
                {"count": 3, "card": {"type": {"name": "Unit"}}},
            ],
            "sideboard": [],
        })

    def test_set_leader_count(self) -> None:
        deck = oracle.apply_mutation(
            self.deck(), {"type": "set_leader_count", "value": 2}
        )
        main_deck = cast("list[JsonDict]", deck["mainDeck"])
        self.assertEqual(main_deck[0]["count"], 2)

    def test_unit_in_leader_slot(self) -> None:
        deck = oracle.apply_mutation(self.deck(), {"type": "unit_in_leader_slot"})
        entry = cast("list[JsonDict]", deck["mainDeck"])[0]
        card = cast("JsonDict", entry["card"])
        card_type = cast("JsonDict", card["type"])
        self.assertEqual(card_type["name"], "Unit")

    def test_unit_in_leader_slot_swudb(self) -> None:
        deck = cast("JsonDict", {
            "leader": {"id": "HMW_012", "count": 1},
            "base": {"id": "HMW_022", "count": 1},
            "deck": [{"id": "ASH_032", "count": 3}],
            "sideboard": [],
        })
        oracle.apply_mutation(deck, {"type": "unit_in_leader_slot"})
        self.assertEqual(deck["leader"], {"id": "ASH_032", "count": 1})

    def test_leader_in_sideboard(self) -> None:
        deck = oracle.apply_mutation(self.deck(), {"type": "leader_in_sideboard"})
        main_deck = cast("list[JsonDict]", deck["mainDeck"])
        sideboard = cast("list[JsonDict]", deck["sideboard"])
        self.assertEqual(len(main_deck), 2)
        self.assertEqual(len(sideboard), 1)
        entry = sideboard[0]
        card = cast("JsonDict", entry["card"])
        card_type = cast("JsonDict", card["type"])
        self.assertEqual(card_type["name"], "Leader")

    def test_leader_in_sideboard_keeps_the_sideboard_at_ten(self) -> None:
        deck = cast("JsonDict", {
            "mainDeck": [
                {"count": 1, "card": {"type": {"name": "Leader"}}},
                {"count": 1, "card": {"type": {"name": "Base"}}},
            ],
            "sideboard": [
                {"count": 2, "card": {"type": {"name": "Unit"}}},
                {"count": 8, "card": {"type": {"name": "Event"}}},
            ],
        })
        oracle.apply_mutation(deck, {"type": "leader_in_sideboard"})
        sideboard = cast("list[JsonDict]", deck["sideboard"])
        self.assertEqual(
            sum(cast("int", entry["count"]) for entry in sideboard),
            10,
        )
        entry = cast("list[JsonDict]", deck["mainDeck"])[0]
        card = cast("JsonDict", entry["card"])
        card_type = cast("JsonDict", card["type"])
        self.assertEqual(card_type["name"], "Leader")

    def test_add_secondleader(self) -> None:
        deck = oracle.apply_mutation(
            self.deck(), {"type": "add_secondleader", "value": "HMW_012"}
        )
        self.assertEqual(deck["secondleader"], {"id": "HMW_012"})

    def test_unknown_mutation_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            oracle.apply_mutation(self.deck(), {"type": "not-a-mutation"})

    def test_malformed_card_is_rejected(self) -> None:
        deck = cast("JsonDict", {"mainDeck": [{"card": []}]})
        with self.assertRaises(AttributeError):
            oracle.apply_mutation(
                deck, {"type": "set_leader_count", "value": 1}
            )

    def test_malformed_main_deck_is_rejected(self) -> None:
        deck = cast("JsonDict", {"mainDeck": None})
        with self.assertRaises(TypeError):
            oracle.apply_mutation(
                deck, {"type": "set_leader_count", "value": 1}
            )

    def test_non_numeric_count_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            oracle.apply_mutation(
                self.deck(), {"type": "set_leader_count", "value": []}
            )


class OracleExitCodeTests(unittest.TestCase):
    def test_empty_results_is_not_run(self) -> None:
        self.assertEqual(oracle.results_exit_code([]), 2)

    def test_error_is_error(self) -> None:
        self.assertEqual(
            oracle.results_exit_code([{"status": "ERROR"}]), 3
        )

    def test_failure_is_fail(self) -> None:
        self.assertEqual(
            oracle.results_exit_code([{"status": "FAIL"}]), 1
        )

    def test_all_pass_is_pass(self) -> None:
        self.assertEqual(
            oracle.results_exit_code([{"status": "PASS"}]), 0
        )

    def test_unknown_status_is_error(self) -> None:
        self.assertEqual(
            oracle.results_exit_code([{"status": "MAYBE"}]), 3
        )

    def test_missing_status_raises_key_error(self) -> None:
        with self.assertRaises(KeyError):
            oracle.results_exit_code([{}])

    def test_unhashable_status_raises_type_error(self) -> None:
        with self.assertRaises(TypeError):
            oracle.results_exit_code([{"status": []}])


class OracleRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "root"
        (self.root / "data" / "swudb").mkdir(parents=True)
        (self.root / "data" / "swudb" / "cards_normalized.json").write_text(
            "{}", encoding="utf-8"
        )
        self.cases_dir = Path(self._tmp.name) / "cases"
        self.cases_dir.mkdir()
        self.fixture = self.cases_dir / "fixture.json"
        self.fixture.write_text(
            json.dumps({"mainDeck": []}), encoding="utf-8"
        )

    def payload(self, case: JsonDict) -> JsonDict:
        return cast("JsonDict", {"fixture": "fixture.json", "cases": [case]})

    def case(self, **overrides: JsonValue) -> JsonDict:
        case = cast("JsonDict", {
            "id": "case",
            "description": "test case",
            "mutation": {"type": "add_secondleader", "value": "ASH_011"},
            "expected": {
                "validate.valid": False,
                "analyze.legality.ok": False,
            },
            "source": "docs/rules.md",
        })
        case.update(overrides)
        return case

    def run_cases(self, payload: JsonDict) -> tuple[int, OraclePayload]:
        path = self.cases_dir / "cases.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        buf = io.StringIO()
        with (
            mock.patch.object(
                oracle,
                "_actual",
                return_value={
                    "validate.valid": False,
                    "analyze.legality.ok": False,
                },
            ),
            contextlib.redirect_stdout(buf),
        ):
            code = oracle.run_oracle_cases(path, self.root, as_json=True)
        return code, cast("OraclePayload", json.loads(buf.getvalue()))

    def test_pass_case(self) -> None:
        code, payload = self.run_cases(self.payload(self.case()))
        self.assertEqual(code, 0)
        self.assertEqual(payload["results"][0]["status"], "PASS")

    def test_empty_cases_is_not_run(self) -> None:
        code, payload = self.run_cases({"fixture": "fixture.json", "cases": []})
        self.assertEqual(code, 2)
        self.assertEqual(payload["results"], [])

    def test_missing_fixture_is_error(self) -> None:
        code, payload = self.run_cases(
            self.payload(self.case(fixture="missing.json"))
        )
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")
        self.assertIn("fixture", payload["results"][0]["error"])

    def test_non_object_fixture_is_error(self) -> None:
        self.fixture.write_text("[]", encoding="utf-8")
        code, payload = self.run_cases(self.payload(self.case()))
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")
        self.assertIn("list indices", payload["results"][0]["error"])

    def test_missing_expected_is_error(self) -> None:
        case = self.case()
        del case["expected"]
        code, payload = self.run_cases(self.payload(case))
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")
        self.assertIn("expected", payload["results"][0]["error"])

    def test_missing_mutation_is_error(self) -> None:
        case = self.case()
        del case["mutation"]
        code, payload = self.run_cases(self.payload(case))
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")
        self.assertIn("mutation", payload["results"][0]["error"])

    def test_partial_expected_is_error(self) -> None:
        case = self.case(expected={"validate.valid": False})
        code, payload = self.run_cases(self.payload(case))
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")
        self.assertIn("expected", payload["results"][0]["error"])

    def test_non_boolean_expected_is_error(self) -> None:
        case = self.case(
            expected={
                "validate.valid": "false",
                "analyze.legality.ok": False,
            }
        )
        code, payload = self.run_cases(self.payload(case))
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")

    def test_missing_id_is_error(self) -> None:
        case = self.case()
        del case["id"]
        code, payload = self.run_cases(self.payload(case))
        self.assertEqual(code, 3)
        self.assertEqual(payload["results"][0]["status"], "ERROR")
        self.assertIn("id", payload["results"][0]["error"])

    def test_missing_cases_key_is_error(self) -> None:
        code, payload = self.run_cases({"fixture": "fixture.json"})
        self.assertEqual(code, 3)
        self.assertEqual(payload["status"], "error")

    def test_cases_not_a_list_is_error(self) -> None:
        code, payload = self.run_cases(
            {"fixture": "fixture.json", "cases": {}}
        )
        self.assertEqual(code, 3)
        self.assertEqual(payload["status"], "error")

    def test_default_fixture_uses_the_worktree(self) -> None:
        worktree_fixture = self.root / "fixture.json"
        worktree_fixture.write_text("{}", encoding="utf-8")
        self.assertEqual(
            oracle._fixture_path(
                self.root,
                self.cases_dir / "cases.json",
                "fixture.json",
                per_case=False,
            ),
            worktree_fixture,
        )

    def test_missing_per_case_fixture_does_not_fallback(self) -> None:
        (self.root / "deck_swudb.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            oracle._fixture_path(
                self.root,
                self.cases_dir / "cases.json",
                "deck_swudb.json",
                per_case=True,
            )

    def test_per_case_fixture_is_authoritative(self) -> None:
        (self.root / "deck_swudb.json").write_text("{}", encoding="utf-8")
        owned = self.cases_dir / "deck_swudb.json"
        owned.write_text("{}", encoding="utf-8")
        self.assertEqual(
            oracle._fixture_path(
                self.root,
                self.cases_dir / "cases.json",
                "deck_swudb.json",
                per_case=True,
            ),
            owned,
        )

    def test_actual_requires_boolean_values(self) -> None:
        with self.assertRaises(RuntimeError):
            oracle._actual_from_payloads({}, {})
        with self.assertRaises(RuntimeError):
            oracle._actual_from_payloads(
                {"valid": True}, {"legality": {}}
            )
        self.assertEqual(
            oracle._actual_from_payloads(
                {"valid": True}, {"legality": {"ok": False}}
            ),
            {"validate.valid": True, "analyze.legality.ok": False},
        )

    def test_non_json_output_is_rejected(self) -> None:
        with self.assertRaises(RuntimeError):
            oracle._run_json(
                [sys.executable, "-c", "print('not json')"],
                self.root,
            )


class OracleFixtureTests(unittest.TestCase):
    def ref(self, entry: JsonDict) -> JsonDict:
        card = cast("JsonDict", entry["card"])
        expansion = cast("JsonDict", card["expansion"])
        code = expansion["code"]
        number = str(card["cardNumber"])
        if number.isdigit():
            number = f"{int(number):03d}"
        return {
            "id": f"{code}_{number}",
            "count": int(cast(int, entry.get("count", 1))),
        }

    def test_swudb_fixture_matches_the_case_fixture(self) -> None:
        case_fixture = (
            REPO_ROOT
            / "skills/swu-review/tests/fixtures/poggle-blue-endor/deck.json"
        )
        swudb = json.loads(
            (FACTORY_DIR / "oracle_cases" / "deck_swudb.json").read_text(
                encoding="utf-8"
            )
        )
        case = json.loads(case_fixture.read_text(encoding="utf-8"))
        leader = next(
            entry for entry in case["mainDeck"]
            if entry["card"]["type"]["name"] == "Leader"
        )
        base = next(
            entry for entry in case["mainDeck"]
            if entry["card"]["type"]["name"] == "Base"
        )
        deck = [
            self.ref(entry)
            for entry in case["mainDeck"]
            if entry["card"]["type"]["name"] not in ("Leader", "Base")
        ]
        sideboard = [self.ref(entry) for entry in case.get("sideboard", [])]
        self.assertEqual(swudb["leader"], self.ref(leader))
        self.assertEqual(swudb["base"], self.ref(base))
        self.assertEqual(swudb["deck"], deck)
        self.assertEqual(swudb["sideboard"], sideboard)

if __name__ == "__main__":
    unittest.main()
