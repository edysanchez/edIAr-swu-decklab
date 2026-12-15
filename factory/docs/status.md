# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-15.
- Verified commit: `12f66eb` (`main`).
- Last validation: main CI on `12f66eb`; local `factory check` **9/9** with
  `.[dev]` installed and no waiver on 2026-12-15.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10), SWU integration (#12), P0-2 parity (#13), hardening (#14), docs contract (#15), closeout (#17), Dependabot (#18), metrics contract (#19), agent contract (#21), config seam (#22), modularize (#24), quality ratchet (#26), quality invocation (#28), per-category ratchet (#29), closeout (#30), skill-evals intake (#31) |
| #21 `docs/agent-contract` | merged | Agent playbook, task template and `AGENTS.md` section |
| #22 `factory/factory-config` | merged | `.factory.toml` + `factory/config.py`; product paths out of the core |
| #24 `factory/factory-modularize` | merged | Factory split into modules; 176 factory tests |
| #26 `factory/quality-ratchet` | merged | Advisory ratchet; 9 checks, 197 factory tests |
| #28 `factory/factory-quality-invocation` | merged | `{python}`, `--findings`, `--summary-line`; 217 factory tests |
| #29 `factory/factory-quality` | merged | Per-category gate; 238 factory tests |
| #30 `docs/factory-quality-closeout` | merged | Queue and status closeout |
| #31 `docs/skill-evals-intake` | merged | Queue the skill-evals pilot |
| #32 `factory/skill-evals` | open, review | Skill eval pilot (F2c); trigger-3 19/20, `sn-07` near-miss |
| `factory-config` | done | Move product check paths into config (P2-13) |
| `factory-modularize` | done | Split the factory core into modules |
| `quality-ratchet` | done | Advisory baseline check with CI parity |
| `factory-quality` | done | Per-category ratchet semantics |
| `factory-quality-invocation` | done | `{python}`, `--check` and CI single-source |
| `skill-evals` | review (#32), next (T1) | Skill eval pilot (F2c) |
| `skill-description` | ready, next (T2) | Narrow the `SKILL.md` trigger description |
| `legality-policy` | ready, next | One LegalityPolicy follow-up (P1-20) |

## Counts

| Ref | Factory tests | Product tests |
|---|---:|---:|
| `main` | 238 | 107 |
| #32 (open) | 238 | 118 |

## Oracle

- Cases: 4.
- On `main`: **4/4 green**.
- Frozen by `human: @edysanchez, 2026-12-03` after reviewing `rules.md` and
  `data-sources.md`; the oracle is a merge gate.
- T3 packets evaluate the oracle: **4/4 PASS** on `main`.

## Next

1. Review and merge PR #32 (`skill-evals`, T1); CI is green and `factory check`
   is 9/9.
2. After merge: `factory done skill-evals` and close out backlog/status.
3. Start `skill-description` (T2) with WIP=1: narrow the `SKILL.md` description
   and rerun the 20-query trigger set; `sn-07` must no longer trigger.
4. Open `factory-evals` only if the skill pilot is useful; do not queue both
   eval items now.
5. Deferred until after the evals: publish the advisory comment only when the
   ratchet fails (`factory-quality-publish`), and the Ruff cleanup if wanted.
6. `suspension-fail-closed` remains blocked on a T3 oracle case;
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
