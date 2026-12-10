from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

FACTORY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY_DIR))

import config as factory_config  # noqa: E402
import quality  # noqa: E402


def baseline(total: int = 2, imports: int = 1, complexity: int = 1) -> dict[str, int]:
    return {
        "total": total,
        "import_sorting": imports,
        "complexity": complexity,
    }


def findings(imports: int, complexity: int) -> list[dict[str, str]]:
    return [
        *({"code": "I001"} for _ in range(imports)),
        *({"code": "C901"} for _ in range(complexity)),
    ]


class BaselineTests(unittest.TestCase):
    def test_loads_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_text(json.dumps(baseline()), encoding="utf-8")
            loaded = quality.load_baseline(path)
        self.assertEqual(loaded.total, 2)
        self.assertEqual(loaded.import_sorting, 1)
        self.assertEqual(loaded.complexity, 1)

    def test_rejects_invalid_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_text('{"total": 2}', encoding="utf-8")
            with self.assertRaises(quality.QualityError):
                quality.load_baseline(path)

    def test_rejects_non_utf8_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_bytes(b"\xff")
            with self.assertRaises(quality.QualityError):
                quality.load_baseline(path)


class SummaryTests(unittest.TestCase):
    def test_counts_by_code(self) -> None:
        summary = quality.summarize(findings(imports=2, complexity=3))
        self.assertEqual(summary["total"], 5)
        self.assertEqual(summary["import_sorting"], 2)
        self.assertEqual(summary["complexity"], 3)


class EvaluateTests(unittest.TestCase):
    def test_equal_is_pass(self) -> None:
        result = quality.evaluate(quality.summarize(findings(1, 1)), quality.Baseline(**baseline()))
        self.assertEqual(result["status"], "PASS")

    def test_increase_is_fail(self) -> None:
        result = quality.evaluate(quality.summarize(findings(2, 1)), quality.Baseline(**baseline()))
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("increased", result["detail"])

    def test_decrease_is_pass_with_hint(self) -> None:
        result = quality.evaluate(quality.summarize(findings(0, 1)), quality.Baseline(**baseline()))
        self.assertEqual(result["status"], "PASS")
        self.assertIn("update the baseline", result["detail"])


class CheckTests(unittest.TestCase):
    def _config(self, root: Path) -> factory_config.FactoryConfig:
        (root / "baseline.json").write_text(
            json.dumps(baseline()), encoding="utf-8"
        )
        return factory_config.FactoryConfig(
            product=factory_config.ProductConfig(),
            quality=factory_config.QualityConfig(
                advisory_command=("ruff",),
                baseline="baseline.json",
            ),
        )

    def test_unconfigured_is_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = quality.check_advisory(
                Path(tmp),
                factory_config.FactoryConfig(product=factory_config.ProductConfig()),
            )
        self.assertEqual(result["status"], "SKIP")

    def test_equal_findings_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(findings(1, 1)),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "PASS")

    def test_increase_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(findings(2, 1)),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(result["output"])

    def test_missing_module_is_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout="",
                stderr="No module named ruff",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "SKIP")

    def test_missing_executable_is_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            with mock.patch.object(
                quality, "run", side_effect=FileNotFoundError("missing")
            ):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "SKIP")

    def test_timeout_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            with mock.patch.object(
                quality,
                "run",
                side_effect=subprocess.TimeoutExpired(["ruff"], 1),
            ):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")

    def test_bad_json_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"], returncode=1, stdout="not json", stderr=""
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")


class MainTests(unittest.TestCase):
    def test_exit_codes(self) -> None:
        for status, code in (
            ("PASS", 0),
            ("FAIL", 1),
            ("SKIP", 2),
            ("ERROR", 3),
        ):
            result = {
                "name": "quality-advisory",
                "status": status,
                "detail": "",
                "output": "",
            }
            with (
                mock.patch.object(
                    quality, "check_advisory", return_value=result
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(
                    quality.main(
                        ["--check", "--worktree", str(FACTORY_DIR.parent)]
                    ),
                    code,
                )

    def test_tracked_baseline_file(self) -> None:
        config = factory_config.load_config(FACTORY_DIR.parent)
        baseline = quality.load_baseline(
            FACTORY_DIR.parent / config.quality.baseline
        )
        self.assertEqual(baseline.total, 49)
        self.assertEqual(baseline.import_sorting, 9)
        self.assertEqual(baseline.complexity, 40)

if __name__ == "__main__":
    unittest.main()
