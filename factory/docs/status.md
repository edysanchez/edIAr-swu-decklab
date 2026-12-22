# Factory status

**Volatile snapshot. Not merge evidence.** The 101 guide does not depend on
this page.

- Last updated: 2026-12-22.
- Verified commit: `51e87c6` (`main`).
- Last validation: main CI on `51e87c6`; local `factory check` **9/9** with
  `.[dev]` installed and no waiver on 2026-12-22.
- Owner: `@edysanchez` (repository maintainer).
- Update trigger: merge, freeze, PR state change or scope change.
- Stale after: 7 days without validation, or immediately when a listed PR
  merges/closes.
- If stale: do not use this page as merge evidence.

## Branches and PRs

| Ref | State | Scope |
|---|---|---|
| `main` | merged | Factory core (#10), SWU integration (#12), P0-2 parity (#13), hardening (#14), docs contract (#15), closeout (#17), Dependabot (#18), metrics contract (#19), agent contract (#21), config seam (#22), modularize (#24), quality ratchet (#26), quality invocation (#28), per-category ratchet (#29), closeout (#30), skill-evals intake (#31), skill-evals pilot (#32), skill-description intake (#33), skill-evals closeout (#34), Dependabot (#35), skill-description (#36), typing-resolver-cardmarket (#38), typing-analysis (#40), typing-render-report (#42), typing-render-report closeout (#43), typing-clis-fetchers (#44), typing follow-ups intake (#45), typing-clis-fetchers closeout (#46), typing-evals-runner (#47), eval-typing-followups intake (#48), typing-evals-runner closeout (#49), factory explicit-Any follow-up intake (#50), enable-disallow-any-explicit (#51), enable-disallow-any-explicit closeout (#52), typing-product-tests (#53), dead-code-detector intake (#54), typing-product-tests closeout (#55), typing-factory-tests (#56), typing-factory-tests closeout (#57), analyze-deck-standalone (#58), analyze-deck-standalone closeout (#59), ruff-import-sorting-cleanup intake (#60), ruff-import-sorting-cleanup (#61), ruff-import-sorting-cleanup closeout (#62), legality-policy (#63), legality-policy closeout (#64) |
| #21 `docs/agent-contract` | merged | Agent playbook, task template and `AGENTS.md` section |
| #22 `factory/factory-config` | merged | `.factory.toml` + `factory/config.py`; product paths out of the core |
| #24 `factory/factory-modularize` | merged | Factory split into modules; 176 factory tests |
| #26 `factory/quality-ratchet` | merged | Advisory ratchet; 9 checks, 197 factory tests |
| #28 `factory/factory-quality-invocation` | merged | `{python}`, `--findings`, `--summary-line`; 217 factory tests |
| #29 `factory/factory-quality` | merged | Per-category gate; 238 factory tests |
| #30 `docs/factory-quality-closeout` | merged | Queue and status closeout |
| #31 `docs/skill-evals-intake` | merged | Queue the skill-evals pilot |
| #32 `factory/skill-evals` | merged | Skill eval pilot (F2c); trigger-3 19/20, `sn-07` near-miss |
| #33 `docs/skill-description-intake` | merged | Queue the T2 `skill-description` follow-up |
| #34 `docs/skill-evals-closeout` | merged | Close `skill-evals` and refine `skill-description` |
| #35 `dependabot/pip/ruff-0.17.7` | merged | Bump dev Ruff 0.17.6 → 0.17.7 |
| #36 `factory/skill-description` | merged | Narrow the trigger description; trigger-5 20/20, `sn-07` excluded |
| #38 `factory/typing-resolver-cardmarket` | merged | Remove explicit Any from resolver and Cardmarket; 126 product tests |
| #40 `factory/typing-analysis` | merged | Remove explicit Any from analysis.py; root `AnalysisDocument`/`JsonDict` boundary |
| #42 `factory/typing-render-report` | merged | Remove explicit Any from render_report.py; shared `json_types.py` |
| #43 `docs/typing-render-report-closeout` | merged | Close `typing-render-report` |
| #44 `factory/typing-clis-fetchers` | merged | Remove explicit Any from six CLIs/fetchers; quick council 4/4 Ready |
| #45 `docs/typing-followups-intake` | merged | Queue typing, test, mypy-all-code and process follow-ups |
| #46 `docs/typing-clis-fetchers-closeout` | merged | Close `typing-clis-fetchers` |
| #47 `factory/typing-evals-runner` | merged | Remove explicit Any from evals runner; mypy covers evals (9 core files) |
| #48 `docs/eval-typing-followups-intake` | merged | Queue eval JSON validation and runtime shared-type follow-ups |
| #49 `docs/typing-evals-runner-closeout` | merged | Close `typing-evals-runner` |
| #50 `docs/typing-factory-followup-intake` | merged | Queue `typing-factory-explicit-any` |
| #51 `factory/enable-disallow-any-explicit` | merged | Enable `disallow_any_explicit`; zero Any in `skills/swu-review` |
| #52 `docs/enable-disallow-any-explicit-closeout` | merged | Close `enable-disallow-any-explicit` |
| #53 `factory/typing-product-tests` | merged | Type `skills/swu-review/tests` under strict mypy; remove stale fixture |
| #54 `docs/dead-code-detector-intake` | merged | Queue `dead-code-detector` |
| #55 `docs/typing-product-tests-closeout` | merged | Close `typing-product-tests` |
| #56 `factory/typing-factory-tests` | merged | Type `factory/tests` under strict mypy |
| #57 `docs/typing-factory-tests-closeout` | merged | Close `typing-factory-tests` |
| #58 `factory/analyze-deck-standalone` | merged | Fix `analyze_deck.py` standalone imports and add regression test |
| #59 `docs/analyze-deck-standalone-closeout` | merged | Close `analyze-deck-standalone` |
| #60 `docs/ruff-import-sorting-cleanup-intake` | merged | Queue `ruff-import-sorting-cleanup` |
| #61 `factory/ruff-import-sorting-cleanup` | merged | Clean import sorting; make `I` blocking; baseline 40/0/40 |
| #62 `docs/ruff-import-sorting-cleanup-closeout` | merged | Close `ruff-import-sorting-cleanup` |
| #63 `factory/legality-policy` | merged | Share one `LegalityPolicy` across both CLIs; 150 product tests; oracle 4/4 |
| #64 `docs/legality-policy-closeout` | merged | Close `legality-policy` and refresh status |
| `factory-config` | done | Move product check paths into config (P2-13) |
| `factory-modularize` | done | Split the factory core into modules |
| `quality-ratchet` | done | Advisory baseline check with CI parity |
| `factory-quality` | done | Per-category ratchet semantics |
| `factory-quality-invocation` | done | `{python}`, `--check` and CI single-source |
| `skill-evals` | done | Skill eval pilot (F2c) |
| `skill-description` | done | Narrow the `SKILL.md` trigger description (deck context kept) |
| `typing-resolver-cardmarket` | done | Remove explicit Any from resolver and Cardmarket |
| `typing-analysis` | done | Remove explicit Any from `analysis.py`; typed root contract |
| `typing-render-report` | done | Remove explicit Any from `render_report.py`; shared `json_types.py` |
| `typing-clis-fetchers` | done | Remove explicit Any from six CLIs/fetchers (15 Any) |
| `typing-evals-runner` | done | Remove explicit Any from evals/run_evals.py (40 Any); mypy coverage |
| `enable-disallow-any-explicit` | done | Enable `disallow_any_explicit`; zero explicit Any in `skills/swu-review` |
| `typing-product-tests` | done | Type `skills/swu-review/tests` under strict mypy; remove dead fixture |
| `typing-factory-tests` | done | Type `factory/tests` under strict mypy; add to mypy files |
| `analyze-deck-standalone` | done | Fix `analyze_deck.py` standalone imports; synthetic regression test |
| `ruff-import-sorting-cleanup` | done | Clean import sorting; make `I` blocking; baseline 40/0/40 |
| `legality-policy` | done | Share one `LegalityPolicy` across both CLIs; 150 product tests |

## Queued follow-ups (2026-12-16 intake)

| Item | Priority / tier | Scope |
|---|---|---|
| `legality-presenter` | next, T2 | Move legality presentation and legacy diagnostics out of the domain to a CLI presenter while preserving byte-identical outputs |
| `mypy-all-code` | later, T1 | Make mypy cover every tracked `.py`; align CI/factory check; add drift guard (blocked on typing items) |
| `council-quick-review` | later, T1 | Evaluate/document quick council review for code changes |
| `fetch-payload-validation` | later, T2 | Runtime validation for malformed fetched card/deck payloads |
| `eval-json-validation` | later, T2 | Runtime validation for malformed eval manifest/trigger/results JSON |
| `shared-json-types-runtime` | later, T1 | Runtime-importable shared JSON types without path side effects |
| `typing-factory-explicit-any` | later, T1 | Remove explicit Any from eight factory modules and drop the pyproject waiver |
| `dead-code-detector` | later, T1 | Evaluate a Python dead-code detector (Vulture), false positives and advisory baseline |

## Counts

| Ref | Factory tests | Product tests |
|---|---:|---:|
| `main` | 238 | 150 |
| #63 (merged) | 238 | 150 |

## Oracle

- Cases: 4.
- On `main`: **4/4 green**.
- Frozen by `human: @edysanchez, 2026-12-03` after reviewing `rules.md` and
  `data-sources.md`; the oracle is a merge gate.
- T3 packets evaluate the oracle: **4/4 PASS** on `main`.

## Next

1. Start `legality-presenter` (T2 proposal, next; human confirms tier/priority):
   move legacy diagnostic formatting and DTO presentation out of the domain
   behind a CLI presenter while preserving byte-identical `validate_deck` and
   `analysis.json` outputs; golden/differential parity and oracle 4/4 remain
   gates.
2. `suspension-fail-closed` (T3, now) remains blocked until a declared/frozen
   oracle case exists; do not start without domain sign-off.
3. Continue the typing cleanup sequence with `typing-factory-explicit-any`
   (later, T1): remove explicit Any from the eight factory modules and drop the
   pyproject waiver; then `mypy-all-code` can cover every tracked Python file.
4. `council-quick-review` (later, T1) evaluates always-on quick council review;
   `dead-code-detector` (later, T1) evaluates an advisory dead-code detector;
   `fetch-payload-validation` and `eval-json-validation` (later, T2) handle
   malformed payload validation; `shared-json-types-runtime` (later, T1) is
   deferred.
5. Formalize SF-4: classify `SKILL.md`/frontmatter changes as T2 and record the
   eval evidence rule in the vocabulary and PR template.
6. Single-card factual lookup and advice remain out of scope for now; when
   supported, a future item widens the description and revisits the trigger set.
7. Open `factory-evals` only if the skill pilot is useful; do not queue both
   eval items now.
8. Complexity cleanup (40 findings) remains deferred until after
   `typing-factory-explicit-any`; after the evals, publish the advisory comment
   only when the ratchet fails (`factory-quality-publish`).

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
