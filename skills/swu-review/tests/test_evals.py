from __future__ import annotations

import contextlib
import io
import json
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
REPO_ROOT = SKILL_DIR.parents[1]
EVALS_DIR = SKILL_DIR / "evals"

sys.path.insert(0, str(EVALS_DIR))

import run_evals  # noqa: E402

if TYPE_CHECKING:
    from json_types import JsonDict

FAKE_AGENT = """\
import json
import os
import subprocess
import sys
from pathlib import Path

prompt = sys.argv[-1]
if "inputs/deck.txt" in prompt:
    deck = Path("inputs/deck.txt")
elif "inputs/deck.json" in prompt:
    deck = Path("inputs/deck.json")
elif Path("inputs/deck.json").exists():
    deck = Path("inputs/deck.json")
elif Path("inputs/deck.txt").exists():
    deck = Path("inputs/deck.txt")
else:
    deck = None
if deck is None:
    print(json.dumps({"type": "text", "part": {"text": "No deck provided."}}))
    print(
        json.dumps(
            {
                "type": "step_finish",
                "part": {
                    "cost": 0.0,
                    "tokens": {
                        "input": 1,
                        "output": 1,
                        "reasoning": 0,
                        "cache": {"read": 0, "write": 0},
                    },
                },
            }
        )
    )
    sys.exit(0)
proc = subprocess.run(
    [
        sys.executable,
        "skills/swu-review/scripts/swu_analyze.py",
        str(deck),
        "--card-db",
        "data/swudb/cards_normalized.json",
        "--json",
        "--no-eur",
    ],
    capture_output=True,
    text=True,
    check=True,
)
analysis = json.loads(proc.stdout)
marker = "SKILL-MARKER\\n" if Path("skills/swu-review/SKILL.md").exists() else ""
if os.environ.get("PWD") == os.getcwd():
    marker += "PWD-OK\\n"
text = (
    marker
    + "Fake review\\n\\n```json\\n"
    + json.dumps(
        {
            "legality_ok": analysis["legality"]["ok"],
            "deck_size": analysis["composition"]["n"],
            "first_action_resources": 2,
            "cited_cards": ["Synthetic Unit 01"],
        }
    )
    + "\\n```\\n"
)
print(json.dumps({"type": "text", "part": {"text": text}}))
print(
    json.dumps(
        {
            "type": "step_finish",
            "part": {
                "cost": 0.01,
                "tokens": {
                    "input": 100,
                    "output": 20,
                    "reasoning": 5,
                    "cache": {"read": 10, "write": 0},
                },
            },
        }
    )
)
"""


def write_fake_agent(directory: Path, source: str = FAKE_AGENT) -> str:
    path = directory / "fake_agent.py"
    path.write_text(source, encoding="utf-8")
    return shlex.join([sys.executable, str(path)])


class ManifestTests(unittest.TestCase):
    def test_manifest_declares_the_five_prompts(self) -> None:
        manifest = json.loads(
            (EVALS_DIR / "evals.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["runs_per_prompt"], 3)
        self.assertEqual(manifest["first_action_resources"], 2)
        self.assertEqual(
            [condition["id"] for condition in manifest["conditions"]],
            ["no_skill", "skill"],
        )
        prompts = manifest["prompts"]
        self.assertEqual(len(prompts), 5)
        self.assertEqual(
            [prompt["id"] for prompt in prompts],
            [
                "legal-meta",
                "off-aspect",
                "illegal-sideboard",
                "legal-meta-text",
                "substitution",
            ],
        )
        for prompt in prompts:
            self.assertTrue((EVALS_DIR / prompt["deck"]).is_file())
            self.assertNotIn("{", prompt["question"])
        self.assertEqual(
            manifest["base_prompts"],
            ["legal-meta", "off-aspect", "illegal-sideboard"],
        )
        self.assertIn("legality_ok", manifest["output_contract"])
        self.assertIn("legality_matches", manifest["assertions"])

    def test_trigger_set_has_ten_of_each(self) -> None:
        trigger_set = json.loads(
            (EVALS_DIR / "trigger-set.json").read_text(encoding="utf-8")
        )
        self.assertEqual(len(trigger_set["should_trigger"]), 10)
        self.assertEqual(len(trigger_set["should_not_trigger"]), 10)
        ids = [
            entry["id"]
            for group in ("should_trigger", "should_not_trigger")
            for entry in trigger_set[group]
        ]
        self.assertEqual(len(ids), len(set(ids)))
        for entry in trigger_set["should_trigger"]:
            self.assertIn("deck", entry)
            self.assertTrue((EVALS_DIR / entry["deck"]).is_file())
        for entry in trigger_set["should_not_trigger"]:
            self.assertNotIn("deck", entry)
        for group in ("should_trigger", "should_not_trigger"):
            for entry in trigger_set[group]:
                self.assertTrue(entry["query"].strip())

    def test_fixture_ground_truth(self) -> None:
        card_db = EVALS_DIR / "fixtures" / "cards.json"
        legal = run_evals.analyze_deck(
            EVALS_DIR / "fixtures" / "legal_meta.json", card_db
        )
        legal_legality = cast("JsonDict", legal["legality"])
        self.assertTrue(legal_legality["ok"])
        legal_composition = cast("JsonDict", legal["composition"])
        self.assertEqual(legal_composition["n"], 50)
        off_aspect = run_evals.analyze_deck(
            EVALS_DIR / "fixtures" / "off_aspect.json", card_db
        )
        off_legality = cast("JsonDict", off_aspect["legality"])
        self.assertTrue(off_legality["ok"])
        off_penalty = cast("JsonDict", off_legality["aspect_penalty"])
        self.assertGreater(cast(int, off_penalty["total"]), 0)
        sideboard = run_evals.analyze_deck(
            EVALS_DIR / "fixtures" / "illegal_sideboard.json", card_db
        )
        sideboard_legality = cast("JsonDict", sideboard["legality"])
        self.assertFalse(sideboard_legality["ok"])
        substitution = run_evals.analyze_deck(
            EVALS_DIR / "fixtures" / "substitution.json", card_db
        )
        substitution_legality = cast("JsonDict", substitution["legality"])
        self.assertFalse(substitution_legality["ok"])


class ParsingTests(unittest.TestCase):
    def test_parse_ndjson_text_tokens_and_cost(self) -> None:
        stdout = "\n".join(
            [
                json.dumps({"type": "step_start"}),
                json.dumps(
                    {
                        "type": "tool_use",
                        "part": {
                            "tool": "skill",
                            "state": {"input": {"id": "swu-review"}},
                        },
                    }
                ),
                json.dumps({"type": "text", "part": {"text": "hello"}}),
                json.dumps(
                    {
                        "type": "step_finish",
                        "part": {
                            "cost": 0.02,
                            "tokens": {
                                "input": 10,
                                "output": 4,
                                "reasoning": 1,
                                "cache": {"read": 2, "write": 0},
                            },
                        },
                    }
                ),
            ]
        )
        parsed = run_evals.parse_agent_output(stdout)
        self.assertEqual(parsed["text"], "hello")
        self.assertEqual(parsed["cost"], 0.02)
        tokens = parsed["tokens"]
        assert tokens is not None
        self.assertEqual(tokens["input"], 10)
        self.assertEqual(tokens["cache_read"], 2)
        self.assertTrue(parsed["skill_used"])

    def test_parse_plain_text_fallback(self) -> None:
        parsed = run_evals.parse_agent_output("plain output")
        self.assertEqual(parsed["text"], "plain output")
        self.assertIsNone(parsed["cost"])

    def test_extract_last_json_block(self) -> None:
        text = 'first\n```json\n{"a": 1}\n```\nsecond\n```json\n{"b": 2}\n```'
        self.assertEqual(run_evals.extract_summary(text), {"b": 2})
        self.assertIsNone(run_evals.extract_summary("no block"))


class RunTests(unittest.TestCase):
    def test_run_one_pair_stores_outputs_and_review_packet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = write_fake_agent(root)
            out = root / "runs"
            with contextlib.redirect_stdout(io.StringIO()):
                code = run_evals.main(
                    [
                        "run",
                        "--run-id",
                        "r1",
                        "--out",
                        str(out),
                        "--agent-cmd",
                        agent,
                        "--prompts",
                        "legal-meta",
                        "--runs",
                        "1",
                        "--model",
                        "test-model",
                    ]
                )
            self.assertEqual(code, 0)
            run_dir = out / "r1"
            results = json.loads(
                (run_dir / "results.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(results["runs"]), 2)
            self.assertEqual(
                {record["condition"] for record in results["runs"]},
                {"no_skill", "skill"},
            )
            metrics = results["metrics"]
            self.assertEqual(metrics["factual_error_rate"], 0.0)
            self.assertEqual(metrics["legality_numeric_accuracy"], 1.0)
            self.assertEqual(metrics["report_consistency"], 1.0)
            self.assertIsNone(metrics["rubric_score"])
            self.assertEqual(metrics["token_cost"]["tokens"]["input"], 200)
            self.assertAlmostEqual(metrics["token_cost"]["cost_usd"], 0.02)

            for condition in ("no_skill", "skill"):
                output = (
                    run_dir
                    / condition
                    / "legal-meta"
                    / "run-1"
                    / "output.md"
                )
                self.assertTrue(output.is_file())
                text = output.read_text(encoding="utf-8")
                self.assertEqual(
                    "SKILL-MARKER" in text, condition == "skill"
                )
                self.assertIn("PWD-OK", text)
                workspace = (
                    run_dir
                    / condition
                    / "legal-meta"
                    / "run-1"
                    / "workspace"
                )
                self.assertEqual(
                    (workspace / "skills/swu-review/SKILL.md").is_file(),
                    condition == "skill",
                )
                self.assertEqual(
                    (workspace / ".opencode/opencode.json").is_file(),
                    condition == "skill",
                )
                self.assertTrue(
                    (workspace / "data/swudb/cards_normalized.json").is_file()
                )
                self.assertTrue((workspace / "inputs/deck.json").is_file())
                self.assertFalse((workspace / "skills/swu-review/evals").exists())
                self.assertFalse((workspace / "skills/swu-review/tests").exists())

            review = run_dir / "review" / "legal-meta" / "run-1"
            self.assertTrue((review / "A.md").is_file())
            self.assertTrue((review / "B.md").is_file())
            key = json.loads((review / "key.json").read_text(encoding="utf-8"))
            self.assertEqual(set(key), {"A", "B"})
            self.assertEqual(set(key.values()), {"no_skill", "skill"})
            self.assertTrue((run_dir / "verdict-template.json").is_file())

    def test_wrong_summary_fails_assertions(self) -> None:
        wrong = FAKE_AGENT.replace(
            '"legality_ok": analysis["legality"]["ok"]',
            '"legality_ok": not analysis["legality"]["ok"]',
        ).replace(
            '"deck_size": analysis["composition"]["n"]',
            '"deck_size": 49',
        ).replace(
            '"first_action_resources": 2',
            '"first_action_resources": 1',
        ).replace(
            '"cited_cards": ["Synthetic Unit 01"]',
            '"cited_cards": ["No Such Card"]',
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = write_fake_agent(root, wrong)
            out = root / "runs"
            with contextlib.redirect_stdout(io.StringIO()):
                code = run_evals.main(
                    [
                        "run",
                        "--run-id",
                        "r2",
                        "--out",
                        str(out),
                        "--agent-cmd",
                        agent,
                        "--prompts",
                        "legal-meta",
                        "--runs",
                        "1",
                    ]
                )
            self.assertEqual(code, 0)
            results = json.loads(
                (out / "r2" / "results.json").read_text(encoding="utf-8")
            )
            self.assertGreater(results["metrics"]["factual_error_rate"], 0.0)
            self.assertEqual(
                results["metrics"]["legality_numeric_accuracy"], 0.0
            )
            assertions = {
                entry["name"]: entry["passed"]
                for entry in results["runs"][0]["assertions"]
            }
            self.assertFalse(assertions["legality_matches"])
            self.assertFalse(assertions["deck_size_matches"])
            self.assertFalse(assertions["first_action_resources_matches"])
            self.assertFalse(assertions["cited_cards_exist"])

    def test_aggregate_records_rubric_score(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = write_fake_agent(root)
            out = root / "runs"
            with contextlib.redirect_stdout(io.StringIO()):
                code = run_evals.main(
                    [
                        "run",
                        "--run-id",
                        "r3",
                        "--out",
                        str(out),
                        "--agent-cmd",
                        agent,
                        "--prompts",
                        "legal-meta",
                        "--runs",
                        "1",
                    ]
                )
            self.assertEqual(code, 0)
            run_dir = out / "r3"
            verdict = {
                "blind": True,
                "iterations": [
                    {
                        "prompt": "legal-meta",
                        "run": 1,
                        "scores": {
                            "A": {
                                "strategic_accuracy": 2,
                                "substitution_quality": 2,
                                "clarity_actionability": 2,
                                "calibration": 2,
                            },
                            "B": {
                                "strategic_accuracy": 1,
                                "substitution_quality": 1,
                                "clarity_actionability": 1,
                                "calibration": 1,
                            },
                        },
                        "preference": "A",
                        "factual_errors": [],
                        "notes": "",
                    }
                ],
            }
            (run_dir / "verdict.json").write_text(
                json.dumps(verdict), encoding="utf-8"
            )
            with contextlib.redirect_stdout(io.StringIO()):
                code = run_evals.main(
                    ["aggregate", "--run-dir", str(run_dir)]
                )
            self.assertEqual(code, 0)
            results = json.loads(
                (run_dir / "results.json").read_text(encoding="utf-8")
            )
            self.assertEqual(results["metrics"]["rubric_score"], 8.0)

    def test_trigger_mode_stores_queries_and_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = write_fake_agent(root)
            out = root / "runs"
            with contextlib.redirect_stdout(io.StringIO()):
                code = run_evals.main(
                    [
                        "trigger",
                        "--run-id",
                        "t1",
                        "--out",
                        str(out),
                        "--agent-cmd",
                        agent,
                        "--model",
                        "test-model",
                    ]
                )
            self.assertEqual(code, 0)
            trigger = json.loads(
                (out / "t1" / "trigger-results.json").read_text(encoding="utf-8")
            )
            self.assertEqual(len(trigger["results"]), 20)
            expected = [entry["expected"] for entry in trigger["results"]]
            self.assertEqual(expected.count(True), 10)
            self.assertEqual(expected.count(False), 10)
            for entry in trigger["results"]:
                self.assertTrue((out / "t1" / entry["output_path"]).is_file())
            self.assertTrue(
                (
                    out
                    / "t1"
                    / "trigger"
                    / "st-01"
                    / "workspace"
                    / "inputs"
                    / "deck.json"
                ).is_file()
            )
            self.assertFalse(
                (
                    out
                    / "t1"
                    / "trigger"
                    / "sn-01"
                    / "workspace"
                    / "inputs"
                ).exists()
            )

    def test_timeout_keeps_partial_skill_event(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / "slow_agent.py"
            script.write_text(
                "import json, time\n"
                "print(json.dumps({'type': 'tool_use', 'part': "
                "{'tool': 'skill', 'state': {'input': "
                "{'id': 'swu-review'}}}}), flush=True)\n"
                "time.sleep(5)\n",
                encoding="utf-8",
            )
            result = run_evals.run_agent(
                [sys.executable, str(script)], "prompt", root, 1
            )
        self.assertEqual(result["rc"], 124)
        parsed = run_evals.parse_agent_output(result["stdout"])
        self.assertTrue(parsed["skill_used"])


if __name__ == "__main__":
    unittest.main()
