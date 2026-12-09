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

- merge, approve its own scope or mark an item `done`;
- edit `factory/backlog.json` or move an item's status by hand;
- freeze oracle values, edit `expected`, or change `frozen_by`;
- lower the risk tier or widen the scope without a human decision;
- rewrite another item's worktree, branch or packet;
- hide a `SKIP` or a red gate with `--allow-skip`, `--no-check` or
  `--no-oracle`;
- treat a green check as domain approval.

## Before starting

Read, in this order:

1. the item in `factory/backlog.json` (scope, acceptance, risk, oracle);
2. this playbook and [templates/agent-task.md](templates/agent-task.md);
3. the relevant sections of [software-factories-101.md](software-factories-101.md),
   especially §4.10 for gates and exit codes;
4. [AGENTS.md](../../AGENTS.md), the product rules in `docs/rules.md`, and any
   template the item names.

Then, from the control worktree:

```bash
git pull --ff-only
export FACTORY_CONTROL="$PWD"
python3 factory/factory.py list
python3 factory/factory.py show <id>
```

Stop before creating a worktree if:

- the item is missing, `done`, or not `ready`;
- WIP is already at the limit;
- the scope, acceptance or tier is unclear or contradictory;
- the item is T3 without frozen oracle cases;
- the work would need a second item's files.

## Start

```bash
python3 factory/factory.py new <id> --base origin/main
```

The command creates branch `factory/<id>` and the item worktree, links `data/`
when present and marks the item `doing`. Work only there. If the branch is not
`factory/<id>`, the packet will refuse to go green.

For a bug or a regression, write the failing test first and use `prove-red` when
the item asks for it:

```bash
python3 factory/factory.py prove-red <id> --test <path> --base origin/main
```

Inspect the failure: an import or fixture error is not a proof.

## Work

- One item, one question, one PR. Do not mix factory, integration and product
  changes, and do not fix unrelated defects in the same branch.
- Keep the diff inside the item's scope. If the scope must change, stop and ask
  for a backlog update; do not edit the backlog yourself.
- Add or update tests with the behaviour. A test that cannot fail is not
  evidence.
- Never write expected oracle values. The oracle is frozen by a human before
  implementation; if a value looks wrong, stop and report it.
- Do not touch card data or fixtures with real card data. Synthetic data only
  in a PR; live data stays in the optional job.

## Verify

Run from the control worktree against the item worktree:

```bash
python3 factory/factory.py check --worktree <item-worktree>
python3 factory/factory.py oracle --worktree <item-worktree>   # if declared or T3
python3 factory/factory.py packet <id> --worktree <item-worktree>
```

Exit codes: `0` PASS, `1` FAIL, `2` NOT RUN, `3` ERROR. `SKIP` means NOT RUN;
install the missing tool or data instead of waiving it. A waiver is a human
decision and must be written in the packet and the PR.

The packet is the evidence for review. Generate it with `--out` to a private
path, check it for secrets, private URLs and personal data, and attach it only
if the PR is allowed to be public.

## Per-tier checklist

| Tier | Agent does | Human gate | Evidence |
|---|---|---|---|
| T0/T1 docs, tests, tooling | acceptance test or docs link check, `check`, packet | quick review; merge | check table, packet |
| T2 engine behaviour | short design, differential tests, `check` plus oracle if declared, packet | council/design review; merge | design note, check table, oracle |
| T3 rules, legality, data | implement against a **frozen** oracle, `check` plus oracle, packet | domain sign-off (freeze) **before** implementation; merge | frozen cases, oracle 4/4, packet |
| T4 scope, architecture | stop at design; do not implement | human-led design; merge | design note, decision |

An agent may propose a tier, never lower one. If the tier is ambiguous, use the
highest applicable tier and ask.

## Stop and ask

Stop before the next step and report when:

- the scope, acceptance or tier needs to change;
- an oracle expected value looks wrong or is not frozen;
- a rules, legality, schema or data-semantics decision is involved;
- the same failure survives two fix attempts, or two review cycles surface the
  same finding;
- a secret, token, personal data or private URL appears in the diff or output;
- a gate is red or `SKIP` for an environmental reason you cannot fix.

**Hard stop: never merge.** Merge, oracle freeze, domain sign-off and backlog
changes are human decisions. `factory review` and a draft PR are the end of the
agent's work; `factory done` runs after a human merge.

## Report

Use this shape for the handoff; the packet can supply most of it.

- item, branch, HEAD and base;
- what changed and why, mapped to the acceptance items;
- red test / `prove-red` result;
- `check` table and exit code;
- oracle result, or why no oracle ran;
- packet path;
- risks, limitations, waivers and open questions;
- the exact point where you stopped.

## Command reference

```bash
python3 factory/factory.py list
python3 factory/factory.py show <id>
python3 factory/factory.py new <id> --base origin/main
python3 factory/factory.py check --worktree <item-worktree>
python3 factory/factory.py oracle --worktree <item-worktree>
python3 factory/factory.py packet <id> --worktree <item-worktree> --out <path>
python3 factory/factory.py review <id>
# human merges, then:
python3 factory/factory.py done <id>
```
