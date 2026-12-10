# Agent task — <ID>

> Copy this brief to a scratch path for the item; do not edit or commit the
> tracked template. The item in the resolved backlog remains the contract. See
> the [agent playbook](../agent-playbook.md).

## Item

- ID:
- Title:
- Risk tier:
- Priority:
- Milestone:
- Data touch:
- Oracle cases:
- Frozen by:
- Backlog: resolved backlog (`factory/backlog.json` or `FACTORY_BACKLOG`)
- Source, notes and blockers:

## Worktree

- Control worktree:
- Branch: `factory/<ID>`
- Worktree:
- Base: `origin/main`

## Goal

One paragraph. What must be true when this task is done.

## Scope

- ...

## Non-goals

- ...

## Read first

- [ ] Item `<ID>` in the resolved backlog
- [ ] [Agent playbook](../agent-playbook.md)
- [ ] [Software Factories 101](../software-factories-101.md) §4, §6 and §8
- [ ] [AGENTS.md](../../../AGENTS.md)
- [ ] ...

## Acceptance

- [ ] ...
- [ ] `python3 factory/factory.py check --worktree <worktree>` PASS
- [ ] Oracle PASS (whole cases file) if the item declares cases or is T3;
      `frozen_by` is not `proposed...`
- [ ] T3 has at least one declared/frozen oracle case; `oracle: []` is NOT RUN
- [ ] Targeted live-data run if `data_touch: true`
- [ ] Packet generated and reviewed by someone other than the implementer
- [ ] No new skips, no tracked or modified card data

## Commands

```bash
cd <control>
git pull --ff-only
export FACTORY_CONTROL="$PWD"
python3 factory/factory.py show <ID>
python3 factory/factory.py new <ID> --base origin/main
# regression only:
python3 factory/factory.py prove-red <ID> --test <path> --base origin/main
python3 factory/factory.py check --worktree <worktree>
python3 factory/factory.py oracle --worktree <worktree>   # if declared cases or T3
python3 factory/factory.py review <ID>
python3 factory/factory.py packet <ID> --worktree <worktree> --out <packet>
```

`prove-red` exits `0` when the test fails on the base (good), `1` when it passes
(not a regression) and `3` on an ERROR such as a missing worktree or test.

## Stop before

- merge;
- `python3 factory/factory.py new <ID> --force` or any WIP exception;
- `--allow-unfrozen` or any shadow oracle waiver;
- a T3 item with no declared/frozen oracle case; stop before running the
  whole-file oracle and treating a pass as T3 evidence;
- a `data_touch: true` item without its targeted live-data run; stop instead of
  reporting it as a waiver;
- freezing or editing oracle values, `expected` or `frozen_by`;
- editing the backlog by hand or lowering the tier;
- approving, dismissing or counting your own review as independent;
- the `done` transition;
- widening the scope or touching another item.

## Report

- Branch, HEAD and base:
- Diff summary:
- Red test / `prove-red`:
- Check table:
- Oracle:
- Live data:
- Packet:
- PR:
- Review independence:
- Risks, waivers and open questions:
- Stopped at:
