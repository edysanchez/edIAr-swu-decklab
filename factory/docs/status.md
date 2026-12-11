# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-11.
- Verified commit: `6a65eb5` (`main`).
- Last validation: main CI on `6a65eb5`; local `factory check` **9/9** with
  `.[dev]` installed and no waiver on 2026-12-11.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10), SWU integration (#12), P0-2 parity (#13), hardening (#14), docs contract (#15), closeout (#17), Dependabot (#18), metrics contract (#19), agent contract (#21), config seam (#22), modularize (#24), quality ratchet (#26) |
| #21 `docs/agent-contract` | merged | Agent playbook, task template and `AGENTS.md` section |
| #22 `factory/factory-config` | merged | `.factory.toml` + `factory/config.py`; product paths out of the core |
| #24 `factory/factory-modularize` | merged | Factory split into modules; 176 factory tests |
| #26 `factory/quality-ratchet` | merged | Advisory ratchet; 9 checks, 197 factory tests |
| `factory-config` | done | Move product check paths into config (P2-13) |
| `factory-modularize` | done | Split the factory core into modules |
| `quality-ratchet` | done | Advisory baseline check with CI parity |
| `factory-quality` | ready, next (T2) | Per-category ratchet semantics |
| `factory-quality-invocation` | ready, later (T1) | `{python}`, `--check` and CI single-source |
| `legality-policy` | ready, next | One LegalityPolicy follow-up (P1-20) |

## Counts

| Ref | Factory tests | Product tests |
|---|---:|---:|
| `main` | 197 | 107 |
| #26 (merged) | 197 | 107 |

## Oracle

- Cases: 4.
- On `main`: **4/4 green**.
- Frozen by `human: @edysanchez, 2026-12-03` after reviewing `rules.md` and
  `data-sources.md`; the oracle is a merge gate.
- T3 packets evaluate the oracle: **4/4 PASS** on `main`.

## Next

1. Start `factory-quality` (T2) with WIP=1: per-category ratchet semantics.
2. Then `factory-quality-invocation` (T1), then open the `skill-evals` intake
   (F2c); `factory-evals` follows after that.
3. `suspension-fail-closed` remains blocked on a T3 oracle case;
   `legality-policy` is the next product item.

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
