# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-09.
- Verified commit: `9e5670e` (`main`).
- Last validation: main CI on `9e5670e`; local link check and
  `factory check --allow-skip` on 2026-12-09.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10) + hardening (#14) + docs contract (#15) + SWU integration (#12) + P0-2 parity (#13) + factory closeout (#17) + Dependabot (#18) + metrics contract (#19) |
| #17 `docs/backlog-legality-policy` | merged | Close legality-parity; queue legality-policy |
| #18 `dependabot/pip/coverage-7.18.0` | merged | Coverage 7.18.0 |
| #19 `docs/factory-metrics` | merged | `review_rounds` / `rework_commits` contract |
| `factory-config` | ready, next | Move product check commands into config (P2-13) |
| `factory-modularize` | ready, later | Split the factory core into modules |
| `legality-policy` | ready, next | One LegalityPolicy follow-up (P1-20) |

## Counts

| Ref | Factory tests | Product tests |
|---|---:|---:|
| `main` | 155 | 107 |
| #13 (merged) | 155 | 107 |

## Oracle

- Cases: 4.
- On `main`: **4/4 green**.
- Frozen by `human: @edysanchez, 2026-12-03` after reviewing `rules.md` and
  `data-sources.md`; the oracle is a merge gate.
- T3 packets evaluate the oracle: **4/4 PASS** on `main`.

## Next

1. Start `factory-config` (P2-13) with WIP=1.
2. Finish `factory-modularize`.
3. Record the P0-2 pilot go/no-go.
4. Start `legality-policy` or `suspension-fail-closed`.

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
