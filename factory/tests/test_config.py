from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

FACTORY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY_DIR))

import checks  # noqa: E402
import config as factory_config  # noqa: E402
import quality  # noqa: E402


def write_config(root: Path, text: str) -> None:
    (root / ".factory.toml").write_text(text, encoding="utf-8")


def pass_check(name: str) -> dict[str, str]:
    return {"name": name, "status": "PASS", "detail": "", "output": ""}


class ConfigTests(unittest.TestCase):
    def test_loads_product_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n'
                'tests = "checks/product-tests"\n'
                'scripts = "checks/product-scripts"\n',
            )
            config = factory_config.load_config(root)
            self.assertEqual(config.source, root / ".factory.toml")
        self.assertEqual(config.product.tests, "checks/product-tests")
        self.assertEqual(config.product.scripts, "checks/product-scripts")

    def test_strips_product_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n'
                'tests = "  checks/product-tests  "\n'
                'scripts = "  checks/product-scripts  "\n',
            )
            config = factory_config.load_config(root)
        self.assertEqual(config.product.tests, "checks/product-tests")
        self.assertEqual(config.product.scripts, "checks/product-scripts")

    def test_error_includes_config_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, "[product]\ntests = 3\n")
            with self.assertRaises(factory_config.ConfigError) as raised:
                factory_config.load_config(root)
        self.assertIn(str(root / ".factory.toml"), str(raised.exception))

    def test_missing_file_returns_empty_product_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = factory_config.load_config(Path(tmp))
        self.assertIsNone(config.source)
        self.assertIsNone(config.product.tests)
        self.assertIsNone(config.product.scripts)

    def test_empty_product_table_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, "[product]\n")
            config = factory_config.load_config(root)
            self.assertEqual(config.source, root / ".factory.toml")
        self.assertIsNone(config.product.tests)
        self.assertIsNone(config.product.scripts)

    def test_rejects_missing_product_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, "# no product table\n")
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_malformed_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, "[product\n")
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_non_utf8_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".factory.toml").write_bytes(b"\xff")
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_unknown_product_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, '[product]\ntest = "typo"\n')
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_loads_quality_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n'
                '[quality]\n'
                'advisory_command = ["ruff", "check"]\n'
                'baseline = "baseline.json"\n',
            )
            config = factory_config.load_config(root)
        self.assertEqual(config.quality.advisory_command, ("ruff", "check"))
        self.assertEqual(config.quality.baseline, "baseline.json")

    def test_strips_quality_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n'
                '[quality]\n'
                'advisory_command = ["  ruff  ", " check "]\n'
                'baseline = "baseline.json"\n',
            )
            config = factory_config.load_config(root)
        self.assertEqual(config.quality.advisory_command, ("ruff", "check"))

    def test_rejects_partial_quality_config(self) -> None:
        for text in (
            '[product]\n[quality]\nadvisory_command = ["ruff"]\n',
            '[product]\n[quality]\nbaseline = "baseline.json"\n',
        ):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write_config(root, text)
                with self.assertRaises(factory_config.ConfigError):
                    factory_config.load_config(root)

    def test_rejects_unknown_quality_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n[quality]\nunknown = "x"\n',
            )
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_invalid_quality_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n[quality]\nadvisory_command = "ruff"\n',
            )
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_empty_quality_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n[quality]\n'
                'advisory_command = []\n'
                'baseline = "baseline.json"\n',
            )
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_non_string_quality_command_part(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n[quality]\n'
                'advisory_command = ["ruff", 1]\n'
                'baseline = "baseline.json"\n',
            )
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_blank_quality_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n[quality]\n'
                'advisory_command = ["ruff"]\n'
                'baseline = "  "\n',
            )
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_non_table_product(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, 'product = "not-a-table"\n')
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_empty_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, '[product]\ntests = ""\n')
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)

    def test_rejects_non_string_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, "[product]\ntests = 3\n")
            with self.assertRaises(factory_config.ConfigError):
                factory_config.load_config(root)


class RepoConfigTests(unittest.TestCase):
    def test_repo_config_preserves_product_paths(self) -> None:
        config = factory_config.load_config(FACTORY_DIR.parent)
        self.assertEqual(config.product.tests, "skills/swu-review/tests")
        self.assertEqual(config.product.scripts, "skills/swu-review/scripts")
        self.assertEqual(
            config.quality.baseline, "factory/quality-baseline.json"
        )

    def test_factory_core_has_no_product_paths(self) -> None:
        core = sorted(
            path for path in FACTORY_DIR.glob("*.py") if path.name != "oracle.py"
        )
        self.assertTrue(core)
        for path in core:
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("skills/swu-review", source, path.name)


class CollectChecksConfigTests(unittest.TestCase):
    def _collect(self, root: Path) -> tuple[list[dict[str, str]], mock.Mock]:
        advisory = [{"code": "I001"}] * 9 + [{"code": "C901"}] * 40
        proc = subprocess.CompletedProcess(
            args=["ruff"],
            returncode=1,
            stdout=json.dumps(advisory),
            stderr="",
        )
        with (
            mock.patch.object(
                checks,
                "run_check",
                side_effect=lambda name, cmd, cwd: pass_check(name),
            ) as run,
            mock.patch.object(checks, "module_available", return_value=True),
            mock.patch.object(checks, "check_data_guard", return_value=pass_check("data-guard")),
            mock.patch.object(checks, "check_links", return_value=pass_check("links")),
            mock.patch.object(quality, "run", return_value=proc),
        ):
            checks_result = checks.collect_checks(root)
        return checks_result, run

    def test_uses_configured_product_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(
                root,
                '[product]\n'
                'tests = "checks/product-tests"\n'
                'scripts = "checks/product-scripts"\n',
            )
            checks, run = self._collect(root)
        calls = {call.args[0]: call.args[1] for call in run.call_args_list}
        self.assertEqual(
            calls["tests"],
            [
                sys.executable,
                "-m",
                "unittest",
                "discover",
                "-s",
                "checks/product-tests",
            ],
        )
        self.assertEqual(
            calls["mypy-scripts"],
            [sys.executable, "-m", "mypy", "checks/product-scripts"],
        )
        self.assertEqual({check["name"] for check in checks}, {
            "tests",
            "data-guard",
            "tooling-tests",
            "ruff",
            "mypy-core",
            "mypy-scripts",
            "mypy-factory",
            "links",
            "quality-advisory",
        })

    def test_mypy_factory_targets_all_factory_modules(self) -> None:
        checks, run = self._collect(FACTORY_DIR.parent)
        self.assertIn("mypy-factory", {check["name"] for check in checks})
        calls = {call.args[0]: call.args[1] for call in run.call_args_list}
        self.assertEqual(
            calls["mypy-factory"],
            [
                sys.executable,
                "-m",
                "mypy",
                "factory/backlog.py",
                "factory/checks.py",
                "factory/cli.py",
                "factory/common.py",
                "factory/config.py",
                "factory/factory.py",
                "factory/factory_types.py",
                "factory/gitutil.py",
                "factory/oracle.py",
                "factory/oracle_gate.py",
                "factory/packet.py",
                "factory/quality.py",
                "factory/worktree.py",
            ],
        )

    def test_missing_product_config_skips_product_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            checks, run = self._collect(Path(tmp))
        by_name = {check["name"]: check for check in checks}
        self.assertEqual(by_name["tests"]["status"], "SKIP")
        self.assertIn(".factory.toml missing", by_name["tests"]["detail"])
        self.assertEqual(by_name["mypy-scripts"]["status"], "SKIP")
        self.assertIn(".factory.toml missing", by_name["mypy-scripts"]["detail"])
        self.assertNotIn("tests", {call.args[0] for call in run.call_args_list})
        self.assertNotIn("mypy-scripts", {call.args[0] for call in run.call_args_list})

    def test_empty_product_config_reports_no_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, "[product]\n")
            checks, _ = self._collect(root)
        by_name = {check["name"]: check for check in checks}
        self.assertEqual(by_name["tests"]["status"], "SKIP")
        self.assertEqual(by_name["tests"]["detail"], "no product tests configured")
        self.assertEqual(by_name["mypy-scripts"]["status"], "SKIP")
        self.assertEqual(
            by_name["mypy-scripts"]["detail"], "no product scripts configured"
        )

    def test_invalid_config_returns_error_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, 'product = "not-a-table"\n')
            checks, run = self._collect(root)
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["name"], "config")
        self.assertEqual(checks[0]["status"], "ERROR")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
