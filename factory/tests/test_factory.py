from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest import mock

FACTORY_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FACTORY_DIR))

import backlog  # noqa: E402
import checks  # noqa: E402
import common  # noqa: E402
import gitutil  # noqa: E402
import oracle_gate  # noqa: E402
import packet  # noqa: E402
import worktree  # noqa: E402

import factory  # noqa: E402

if TYPE_CHECKING:
    from factory_types import BacklogData
    from json_types import JsonDict

EXAMPLE_BACKLOG = FACTORY_DIR / "backlog.example.json"
CONTROL_WORKTREE = str(FACTORY_DIR.parent)


def init_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for cmd in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "test@example.com"],
        ["git", "config", "user.name", "Test"],
    ):
        proc = gitutil.run(cmd, cwd=path)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr)


def make_item(item_id: str, **overrides: object) -> JsonDict:
    item = cast("JsonDict", {
        "id": item_id,
        "title": f"Title for {item_id}",
        "status": "ready",
        "priority": "next",
        "risk": "T1",
        "data_touch": False,
        "milestone": None,
        "scope": "Example scope.",
        "acceptance": ["The example passes."],
        "oracle": [],
        "source": "test",
        "notes": "",
    })
    item.update(cast("JsonDict", overrides))
    return item


def make_backlog(*items: JsonDict) -> JsonDict:
    return cast("JsonDict", {"wip_limit": 1, "items": list(items)})


def make_check(name: str, status: str) -> JsonDict:
    return cast("JsonDict", {
        "name": name,
        "status": status,
        "detail": "",
        "output": "",
    })


class GateTests(unittest.TestCase):
    def test_all_pass(self) -> None:
        self.assertEqual(
            checks.gate_result([make_check("tests", "PASS")]),
            (0, "PASS"),
        )

    def test_fail_wins(self) -> None:
        self.assertEqual(
            checks.gate_result(
                [make_check("tests", "PASS"), make_check("ruff", "FAIL")]
            ),
            (1, "FAIL"),
        )

    def test_skip_is_not_run_by_default(self) -> None:
        self.assertEqual(
            checks.gate_result([make_check("tests", "PASS"), make_check("ruff", "SKIP")]),
            (2, "NOT RUN"),
        )

    def test_skip_with_allow_skip(self) -> None:
        self.assertEqual(
            checks.gate_result(
                [make_check("tests", "PASS"), make_check("ruff", "SKIP")],
                allow_skip=True,
            ),
            (0, "PASS WITH WAIVER"),
        )

    def test_no_checks_is_not_run(self) -> None:
        self.assertEqual(checks.gate_result([]), (2, "NOT RUN"))

    def test_unknown_status_is_error(self) -> None:
        self.assertEqual(
            checks.gate_result([make_check("tests", "ERROR")]),
            (3, "ERROR"),
        )

    def test_counts_include_unknown_as_error(self) -> None:
        self.assertEqual(
            checks.gate_counts(
                [make_check("tests", "PASS"), make_check("other", "ERROR")]
            ),
            (1, 0, 0, 1),
        )


SKIP_TEST = (
    "import unittest\n"
    "class T(unittest.TestCase):\n"
    "    @unittest.skip('no data')\n"
    "    def test_skip(self):\n"
    "        pass\n"
    "unittest.main()\n"
)
FAIL_TEST = (
    "import unittest\n"
    "class T(unittest.TestCase):\n"
    "    def test_fail(self):\n"
    "        self.fail('boom')\n"
    "unittest.main()\n"
)


class RunCheckTests(unittest.TestCase):
    def test_passing_command_is_pass(self) -> None:
        result = checks.run_check(
            "tests", [sys.executable, "-c", "print('ok')"], factory.ROOT
        )
        self.assertEqual(result["status"], "PASS")

    def test_skipped_test_is_skip(self) -> None:
        result = checks.run_check(
            "tests", [sys.executable, "-c", SKIP_TEST], factory.ROOT
        )
        self.assertEqual(result["status"], "SKIP")
        self.assertIn("1 skipped", result["detail"])

    def test_failing_test_is_fail(self) -> None:
        result = checks.run_check(
            "tests", [sys.executable, "-c", FAIL_TEST], factory.ROOT
        )
        self.assertEqual(result["status"], "FAIL")

    def test_pytest_style_skip_is_skip(self) -> None:
        result = checks.run_check(
            "tests",
            [sys.executable, "-c", "print('13 skipped')"],
            factory.ROOT,
        )
        self.assertEqual(result["status"], "SKIP")
        self.assertIn("13 skipped", result["detail"])

    def test_check_with_skipped_tests_is_not_run(self) -> None:
        check_rows = [checks.run_check("tests", [sys.executable, "-c", SKIP_TEST], factory.ROOT)]
        with mock.patch.object(checks, "collect_checks", return_value=check_rows):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(["check", "--json"])
        self.assertEqual(code, factory.EXIT_NOT_RUN)
        summary = json.loads(buf.getvalue())["summary"]
        self.assertEqual(summary["status"], "NOT RUN")
        self.assertEqual(summary["skipped"], 1)

    def test_check_with_skipped_tests_and_waiver_is_green(self) -> None:
        check_rows = [checks.run_check("tests", [sys.executable, "-c", SKIP_TEST], factory.ROOT)]
        with mock.patch.object(checks, "collect_checks", return_value=check_rows):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(["check", "--allow-skip", "--json"])
        self.assertEqual(code, factory.EXIT_PASS)
        summary = json.loads(buf.getvalue())["summary"]
        self.assertEqual(summary["status"], "PASS WITH WAIVER")

    def test_check_allow_skip_returns_zero(self) -> None:
        check_rows = [make_check("tests", "PASS"), make_check("ruff", "SKIP")]
        with mock.patch.object(checks, "collect_checks", return_value=check_rows):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(["check", "--allow-skip", "--json"])
        self.assertEqual(code, factory.EXIT_PASS)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["summary"]["status"], "PASS WITH WAIVER")


class OracleSummaryTests(unittest.TestCase):
    def test_empty_results_is_not_run(self) -> None:
        summary = oracle_gate.oracle_summary({"results": []})
        self.assertEqual(summary["status"], "not run")

    def test_unknown_result_status_is_error(self) -> None:
        summary = oracle_gate.oracle_summary({"results": [{"status": "MAYBE"}]})
        self.assertEqual(summary["status"], "error")

    def test_non_object_result_is_error(self) -> None:
        summary = oracle_gate.oracle_summary({"results": ["PASS"]})
        self.assertEqual(summary["status"], "error")

    def test_mixed_known_statuses_still_summarize(self) -> None:
        summary = oracle_gate.oracle_summary(
            {"results": [{"status": "PASS"}, {"status": "FAIL"}]}
        )
        self.assertEqual(summary["status"], "fail")
        self.assertIn("1 passed", summary["detail"])


class CliGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_BACKLOG"] = str(EXAMPLE_BACKLOG)
        os.environ["FACTORY_CONTROL"] = str(FACTORY_DIR.parent)

    def tearDown(self) -> None:
        if self._old_backlog is None:
            os.environ.pop("FACTORY_BACKLOG", None)
        else:
            os.environ["FACTORY_BACKLOG"] = self._old_backlog
        if self._old_control is None:
            os.environ.pop("FACTORY_CONTROL", None)
        else:
            os.environ["FACTORY_CONTROL"] = self._old_control

    def test_check_json_includes_summary(self) -> None:
        check_rows = [make_check("tests", "PASS"), make_check("ruff", "SKIP")]
        with mock.patch.object(checks, "collect_checks", return_value=check_rows):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(["check", "--json"])
        self.assertEqual(code, 2)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["summary"]["status"], "NOT RUN")
        self.assertEqual(payload["summary"]["skipped"], 1)

    def test_packet_no_check_reports_not_run(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(
                [
                    "packet",
                    "example-path-config",
                    "--worktree",
                    CONTROL_WORKTREE,
                    "--no-check",
                    "--base",
                    "HEAD",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("Gate: not run", buf.getvalue())

    def test_packet_with_skip_returns_not_run(self) -> None:
        check_rows = [make_check("tests", "PASS"), make_check("ruff", "SKIP")]
        with mock.patch.object(checks, "collect_checks", return_value=check_rows):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(
                    [
                        "packet",
                        "example-path-config",
                        "--worktree",
                        CONTROL_WORKTREE,
                        "--base",
                        "HEAD",
                    ]
                )
        self.assertEqual(code, 2)
        self.assertIn("NOT RUN", buf.getvalue())

    def test_packet_includes_revision_evidence(self) -> None:
        real_git_output = gitutil.git_output

        def fake_git_output(
            args: list[str], cwd: Path, *, strip: bool = True
        ) -> str | None:
            if args == ["branch", "--show-current"]:
                return "foreign-branch"
            return real_git_output(args, cwd, strip=strip)

        buf = io.StringIO()
        with (
            mock.patch.object(
                gitutil,
                "git_output",
                side_effect=fake_git_output,
            ),
            mock.patch.object(
                checks,
                "collect_checks",
                return_value=[make_check("tests", "PASS")],
            ),
            contextlib.redirect_stdout(buf),
        ):
            code = factory.main(
                [
                    "packet",
                    "example-path-config",
                    "--worktree",
                    CONTROL_WORKTREE,
                    "--base",
                    "HEAD",
                ]
            )
        self.assertEqual(code, 2)
        text = buf.getvalue()
        self.assertIn("NOT THE ITEM WORKTREE", text)
        for field in (
            "Branch:",
            "HEAD:",
            "Base:",
            "Merge base:",
            "## Commits",
            "## Committed diff",
            "Oracle:",
        ):
            self.assertIn(field, text)

    def test_packet_bad_base_returns_error(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            code = factory.main(
                [
                    "packet",
                    "example-path-config",
                    "--worktree",
                    CONTROL_WORKTREE,
                    "--no-check",
                    "--base",
                    "no-such-base",
                ]
            )
        self.assertEqual(code, factory.EXIT_ERROR)

    def test_oracle_status_not_installed_without_cases(self) -> None:
        item = make_item("t3-item", risk="T3", oracle=["case"])
        with mock.patch.dict(
            os.environ, {"FACTORY_ORACLE_CASES": "/no/such/cases.json"}
        ):
            status = oracle_gate.oracle_status(FACTORY_DIR.parent, item)
        self.assertEqual(status["status"], "not installed")

    def test_packet_t3_without_oracle_is_not_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backlog.json"
            path.write_text(
                json.dumps(
                    make_backlog(make_item("rules-item", risk="T3", oracle=[]))
                ),
                encoding="utf-8",
            )
            old = os.environ.get("FACTORY_BACKLOG")
            os.environ["FACTORY_BACKLOG"] = str(path)
            try:
                with mock.patch.object(
                    checks,
                    "collect_checks",
                    return_value=[make_check("tests", "PASS")],
                ):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        code = factory.main(
                            [
                                "packet",
                                "rules-item",
                                "--worktree",
                                CONTROL_WORKTREE,
                                "--base",
                                "HEAD",
                            ]
                        )
            finally:
                if old is None:
                    os.environ.pop("FACTORY_BACKLOG", None)
                else:
                    os.environ["FACTORY_BACKLOG"] = old
        self.assertEqual(code, 2)
        self.assertIn("Oracle: not run", buf.getvalue())

    def test_packet_t3_oracle_fail_returns_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backlog.json"
            path.write_text(
                json.dumps(
                    make_backlog(
                        make_item("rules-item", risk="T3", oracle=["case"])
                    )
                ),
                encoding="utf-8",
            )
            old = os.environ.get("FACTORY_BACKLOG")
            os.environ["FACTORY_BACKLOG"] = str(path)
            try:
                with mock.patch.object(
                    checks,
                    "collect_checks",
                    return_value=[make_check("tests", "PASS")],
                ), mock.patch.object(
                    oracle_gate,
                    "oracle_status",
                    return_value={"status": "fail", "detail": "1 failed"},
                ):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        code = factory.main(
                            [
                                "packet",
                                "rules-item",
                                "--worktree",
                                CONTROL_WORKTREE,
                                "--base",
                                "HEAD",
                            ]
                        )
            finally:
                if old is None:
                    os.environ.pop("FACTORY_BACKLOG", None)
                else:
                    os.environ["FACTORY_BACKLOG"] = old
        self.assertEqual(code, 1)
        self.assertIn("Oracle: fail", buf.getvalue())
        self.assertIn("oracle fail", buf.getvalue())


class PacketGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_CONTROL"] = str(FACTORY_DIR.parent)
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        for name, old in (
            ("FACTORY_BACKLOG", self._old_backlog),
            ("FACTORY_CONTROL", self._old_control),
        ):
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old

    def packet(
        self,
        item: JsonDict,
        *,
        check_rows: list[JsonDict] | None = None,
        oracle: JsonDict | None = None,
        extra: tuple[str, ...] = (),
    ) -> tuple[int, str]:
        path = Path(self._tmp.name) / f"{item['id']}.json"
        path.write_text(json.dumps(make_backlog(item)), encoding="utf-8")
        os.environ["FACTORY_BACKLOG"] = str(path)
        with contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(
                    checks,
                    "collect_checks",
                    return_value=check_rows or [make_check("tests", "PASS")],
                )
            )
            if oracle is not None:
                stack.enter_context(
                    mock.patch.object(oracle_gate, "oracle_status", return_value=oracle)
                )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(
                    [
                        "packet",
                        cast(str, item["id"]),
                        "--worktree",
                        CONTROL_WORKTREE,
                        "--base",
                        "HEAD",
                        *extra,
                    ]
                )
        return code, buf.getvalue()

    def test_no_check_packet_is_not_run(self) -> None:
        code, text = self.packet(make_item("plain"), extra=("--no-check",))
        self.assertEqual(code, 2)
        self.assertIn("Gate: not run", text)

    def test_no_oracle_on_t3_is_not_run(self) -> None:
        item = make_item("rules", risk="T3", oracle=["case"])
        code, text = self.packet(item, extra=("--no-oracle",))
        self.assertEqual(code, 2)
        self.assertIn("Oracle: not requested", text)

    def test_no_oracle_with_declared_cases_is_not_run(self) -> None:
        item = make_item("plain", risk="T1", oracle=["case"])
        code, text = self.packet(item, extra=("--no-oracle",))
        self.assertEqual(code, 2)
        self.assertIn("Oracle: not requested", text)

    def test_allow_skip_does_not_waive_t3_oracle(self) -> None:
        item = make_item("rules", risk="T3", oracle=["case"])
        code, text = self.packet(
            item,
            oracle={"status": "not installed", "detail": "no oracle integration"},
            extra=("--allow-skip",),
        )
        self.assertEqual(code, 2)
        self.assertIn("oracle not installed", text)

    def test_oracle_fail_blocks_a_t1_item(self) -> None:
        item = make_item("plain", risk="T1", oracle=["case"])
        code, text = self.packet(
            item,
            oracle={"status": "fail", "detail": "1 failed"},
        )
        self.assertEqual(code, 1)
        self.assertIn("oracle fail", text)

    def test_oracle_error_blocks_a_t1_item(self) -> None:
        item = make_item("plain", risk="T1", oracle=["case"])
        code, text = self.packet(
            item,
            oracle={"status": "error", "detail": "1 error"},
        )
        self.assertEqual(code, 3)
        self.assertIn("oracle error", text)

    def test_foreign_worktree_warning_reports_the_final_gate(self) -> None:
        item = make_item("plain", risk="T1")
        code, text = self.packet(
            item,
            check_rows=[make_check("tests", "FAIL")],
        )
        self.assertEqual(code, factory.EXIT_FAIL)
        self.assertIn("final gate: FAIL (1)", text)

    def test_foreign_worktree_warning_reports_not_run(self) -> None:
        item = make_item("plain", risk="T1")
        code, text = self.packet(
            item,
            check_rows=[make_check("tests", "PASS")],
        )
        self.assertEqual(code, factory.EXIT_NOT_RUN)
        self.assertIn("final gate: NOT RUN (2)", text)

    def test_foreign_worktree_warning_reports_error(self) -> None:
        item = make_item("plain", risk="T1")
        code, text = self.packet(
            item,
            check_rows=[make_check("tests", "ERROR")],
        )
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("final gate: ERROR (3)", text)

    def test_packet_forwards_allow_unfrozen(self) -> None:
        item = make_item("rules", risk="T3", oracle=["case"])
        path = Path(self._tmp.name) / "rules.json"
        path.write_text(json.dumps(make_backlog(item)), encoding="utf-8")
        os.environ["FACTORY_BACKLOG"] = str(path)
        with (
            mock.patch.object(
                checks,
                "collect_checks",
                return_value=[make_check("tests", "PASS")],
            ),
            mock.patch.object(
                oracle_gate,
                "oracle_status",
                return_value={"status": "pass", "detail": "1 passed"},
            ) as oracle_mock,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = factory.main(
                [
                    "packet",
                    "rules",
                    "--worktree",
                    CONTROL_WORKTREE,
                    "--base",
                    "HEAD",
                    "--allow-unfrozen",
                ]
            )
        self.assertEqual(code, factory.EXIT_NOT_RUN)
        self.assertTrue(oracle_mock.call_args.kwargs["allow_unfrozen"])


class PacketWorktreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.worktrees = Path(self._tmp.name) / "worktrees"
        self.worktrees.mkdir()
        self.item_id = f"packet-item-{uuid.uuid4().hex[:8]}"
        self.backlog = Path(self._tmp.name) / "backlog.json"
        self.backlog.write_text(
            json.dumps(make_backlog(make_item(self.item_id))), encoding="utf-8"
        )
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_BACKLOG"] = str(self.backlog)
        os.environ["FACTORY_CONTROL"] = CONTROL_WORKTREE
        self.addCleanup(self._restore_env)
        self._worktrees_patch = mock.patch.object(
            common, "DEFAULT_WORKTREES", self.worktrees
        )
        self._worktrees_patch.start()
        self.addCleanup(self._worktrees_patch.stop)
        self.created: list[tuple[Path, str]] = []
        self.addCleanup(self._remove_worktrees)

    def _restore_env(self) -> None:
        for name, old in (
            ("FACTORY_BACKLOG", self._old_backlog),
            ("FACTORY_CONTROL", self._old_control),
        ):
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old

    def _remove_worktrees(self) -> None:
        for path, branch in reversed(self.created):
            gitutil.run(
                ["git", "worktree", "remove", "--force", str(path)],
                cwd=factory.ROOT,
            )
            gitutil.run(["git", "branch", "-D", branch], cwd=factory.ROOT)

    def add_worktree(self, branch: str) -> Path:
        path = self.worktrees / self.item_id
        proc = gitutil.run(
            ["git", "worktree", "add", "-b", branch, str(path), "HEAD"],
            cwd=factory.ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.created.append((path, branch))
        return path

    def packet(self, *extra: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = factory.main(
                ["packet", self.item_id, "--base", "HEAD", *extra]
            )
        return code, out.getvalue(), err.getvalue()

    def test_default_resolves_the_item_worktree(self) -> None:
        self.add_worktree(f"factory/{self.item_id}")
        with mock.patch.object(
            checks,
            "collect_checks",
            return_value=[make_check("tests", "PASS")],
        ):
            code, text, _ = self.packet()
        self.assertEqual(code, 0)
        self.assertIn(f"Branch: `factory/{self.item_id}`", text)
        self.assertIn(f"Worktree: `{self.worktrees / self.item_id}`", text)
        self.assertNotIn("NOT THE ITEM WORKTREE", text)

    def test_missing_default_worktree_errors(self) -> None:
        with mock.patch.object(checks, "collect_checks") as collect:
            code, _, err = self.packet()
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("no worktree", err)
        collect.assert_not_called()

    def test_wrong_default_branch_is_not_green(self) -> None:
        self.add_worktree(f"wrong/{self.item_id}")
        with mock.patch.object(
            checks,
            "collect_checks",
            return_value=[make_check("tests", "PASS")],
        ):
            code, text, _ = self.packet()
        self.assertEqual(code, factory.EXIT_NOT_RUN)
        self.assertIn("NOT THE ITEM WORKTREE", text)
        self.assertIn(f"factory/{self.item_id}", text)

    def test_packet_fails_when_merge_base_is_missing(self) -> None:
        self.add_worktree(f"factory/{self.item_id}")
        real_git_output = gitutil.git_output

        def fake_git_output(
            args: list[str], cwd: Path, *, strip: bool = True
        ) -> str | None:
            if args and args[0] == "merge-base":
                return None
            return real_git_output(args, cwd, strip=strip)

        with (
            mock.patch.object(gitutil, "git_output", side_effect=fake_git_output),
            mock.patch.object(
                checks,
                "collect_checks",
                return_value=[make_check("tests", "PASS")],
            ),
        ):
            code, _, err = self.packet()
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("cannot read merge base", err)

    def test_packet_out_writes_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "packet.md"
            with contextlib.redirect_stdout(io.StringIO()):
                code = factory.main(
                    [
                        "packet",
                        self.item_id,
                        "--worktree",
                        CONTROL_WORKTREE,
                        "--no-check",
                        "--base",
                        "HEAD",
                        "--out",
                        str(out),
                    ]
                )
            self.assertEqual(code, 2)
            self.assertTrue(out.exists())
            self.assertIn("Review packet", out.read_text(encoding="utf-8"))


class OracleContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.factory_dir = Path(self._tmp.name) / "factory"
        self.factory_dir.mkdir()
        self.cases = Path(self._tmp.name) / "cases.json"
        self.cases.write_text(
            json.dumps(
                {
                    "frozen_by": "human: test",
                    "cases": [{"id": "case"}],
                }
            ),
            encoding="utf-8",
        )
        self.argv_file = Path(self._tmp.name) / "argv.json"
        self._old_cases = os.environ.get("FACTORY_ORACLE_CASES")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_ORACLE_CASES"] = str(self.cases)
        os.environ["FACTORY_CONTROL"] = CONTROL_WORKTREE
        self.addCleanup(self._restore_env)
        self._factory_dir_patch = mock.patch.object(
            common, "FACTORY_DIR", self.factory_dir
        )
        self._factory_dir_patch.start()
        self.addCleanup(self._factory_dir_patch.stop)
        self.item = make_item("oracle-item", oracle=["case"])

    def _restore_env(self) -> None:
        for name, old in (
            ("FACTORY_ORACLE_CASES", self._old_cases),
            ("FACTORY_CONTROL", self._old_control),
        ):
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old

    def write_runner(self, output: str, exit_code: int = 0) -> None:
        (self.factory_dir / "oracle.py").write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            f"Path({str(self.argv_file)!r}).write_text(json.dumps(sys.argv))\n"
            f"print({output!r})\n"
            f"raise SystemExit({exit_code})\n",
            encoding="utf-8",
        )

    def argv(self) -> list[str]:
        return cast(list[str], json.loads(self.argv_file.read_text(encoding="utf-8")))

    def test_oracle_status_runs_the_cli_with_cases(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}))
        status = oracle_gate.oracle_status(factory.ROOT, self.item)
        self.assertEqual(status["status"], "pass")
        argv = self.argv()
        self.assertIn("--cases", argv)
        self.assertEqual(argv[argv.index("--cases") + 1], str(self.cases))
        self.assertIn("--worktree", argv)
        self.assertEqual(
            argv[argv.index("--worktree") + 1],
            str(factory.ROOT),
        )
        self.assertIn("--json", argv)

    def test_oracle_command_runs_the_cli_with_cases(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "FAIL"}]}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(["oracle", "--json"])
        self.assertEqual(code, factory.EXIT_FAIL)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["results"][0]["status"], "FAIL")
        argv = self.argv()
        self.assertIn("--cases", argv)
        self.assertEqual(argv[argv.index("--cases") + 1], str(self.cases))

    def test_oracle_command_without_json_returns_the_runner_code(self) -> None:
        self.write_runner("CASE STATUS\ncase PASS", exit_code=1)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(["oracle"])
        self.assertEqual(code, 1)
        self.assertIn("CASE STATUS", buf.getvalue())
        self.assertNotIn("--json", self.argv())

    def test_oracle_json_rejects_non_json_output(self) -> None:
        self.write_runner("not json")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(["oracle", "--json"])
        self.assertEqual(code, factory.EXIT_ERROR)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["status"], "error")

    def test_oracle_json_empty_results_is_not_run(self) -> None:
        self.write_runner(json.dumps({"results": []}))
        with contextlib.redirect_stdout(io.StringIO()):
            code = factory.main(["oracle", "--json"])
        self.assertEqual(code, factory.EXIT_NOT_RUN)

    def test_oracle_json_unknown_status_is_error(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "MAYBE"}]}))
        with contextlib.redirect_stdout(io.StringIO()):
            code = factory.main(["oracle", "--json"])
        self.assertEqual(code, factory.EXIT_ERROR)

    def test_oracle_json_without_cases_is_not_installed(self) -> None:
        with mock.patch.dict(
            os.environ, {"FACTORY_ORACLE_CASES": "/no/such/cases.json"}
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = factory.main(["oracle", "--json"])
        self.assertEqual(code, factory.EXIT_NOT_RUN)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["status"], "not installed")

    def test_empty_cases_env_uses_the_default(self) -> None:
        with mock.patch.dict(os.environ, {"FACTORY_ORACLE_CASES": ""}):
            self.assertEqual(oracle_gate.oracle_cases_path(), common.ORACLE_CASES)

    def test_t3_unfrozen_oracle_is_not_run(self) -> None:
        self.cases.write_text(
            json.dumps(
                {
                    "frozen_by": "proposed-by-agent-for-human-review",
                    "cases": [{"id": "case"}],
                }
            ),
            encoding="utf-8",
        )
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}))
        item = {**self.item, "risk": "T3"}
        status = oracle_gate.oracle_status(factory.ROOT, item)
        self.assertEqual(status["status"], "not run")
        self.assertIn("not frozen", status["detail"])

    def test_t3_unfrozen_oracle_can_be_allowed(self) -> None:
        self.cases.write_text(
            json.dumps(
                {
                    "frozen_by": "proposed-by-agent-for-human-review",
                    "cases": [{"id": "case"}],
                }
            ),
            encoding="utf-8",
        )
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}))
        item = {**self.item, "risk": "T3"}
        status = oracle_gate.oracle_status(
            factory.ROOT, item, allow_unfrozen=True
        )
        self.assertEqual(status["status"], "pass")

    def test_t3_frozen_oracle_passes(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}))
        item = {**self.item, "risk": "T3"}
        status = oracle_gate.oracle_status(factory.ROOT, item)
        self.assertEqual(status["status"], "pass")

    def test_missing_oracle_case_is_error(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}))
        self.cases.write_text(
            json.dumps(
                {
                    "frozen_by": "human: test",
                    "cases": [{"id": "other-case"}],
                }
            ),
            encoding="utf-8",
        )
        status = oracle_gate.oracle_status(factory.ROOT, self.item)
        self.assertEqual(status["status"], "error")
        self.assertIn("missing", status["detail"])

    def test_oracle_command_maps_unknown_exit_to_error(self) -> None:
        self.write_runner("CASE STATUS", exit_code=7)
        with contextlib.redirect_stdout(io.StringIO()):
            code = factory.main(["oracle"])
        self.assertEqual(code, factory.EXIT_ERROR)

    def test_oracle_status_rejects_pass_with_nonzero_exit(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}), exit_code=9)
        status = oracle_gate.oracle_status(factory.ROOT, self.item)
        self.assertEqual(status["status"], "error")

    def test_oracle_json_rejects_pass_with_nonzero_exit(self) -> None:
        self.write_runner(json.dumps({"results": [{"status": "PASS"}]}), exit_code=9)
        with contextlib.redirect_stdout(io.StringIO()):
            code = factory.main(["oracle", "--json"])
        self.assertEqual(code, factory.EXIT_ERROR)


class ControlWorktreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_control = os.environ.get("FACTORY_CONTROL")
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        os.environ["FACTORY_CONTROL"] = str(FACTORY_DIR.parent)
        os.environ["FACTORY_BACKLOG"] = str(EXAMPLE_BACKLOG)

    def tearDown(self) -> None:
        if self._old_control is None:
            os.environ.pop("FACTORY_CONTROL", None)
        else:
            os.environ["FACTORY_CONTROL"] = self._old_control
        if self._old_backlog is None:
            os.environ.pop("FACTORY_BACKLOG", None)
        else:
            os.environ["FACTORY_BACKLOG"] = self._old_backlog

    def test_control_root_uses_env(self) -> None:
        self.assertEqual(gitutil.control_root(), FACTORY_DIR.parent.resolve())

    def test_ensure_control_accepts_control(self) -> None:
        gitutil.ensure_control()

    def test_ensure_control_rejects_other(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FACTORY_CONTROL"] = tmp
            with self.assertRaises(factory.FactoryError):
                gitutil.ensure_control()

    def test_list_reports_resolved_backlog(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(["list"])
        self.assertEqual(code, 0)
        self.assertIn("Backlog:", buf.getvalue())

    def test_list_rejects_non_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FACTORY_CONTROL"] = tmp
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(["list"])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("control worktree", err.getvalue())

    def test_new_rejects_non_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FACTORY_CONTROL"] = tmp
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(["new", "example-path-config"])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("control worktree", err.getvalue())

    def test_packet_rejects_non_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FACTORY_CONTROL"] = tmp
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(
                    ["packet", "example-path-config", "--no-check", "--base", "HEAD"]
                )
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("control worktree", err.getvalue())

    def test_show_rejects_non_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FACTORY_CONTROL"] = tmp
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(["show", "example-path-config"])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("control worktree", err.getvalue())

    def test_oracle_rejects_non_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["FACTORY_CONTROL"] = tmp
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(["oracle"])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("control worktree", err.getvalue())


class NewTransactionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.item_id = f"example-path-config-{uuid.uuid4().hex[:8]}"
        self.backlog = self.tmp / "backlog.json"
        data = json.loads(EXAMPLE_BACKLOG.read_text(encoding="utf-8"))
        data["items"][0]["id"] = self.item_id
        self.backlog.write_text(json.dumps(data), encoding="utf-8")
        self.worktrees = self.tmp / "worktrees"
        self.worktrees.mkdir()
        self.worktree = self.worktrees / self.item_id
        self.branch = f"factory/{self.item_id}"
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        self._old_metrics = os.environ.get("FACTORY_METRICS")
        os.environ["FACTORY_BACKLOG"] = str(self.backlog)
        os.environ["FACTORY_CONTROL"] = str(FACTORY_DIR.parent)
        os.environ["FACTORY_METRICS"] = str(self.tmp / "metrics.log")
        self.extra: list[tuple[Path, str]] = []
        self._cleanup()

    def _cleanup(self) -> None:
        for wt, branch in [(self.worktree, self.branch), *self.extra]:
            if wt.exists():
                gitutil.run(
                    ["git", "worktree", "remove", "--force", str(wt)],
                    cwd=factory.ROOT,
                )
                if wt.exists():
                    shutil.rmtree(wt, ignore_errors=True)
            gitutil.run(["git", "branch", "-D", branch], cwd=factory.ROOT)

    def tearDown(self) -> None:
        self._cleanup()
        if self._old_backlog is None:
            os.environ.pop("FACTORY_BACKLOG", None)
        else:
            os.environ["FACTORY_BACKLOG"] = self._old_backlog
        if self._old_control is None:
            os.environ.pop("FACTORY_CONTROL", None)
        else:
            os.environ["FACTORY_CONTROL"] = self._old_control
        if self._old_metrics is None:
            os.environ.pop("FACTORY_METRICS", None)
        else:
            os.environ["FACTORY_METRICS"] = self._old_metrics
        self._tmp.cleanup()

    def item(self) -> JsonDict:
        data = cast(
            "JsonDict",
            json.loads(self.backlog.read_text(encoding="utf-8")),
        )
        return cast("list[JsonDict]", data["items"])[0]

    def new_item(self, item_id: str, *extra: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return factory.main(
                [
                    "new",
                    item_id,
                    "--base",
                    "HEAD",
                    "--worktree-dir",
                    str(self.worktrees),
                    *extra,
                ]
            )

    def new(self, *extra: str) -> int:
        return self.new_item(self.item_id, *extra)

    def test_new_uses_dynamic_default_worktree_dir(self) -> None:
        with mock.patch.object(common, "DEFAULT_WORKTREES", self.worktrees):
            with contextlib.redirect_stdout(io.StringIO()):
                code = factory.main(["new", self.item_id, "--base", "HEAD"])
        self.assertEqual(code, 0)
        self.assertTrue(self.worktree.exists())

    def add_item(self) -> str:
        data = json.loads(self.backlog.read_text(encoding="utf-8"))
        item = dict(data["items"][0])
        item["id"] = f"second-{uuid.uuid4().hex[:8]}"
        data["items"].append(item)
        self.backlog.write_text(json.dumps(data), encoding="utf-8")
        self.extra.append(
            (self.worktrees / item["id"], f"factory/{item['id']}")
        )
        return str(item["id"])

    def status_of(self, item_id: str) -> str:
        data = json.loads(self.backlog.read_text(encoding="utf-8"))
        return next(
            str(item["status"]) for item in data["items"] if item["id"] == item_id
        )

    def test_new_creates_worktree_branch_and_marks_doing(self) -> None:
        code = self.new()
        self.assertEqual(code, 0)
        self.assertTrue(self.worktree.exists())
        self.assertTrue(gitutil.branch_exists(self.branch))
        self.assertEqual(self.item()["status"], "doing")

    def test_wip_limit_blocks_a_second_item(self) -> None:
        second = self.add_item()
        self.assertEqual(self.new(), 0)
        self.assertEqual(self.new_item(second), factory.EXIT_ERROR)
        self.assertFalse((self.worktrees / second).exists())
        self.assertEqual(self.status_of(second), "ready")

    def test_force_ignores_the_wip_limit(self) -> None:
        second = self.add_item()
        self.assertEqual(self.new(), 0)
        self.assertEqual(self.new_item(second, "--force"), 0)
        self.assertTrue((self.worktrees / second).exists())
        self.assertEqual(self.status_of(second), "doing")

    def test_existing_branch_fails_without_side_effects(self) -> None:
        gitutil.run(["git", "branch", self.branch], cwd=factory.ROOT)
        code = self.new()
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertFalse(self.worktree.exists())
        self.assertEqual(self.item()["status"], "ready")

    def test_existing_worktree_fails_without_branch(self) -> None:
        self.worktree.mkdir()
        code = self.new()
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertFalse(gitutil.branch_exists(self.branch))
        self.assertEqual(self.item()["status"], "ready")

    def test_bad_base_fails_without_side_effects(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            code = factory.main(
                [
                    "new",
                    self.item_id,
                    "--base",
                    "no-such-base",
                    "--worktree-dir",
                    str(self.worktrees),
                ]
            )
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertFalse(self.worktree.exists())
        self.assertFalse(gitutil.branch_exists(self.branch))
        self.assertEqual(self.item()["status"], "ready")

    def test_failure_after_save_restores_the_backlog(self) -> None:
        real_save = backlog.save_backlog
        calls = 0

        def save_then_fail(data: BacklogData) -> None:
            nonlocal calls
            real_save(data)
            calls += 1
            if calls == 1:
                raise OSError("after write")

        with mock.patch.object(backlog, "save_backlog", side_effect=save_then_fail):
            code = self.new()
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertFalse(self.worktree.exists())
        self.assertFalse(gitutil.branch_exists(self.branch))
        self.assertEqual(self.item()["status"], "ready")

    def test_rollback_does_not_delete_resources_it_did_not_create(self) -> None:
        gitutil.run(["git", "branch", self.branch], cwd=factory.ROOT)
        original = json.loads(self.backlog.read_text(encoding="utf-8"))
        errors = worktree.rollback_new(
            self.worktree,
            self.branch,
            original,
            False,
            False,
            False,
        )
        self.assertEqual(errors, [])
        self.assertTrue(gitutil.branch_exists(self.branch))

    def test_review_moves_doing_to_review(self) -> None:
        self.assertEqual(self.new(), 0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(["review", self.item_id])
        self.assertEqual(code, 0)
        self.assertIn("doing -> review", buf.getvalue())
        self.assertEqual(self.item()["status"], "review")

    def test_review_requires_doing(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = factory.main(["review", self.item_id])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("not 'doing'", err.getvalue())

    def test_review_can_generate_the_packet(self) -> None:
        self.assertEqual(self.new(), 0)
        with (
            mock.patch.object(packet, "cmd_packet", return_value=0) as packet_mock,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            code = factory.main(["review", self.item_id, "--packet"])
        self.assertEqual(code, 0)
        packet_mock.assert_called_once()

    def test_done_cleans_up_and_records_metrics(self) -> None:
        self.assertEqual(self.new(), 0)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(factory.main(["review", self.item_id]), 0)
            code = factory.main(["done", self.item_id])
        self.assertEqual(code, 0)
        self.assertEqual(self.item()["status"], "done")
        self.assertFalse(self.worktree.exists())
        self.assertFalse(gitutil.branch_exists(self.branch))
        metrics = (self.tmp / "metrics.log").read_text(encoding="utf-8")
        self.assertIn(self.item_id, metrics)

    def test_done_requires_review(self) -> None:
        self.assertEqual(self.new(), 0)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = factory.main(["done", self.item_id])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("not 'review'", err.getvalue())

    def test_rollback_preserves_a_preexisting_worktree(self) -> None:
        gitutil.run(["git", "branch", self.branch], cwd=factory.ROOT)
        proc = gitutil.run(
            ["git", "worktree", "add", str(self.worktree), self.branch],
            cwd=factory.ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        original = json.loads(self.backlog.read_text(encoding="utf-8"))
        errors = worktree.rollback_new(
            self.worktree,
            self.branch,
            original,
            False,
            False,
            False,
        )
        self.assertEqual(errors, [])
        self.assertTrue(self.worktree.exists())
        self.assertTrue(gitutil.branch_exists(self.branch))

    def test_save_failure_cleans_the_temp_file(self) -> None:
        original = json.loads(self.backlog.read_text(encoding="utf-8"))
        with mock.patch.object(
            os, "fsync", side_effect=OSError("boom")
        ):
            with self.assertRaises(factory.FactoryError):
                backlog.save_backlog(original)
        self.assertEqual(list(self.tmp.glob(".backlog.json.*")), [])


class BacklogLockTests(unittest.TestCase):
    def test_symlink_and_target_share_the_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "backlog.json"
            target.write_text(
                json.dumps(make_backlog(make_item("item"))), encoding="utf-8"
            )
            alias = Path(tmp) / "alias.json"
            alias.symlink_to(target)
            with mock.patch.dict(
                os.environ, {"FACTORY_BACKLOG": str(alias)}
            ):
                self.assertEqual(backlog.backlog_target(), target.resolve())
                with backlog.backlog_lock():
                    script = (
                        "import fcntl, sys\n"
                        "with open(sys.argv[1], 'a+') as handle:\n"
                        "    try:\n"
                        "        fcntl.flock(\n"
                        "            handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB\n"
                        "        )\n"
                        "    except BlockingIOError:\n"
                        "        print('blocked')\n"
                        "    else:\n"
                        "        print('acquired')\n"
                    )
                    proc = subprocess.run(
                        [
                            sys.executable,
                            "-c",
                            script,
                            str(target.parent / ".factory-backlog.lock"),
                        ],
                        capture_output=True,
                        text=True,
                    )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "blocked")


class DataLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        init_repo(self.repo)
        self.item_id = f"data-item-{uuid.uuid4().hex[:8]}"
        self.backlog = Path(self._tmp.name) / "backlog.json"
        self.backlog.write_text(
            json.dumps(make_backlog(make_item(self.item_id))), encoding="utf-8"
        )
        self.worktrees = Path(self._tmp.name) / "worktrees"
        self.worktree = self.worktrees / self.item_id
        self.branch = f"factory/{self.item_id}"
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_BACKLOG"] = str(self.backlog)
        os.environ["FACTORY_CONTROL"] = str(self.repo)
        self.addCleanup(self._restore_env)
        self._common_root_patch = mock.patch.object(common, "ROOT", self.repo)
        self._common_root_patch.start()
        self.addCleanup(self._common_root_patch.stop)
        self.addCleanup(self._cleanup)

    def _restore_env(self) -> None:
        for name, old in (
            ("FACTORY_BACKLOG", self._old_backlog),
            ("FACTORY_CONTROL", self._old_control),
        ):
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old

    def _cleanup(self) -> None:
        if self.worktree.exists():
            gitutil.run(
                ["git", "worktree", "remove", "--force", str(self.worktree)],
                cwd=self.repo,
            )
        gitutil.run(["git", "branch", "-D", self.branch], cwd=self.repo)

    def add_data(self) -> None:
        (self.repo / "data").mkdir()
        (self.repo / "data" / "cards.json").write_text("{}", encoding="utf-8")

    def commit_base(self) -> None:
        (self.repo / "README.md").write_text("# Repo\n", encoding="utf-8")
        gitutil.run(["git", "add", "README.md"], cwd=self.repo)
        proc = gitutil.run(["git", "commit", "-qm", "base"], cwd=self.repo)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def new(self, *extra: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()):
            return factory.main(
                [
                    "new",
                    self.item_id,
                    "--base",
                    "HEAD",
                    "--worktree-dir",
                    str(self.worktrees),
                    *extra,
                ]
            )

    def test_new_links_data_and_keeps_the_worktree_clean(self) -> None:
        self.commit_base()
        self.add_data()
        self.assertEqual(self.new(), 0)
        link = self.worktree / "data"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), (self.repo / "data").resolve())
        self.assertEqual(gitutil.git_output(["status", "--short"], self.worktree), "")

    def test_no_data_link_skips_the_symlink(self) -> None:
        self.commit_base()
        self.add_data()
        self.assertEqual(self.new("--no-data-link"), 0)
        self.assertFalse((self.worktree / "data").exists())

    def test_new_without_data_source_does_not_link(self) -> None:
        self.commit_base()
        self.assertEqual(self.new(), 0)
        self.assertFalse((self.worktree / "data").exists())

    def test_failure_removes_the_data_link(self) -> None:
        self.commit_base()
        self.add_data()
        with mock.patch.object(
            backlog, "save_backlog", side_effect=OSError("boom")
        ):
            code = self.new()
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertFalse(self.worktree.exists())
        self.assertFalse(gitutil.branch_exists(self.branch))


class ExampleBacklogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.factory_dir = Path(self._tmp.name) / "factory"
        self.factory_dir.mkdir()
        self.item_id = f"example-item-{uuid.uuid4().hex[:8]}"
        data = json.loads(EXAMPLE_BACKLOG.read_text(encoding="utf-8"))
        data["items"][0]["id"] = self.item_id
        self.example = self.factory_dir / "backlog.example.json"
        self.example.write_text(json.dumps(data), encoding="utf-8")
        self.before = self.example.read_bytes()
        self.worktrees = Path(self._tmp.name) / "worktrees"
        self.worktree = self.worktrees / self.item_id
        self.branch = f"factory/{self.item_id}"
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_BACKLOG"] = str(self.example)
        os.environ["FACTORY_CONTROL"] = CONTROL_WORKTREE
        self.addCleanup(self._restore_env)
        self._factory_dir_patch = mock.patch.object(
            common, "FACTORY_DIR", self.factory_dir
        )
        self._factory_dir_patch.start()
        self.addCleanup(self._factory_dir_patch.stop)
        self.addCleanup(self._cleanup)

    def _restore_env(self) -> None:
        for name, old in (
            ("FACTORY_BACKLOG", self._old_backlog),
            ("FACTORY_CONTROL", self._old_control),
        ):
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old

    def _cleanup(self) -> None:
        if self.worktree.exists():
            gitutil.run(
                ["git", "worktree", "remove", "--force", str(self.worktree)],
                cwd=factory.ROOT,
            )
            shutil.rmtree(self.worktree, ignore_errors=True)
        gitutil.run(["git", "branch", "-D", self.branch], cwd=factory.ROOT)

    def test_new_refuses_the_example_backlog(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = factory.main(
                [
                    "new",
                    self.item_id,
                    "--base",
                    "HEAD",
                    "--worktree-dir",
                    str(self.worktrees),
                ]
            )
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("template", err.getvalue())
        self.assertEqual(self.example.read_bytes(), self.before)
        self.assertFalse(self.worktree.exists())
        self.assertFalse(gitutil.branch_exists(self.branch))


class StatusTests(unittest.TestCase):
    def test_status_json_reports_the_worktree(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(["status", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(payload["branch"])
        self.assertIn("behind_origin_main", payload)
        self.assertIn("data", payload)

    def test_status_rejects_non_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(["status", "--worktree", tmp])
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("not a git worktree", err.getvalue())


class ErrorExitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_CONTROL"] = str(FACTORY_DIR.parent)
        self.addCleanup(self._restore_env)
        self.path = Path(self._tmp.name) / "backlog.json"

    def _restore_env(self) -> None:
        for name, old in (
            ("FACTORY_BACKLOG", self._old_backlog),
            ("FACTORY_CONTROL", self._old_control),
        ):
            if old is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = old

    def run_cli(self, *argv: str) -> tuple[int, str]:
        os.environ["FACTORY_BACKLOG"] = str(self.path)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = factory.main(list(argv))
        return code, err.getvalue()

    def test_unknown_item_exits_error(self) -> None:
        self.path.write_text(
            json.dumps(make_backlog(make_item("known"))), encoding="utf-8"
        )
        code, err = self.run_cli("show", "nope")
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("error: unknown item: nope", err)

    def test_missing_backlog_exits_error(self) -> None:
        code, err = self.run_cli("list")
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("error: backlog not found", err)

    def test_invalid_backlog_exits_error(self) -> None:
        self.path.write_text(
            json.dumps({"items": [{"id": "Bad ID"}]}), encoding="utf-8"
        )
        code, err = self.run_cli("list")
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("error: backlog.json:", err)

    def test_status_git_failure_exits_error(self) -> None:
        with mock.patch.object(gitutil, "git_output", return_value=None):
            code, err = self.run_cli("status")
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("error: git status failed", err)

    def test_missing_argument_exits_error(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            factory.main(["packet"])
        self.assertEqual(ctx.exception.code, factory.EXIT_ERROR)
        self.assertIn("error:", err.getvalue())

    def test_unknown_command_exits_error(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            factory.main(["nope"])
        self.assertEqual(ctx.exception.code, factory.EXIT_ERROR)
        self.assertIn("error:", err.getvalue())

    def test_help_exits_zero(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                factory.main(["--help"])
        self.assertEqual(ctx.exception.code, factory.EXIT_PASS)

    def test_new_refuses_the_shipped_example(self) -> None:
        before = EXAMPLE_BACKLOG.read_bytes()
        os.environ["FACTORY_BACKLOG"] = str(EXAMPLE_BACKLOG)
        with tempfile.TemporaryDirectory() as tmp:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = factory.main(
                    [
                        "new",
                        "example-path-config",
                        "--base",
                        "HEAD",
                        "--worktree-dir",
                        tmp,
                    ]
                )
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("template", err.getvalue())
        self.assertEqual(EXAMPLE_BACKLOG.read_bytes(), before)


class BacklogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_backlog = os.environ.get("FACTORY_BACKLOG")
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_BACKLOG"] = str(EXAMPLE_BACKLOG)
        os.environ["FACTORY_CONTROL"] = str(FACTORY_DIR.parent)
        self.data = backlog.load_backlog()

    def tearDown(self) -> None:
        if self._old_backlog is None:
            os.environ.pop("FACTORY_BACKLOG", None)
        else:
            os.environ["FACTORY_BACKLOG"] = self._old_backlog
        if self._old_control is None:
            os.environ.pop("FACTORY_CONTROL", None)
        else:
            os.environ["FACTORY_CONTROL"] = self._old_control

    def test_ids_are_unique(self) -> None:
        ids = [item["id"] for item in self.data["items"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_wip_items_include_review(self) -> None:
        data = make_backlog(make_item("review-item", status="review"))
        self.assertEqual(
            [item["id"] for item in backlog.wip_items(data)],
            ["review-item"],
        )

    def test_render_list_contains_example(self) -> None:
        text = backlog.render_list(self.data)
        self.assertIn("example-path-config", text)
        self.assertIn("WIP:", text)

    def test_item_has_acceptance(self) -> None:
        item = backlog.find_item(self.data, "example-path-config")
        text = backlog.render_item(item)
        self.assertIn("Acceptance", text)

    def test_item_has_no_f1_boolean(self) -> None:
        item = backlog.find_item(self.data, "example-path-config")
        text = backlog.render_item(item)
        self.assertNotIn("F1: False", text)
        self.assertIn("Milestone:", text)
        self.assertIn("Process:", text)

    def test_packet_without_checks(self) -> None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = factory.main(
                [
                    "packet",
                    "example-path-config",
                    "--worktree",
                    CONTROL_WORKTREE,
                    "--no-check",
                    "--base",
                    "HEAD",
                ]
            )
        self.assertEqual(code, 2)
        text = buf.getvalue()
        self.assertIn("Review packet — example-path-config", text)
        self.assertIn("Human gates", text)


class BacklogValidationTests(unittest.TestCase):
    def test_render_list_sorts_by_priority(self) -> None:
        data = make_backlog(
            make_item("later-item", priority="later"),
            make_item("now-item", priority="now"),
            make_item("next-item", priority="next"),
        )
        text = backlog.render_list(data)
        self.assertLess(text.index("now-item"), text.index("next-item"))
        self.assertLess(text.index("next-item"), text.index("later-item"))

    def test_render_list_hides_non_ready_by_default(self) -> None:
        data = make_backlog(
            make_item("ready-item"),
            make_item("doing-item", status="doing"),
        )
        self.assertNotIn("doing-item", backlog.render_list(data))
        self.assertIn("doing-item", backlog.render_list(data, show_all=True))

    def test_render_item_shows_process_and_milestone(self) -> None:
        item = make_item(
            "rules-item",
            risk="T3",
            data_touch=True,
            milestone="functional-core",
        )
        text = backlog.render_item(item)
        self.assertIn("domain sign-off (T3) + data", text)
        self.assertIn("functional core (F1)", text)

    def test_validate_rejects_invalid_priority(self) -> None:
        with self.assertRaises(factory.FactoryError):
            backlog.validate_backlog(
                make_backlog(make_item("bad-priority", priority="urgent"))
            )

    def test_validate_rejects_invalid_status(self) -> None:
        with self.assertRaises(factory.FactoryError):
            backlog.validate_backlog(
                make_backlog(make_item("bad-status", status="Doing"))
            )

    def test_validate_rejects_invalid_id(self) -> None:
        with self.assertRaises(factory.FactoryError):
            backlog.validate_backlog(make_backlog(make_item("Bad ID")))

    def test_validate_rejects_duplicate_id(self) -> None:
        data = make_backlog(
            make_item("legality-parity"),
            make_item("legality-parity"),
        )
        with self.assertRaises(factory.FactoryError):
            backlog.validate_backlog(data)

    def test_t3_without_oracle_warns(self) -> None:
        data = make_backlog(make_item("rules-item", risk="T3", oracle=[]))
        warnings = backlog.backlog_warnings(data)
        self.assertTrue(warnings)
        self.assertIn("T3 ready without oracle", warnings[0])

    def test_validate_accepts_a_valid_item(self) -> None:
        data = make_backlog(make_item("valid-item"))
        self.assertEqual(backlog.validate_backlog(data), data)

    def test_validate_accepts_null_optional_strings(self) -> None:
        data = make_backlog(
            make_item(
                "null-optional",
                scope=None,
                source=None,
                notes=None,
            )
        )
        validated = backlog.validate_backlog(data)
        item = validated["items"][0]
        self.assertIsNone(item.get("scope"))
        self.assertIsNone(item.get("source"))
        self.assertIsNone(item.get("notes"))


class MarkdownTests(unittest.TestCase):
    def test_markdown_targets_ignores_fenced_and_inline_code(self) -> None:
        text = (
            "`[inline](inline.md)`\n"
            "```\n[fenced](fenced.md)\n```\n"
            "[real](real.md)\n"
            "[reference]: reference.md\n"
        )
        targets = checks.markdown_targets(text)
        self.assertIn("real.md", targets)
        self.assertIn("reference.md", targets)
        self.assertNotIn("inline.md", targets)
        self.assertNotIn("fenced.md", targets)

    def test_fenced_block_extends_the_fence(self) -> None:
        block = checks.fenced_block("a ``` b")
        self.assertEqual(block[0], "````text")
        self.assertEqual(block[-1], "````")


class DataGuardTests(unittest.TestCase):
    def test_tracked_data_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "data").mkdir()
            (repo / "data" / "cards.json").write_text("{}", encoding="utf-8")
            gitutil.run(["git", "add", "data/cards.json"], cwd=repo)
            result = checks.check_data_guard(repo)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("tracked card data found", result["detail"])

    def test_untracked_data_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "data").mkdir()
            (repo / "data" / "cards.json").write_text("{}", encoding="utf-8")
            result = checks.check_data_guard(repo)
        self.assertEqual(result["status"], "PASS")

    def test_tracked_skills_data_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "skills" / "data").mkdir(parents=True)
            (repo / "skills" / "data" / "cards.json").write_text(
                "{}", encoding="utf-8"
            )
            gitutil.run(["git", "add", "skills/data/cards.json"], cwd=repo)
            result = checks.check_data_guard(repo)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("skills/data", result["output"])


class LinkCheckTests(unittest.TestCase):
    def test_broken_link_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "docs").mkdir()
            (repo / "docs" / "a.md").write_text(
                "[missing](missing.md)\n", encoding="utf-8"
            )
            result = checks.check_links(repo)
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("docs/a.md: missing.md", result["output"])

    def test_valid_links_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_repo(repo)
            (repo / "docs").mkdir()
            (repo / "docs" / "a.md").write_text(
                "[ok](b.md)\n"
                "[anchor](#section)\n"
                "[web](https://example.com)\n"
                "`[inline](inline.md)`\n"
                "```\n[fenced](fenced.md)\n```\n",
                encoding="utf-8",
            )
            (repo / "docs" / "b.md").write_text("# B\n", encoding="utf-8")
            result = checks.check_links(repo)
        self.assertEqual(result["status"], "PASS")


class ProveRedTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        init_repo(self.repo)
        (self.repo / "lib.py").write_text(
            "def value():\n    return 1\n", encoding="utf-8"
        )
        gitutil.run(["git", "add", "lib.py"], cwd=self.repo)
        proc = gitutil.run(["git", "commit", "-qm", "base"], cwd=self.repo)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.worktree = Path(self._tmp.name) / "current"
        proc = gitutil.run(
            [
                "git",
                "worktree",
                "add",
                "-b",
                "factory/item",
                str(self.worktree),
                "HEAD",
            ],
            cwd=self.repo,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        (self.worktree / "lib.py").write_text(
            "def value():\n    return 2\n", encoding="utf-8"
        )
        tests = self.worktree / "tests"
        tests.mkdir()
        (tests / "test_red.py").write_text(
            "import sys, unittest\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
            "import lib\n"
            "class T(unittest.TestCase):\n"
            "    def test_value(self):\n"
            "        self.assertEqual(lib.value(), 2)\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n",
            encoding="utf-8",
        )
        (tests / "test_green.py").write_text(
            "import sys, unittest\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1]))\n"
            "import lib\n"
            "class T(unittest.TestCase):\n"
            "    def test_value(self):\n"
            "        self.assertEqual(lib.value(), 1)\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n",
            encoding="utf-8",
        )
        self._old_control = os.environ.get("FACTORY_CONTROL")
        os.environ["FACTORY_CONTROL"] = str(self.repo)
        self.addCleanup(self._restore_env)
        self._common_root_patch = mock.patch.object(common, "ROOT", self.repo)
        self._common_root_patch.start()
        self.addCleanup(self._common_root_patch.stop)
        self.addCleanup(self._cleanup)

    def _restore_env(self) -> None:
        if self._old_control is None:
            os.environ.pop("FACTORY_CONTROL", None)
        else:
            os.environ["FACTORY_CONTROL"] = self._old_control

    def _cleanup(self) -> None:
        if self.worktree.exists():
            gitutil.run(
                ["git", "worktree", "remove", "--force", str(self.worktree)],
                cwd=self.repo,
            )
        gitutil.run(["git", "branch", "-D", "factory/item"], cwd=self.repo)

    def prove(self, test: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = factory.main(
                [
                    "prove-red",
                    "item",
                    "--base",
                    "HEAD",
                    "--test",
                    test,
                ]
            )
        return code, out.getvalue(), err.getvalue()

    def test_test_that_fails_on_base_passes(self) -> None:
        code, out, _ = self.prove("tests/test_red.py")
        self.assertEqual(code, factory.EXIT_PASS)
        self.assertIn("RED on base", out)

    def test_test_that_passes_on_base_is_rejected(self) -> None:
        code, _, err = self.prove("tests/test_green.py")
        self.assertEqual(code, factory.EXIT_FAIL)
        self.assertIn("passes on base", err)

    def test_missing_test_is_an_error(self) -> None:
        code, _, err = self.prove("tests/nope.py")
        self.assertEqual(code, factory.EXIT_ERROR)
        self.assertIn("test not found", err)


class WorktreeValidationTests(unittest.TestCase):
    def test_require_worktree_accepts_the_checkout(self) -> None:
        gitutil.require_worktree(FACTORY_DIR.parent)

    def test_require_worktree_rejects_missing_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(factory.FactoryError):
                gitutil.require_worktree(Path(tmp) / "missing")

    def test_require_worktree_rejects_non_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(factory.FactoryError):
                gitutil.require_worktree(Path(tmp))

    def test_check_data_guard_fails_on_non_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = checks.check_data_guard(Path(tmp))
            self.assertEqual(result["status"], "FAIL")

    def test_check_links_fails_on_non_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = checks.check_links(Path(tmp))
            self.assertEqual(result["status"], "FAIL")

    def test_check_rejects_non_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stderr(io.StringIO()):
                code = factory.main(["check", "--worktree", tmp])
        self.assertEqual(code, factory.EXIT_ERROR)


class ScriptEntrypointTests(unittest.TestCase):
    def test_help_runs_as_a_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, str(FACTORY_DIR / "factory.py"), "--help"],
                cwd=tmp,
                text=True,
                capture_output=True,
                timeout=30,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Tiny software-factory CLI", proc.stdout)
        for command in (
            "list",
            "show",
            "new",
            "review",
            "done",
            "prove-red",
            "status",
            "check",
            "oracle",
            "packet",
        ):
            self.assertIn(command, proc.stdout)


if __name__ == "__main__":
    unittest.main()
