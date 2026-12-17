#!/usr/bin/env python3
"""Manual F2c skill-eval runner for swu-review.

The runner builds a disposable sandbox per condition, invokes a configurable
agent command (OpenCode by default), parses its NDJSON output, checks the
deterministic assertions and stores the results under ``evals/runs/``. It is
manual/scheduled: no CI job invokes it.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict, cast

if TYPE_CHECKING:
    from json_types import JsonDict, JsonValue

EVALS_DIR = Path(__file__).resolve().parent
SKILL_DIR = EVALS_DIR.parent
REPO_ROOT = SKILL_DIR.parents[1]
EVALS_MANIFEST = EVALS_DIR / "evals.json"
TRIGGER_SET = EVALS_DIR / "trigger-set.json"
DEFAULT_RUNS_DIR = EVALS_DIR / "runs"

FACTUAL_ASSERTIONS = frozenset(
    {
        "legality_matches",
        "deck_size_matches",
        "first_action_resources_matches",
        "cited_cards_exist",
        "no_card_text",
    }
)
LEGALITY_NUMERIC_ASSERTIONS = frozenset(
    {
        "legality_matches",
        "deck_size_matches",
        "first_action_resources_matches",
    }
)
RUBRIC_DIMENSIONS = (
    "strategic_accuracy",
    "substitution_quality",
    "clarity_actionability",
    "calibration",
)


class PromptSpec(TypedDict):
    id: str
    deck: str
    question: str


class ConditionSpec(TypedDict):
    id: str
    skill: bool


class Manifest(TypedDict):
    schema_version: int
    skill: str
    skill_file: str
    card_db: str
    conditions: list[ConditionSpec]
    runs_per_prompt: int
    base_prompts: list[str]
    first_action_resources: int
    assertions: list[str]
    output_contract: str
    prompts: list[PromptSpec]


class Summary(TypedDict):
    legality_ok: bool
    deck_size: int
    first_action_resources: int
    cited_cards: list[str]


class AssertionResult(TypedDict):
    name: str
    passed: bool
    detail: str


class ParsedAgentOutput(TypedDict):
    text: str
    tokens: dict[str, int] | None
    cost: float | None
    session_id: str | None
    skill_used: bool


class AgentResult(TypedDict):
    rc: int
    stdout: str
    stderr: str
    latency: float


class RunMeta(TypedDict):
    run_id: str
    prompt: str
    condition: str
    run: int
    model: str
    temperature: str
    commit: str
    date: str
    agent_command: list[str]
    agent_command_configured: bool
    exit_code: int
    stderr: str
    latency_seconds: float
    tokens: dict[str, int] | None
    cost: float | None
    session_id: str | None
    skill_used: bool
    summary: JsonDict | None
    assertions: list[AssertionResult]
    output_path: str
    workspace_path: str


class TriggerQuery(TypedDict):
    id: str
    query: str
    deck: NotRequired[str]


class TriggerSet(TypedDict):
    schema_version: int
    should_trigger: list[TriggerQuery]
    should_not_trigger: list[TriggerQuery]


class TriggerMeta(TypedDict):
    query_id: str
    query: str
    expected: bool
    triggered: bool | None
    skill_used: bool
    session_id: str | None
    exit_code: int
    latency_seconds: float
    tokens: dict[str, int] | None
    cost: float | None
    output_path: str
    workspace_path: str


class LatencyMetrics(TypedDict):
    total: float
    mean: float


class TokenCostMetrics(TypedDict):
    tokens: dict[str, int]
    tokens_total: int
    cost_usd: float


class Metrics(TypedDict):
    factual_error_rate: float
    legality_numeric_accuracy: float
    rubric_score: float | None
    report_consistency: float
    latency_seconds: LatencyMetrics
    token_cost: TokenCostMetrics


class VerdictTemplate(TypedDict):
    blind: bool
    iterations: list[JsonDict]


class ResultsDocument(TypedDict):
    run_id: str
    model: str
    temperature: str
    commit: str
    date: str
    blind: bool
    runs_per_prompt: int
    prompts: list[str]
    conditions: list[str]
    runs: list[RunMeta]
    metrics: Metrics


@dataclass(frozen=True)
class AssertionInputs:
    summary: JsonDict | None
    text: str
    analysis: JsonDict
    cards: JsonDict
    expected_resources: int
    agent_rc: int
    workspace_clean: bool


@dataclass(frozen=True)
class SuiteContext:
    manifest: Manifest
    args: argparse.Namespace
    run_dir: Path
    cards: JsonDict
    card_db_path: Path


@dataclass(frozen=True)
class TriggerContext:
    args: argparse.Namespace
    card_db_path: Path
    run_dir: Path


def load_json(path: Path) -> JsonValue:
    return cast("JsonValue", json.loads(path.read_text(encoding="utf-8")))


def analyze_deck(deck: Path, card_db: Path) -> JsonDict:
    proc = subprocess.run(
        [
            sys.executable,
            str(SKILL_DIR / "scripts" / "swu_analyze.py"),
            str(deck),
            "--card-db",
            str(card_db),
            "--json",
            "--no-eur",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"analysis failed for {deck}: {proc.stderr.strip()}"
        )
    return cast("JsonDict", json.loads(proc.stdout))


def _parse_event(line: str) -> JsonDict | None:
    if not line:
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(event, dict) or "type" not in event:
        return None
    return cast("JsonDict", event)


def _event_text(event: JsonDict) -> str | None:
    if event.get("type") != "text":
        return None
    part = event.get("part")
    if isinstance(part, dict):
        text = part.get("text")
        if isinstance(text, str):
            return text
    return None


def _event_usage(
    event: JsonDict,
) -> tuple[dict[str, int] | None, float | None]:
    if event.get("type") != "step_finish":
        return None, None
    part = event.get("part")
    if not isinstance(part, dict):
        return None, None
    raw_cost = part.get("cost")
    cost: float | None = None
    if isinstance(raw_cost, (int, float)) and not isinstance(raw_cost, bool):
        cost = float(raw_cost)
    raw_tokens = part.get("tokens")
    if not isinstance(raw_tokens, dict):
        return None, cost
    tokens = {
        "input": 0,
        "output": 0,
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
    }
    for key in ("input", "output", "reasoning"):
        value = raw_tokens.get(key, 0)
        if isinstance(value, int) and not isinstance(value, bool):
            tokens[key] = value
    cache = raw_tokens.get("cache")
    if isinstance(cache, dict):
        for key, target in (("read", "cache_read"), ("write", "cache_write")):
            value = cache.get(key, 0)
            if isinstance(value, int) and not isinstance(value, bool):
                tokens[target] = value
    return tokens, cost


def _merge_tokens(
    total: dict[str, int] | None, delta: dict[str, int] | None
) -> dict[str, int] | None:
    if delta is None:
        return total
    if total is None:
        total = {key: 0 for key in delta}
    for key, value in delta.items():
        total[key] += value
    return total


def _event_skill_used(event: JsonDict) -> bool:
    if event.get("type") != "tool_use":
        return False
    part = event.get("part")
    if not isinstance(part, dict) or part.get("tool") != "skill":
        return False
    state = part.get("state")
    if not isinstance(state, dict):
        return False
    input_data = state.get("input")
    if not isinstance(input_data, dict):
        return False
    return input_data.get("id") == "swu-review"


def parse_agent_output(stdout: str) -> ParsedAgentOutput:
    texts: list[str] = []
    tokens: dict[str, int] | None = None
    cost: float | None = None
    session_id: str | None = None
    skill_used = False
    saw_event = False
    for raw_line in stdout.splitlines():
        event = _parse_event(raw_line.strip())
        if event is None:
            continue
        saw_event = True
        raw_session_id = event.get("sessionID")
        if isinstance(raw_session_id, str):
            session_id = raw_session_id
        if _event_skill_used(event):
            skill_used = True
        text = _event_text(event)
        if text is not None:
            texts.append(text)
        delta, event_cost = _event_usage(event)
        tokens = _merge_tokens(tokens, delta)
        if event_cost is not None:
            cost = (cost or 0.0) + event_cost
    if saw_event and (texts or tokens is not None or cost is not None):
        return {
            "text": "\n".join(texts).strip(),
            "tokens": tokens,
            "cost": cost,
            "session_id": session_id,
            "skill_used": skill_used,
        }
    return {
        "text": stdout.strip(),
        "tokens": None,
        "cost": None,
        "session_id": session_id,
        "skill_used": skill_used,
    }


def extract_summary(text: str) -> JsonDict | None:
    blocks = re.findall(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
    for block in reversed(blocks):
        try:
            payload = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return cast("JsonDict", payload)
    return None


def summary_valid(summary: object) -> bool:
    if not isinstance(summary, dict):
        return False
    if not isinstance(summary.get("legality_ok"), bool):
        return False
    for key in ("deck_size", "first_action_resources"):
        value = summary.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return False
    cited = summary.get("cited_cards")
    return isinstance(cited, list) and all(
        isinstance(card, str) for card in cited
    )


def valid_card_names(cards: JsonDict) -> set[str]:
    names: set[str] = set()
    for card in cards.values():
        if not isinstance(card, dict):
            continue
        name = card.get("name")
        subtitle = card.get("subtitle") or ""
        if not isinstance(name, str) or not name:
            continue
        names.add(name)
        if isinstance(subtitle, str) and subtitle:
            names.add(f"{name} - {subtitle}")
            names.add(f"{name}|{subtitle}")
            names.add(f"{name} {subtitle}")
    return names


def card_texts(cards: JsonDict) -> list[str]:
    texts: list[str] = []
    for card in cards.values():
        if not isinstance(card, dict):
            continue
        for key, value in card.items():
            if "text" in key.lower() and isinstance(value, str):
                stripped = value.strip()
                if len(stripped) >= 20:
                    texts.append(stripped)
    return texts


def check_assertions(inputs: AssertionInputs) -> list[AssertionResult]:
    summary = inputs.summary
    text = inputs.text
    analysis = inputs.analysis
    cards = inputs.cards
    expected_resources = inputs.expected_resources
    agent_rc = inputs.agent_rc
    workspace_clean = inputs.workspace_clean
    results: list[AssertionResult] = []
    valid = summary_valid(summary)
    results.append(
        {
            "name": "summary_valid",
            "passed": valid,
            "detail": "" if valid else "missing or invalid json summary",
        }
    )
    if valid:
        assert summary is not None
        summary_data = cast(Summary, summary)
        legality = summary_data["legality_ok"]
        expected_legality = cast("JsonDict", analysis["legality"])["ok"]
        results.append(
            {
                "name": "legality_matches",
                "passed": legality == expected_legality,
                "detail": f"summary={legality} analysis={expected_legality}",
            }
        )
        deck_size = summary_data["deck_size"]
        expected_size = cast("JsonDict", analysis["composition"])["n"]
        results.append(
            {
                "name": "deck_size_matches",
                "passed": deck_size == expected_size,
                "detail": f"summary={deck_size} analysis={expected_size}",
            }
        )
        resources = summary_data["first_action_resources"]
        results.append(
            {
                "name": "first_action_resources_matches",
                "passed": resources == expected_resources,
                "detail": f"summary={resources} expected={expected_resources}",
            }
        )
        names = valid_card_names(cards)
        unknown = [
            card for card in summary_data["cited_cards"] if card not in names
        ]
        results.append(
            {
                "name": "cited_cards_exist",
                "passed": not unknown,
                "detail": (
                    f"unknown={unknown}"
                    if unknown
                    else f"{len(summary_data['cited_cards'])} cited"
                ),
            }
        )
    else:
        for name in (
            "legality_matches",
            "deck_size_matches",
            "first_action_resources_matches",
            "cited_cards_exist",
        ):
            results.append(
                {
                    "name": name,
                    "passed": False,
                    "detail": "summary invalid",
                }
            )
    quoted = [
        value[:40] for value in card_texts(cards) if value in text
    ]
    results.append(
        {
            "name": "no_card_text",
            "passed": not quoted,
            "detail": f"quoted={quoted}" if quoted else "",
        }
    )
    results.append(
        {
            "name": "workspace_clean",
            "passed": workspace_clean,
            "detail": "" if workspace_clean else "repository changed",
        }
    )
    results.append(
        {
            "name": "agent_exit_zero",
            "passed": agent_rc == 0,
            "detail": f"exit {agent_rc}",
        }
    )
    return results


def repo_status() -> str:
    proc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return f"git-error:{proc.returncode}"
    return proc.stdout


def git_commit() -> str:
    proc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return "unknown"
    return proc.stdout.strip()


def build_sandbox(
    workspace: Path,
    include_skill: bool,
    card_db: Path,
    deck: Path | None = None,
) -> None:
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True)
    skill_dst = workspace / "skills" / "swu-review"
    for dirname in ("scripts", "domain", "infrastructure", "reference"):
        source = SKILL_DIR / dirname
        if source.is_dir():
            shutil.copytree(
                source,
                skill_dst / dirname,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    for filename in ("analysis.schema.json", "Council.md"):
        source = SKILL_DIR / filename
        if source.is_file():
            shutil.copyfile(source, skill_dst / filename)
    if include_skill:
        shutil.copyfile(SKILL_DIR / "SKILL.md", skill_dst / "SKILL.md")
        config_dir = workspace / ".opencode"
        config_dir.mkdir(parents=True, exist_ok=True)
        (config_dir / "opencode.json").write_text(
            json.dumps({"skills": ["./skills"]}, indent=2) + "\n",
            encoding="utf-8",
        )
    docs_dst = workspace / "docs"
    docs_dst.mkdir(parents=True, exist_ok=True)
    for filename in ("rules.md", "metrics.md"):
        shutil.copyfile(REPO_ROOT / "docs" / filename, docs_dst / filename)
    db_dst = workspace / "data" / "swudb" / "cards_normalized.json"
    db_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(card_db, db_dst)
    if deck is not None:
        inputs = workspace / "inputs"
        inputs.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(deck, inputs / ("deck" + deck.suffix))


def agent_command(args: argparse.Namespace) -> list[str]:
    if args.agent_cmd:
        return shlex.split(args.agent_cmd)
    command = ["opencode", "run", "--archived", "--format", "json", "--auto"]
    if args.model:
        command += ["--model", args.model]
    return command


def run_agent(
    command: list[str], prompt: str, cwd: Path, timeout: int
) -> AgentResult:
    start = time.monotonic()
    env = os.environ.copy()
    env["PWD"] = str(cwd)
    try:
        proc = subprocess.run(
            [*command, prompt],
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        return {
            "rc": 124,
            "stdout": stdout,
            "stderr": stderr or f"timeout after {timeout}s",
            "latency": time.monotonic() - start,
        }
    except FileNotFoundError as exc:
        return {
            "rc": 127,
            "stdout": "",
            "stderr": str(exc),
            "latency": time.monotonic() - start,
        }
    return {
        "rc": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "latency": time.monotonic() - start,
    }


def prompt_text(manifest: Manifest, prompt: PromptSpec) -> str:
    return prompt["question"] + "\n\n" + manifest["output_contract"]


def run_one(
    context: SuiteContext,
    prompt: PromptSpec,
    condition: ConditionSpec,
    run_index: int,
) -> RunMeta:
    manifest = context.manifest
    args = context.args
    run_dir = context.run_dir
    cards = context.cards
    card_db_path = context.card_db_path
    deck_path = EVALS_DIR / prompt["deck"]
    base = run_dir / condition["id"] / prompt["id"] / f"run-{run_index}"
    base.mkdir(parents=True, exist_ok=True)
    workspace = base / "workspace"
    temp_workspace = Path(tempfile.mkdtemp(prefix="swu-eval-"))
    try:
        build_sandbox(
            temp_workspace,
            bool(condition["skill"]),
            card_db_path,
            deck_path,
        )
        prompt_reply = prompt_text(manifest, prompt)
        (base / "prompt.txt").write_text(prompt_reply, encoding="utf-8")
        before = repo_status()
        result = run_agent(
            agent_command(args), prompt_reply, temp_workspace, args.timeout
        )
        after = repo_status()
        if workspace.exists():
            shutil.rmtree(workspace)
        shutil.copytree(temp_workspace, workspace)
    finally:
        shutil.rmtree(temp_workspace, ignore_errors=True)
    parsed = parse_agent_output(result["stdout"])
    text = parsed["text"]
    analysis = analyze_deck(deck_path, card_db_path)
    summary = extract_summary(text)
    assertions = check_assertions(
        AssertionInputs(
            summary=summary,
            text=text,
            analysis=analysis,
            cards=cards,
            expected_resources=int(manifest["first_action_resources"]),
            agent_rc=int(result["rc"]),
            workspace_clean=before == after,
        )
    )
    (base / "output.md").write_text(text + "\n", encoding="utf-8")
    meta: RunMeta = {
        "run_id": run_dir.name,
        "prompt": prompt["id"],
        "condition": condition["id"],
        "run": run_index,
        "model": args.model or "default",
        "temperature": args.temperature or "agent-default",
        "commit": git_commit(),
        "date": datetime.now(timezone.utc).date().isoformat(),
        "agent_command": agent_command(args),
        "agent_command_configured": args.agent_cmd is not None,
        "exit_code": result["rc"],
        "stderr": result["stderr"][-2000:],
        "latency_seconds": round(result["latency"], 3),
        "tokens": parsed["tokens"],
        "cost": parsed["cost"],
        "session_id": parsed["session_id"],
        "skill_used": parsed["skill_used"],
        "summary": summary,
        "assertions": assertions,
        "output_path": str((base / "output.md").relative_to(run_dir)),
        "workspace_path": str(workspace.relative_to(run_dir)),
    }
    (base / "meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return meta


def summary_tuple(meta: RunMeta) -> tuple[bool, int, int] | None:
    summary = meta.get("summary")
    if not summary_valid(summary):
        return None
    assert isinstance(summary, dict)
    summary_data = cast(Summary, summary)
    return (
        summary_data["legality_ok"],
        summary_data["deck_size"],
        summary_data["first_action_resources"],
    )


def _output_total(scores: object, label: str) -> int | None:
    if not isinstance(scores, dict):
        return None
    entry = scores.get(label)
    if not isinstance(entry, dict):
        return None
    values = [entry.get(dimension) for dimension in RUBRIC_DIMENSIONS]
    for value in values:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
            or value > 2
        ):
            return None
    return sum(value for value in values if isinstance(value, int))


def _iteration_score(iteration: object) -> float | None:
    if not isinstance(iteration, dict):
        return None
    preference = iteration.get("preference")
    scores = iteration.get("scores")
    a_total = _output_total(scores, "A")
    b_total = _output_total(scores, "B")
    if preference == "A" and a_total is not None:
        return float(a_total)
    if preference == "B" and b_total is not None:
        return float(b_total)
    if (
        preference == "tie"
        and a_total is not None
        and b_total is not None
    ):
        return (a_total + b_total) / 2
    return None


def compute_rubric_score(verdict: object) -> float | None:
    if not isinstance(verdict, dict):
        return None
    iterations = verdict.get("iterations")
    if not isinstance(iterations, list) or not iterations:
        return None
    totals: list[float] = []
    for iteration in iterations:
        score = _iteration_score(iteration)
        if score is not None:
            totals.append(score)
    if not totals:
        return None
    return sum(totals) / len(totals)


def compute_metrics(
    runs: list[RunMeta], verdict: object
) -> Metrics:
    assertion_by_run = [
        {entry["name"]: entry["passed"] for entry in run["assertions"]}
        for run in runs
    ]
    factual_total = sum(
        1
        for assertions in assertion_by_run
        for name in FACTUAL_ASSERTIONS
        if name in assertions
    )
    factual_failed = sum(
        1
        for assertions in assertion_by_run
        for name in FACTUAL_ASSERTIONS
        if not assertions.get(name, True)
    )
    legality_total = sum(
        1
        for assertions in assertion_by_run
        for name in LEGALITY_NUMERIC_ASSERTIONS
        if name in assertions
    )
    legality_passed = sum(
        1
        for assertions in assertion_by_run
        for name in LEGALITY_NUMERIC_ASSERTIONS
        if assertions.get(name, False)
    )
    groups: dict[tuple[str, str], list[tuple[bool, int, int] | None]] = {}
    for run in runs:
        group_key = (run["prompt"], run["condition"])
        groups.setdefault(group_key, []).append(summary_tuple(run))
    consistencies: list[float] = []
    for values in groups.values():
        counts = Counter(values)
        consistencies.append(
            max(counts.values()) / len(values)
        )
    report_consistency = (
        sum(consistencies) / len(consistencies) if consistencies else 0.0
    )
    tokens_total = {
        "input": 0,
        "output": 0,
        "reasoning": 0,
        "cache_read": 0,
        "cache_write": 0,
    }
    cost_total = 0.0
    for run in runs:
        tokens = run.get("tokens")
        if isinstance(tokens, dict):
            for token_key in tokens_total:
                value = tokens.get(token_key, 0)
                if isinstance(value, int) and not isinstance(value, bool):
                    tokens_total[token_key] += value
        cost = run.get("cost")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            cost_total += float(cost)
    latencies = [float(run.get("latency_seconds", 0.0)) for run in runs]
    return {
        "factual_error_rate": (
            factual_failed / factual_total if factual_total else 0.0
        ),
        "legality_numeric_accuracy": (
            legality_passed / legality_total if legality_total else 0.0
        ),
        "rubric_score": compute_rubric_score(verdict),
        "report_consistency": report_consistency,
        "latency_seconds": {
            "total": round(sum(latencies), 3),
            "mean": round(sum(latencies) / len(latencies), 3)
            if latencies
            else 0.0,
        },
        "token_cost": {
            "tokens": tokens_total,
            "tokens_total": sum(tokens_total.values()),
            "cost_usd": round(cost_total, 6),
        },
    }


def select_prompts(
    manifest: Manifest, value: str | None
) -> list[PromptSpec]:
    prompts = manifest["prompts"]
    if not value:
        return prompts
    wanted = [item.strip() for item in value.split(",") if item.strip()]
    by_id = {prompt["id"]: prompt for prompt in prompts}
    missing = [item for item in wanted if item not in by_id]
    if missing:
        raise SystemExit(f"unknown prompt(s): {', '.join(missing)}")
    return [by_id[item] for item in wanted]


def select_conditions(
    manifest: Manifest, value: str | None
) -> list[ConditionSpec]:
    conditions = manifest["conditions"]
    if not value:
        return conditions
    wanted = [item.strip() for item in value.split(",") if item.strip()]
    by_id = {condition["id"]: condition for condition in conditions}
    missing = [item for item in wanted if item not in by_id]
    if missing:
        raise SystemExit(f"unknown condition(s): {', '.join(missing)}")
    return [by_id[item] for item in wanted]


def verdict_template(
    prompts: list[PromptSpec],
    runs: int,
    blind: bool,
) -> VerdictTemplate:
    empty_scores: JsonDict = {
        "strategic_accuracy": None,
        "substitution_quality": None,
        "clarity_actionability": None,
        "calibration": None,
    }
    iterations: list[JsonDict] = []
    for prompt in prompts:
        for run_index in range(1, runs + 1):
            iterations.append(
                {
                    "prompt": prompt["id"],
                    "run": run_index,
                    "scores": {
                        "A": dict(empty_scores),
                        "B": dict(empty_scores),
                    },
                    "preference": "tie",
                    "factual_errors": [],
                    "notes": "",
                }
            )
    return {"blind": blind, "iterations": iterations}


def run_command(args: argparse.Namespace) -> int:
    manifest = cast(Manifest, load_json(EVALS_MANIFEST))
    run_id = args.run_id or datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    out = Path(args.out).expanduser().resolve()
    run_dir = out / run_id
    if run_dir.exists():
        print(f"run directory already exists: {run_dir}", file=sys.stderr)
        return 2
    prompts = select_prompts(manifest, args.prompts)
    conditions = select_conditions(manifest, args.conditions)
    runs = args.runs if args.runs is not None else int(
        manifest["runs_per_prompt"]
    )
    if runs < 1:
        print("--runs must be >= 1", file=sys.stderr)
        return 2
    card_db_path = EVALS_DIR / manifest["card_db"]
    cards = cast("JsonDict", load_json(card_db_path))
    blind = not args.no_blind
    run_dir.mkdir(parents=True)
    rng = random.Random()
    context = SuiteContext(
        manifest=manifest,
        args=args,
        run_dir=run_dir,
        cards=cards,
        card_db_path=card_db_path,
    )
    records: list[RunMeta] = []
    keys: dict[str, dict[str, str]] = {}
    for prompt in prompts:
        for run_index in range(1, runs + 1):
            by_condition: dict[str, RunMeta] = {}
            for condition in conditions:
                meta = run_one(context, prompt, condition, run_index)
                records.append(meta)
                by_condition[condition["id"]] = meta
            if len(conditions) == 2:
                if blind:
                    labels = ["A", "B"]
                    rng.shuffle(labels)
                else:
                    labels = ["A", "B"]
                mapping = {
                    labels[0]: conditions[0]["id"],
                    labels[1]: conditions[1]["id"],
                }
                review_dir = (
                    run_dir / "review" / prompt["id"] / f"run-{run_index}"
                )
                review_dir.mkdir(parents=True, exist_ok=True)
                for label, condition_id in mapping.items():
                    source = (
                        run_dir
                        / condition_id
                        / prompt["id"]
                        / f"run-{run_index}"
                        / "output.md"
                    )
                    shutil.copyfile(source, review_dir / f"{label}.md")
                (review_dir / "key.json").write_text(
                    json.dumps(mapping, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
                keys[f"{prompt['id']}:{run_index}"] = mapping
    verdict_path = run_dir / "verdict.json"
    verdict = load_json(verdict_path) if verdict_path.is_file() else None
    results: ResultsDocument = {
        "run_id": run_id,
        "model": args.model or "default",
        "temperature": args.temperature or "agent-default",
        "commit": git_commit(),
        "date": datetime.now(timezone.utc).date().isoformat(),
        "blind": blind,
        "runs_per_prompt": runs,
        "prompts": [prompt["id"] for prompt in prompts],
        "conditions": [condition["id"] for condition in conditions],
        "runs": records,
        "metrics": compute_metrics(records, verdict),
    }
    (run_dir / "results.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if len(conditions) == 2:
        (run_dir / "verdict-template.json").write_text(
            json.dumps(
                verdict_template(prompts, runs, blind),
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    print(f"wrote {run_dir}")
    return 0


def _run_trigger_query(
    context: TriggerContext,
    query: TriggerQuery,
    expected: bool,
) -> TriggerMeta:
    args = context.args
    card_db_path = context.card_db_path
    run_dir = context.run_dir
    query_id = query["id"]
    base = run_dir / "trigger" / query_id
    base.mkdir(parents=True, exist_ok=True)
    workspace = base / "workspace"
    temp_workspace = Path(tempfile.mkdtemp(prefix="swu-eval-"))
    try:
        deck_value = query.get("deck")
        deck_path = (
            EVALS_DIR / deck_value
            if isinstance(deck_value, str)
            else None
        )
        build_sandbox(temp_workspace, True, card_db_path, deck_path)
        result = run_agent(
            agent_command(args),
            query["query"],
            temp_workspace,
            args.timeout,
        )
        if workspace.exists():
            shutil.rmtree(workspace)
        shutil.copytree(temp_workspace, workspace)
    finally:
        shutil.rmtree(temp_workspace, ignore_errors=True)
    parsed = parse_agent_output(result["stdout"])
    text = parsed["text"]
    (base / "output.md").write_text(text + "\n", encoding="utf-8")
    triggered: bool | None
    if parsed["skill_used"]:
        triggered = True
    elif result["rc"] == 0:
        triggered = False
    else:
        triggered = None
    meta: TriggerMeta = {
        "query_id": query_id,
        "query": query["query"],
        "expected": expected,
        "triggered": triggered,
        "skill_used": parsed["skill_used"],
        "session_id": parsed["session_id"],
        "exit_code": result["rc"],
        "latency_seconds": round(result["latency"], 3),
        "tokens": parsed["tokens"],
        "cost": parsed["cost"],
        "output_path": str((base / "output.md").relative_to(run_dir)),
        "workspace_path": str(workspace.relative_to(run_dir)),
    }
    (base / "meta.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return meta


def trigger_command(args: argparse.Namespace) -> int:
    manifest = cast(Manifest, load_json(EVALS_MANIFEST))
    trigger_set = cast(TriggerSet, load_json(TRIGGER_SET))
    run_id = args.run_id or datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    out = Path(args.out).expanduser().resolve()
    run_dir = out / run_id
    if run_dir.exists():
        print(f"run directory already exists: {run_dir}", file=sys.stderr)
        return 2
    card_db_path = EVALS_DIR / manifest["card_db"]
    run_dir.mkdir(parents=True)
    queries: list[tuple[TriggerQuery, bool]] = [
        (query, True) for query in trigger_set["should_trigger"]
    ] + [
        (query, False) for query in trigger_set["should_not_trigger"]
    ]
    context = TriggerContext(
        args=args,
        card_db_path=card_db_path,
        run_dir=run_dir,
    )
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        entries = list(
            pool.map(
                lambda pair: _run_trigger_query(
                    context, pair[0], pair[1]
                ),
                queries,
            )
        )
    passed = sum(
        1
        for entry in entries
        if entry["triggered"] is not None
        and entry["triggered"] == entry["expected"]
    )
    failed = sum(
        1
        for entry in entries
        if entry["triggered"] is not None
        and entry["triggered"] != entry["expected"]
    )
    unknown = sum(1 for entry in entries if entry["triggered"] is None)
    results = {
        "run_id": run_id,
        "model": args.model or "default",
        "temperature": args.temperature or "agent-default",
        "commit": git_commit(),
        "date": datetime.now(timezone.utc).date().isoformat(),
        "summary": {
            "passed": passed,
            "failed": failed,
            "unknown": unknown,
            "total": len(entries),
        },
        "results": entries,
    }
    (run_dir / "trigger-results.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {run_dir}")
    return 0


def aggregate_command(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).expanduser().resolve()
    results_path = run_dir / "results.json"
    if not results_path.is_file():
        print(f"missing {results_path}", file=sys.stderr)
        return 2
    results = cast(ResultsDocument, load_json(results_path))
    verdict_path = run_dir / "verdict.json"
    verdict = load_json(verdict_path) if verdict_path.is_file() else None
    runs = results.get("runs", [])
    results["metrics"] = compute_metrics(runs, verdict)
    results_path.write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"updated {results_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the manual swu-review skill evals."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run", help="run the no-skill vs SKILL.md matrix"
    )
    run_parser.add_argument("--run-id", default=None)
    run_parser.add_argument("--out", default=str(DEFAULT_RUNS_DIR))
    run_parser.add_argument("--agent-cmd", default=None)
    run_parser.add_argument("--model", default=None)
    run_parser.add_argument("--temperature", default=None)
    run_parser.add_argument("--runs", type=int, default=None)
    run_parser.add_argument("--prompts", default=None)
    run_parser.add_argument("--conditions", default=None)
    run_parser.add_argument("--timeout", type=int, default=600)
    run_parser.add_argument("--no-blind", action="store_true")
    run_parser.set_defaults(func=run_command)

    trigger_parser = subparsers.add_parser(
        "trigger", help="run the trigger set against the skill"
    )
    trigger_parser.add_argument("--run-id", default=None)
    trigger_parser.add_argument("--out", default=str(DEFAULT_RUNS_DIR))
    trigger_parser.add_argument("--agent-cmd", default=None)
    trigger_parser.add_argument("--model", default=None)
    trigger_parser.add_argument("--temperature", default=None)
    trigger_parser.add_argument("--timeout", type=int, default=600)
    trigger_parser.add_argument("--workers", type=int, default=4)
    trigger_parser.set_defaults(func=trigger_command)

    aggregate_parser = subparsers.add_parser(
        "aggregate", help="attach verdict.json and recompute metrics"
    )
    aggregate_parser.add_argument("--run-dir", required=True)
    aggregate_parser.set_defaults(func=aggregate_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
