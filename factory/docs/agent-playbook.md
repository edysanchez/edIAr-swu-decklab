# Agent playbook

The operating contract for an agent working in this repository's software
factory. The [101 guide](software-factories-101.md) explains the process and the
reasons; this page is the checklist. The per-item brief is
[templates/agent-task.md](templates/agent-task.md).

The factory does not invoke agents or call an LLM. It creates the worktree, runs
the checks and assembles the packet. The agent implements and verifies; humans
approve design, freeze oracle values and merge.

## Role

An agent may:

- read the backlog, the rules and the item's evidence;
- implement the item inside its own worktree;
- add tests and run the check bundle and the oracle;
- prepare the packet and a draft PR.

An agent must not:

- merge, approve or dismiss a review of its own PR/packet, or mark an item
  `done`;
- edit the resolved backlog (`factory/backlog.json` or `FACTORY_BACKLOG`) by
  hand or move an item's status by hand; use `new` and `review` for the
  agent-side transitions;
- freeze oracle values, edit `expected`, or change `frozen_by`;
- lower the risk tier or widen the scope without a human decision;
- use `python3 factory/factory.py new <id> --force` to exceed the configured
  WIP limit;
- use `--allow-unfrozen` to turn a T3 shadow pass into a green packet;
- rewrite another item's worktree, branch or packet;
- waive a `SKIP` with `--allow-skip`, or turn required checks or the oracle off
  with `--no-check`/`--no-oracle`;
- treat a green check as domain approval.

## Review independence

A review counts only when it is produced by a human or a separate review-only
agent that explicitly evaluates the packet. The implementing agent's self-review
does not count, and the `factory review` status transition is not a review cycle.
Do not approve or dismiss your own PR, and do not count your own packet check as
independent review. The metric definitions are in the 101 guide, §8.

## Before starting

From the control worktree, update the checkout first:

```bash
cd <control>
git pull --ff-only
export FACTORY_CONTROL="$PWD"
```

Do not point `FACTORY_CONTROL` at an item worktree; that bypasses the control
check.

Then read, in this order:

1. the item in the resolved backlog (`factory/backlog.json` or
   `FACTORY_BACKLOG`): scope, acceptance, risk and oracle;
2. this playbook and [templates/agent-task.md](templates/agent-task.md);
3. the relevant sections of [software-factories-101.md](software-factories-101.md),
   especially §4.10 for gates and exit codes and §8 for review metrics;
4. [AGENTS.md](../../AGENTS.md), the product rules in
   [docs/rules.md](../../docs/rules.md), and any template the item names.

Then inspect the queue:

```bash
python3 factory/factory.py list
python3 factory/factory.py show <id>
```

Stop before creating a worktree if:

- the item is missing, `done`, or not `ready`;
- WIP is already at the limit;
- the scope, acceptance or tier is unclear or contradictory;
- the item is T3 without at least one declared/frozen oracle case;
- the work would need a second item's files.

## Start

```bash
python3 factory/factory.py new <id> --base origin/main
```

The command creates branch `factory/<id>` and the item worktree, links `data/`
when present and marks the item `doing`. Work only there. If the branch is not
`factory/<id>`, the packet will refuse to go green.

A WIP exception (`--force`) is a human decision, not a normal start. Do not use
it without explicit approval.

For a bug or a regression, write the failing test first and use `prove-red` when
the item asks for it:

```bash
python3 factory/factory.py prove-red <id> --test <path> --base origin/main
```

`prove-red` exits `0` when the test fails on the base (good), `1` when it passes
on the base (not a regression) and `3` on an ERROR such as a missing worktree or
test. Inspect the failure: an import or fixture error is not a proof.

## Work

- One item, one question, one PR. Do not mix factory, integration and product
  changes, and do not fix unrelated defects in the same branch.
- Keep the diff inside the item's scope. If the scope must change, stop and ask
  for a backlog update; do not edit the backlog yourself.
- Add or update tests with the behaviour. A test that cannot fail is not
  evidence.
- Never write expected oracle values. The oracle is frozen by a human before
  implementation; if a value looks wrong, stop and report it.
- Do not modify or commit card data, and do not add fixtures with real card
  data. Reading the local `data/` cache is allowed; synthetic data only in a
  PR.

## Verify

Run from the control worktree against the item worktree:

```bash
python3 factory/factory.py check --worktree <item-worktree>
python3 factory/factory.py oracle --worktree <item-worktree>   # if declared cases or T3
python3 factory/factory.py review <id>
python3 factory/factory.py packet <id> --worktree <item-worktree> --out <path>
```

`check`, `oracle` and `packet` use `0` PASS, `1` FAIL, `2` NOT RUN,
`3` ERROR. Plain `review` is a status transition and returns `0`/`3`;
`review --packet` returns the packet gate. `SKIP` means NOT RUN; install the
missing tool or data instead of waiving it. A waiver is a human decision and
must be recorded in the PR or handoff; the packet has no waiver field.

The packet is the evidence for review. Generate it with `--out` to a private
path, check it for secrets, private URLs and personal data, and attach it only
if the PR is allowed to be public.

## Per-tier checklist

| Tier | Agent does | Human gate | Evidence |
|---|---|---|---|
| T0/T1 docs, tests, tooling | the item's acceptance test (docs link check only for docs-only), `check`, oracle if declared, `review`, packet | quick review; merge | check table, oracle if declared, packet |
| T2 engine behaviour | short design, differential tests, `check` plus oracle if declared, `review`, packet | design review **before** implementation; merge after | design note, check table, oracle |
| T3 rules, legality, data | implement against a **frozen** oracle, run the whole cases file, targeted live-data run if `data_touch: true`, `review`, packet | freeze/domain sign-off **before** implementation; merge | oracle PASS (whole cases file), `frozen_by` not `proposed...`, live-data result if `data_touch`, packet |
| T4 scope, architecture | stop at design; do not implement | human-led design; merge | design note, decision |

An agent may propose a tier, never lower one. If the tier is ambiguous, use the
highest applicable tier and ask.

`check` does not run the live-data Poggle job. A `data_touch: true` item needs
the targeted live run described in [templates/pr.md](templates/pr.md).

## Stop and ask

Stop before the next step and report when:

- the scope, acceptance or tier needs to change;
- an oracle expected value looks wrong or is not frozen;
- a rules, legality, schema or data-semantics decision is involved;
- a WIP exception (`--force`) or a shadow oracle waiver (`--allow-unfrozen`) is
  requested;
- a `data_touch: true` item cannot run its targeted live-data case; stop instead
  of reporting an unrun case as a waiver;
- the same failure survives two fix attempts, or two review cycles surface the
  same finding;
- a secret, token, personal data or private URL appears in the diff or output;
- a gate is red or `SKIP` for an environmental reason you cannot fix.

**Hard stop: never merge.** Manual backlog edits, `--force`, `--allow-unfrozen`,
design, oracle freeze, domain sign-off and merge are human decisions. `new` and
`review` are the agent-side queue transitions; a human runs `done` after the
merge.

## Report

Use this shape for the handoff; the packet can supply most of it.

- item, branch, HEAD and base;
- what changed and why, mapped to the acceptance items;
- red test / `prove-red` result;
- `check` table and exit code;
- oracle result, or why no oracle ran;
- targeted live-data result for a `data_touch` item, or the blocker that stopped
  the item;
- packet path and PR URL;
- risks, limitations, waivers and open questions;
- review independence: who reviewed, or review pending;
- the exact point where you stopped.

## Command reference

```bash
python3 factory/factory.py list
python3 factory/factory.py show <id>
python3 factory/factory.py new <id> --base origin/main
python3 factory/factory.py status --worktree <item-worktree>
python3 factory/factory.py prove-red <id> --test <path> --base origin/main
python3 factory/factory.py check --worktree <item-worktree>
python3 factory/factory.py oracle --worktree <item-worktree>
python3 factory/factory.py review <id> [--packet]
python3 factory/factory.py packet <id> --worktree <item-worktree> --out <path>
# human merges, then a human runs:
python3 factory/factory.py done <id>
```
