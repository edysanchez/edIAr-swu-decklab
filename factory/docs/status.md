# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-03.
- Verified commit: `6d050e8` (`main`).
- Last validation: local link check and `factory check --allow-skip` on
  2026-12-03.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10) + hardening (#14) + docs contract (#15) |
| #12 `spike/swu-integration` | open, draft | SWU backlog, oracle runner and cases |
| #13 `factory/legality-parity` | open | P0-2 product fix |

## Counts

| Ref | Factory tests | Product tests | CLI lines |
|---|---:|---:|---:|
| `main` | 127 | 84 | 1,590 |
| #12 | 155 | 84 | 1,590 |
| #13 | 114 (pre-rebase) | 88 | — |

## Oracle

- Cases: 4.
- Against `main` without the P0-2 fix: **3/4 red** (`leader-count-2`,
  `unit-in-leader-slot`, `secondleader`).
- With #13: **4/4 green**.
- Frozen by `human: @edysanchez, 2026-12-03` after reviewing `rules.md` and
  `data-sources.md`; the oracle is a merge gate.
- T3 packets evaluate the oracle: **3/4 FAIL** on #12 alone, **4/4 PASS** with
  #13.

## Next

1. Merge #12 (oracle frozen).
2. Finish #13 (regression test and shared-model scope).
3. Run the P0-2 pilot and record metrics.
4. Decide go/no-go for product 0.1.

## Not in the status

- Branch names, test counts and PR numbers change often; the 101 guide does not
  depend on them.
- Required-check configuration and external-link schedules are tracked in
  `docs/ci.md`.

## Update checklist

1. Re-run the local link check and `factory check --allow-skip`.
2. Update the PR/branch table, counts and oracle state.
3. Update `Last updated` and `Verified commit`.
4. If a listed PR merged or closed, update immediately and note it in the next
   merge review.
