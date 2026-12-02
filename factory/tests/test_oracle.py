from __future__ import annotations

import sys
import unittest
from pathlib import Path

FACTORY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY_DIR))

import oracle  # noqa: E402


class OracleMutationTests(unittest.TestCase):
    def deck(self) -> dict:
        return {
            "mainDeck": [
                {"count": 1, "card": {"type": {"name": "Leader"}}},
                {"count": 3, "card": {"type": {"name": "Unit"}}},
            ],
            "sideboard": [],
        }

    def test_set_leader_count(self) -> None:
        deck = oracle.apply_mutation(
            self.deck(), {"type": "set_leader_count", "value": 2}
        )
        self.assertEqual(deck["mainDeck"][0]["count"], 2)

    def test_unit_in_leader_slot(self) -> None:
        deck = oracle.apply_mutation(self.deck(), {"type": "unit_in_leader_slot"})
        self.assertEqual(deck["mainDeck"][0]["card"]["type"]["name"], "Unit")

    def test_unit_in_leader_slot_swudb(self) -> None:
        deck = {
            "leader": {"id": "HMW_012", "count": 1},
            "base": {"id": "HMW_022", "count": 1},
            "deck": [{"id": "ASH_032", "count": 3}],
            "sideboard": [],
        }
        oracle.apply_mutation(deck, {"type": "unit_in_leader_slot"})
        self.assertEqual(deck["leader"], {"id": "ASH_032", "count": 1})

    def test_leader_in_sideboard(self) -> None:
        deck = oracle.apply_mutation(self.deck(), {"type": "leader_in_sideboard"})
        self.assertEqual(len(deck["mainDeck"]), 2)
        self.assertEqual(len(deck["sideboard"]), 1)
        self.assertEqual(deck["sideboard"][0]["card"]["type"]["name"], "Leader")

    def test_leader_in_sideboard_keeps_the_sideboard_at_ten(self) -> None:
        deck = {
            "mainDeck": [
                {"count": 1, "card": {"type": {"name": "Leader"}}},
                {"count": 1, "card": {"type": {"name": "Base"}}},
            ],
            "sideboard": [
                {"count": 2, "card": {"type": {"name": "Unit"}}},
                {"count": 8, "card": {"type": {"name": "Event"}}},
            ],
        }
        oracle.apply_mutation(deck, {"type": "leader_in_sideboard"})
        self.assertEqual(
            sum(entry["count"] for entry in deck["sideboard"]), 10
        )
        self.assertEqual(deck["mainDeck"][0]["card"]["type"]["name"], "Leader")

    def test_add_secondleader(self) -> None:
        deck = oracle.apply_mutation(
            self.deck(), {"type": "add_secondleader", "value": "ASH_011"}
        )
        self.assertEqual(deck["secondleader"], {"id": "ASH_011"})

    def test_unknown_mutation_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            oracle.apply_mutation(self.deck(), {"type": "not-a-mutation"})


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


if __name__ == "__main__":
    unittest.main()
