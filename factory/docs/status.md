# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-04.
- Verified commit: `f4b42cf` (`main`).
- Last validation: main CI on `f4b42cf`; local link check and
  `factory check --allow-skip` on 2026-12-04.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10) + hardening (#14) + docs contract (#15) + SWU integration (#12) + P0-2 parity (#13) |
| #12 `spike/swu-integration` | merged | SWU backlog, oracle runner and cases |
| #13 `factory/legality-parity` | merged | P0-2 product fix: Deck/CardIndex parity |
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

1. Start `legality-policy` (P1-20) with WIP=1.
2. Run the P0-2 pilot and record metrics.
3. Decide go/no-go for product 0.1.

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
