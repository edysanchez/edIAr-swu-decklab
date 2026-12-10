"""Review packet assembly."""

from __future__ import annotations

import argparse
from pathlib import Path

import backlog
import checks
import gitutil
import oracle_gate
from common import EXIT_ERROR, EXIT_FAIL, EXIT_NOT_RUN, GATE_LABELS, FactoryError


def cmd_packet(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    data = backlog.load_backlog()
    item = backlog.find_item(data, args.item)
    cwd = gitutil.packet_worktree(item, args.worktree)
    gitutil.require_worktree(cwd)
    branch = gitutil.git_output(["branch", "--show-current"], cwd) or "(detached)"
    expected_branch = f"factory/{item['id'].lower()}"
    foreign_worktree = branch != expected_branch
    check_rows = [] if args.no_check else checks.collect_checks(cwd)
    if args.no_check:
        gate_code = EXIT_NOT_RUN
        gate_line = "Gate: not run (no checks requested)"
    else:
        gate_code, _ = checks.gate_result(check_rows, allow_skip=args.allow_skip)

    oracle_required = item.get("risk") == "T3" or bool(item.get("oracle"))
    oracle = oracle_gate.oracle_status(
        cwd,
        item,
        requested=not args.no_check and not args.no_oracle,
        allow_unfrozen=args.allow_unfrozen,
    )
    if not args.no_check:
        if oracle["status"] == "error":
            gate_code = checks.strictest_gate(gate_code, EXIT_ERROR)
        elif oracle["status"] == "fail":
            gate_code = checks.strictest_gate(gate_code, EXIT_FAIL)
        elif oracle_required and oracle["status"] in {
            "not run",
            "not installed",
            "not requested",
        }:
            gate_code = checks.strictest_gate(gate_code, EXIT_NOT_RUN)

    if foreign_worktree:
        gate_code = checks.strictest_gate(gate_code, EXIT_NOT_RUN)

    if not args.no_check:
        passed, failed, skipped, errors = checks.gate_counts(check_rows)
        check_label = checks.gate_result(check_rows, allow_skip=args.allow_skip)[1]
        gate_line = (
            f"Gate: {passed} PASS, {failed} FAIL, {skipped} SKIP, "
            f"{errors} ERROR — checks {check_label}; "
            f"oracle {oracle['status']} (exit {gate_code})"
        )

    base_ref = args.base
    base_sha = gitutil.resolve_base(base_ref, cwd)
    head = gitutil.required_git_output(["rev-parse", "HEAD"], cwd, "HEAD")
    merge_base = gitutil.required_git_output(
        ["merge-base", base_ref, "HEAD"], cwd, "merge base"
    )
    commits = (
        gitutil.required_git_output(
            ["log", "--oneline", f"{base_ref}..HEAD"], cwd, "commits"
        )
        or "(no commits)"
    )
    committed = (
        gitutil.required_git_output(
            ["diff", "--stat", f"{base_ref}...HEAD"], cwd, "committed diff"
        )
        or "(no committed diff)"
    )
    status = gitutil.git_output(["status", "--short"], cwd, strip=False)
    if status is None:
        raise FactoryError(f"git status failed in {cwd}")
    uncommitted = (
        gitutil.required_git_output(
            ["diff", "--stat", "HEAD"], cwd, "uncommitted diff"
        )
        or "(no uncommitted diff)"
    )

    lines = [
        f"# Review packet — {item['id']}",
        "",
        f"- Backlog: `{backlog.backlog_path()}`",
        f"- Worktree: `{cwd}`",
        f"- Branch: `{branch}`"
        + (" — NOT THE ITEM WORKTREE" if foreign_worktree else ""),
        f"- Expected branch: `{expected_branch}`",
        f"- HEAD: `{head}`",
        f"- Base: `{base_ref}` @ `{base_sha[:12]}`",
        f"- Merge base: `{merge_base[:12]}`",
        "",
        backlog.render_item(item),
        "",
        "## Verification",
        "",
    ]
    if foreign_worktree:
        lines += [
            f"WARNING: NOT THE ITEM WORKTREE — expected branch `{expected_branch}`. "
            f"The packet is not valid item evidence; final gate: "
            f"{GATE_LABELS.get(gate_code, 'ERROR')} ({gate_code}).",
            "",
        ]
    if check_rows:
        lines += ["| Check | Status | Detail |", "|---|---|---|"]
        for check in check_rows:
            lines.append(f"| `{check['name']}` | {check['status']} | {check['detail']} |")
        failures = [check for check in check_rows if check["status"] == "FAIL"]
        for check in failures:
            lines += [
                "",
                f"<details><summary>{check['name']} output</summary>",
                "",
                *checks.fenced_block(check["output"][-4000:] or "(no output)"),
                "",
                "</details>",
            ]
    else:
        lines.append("Not run (`--no-check`).")
    lines += [
        "",
        gate_line,
        "Oracle: "
        f"{oracle['status']} — {' '.join(oracle['detail'].splitlines())}",
        "",
        "## Commits",
        "",
        *checks.fenced_block(commits),
        "",
        "## Committed diff",
        "",
        *checks.fenced_block(committed),
        "",
        "## Working tree",
        "",
        *checks.fenced_block(status or "(clean)"),
        "",
        "### Uncommitted diff",
        "",
        *checks.fenced_block(uncommitted),
        "",
        "## Human gates",
        "",
        "- [ ] The design and the scope were approved before implementation.",
        "- [ ] Expected values for rules/legality were frozen by a human.",
        "- [ ] `check` is green, or every skip is explained.",
        "- [ ] The council ran if this is a T2/T3/T4 item.",
        "- [ ] A human merges; there is no auto-merge.",
        "",
        "## Council triggers",
        "",
        "- Legality, rules, schema, cross-cutting or scope changes.",
        "- Any failure in the adversarial oracle.",
        "- Any new dependency, public output or data source.",
    ]
    body = "\n".join(lines)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body + "\n", encoding="utf-8")
        print(out)
    else:
        print(body)
    return gate_code
