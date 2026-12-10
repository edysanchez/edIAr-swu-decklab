# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-10.
- Verified commit: `61121f9` (`main`).
- Last validation: main CI on `61121f9`; local `factory check` **8/8** on
  2026-12-10.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10), SWU integration (#12), P0-2 parity (#13), hardening (#14), docs contract (#15), closeout (#17), Dependabot (#18), metrics contract (#19), agent contract (#21), config seam (#22) |
| #19 `docs/factory-metrics` | merged | `review_rounds` / `rework_commits` contract |
| #21 `docs/agent-contract` | merged | Agent playbook, task template and `AGENTS.md` section |
| #22 `factory/factory-config` | merged | `.factory.toml` + `factory/config.py`; product paths out of the core |
| `factory-config` | done | Move product check paths into config (P2-13) |
| `factory-modularize` | ready, later | Split the factory core into modules |
| `legality-policy` | ready, next | One LegalityPolicy follow-up (P1-20) |

## Counts

| Ref | Factory tests | Product tests |
|---|---:|---:|
| `main` | 174 | 107 |
| #22 (merged) | 174 | 107 |

## Oracle

- Cases: 4.
- On `main`: **4/4 green**.
- Frozen by `human: @edysanchez, 2026-12-03` after reviewing `rules.md` and
  `data-sources.md`; the oracle is a merge gate.
- T3 packets evaluate the oracle: **4/4 PASS** on `main`.

## Next

1. Start `factory-modularize` (factory track) with WIP=1.
2. Run the factory quality baseline after the split.
3. Keep `legality-policy` as next in the product queue.

## Not in the status

- Branch names, test counts and PR numbers change often; the 101 guide does not
  depend on them.
- Required-check configuration and external-link schedules are tracked in
  `docs/ci.md`.

## Update checklist

1. Re-run the local link check and `factory check`.
2. Update the PR/branch table, counts and oracle state.
3. Update `Last updated` and `Verified commit`.
4. If a listed PR merged or closed, update immediately and note it in the next
   merge review.
