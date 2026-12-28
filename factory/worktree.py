"""Queue and worktree commands."""

from __future__ import annotations

import argparse
import copy
import json
import shlex
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import backlog
import common
import gitutil
from common import EXIT_FAIL, EXIT_PASS, FactoryError
from factory_types import BacklogData


def cmd_list(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    data = backlog.load_backlog()
    print(f"Backlog: {backlog.backlog_path()}")
    print(backlog.render_list(data, show_all=args.all))
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    data = backlog.load_backlog()
    print(f"Backlog: {backlog.backlog_path()}")
    print(backlog.render_item(backlog.find_item(data, args.item)))
    return 0


def rollback_new(
    worktree: Path,
    branch: str,
    original: BacklogData,
    data_link_created: bool,
    worktree_created: bool,
    branch_created: bool,
) -> list[str]:
    errors: list[str] = []
    if worktree_created and worktree.exists():
        proc = gitutil.run(["git", "worktree", "remove", "--force", str(worktree)], cwd=common.ROOT)
        if proc.returncode != 0 and worktree.exists():
            shutil.rmtree(worktree, ignore_errors=True)
        if worktree.exists():
            errors.append(f"cannot remove worktree {worktree}")
    try:
        if branch_created and gitutil.branch_exists(branch):
            proc = gitutil.run(["git", "branch", "-D", branch], cwd=common.ROOT)
            if proc.returncode != 0:
                errors.append(f"cannot delete branch {branch}")
    except FactoryError as exc:
        errors.append(str(exc))
    if data_link_created:
        link = worktree / "data"
        if link.is_symlink():
            try:
                link.unlink()
            except OSError as exc:
                errors.append(f"cannot remove data link: {exc}")
    try:
        backlog.save_backlog(original)
    except Exception as exc:  # noqa: BLE001 - rollback reports, never hides
        errors.append(f"cannot restore backlog: {exc}")
    return errors


def cmd_new(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    backlog.ensure_backlog_writable()
    with backlog.backlog_lock():
        backlog.ensure_mutable_backlog()
        backlog.ensure_backlog_writable()
        return _cmd_new_locked(args)


def _cmd_new_locked(args: argparse.Namespace) -> int:
    data = backlog.load_backlog()
    item = backlog.find_item(data, args.item)
    if item.get("status") != "ready":
        raise FactoryError(f"{item['id']} is {item.get('status')!r}, not 'ready'")
    wip = backlog.wip_items(data)
    if len(wip) >= data.get("wip_limit", 1) and not args.force:
        raise FactoryError(
            f"WIP limit reached: {wip[0]['id']} is {wip[0].get('status')!r}. "
            "Finish it or pass --force."
        )

    base = args.base
    if args.fetch:
        proc = gitutil.run(["git", "fetch", "origin"], cwd=common.ROOT)
        if proc.returncode != 0:
            raise FactoryError(proc.stderr.strip() or "git fetch failed")

    base_sha = gitutil.resolve_base(base, common.ROOT)
    branch = f"factory/{item['id'].lower()}"
    worktree_root = (
        args.worktree_dir
        if args.worktree_dir is not None
        else str(common.DEFAULT_WORKTREES)
    )
    worktree = Path(worktree_root).expanduser().resolve() / item["id"].lower()
    if worktree.exists():
        raise FactoryError(f"worktree already exists: {worktree}")
    if gitutil.branch_exists(branch):
        raise FactoryError(f"branch already exists: {branch}")

    original = copy.deepcopy(data)
    data_link_created = False
    worktree_created = False
    branch_created = False
    try:
        proc = gitutil.run(
            ["git", "worktree", "add", "-b", branch, str(worktree), base_sha],
            cwd=common.ROOT,
        )
        if proc.returncode != 0:
            raise FactoryError(proc.stderr.strip() or "git worktree add failed")
        worktree_created = True
        branch_created = True

        data_source = common.ROOT / "data"
        data_link = worktree / "data"
        if not args.no_data_link and data_source.exists() and not data_link.exists():
            data_link.symlink_to(data_source, target_is_directory=True)
            data_link_created = True
            gitutil.ignore_data_link(worktree)

        item["status"] = "doing"
        backlog.save_backlog(data)
    except Exception as exc:  # noqa: BLE001 - rollback, then re-raise clearly
        errors = rollback_new(
            worktree,
            branch,
            original,
            data_link_created,
            worktree_created,
            branch_created,
        )
        message = f"new failed: {exc}"
        if errors:
            message += "\nrollback errors:\n" + "\n".join(f"- {error}" for error in errors)
            message += (
                "\nrecovery: git worktree remove --force "
                f"{shlex.quote(str(worktree))}; "
                f"git branch -D {shlex.quote(branch)}"
            )
        raise FactoryError(message) from exc

    print(f"Backlog:  {backlog.backlog_path()}")
    print(f"Worktree: {worktree}")
    print(f"Branch:   {branch}")
    print(f"Base:     {base}")
    print()
    python = shlex.quote(sys.executable)
    script = shlex.quote(str(common.ROOT / "factory" / "factory.py"))
    target = shlex.quote(str(worktree))
    base = shlex.quote(args.base)
    print("Next:")
    print(f"  cd {target}")
    print(f"  {python} {script} check --worktree {target}")
    print(f"  {python} {script} oracle --worktree {target}")
    print(
        f"  {python} {script} packet {item['id']} "
        f"--base {base} --worktree {target}"
    )
    print("  # add --allow-skip to check/packet when data/ is missing")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    with backlog.backlog_lock():
        data = backlog.load_backlog()
        item = backlog.find_item(data, args.item)
        if item.get("status") != "doing":
            raise FactoryError(
                f"{item['id']} is {item.get('status')!r}, not 'doing'"
            )
        item["status"] = "review"
        backlog.save_backlog(data)
    try:
        target = str(gitutil.packet_worktree(item, None))
    except FactoryError:
        target = "<item worktree>"
    print(f"{item['id']}: doing -> review")
    print(
        "Next: "
        f"{sys.executable} {common.ROOT / 'factory' / 'factory.py'} packet "
        f"{item['id']} --worktree {target}"
    )
    if getattr(args, "packet", False):
        import packet

        return packet.cmd_packet(
            argparse.Namespace(
                item=item["id"],
                worktree=None,
                base="origin/main",
                out=str(
                    Path(tempfile.gettempdir())
                    / f"{item['id']}-packet.md"
                ),
                no_check=False,
                no_oracle=False,
                allow_skip=False,
                allow_unfrozen=False,
            )
        )
    return 0


def cmd_done(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    with backlog.backlog_lock():
        data = backlog.load_backlog()
        item = backlog.find_item(data, args.item)
        if item.get("status") != "review":
            raise FactoryError(
                f"{item['id']} is {item.get('status')!r}, not 'review'"
            )
        branch = f"factory/{item['id'].lower()}"
        worktree = (
            Path(args.worktree).expanduser().resolve()
            if args.worktree
            else gitutil.worktree_for_branch(branch)
        )
        if worktree is not None and worktree.resolve() == common.ROOT.resolve():
            raise FactoryError("refusing to remove the control worktree")
        if worktree is not None and worktree.exists():
            proc = gitutil.run(
                ["git", "worktree", "remove", "--force", str(worktree)],
                cwd=common.ROOT,
            )
            if proc.returncode != 0 and worktree.exists():
                raise FactoryError(
                    proc.stderr.strip() or f"cannot remove worktree {worktree}"
                )
        if gitutil.branch_exists(branch):
            proc = gitutil.run(["git", "branch", "-D", branch], cwd=common.ROOT)
            if proc.returncode != 0:
                raise FactoryError(
                    proc.stderr.strip() or f"cannot delete branch {branch}"
                )
        item["status"] = "done"
        backlog.save_backlog(data)
        today = datetime.now(timezone.utc).date().isoformat()
        line = (
            f"{today} | {item['id']} | {item.get('risk', '?')} | "
            "? | ? | ? | ? | ? | ?"
        )
        metrics = backlog.metrics_path()
        metrics.parent.mkdir(parents=True, exist_ok=True)
        with metrics.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    print(f"{item['id']}: review -> done")
    print(f"Metrics: {line}")
    return 0


def cmd_prove_red(args: argparse.Namespace) -> int:
    gitutil.ensure_control()
    branch = f"factory/{args.item.lower()}"
    worktree = (
        Path(args.worktree).expanduser().resolve()
        if args.worktree
        else gitutil.worktree_for_branch(branch)
    )
    if worktree is None or not worktree.is_dir():
        raise FactoryError(f"no worktree for {args.item}; pass --worktree")
    test_path = Path(args.test)
    if test_path.is_absolute() or ".." in test_path.parts:
        raise FactoryError("--test must be a relative path inside the item worktree")
    source = worktree / test_path
    if not source.is_file():
        raise FactoryError(f"test not found: {source}")
    base_sha = gitutil.resolve_base(args.base, common.ROOT)
    tmp = Path(tempfile.mkdtemp(prefix="factory-red-"))
    temp_worktree = tmp / "worktree"
    try:
        proc = gitutil.run(
            ["git", "worktree", "add", "--detach", str(temp_worktree), base_sha],
            cwd=common.ROOT,
        )
        if proc.returncode != 0:
            raise FactoryError(
                proc.stderr.strip() or "cannot create the base worktree"
            )
        target = temp_worktree / test_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        data_source = common.ROOT / "data"
        if data_source.exists():
            (temp_worktree / "data").symlink_to(
                data_source, target_is_directory=True
            )
            gitutil.ignore_data_link(temp_worktree)
        result = gitutil.run([sys.executable, str(target)], cwd=temp_worktree)
        output = (result.stdout + "\n" + result.stderr).strip()
        if output:
            print(output)
        if result.returncode == 0:
            print(
                f"FAIL: {test_path} passes on base {base_sha[:12]}",
                file=sys.stderr,
            )
            return EXIT_FAIL
        print(f"RED on base {base_sha[:12]}: {test_path}")
        return EXIT_PASS
    finally:
        if temp_worktree.exists():
            proc = gitutil.run(
                ["git", "worktree", "remove", "--force", str(temp_worktree)],
                cwd=common.ROOT,
            )
            if proc.returncode != 0 and temp_worktree.exists():
                shutil.rmtree(temp_worktree, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_status(args: argparse.Namespace) -> int:
    cwd = gitutil.resolve_worktree(args.worktree)
    gitutil.require_worktree(cwd)
    branch = gitutil.git_output(["branch", "--show-current"], cwd) or "(detached)"
    head = gitutil.git_output(["rev-parse", "--short", "HEAD"], cwd) or "unknown"
    behind_raw = gitutil.git_output(["rev-list", "--count", "HEAD..origin/main"], cwd)
    behind: int | None = int(behind_raw) if behind_raw and behind_raw.isdigit() else None
    dirty = gitutil.git_output(["status", "--short"], cwd, strip=False)
    if dirty is None:
        raise FactoryError(f"git status failed in {cwd}")
    data = (cwd / "data").exists()
    payload = {
        "worktree": str(cwd),
        "branch": branch,
        "head": head,
        "behind_origin_main": behind,
        "dirty": bool(dirty),
        "data": data,
        "status": dirty.splitlines(),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    behind_text = f"{behind} commit(s)" if behind is not None else "unknown"
    print(f"Worktree:  {cwd}")
    print(f"Branch:    {branch} @ {head}")
    print(f"Behind:    {behind_text} behind origin/main")
    print(f"Data:      {'present' if data else 'missing'}")
    print(f"Dirty:     {'yes' if dirty else 'no'}")
    if dirty:
        print(dirty)
    return 0
