# Agent task — <ID>

> Fill this brief from the backlog item before starting. It is the agent's
> context; the item in `factory/backlog.json` remains the contract. See the
> [agent playbook](../agent-playbook.md).

## Item

- ID:
- Title:
- Risk tier:
- Priority:
- Milestone:
- Data touch:
- Backlog: `factory/backlog.json`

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

- [ ] Item `<ID>` in `factory/backlog.json`
- [ ] [Agent playbook](../agent-playbook.md)
- [ ] [Software Factories 101](../software-factories-101.md) §4 and §6
- [ ] [AGENTS.md](../../../AGENTS.md)
- [ ] ...

## Acceptance

- [ ] ...
- [ ] `factory check` PASS
- [ ] Oracle PASS (if the item declares cases or is T3)
- [ ] Packet generated and reviewed
- [ ] No new skips, no tracked card data

## Commands

```bash
export FACTORY_CONTROL=<control>
python3 factory/factory.py show <ID>
python3 factory/factory.py new <ID> --base origin/main
python3 factory/factory.py check --worktree <worktree>
python3 factory/factory.py oracle --worktree <worktree>
python3 factory/factory.py packet <ID> --worktree <worktree> --out <packet>
```

## Stop before

- merge;
- freezing or editing oracle values, `expected` or `frozen_by`;
- editing `factory/backlog.json` or lowering the tier;
- `factory done`;
- widening the scope or touching another item.

## Report

- Branch, HEAD and base:
- Diff summary:
- Red test / `prove-red`:
- Check table:
- Oracle:
- Packet:
- Risks, waivers and open questions:
- Stopped at:
