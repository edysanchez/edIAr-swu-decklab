# SWU integration

This layer adds the project-specific parts on top of the factory core:

- `.factory.toml` — product test/script paths plus the quality advisory command
  and baseline; the oracle keeps its own integration script paths.
- `factory/backlog.json` — the real SWU queue (cleanup, `legality-parity`,
  `suspension-fail-closed`).
- `factory/oracle.py` — the differential runner over `validate_deck` and
  `swu_analyze`.
- `factory/oracle_cases/legality.json` — the adversarial legality cases.
- `factory/oracle_cases/deck_swudb.json` — the explicit-leader fixture used by
  `unit-in-leader-slot`.
- `factory/tests/test_oracle.py` — tests for the oracle mutations.

The core README and the 101 guide describe the core; this layer adds the SWU
files on top. Run the loop from the control worktree:

```bash
python3 factory/factory.py list
python3 factory/factory.py show legality-parity
python3 factory/factory.py oracle
python3 factory/factory.py packet legality-parity --no-check
```

On `main` before the P0-2 fix, the oracle is expected to be **red** on
`leader-count-2`, `unit-in-leader-slot` and `secondleader`. That is the product
gap `legality-parity` exposes (defect P0-2 in `code-health.md`), not a factory
failure. After the P0-2 fix, all four cases pass.

The expected values are frozen by `human: @edysanchez, 2026-12-03` after
reviewing `docs/rules.md` and `docs/data-sources.md`. The oracle is a T3 packet
gate; a packet that runs it evaluates the result. `--allow-unfrozen` is only for
an explicit shadow run and does not replace the human sign-off.

The oracle uses the Poggle fixture and the real card cache. It is a T3 packet
gate, not a required CI check: do not add it to the PR workflow until it uses a
synthetic fixture. Keep the real-data run in the scheduled live job.
