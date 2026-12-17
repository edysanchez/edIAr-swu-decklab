from __future__ import annotations

import contextlib
import io
import json
import os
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
        self.assertEqual(summary["other"], 0)

    def test_counts_i002_and_other(self) -> None:
        summary = quality.summarize(
            [
                {"code": "I001"},
                {"code": "I002"},
                {"code": "C901"},
                {"code": "invalid-syntax"},
            ]
        )
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["import_sorting"], 2)
        self.assertEqual(summary["complexity"], 1)
        self.assertEqual(summary["other"], 1)

    def test_missing_code_is_other(self) -> None:
        summary = quality.summarize([{"code": None}, {}])
        self.assertEqual(summary["other"], 2)

    def test_all_complexity_codes(self) -> None:
        codes = ["C901", "PLR0911", "PLR0912", "PLR0913", "PLR0915"]
        summary = quality.summarize([{"code": code} for code in codes])
        self.assertEqual(summary["complexity"], 5)
        self.assertEqual(summary["other"], 0)


class CommandTests(unittest.TestCase):
    def test_literal_command_is_unchanged(self) -> None:
        command = ("python3", "-m", "ruff")
        self.assertEqual(quality.resolve_command(command), command)

    def test_python_placeholder_resolves_to_sys_executable(self) -> None:
        resolved = quality.resolve_command(("{python}", "-m", "ruff"))
        self.assertEqual(resolved, (sys.executable, "-m", "ruff"))

    def test_unknown_placeholder_is_an_error(self) -> None:
        with self.assertRaises(quality.QualityError):
            quality.resolve_command(("{python}", "{other}"))

    def test_malformed_placeholder_is_an_error(self) -> None:
        for token in ("{{python}}", "{a{b}}", "{python}}"):
            with self.subTest(token=token):
                with self.assertRaises(quality.QualityError):
                    quality.resolve_command((token, "-m", "ruff"))


class EvaluateTests(unittest.TestCase):
    def test_equal_is_pass(self) -> None:
        result = quality.evaluate(quality.summarize(findings(1, 1)), quality.Baseline(**baseline()))
        self.assertEqual(result["status"], "PASS")

    def test_increase_is_fail(self) -> None:
        result = quality.evaluate(quality.summarize(findings(2, 1)), quality.Baseline(**baseline()))
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("above baseline", result["detail"])

    def test_decrease_is_pass_with_hint(self) -> None:
        result = quality.evaluate(quality.summarize(findings(0, 1)), quality.Baseline(**baseline()))
        self.assertEqual(result["status"], "PASS")
        self.assertIn("update the baseline", result["detail"])

    def test_import_increase_fails_even_when_total_equal(self) -> None:
        result = quality.evaluate(
            quality.summarize(findings(10, 39)),
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("import-sorting 10 > 9", result["detail"])

    def test_complexity_increase_fails_even_when_total_equal(self) -> None:
        result = quality.evaluate(
            quality.summarize(findings(8, 41)),
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("complexity 41 > 40", result["detail"])

    def test_total_down_imports_up_fails(self) -> None:
        result = quality.evaluate(
            quality.summarize(findings(10, 38)),
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("import-sorting 10 > 9", result["detail"])

    def test_total_down_complexity_up_fails(self) -> None:
        result = quality.evaluate(
            quality.summarize(findings(7, 41)),
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("complexity 41 > 40", result["detail"])

    def test_both_categories_up_fails(self) -> None:
        result = quality.evaluate(
            quality.summarize(findings(10, 41)),
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("import-sorting 10 > 9", result["detail"])
        self.assertIn("complexity 41 > 40", result["detail"])

    def test_total_down_every_category_below_passes(self) -> None:
        result = quality.evaluate(
            quality.summarize(findings(8, 39)),
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "PASS")
        self.assertIn("update the baseline", result["detail"])

    def test_other_findings_are_error(self) -> None:
        result = quality.evaluate(
            {
                "total": 52,
                "import_sorting": 9,
                "complexity": 40,
                "other": 3,
            },
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "ERROR")

    def test_total_backstop_fails(self) -> None:
        result = quality.evaluate(
            {
                "total": 50,
                "import_sorting": 9,
                "complexity": 40,
                "other": 0,
            },
            quality.Baseline(total=49, import_sorting=9, complexity=40),
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("advisory total 50 > 49", result["detail"])


class ConfigTests(unittest.TestCase):
    def test_configured_select_codes_are_categorised(self) -> None:
        config = factory_config.load_config(FACTORY_DIR.parent)
        command = config.quality.advisory_command
        assert command is not None
        selectors = command[command.index("--select") + 1].split(",")
        for selector in selectors:
            with self.subTest(selector=selector):
                self.assertTrue(
                    any(
                        code.startswith(selector)
                        for code in quality.KNOWN_CODES
                    ),
                    f"{selector} has no category",
                )
        for code in quality.KNOWN_CODES:
            with self.subTest(code=code):
                self.assertTrue(
                    any(code.startswith(selector) for selector in selectors),
                    f"{code} is not selected",
                )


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

    def test_category_increase_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(findings(2, 0)),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("import-sorting 2 > 1", result["detail"])

    def test_i002_counts_as_import_sorting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": "I002"}]),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "PASS")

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

    def test_unknown_code_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": "invalid-syntax"}]),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("invalid-syntax", result["detail"])

    def test_unknown_code_reports_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(
                    [
                        {
                            "code": "invalid-syntax",
                            "filename": "a.py",
                            "location": {"row": 3},
                        }
                    ]
                ),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("invalid-syntax at a.py:3", result["detail"])

    def test_missing_code_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{}]),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("<missing>", result["detail"])

    def test_null_code_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": None}]),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("<missing>", result["detail"])

    def test_empty_code_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": ""}]),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("<missing>", result["detail"])

    def test_non_string_code_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": 123}]),
                stderr="",
            )
            with mock.patch.object(quality, "run", return_value=proc):
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("123", result["detail"])

    def test_main_unknown_code_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": "invalid-syntax"}]),
                stderr="",
            )
            with (
                mock.patch.object(quality, "run", return_value=proc),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                code = quality.main(["--worktree", str(root)])
        self.assertEqual(code, 3)

    def test_unknown_placeholder_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self._config(root)
            config = factory_config.FactoryConfig(
                product=config.product,
                quality=factory_config.QualityConfig(
                    advisory_command=("{python}", "{other}"),
                    baseline=config.quality.baseline,
                ),
            )
            with mock.patch.object(quality, "run") as run:
                result = quality.check_advisory(root, config)
        self.assertEqual(result["status"], "ERROR")
        self.assertIn("{other}", result["detail"])
        run.assert_not_called()


class FindingsTests(unittest.TestCase):
    def test_render_findings_has_summary_and_lines(self) -> None:
        problems = [
            {
                "filename": "/repo/a.py",
                "location": {"row": 1, "column": 2},
                "code": "I001",
                "message": "unsorted",
            },
            {
                "filename": "/repo/b.py",
                "location": {"row": 3, "column": 4},
                "code": "C901",
                "message": "complex",
            },
        ]
        summary = quality.summarize(problems)
        rendered = quality.render_findings(
            problems, summary, cwd=Path("/repo")
        )
        header = rendered.splitlines()[0]
        self.assertEqual(
            json.loads(header.split(": ", 1)[1]),
            {
                "total": 2,
                "import_sorting": 1,
                "complexity": 1,
                "other": 0,
            },
        )
        self.assertIn("a.py:1:2: I001 unsorted", rendered)
        self.assertIn("b.py:3:4: C901 complex", rendered)

    def test_main_writes_findings_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            out = root / "findings.txt"
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(findings(2, 1)),
                stderr="",
            )
            with (
                mock.patch.object(quality, "run", return_value=proc),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = quality.main(
                    ["--findings", str(out), "--worktree", str(root)]
                )
            self.assertEqual(code, 0)
            self.assertTrue(out.is_file())
            text = out.read_text(encoding="utf-8")
            self.assertIn("# ruff-advisory-summary:", text)
            self.assertIn("I001", text)
            self.assertIn("C901", text)

    def test_main_findings_bad_json_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            out = root / "findings.txt"
            proc = subprocess.CompletedProcess(
                args=["ruff"], returncode=1, stdout="not json", stderr=""
            )
            with (
                mock.patch.object(quality, "run", return_value=proc),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = quality.main(
                    ["--findings", str(out), "--worktree", str(root)]
                )
            self.assertEqual(code, 3)
            self.assertFalse(out.exists())

    def test_relative_findings_path_uses_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            root = parent / "worktree"
            root.mkdir()
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(findings(1, 1)),
                stderr="",
            )
            old_cwd = Path.cwd()
            try:
                os.chdir(parent)
                with (
                    mock.patch.object(quality, "run", return_value=proc),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    code = quality.main(
                        ["--findings", "out.txt", "--worktree", str(root)]
                    )
            finally:
                os.chdir(old_cwd)
            self.assertEqual(code, 0)
            self.assertTrue((root / "out.txt").is_file())
            self.assertFalse((parent / "out.txt").exists())

    def test_main_findings_unwritable_path_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            out = root / "missing" / "findings.txt"
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps(findings(1, 1)),
                stderr="",
            )
            with (
                mock.patch.object(quality, "run", return_value=proc),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                code = quality.main(
                    ["--findings", str(out), "--worktree", str(root)]
                )
            self.assertEqual(code, 3)
            self.assertFalse(out.exists())

    def test_main_findings_skip_returns_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["missing-tool"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            out = root / "findings.txt"
            with (
                mock.patch.object(
                    quality,
                    "run",
                    side_effect=FileNotFoundError("missing"),
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = quality.main(
                    ["--findings", str(out), "--worktree", str(root)]
                )
            self.assertEqual(code, 2)
            self.assertFalse(out.exists())

    def test_main_writes_other_for_unknown_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_text(
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "baseline.json"\n',
                encoding="utf-8",
            )
            (root / "baseline.json").write_text(
                json.dumps(baseline()), encoding="utf-8"
            )
            out = root / "findings.txt"
            proc = subprocess.CompletedProcess(
                args=["ruff"],
                returncode=1,
                stdout=json.dumps([{"code": "invalid-syntax"}]),
                stderr="",
            )
            with (
                mock.patch.object(quality, "run", return_value=proc),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = quality.main(
                    ["--findings", str(out), "--worktree", str(root)]
                )
            self.assertEqual(code, 0)
            text = out.read_text(encoding="utf-8")
            header = text.splitlines()[0]
            summary = json.loads(header.split(": ", 1)[1])
            self.assertEqual(summary["total"], 1)
            self.assertEqual(summary["other"], 1)

    def test_render_findings_uses_missing_code(self) -> None:
        rendered = quality.render_findings(
            [
                {
                    "filename": "x.py",
                    "location": {"row": 1, "column": 1},
                    "message": "bad",
                }
            ],
            {
                "total": 1,
                "import_sorting": 0,
                "complexity": 0,
                "other": 1,
            },
        )
        self.assertIn("<missing>", rendered)


class SummaryLineTests(unittest.TestCase):
    def _write(self, path: Path, summary: str) -> None:
        path.write_text(
            f"# ruff-advisory-summary: {summary}\n\n"
            "a.py:1:2: I001 unsorted\n",
            encoding="utf-8",
        )

    def test_renders_exact_line(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "findings.txt"
            self._write(
                path,
                '{"total": 49, "import_sorting": 9, '
                '"complexity": 40, "other": 0}',
            )
            out = io.StringIO()
            with (
                contextlib.redirect_stdout(out),
                mock.patch.object(quality, "run") as run,
            ):
                code = quality.main(["--summary-line", str(path)])
        self.assertEqual(code, 0)
        self.assertEqual(
            out.getvalue().strip(),
            "**9** import-sorting · **40** complexity · **0** other",
        )
        run.assert_not_called()

    def test_missing_other_defaults_to_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "findings.txt"
            self._write(
                path,
                '{"total": 49, "import_sorting": 9, "complexity": 40}',
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = quality.main(["--summary-line", str(path)])
        self.assertEqual(code, 0)
        self.assertTrue(out.getvalue().strip().endswith("**0** other"))

    def test_missing_file_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.txt"
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = quality.main(["--summary-line", str(path)])
        self.assertEqual(code, 3)
        self.assertIn("cannot read findings", err.getvalue())

    def test_missing_header_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "findings.txt"
            path.write_text("not a header\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = quality.main(["--summary-line", str(path)])
        self.assertEqual(code, 3)
        self.assertIn("missing", err.getvalue())

    def test_invalid_json_header_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "findings.txt"
            path.write_text(
                "# ruff-advisory-summary: not-json\n", encoding="utf-8"
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = quality.main(["--summary-line", str(path)])
        self.assertEqual(code, 3)
        self.assertIn("invalid summary", err.getvalue())

    def test_invalid_count_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "findings.txt"
            path.write_text(
                '# ruff-advisory-summary: {"total": 1, '
                '"import_sorting": 0, "complexity": -1}\n',
                encoding="utf-8",
            )
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = quality.main(["--summary-line", str(path)])
        self.assertEqual(code, 3)
        self.assertIn("non-negative", err.getvalue())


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
                        ["--worktree", str(FACTORY_DIR.parent)]
                    ),
                    code,
                )

    def test_check_flag_is_a_migration_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = quality.main(["--check"])
        self.assertEqual(code, 3)
        self.assertIn("--check", err.getvalue())

    def test_tracked_quality_config_and_baseline(self) -> None:
        config = factory_config.load_config(FACTORY_DIR.parent)
        command = config.quality.advisory_command
        assert command is not None
        self.assertEqual(command[0], "{python}")
        baseline_name = config.quality.baseline
        assert baseline_name is not None
        baseline = quality.load_baseline(FACTORY_DIR.parent / baseline_name)
        self.assertEqual(baseline.total, 49)
        self.assertEqual(baseline.import_sorting, 9)
        self.assertEqual(baseline.complexity, 40)

if __name__ == "__main__":
    unittest.main()
