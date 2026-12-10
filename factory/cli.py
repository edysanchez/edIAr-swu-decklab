"""Command-line parser and entrypoint for the factory."""

from __future__ import annotations

import argparse
import sys
from typing import NoReturn

import checks
import oracle_gate
import packet as packet_cmd
import worktree
from common import DEFAULT_WORKTREES, EXIT_ERROR, FactoryError


class FactoryArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = FactoryArgumentParser(description="Tiny software-factory CLI (spike)")
    sub = parser.add_subparsers(dest="command", required=True)

    list_cmd = sub.add_parser("list", help="list the tracked backlog")
    list_cmd.add_argument("--all", action="store_true", help="include non-ready items")
    list_cmd.set_defaults(func=worktree.cmd_list)

    show = sub.add_parser("show", help="show one backlog item")
    show.add_argument("item")
    show.set_defaults(func=worktree.cmd_show)

    new = sub.add_parser("new", help="create a worktree for a ready item")
    new.add_argument("item")
    new.add_argument("--base", default="origin/main", help="git revision to base on")
    new.add_argument(
        "--worktree-dir",
        default=str(DEFAULT_WORKTREES),
        help="parent directory for worktrees (default: %(default)s)",
    )
    new.add_argument("--fetch", action="store_true", help="run git fetch origin first")
    new.add_argument("--no-data-link", action="store_true", help="do not symlink data/")
    new.add_argument("--force", action="store_true", help="ignore the WIP limit")
    new.set_defaults(func=worktree.cmd_new)

    review = sub.add_parser("review", help="move a doing item to review")
    review.add_argument("item")
    review.add_argument(
        "--packet",
        action="store_true",
        help="generate the review packet after the transition",
    )
    review.set_defaults(func=worktree.cmd_review)

    done = sub.add_parser("done", help="close a reviewed item and record metrics")
    done.add_argument("item")
    done.add_argument("--worktree")
    done.set_defaults(func=worktree.cmd_done)

    prove = sub.add_parser(
        "prove-red", help="prove a test fails on the base revision"
    )
    prove.add_argument("item")
    prove.add_argument(
        "--test", required=True, help="test path relative to the item worktree"
    )
    prove.add_argument("--base", default="origin/main")
    prove.add_argument("--worktree")
    prove.set_defaults(func=worktree.cmd_prove_red)

    status = sub.add_parser("status", help="show worktree state")
    status.add_argument("--worktree")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=worktree.cmd_status)

    check = sub.add_parser("check", help="run the local verification bundle")
    check.add_argument("--worktree")
    check.add_argument("--json", action="store_true")
    check.add_argument("--show-output", action="store_true", help="print failing output")
    check.add_argument(
        "--allow-skip",
        action="store_true",
        help="exit 0 when the only non-pass results are SKIPs",
    )
    check.set_defaults(func=checks.cmd_check)

    oracle = sub.add_parser("oracle", help="run the adversarial legality oracle")
    oracle.add_argument("--worktree")
    oracle.add_argument("--json", action="store_true")
    oracle.set_defaults(func=oracle_gate.cmd_oracle)

    packet = sub.add_parser("packet", help="build a review packet")
    packet.add_argument("item")
    packet.add_argument("--worktree")
    packet.add_argument("--base", default="origin/main", help="base revision for evidence")
    packet.add_argument("--out", help="write the packet to a file")
    packet.add_argument("--no-check", action="store_true", help="skip verification")
    packet.add_argument("--no-oracle", action="store_true", help="skip the oracle")
    packet.add_argument(
        "--allow-skip",
        action="store_true",
        help="exit 0 when the only non-pass results are SKIPs",
    )
    packet.add_argument(
        "--allow-unfrozen",
        action="store_true",
        help="accept a T3 oracle whose frozen_by is still a proposal",
    )
    packet.set_defaults(func=packet_cmd.cmd_packet)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except FactoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 - the CLI reports, never hides
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
