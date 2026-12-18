# CI and local checks

The repository uses GitHub Actions. The pipeline is split by failure surface so
that only deterministic, offline checks can become required.

## Workflows

| Workflow | Trigger | Gate | What it does |
|---|---|---|---|
| `tests` | push to `main`, PR to `main` | Required | Data-free `unittest` suite, factory tooling tests, coverage report, no tracked card data |
| `quality` | push to `main`, PR to `main` | Ruff (`E4`, `E7`, `E9`, `F`, `I`) required; complexity advisory with a ratchet; mypy strict required for `domain/` + `infrastructure/`, `scripts/` and `factory/*.py` | Lint, ratchet and type checks |
| `docs` | PR to `main`; weekly schedule; manual | Local links on PR; external links on schedule | Markdown link check |
| `live-data` | Weekly schedule; manual | Never a PR gate | Fetch the real catalogue and run the Poggle contract test |

The scheduled `live-data` job needs network access and writes to the gitignored
`data/swudb/` directory. It is deliberately not part of the PR checks.

## Local commands

Install the dev tools from the single declaration:

```bash
python3 -m pip install ".[dev]"
```

Run the data-free suite and the coverage report:

```bash
python3 -m coverage run -m unittest discover -s skills/swu-review/tests
python3 -m coverage report -m
```

Run the factory tooling tests:

```bash
python3 -m unittest discover -s factory/tests
```

Run the checks that gate a PR:

```bash
python3 -m ruff check .
python3 -m mypy
python3 -m mypy skills/swu-review/scripts
python3 -m mypy factory/*.py
python3 factory/quality.py
```

`python3 factory/quality.py --findings ruff-advisory.txt` writes the CI
findings file from the same configured command; the ratchet above remains the
gate.

`python3 -m mypy` checks `skills/swu-review/domain/` and
`skills/swu-review/infrastructure/`; the next two commands check the scripts
and the factory. All run with `strict = true` from `pyproject.toml`.

The factory also has its own local bundle, which mirrors these checks. It does
not run the oracle; use `factory.py oracle` separately when the project
integration is present:

```bash
python3 factory/factory.py check --allow-skip   # no data/ in a clean clone
python3 factory/factory.py oracle               # integration only
```

Run the live-data path manually only when you need it:

```bash
python3 skills/swu-review/scripts/fetch_cards.py
python3 -m unittest discover -s skills/swu-review/tests -p 'test_poggle_golden.py' -v
```

## Baselines

Current snapshot — 2026-12-18:

- **Tests:** 127 product tests; 13 Poggle skips without `data/`.
- **Factory tests:** 238 tooling tests; they need no card data.
- **Coverage:** not enforced; run `python3 -m coverage report -m` for the
  current value.
- **Ruff:** clean with `E4`, `E7`, `E9`, `F` and `I` (import sorting is
  blocking).
- **Ruff advisory:** 40 complexity findings (`C90`, `PLR0911`, `PLR0912`,
  `PLR0913`, `PLR0915`). The run summary shows the counts; the full list is in
  the step log and in a sticky PR comment. Both come from `quality.py
  --findings`, and the summary line comes from `quality.py --summary-line`.
  The advisory Ruff select list lives in `.factory.toml` (the blocking select
  lives in `pyproject.toml`); the category map lives in `factory/quality.py`,
  so register a new code in the map before adding it to `--select`. The ratchet
  is per-category: it fails if either category is above
  `factory/quality-baseline.json`; uncategorised codes are ERROR.
  `import_sorting: 0` remains in the baseline as a second guard alongside the
  blocking `I` lint rules.
- **mypy:** clean and strict on `domain/`, `infrastructure/`, `scripts/` and
  `factory/*.py`.
- **Links:** all tracked Markdown local links resolve.
- **Skill evals:** manual/scheduled pilot, not a CI gate; see
  [`../skills/swu-review/evals/README.md`](../skills/swu-review/evals/README.md).

The advisory ratchet is per-category: it fails when either category is above
its baseline and allows decreases. Do not turn the other numbers into targets;
coverage is a visibility tool, not a target.

## Required checks

After the pipeline lands on `main`, enable branch protection for `main` and
require the deterministic checks:

- `test`
- `ruff`
- `mypy`
- `local-links` (once it has run green at least once)

Do **not** require `live-data` or `external-links`. They depend on the network
and would make unrelated PRs fail.

## Dependency updates

Dev tools are pinned in `pyproject.toml`. Dependabot opens weekly update PRs for
GitHub Actions and Python dependencies. The workflow files use the current
action majors (`actions/checkout@v7`, `actions/setup-python@v7`).

## Not in the pipeline yet

- Complexity rules are advisory but ratcheted. After import sorting moved into
  blocking `ruff check .`, add `B`, `UP`, `SIM`, `C4`, `RUF`, then make
  complexity blocking.
- `ruff format --check` — needs a dedicated formatting commit first.
- Removing `Any` from the JSON/card boundaries — the next typing ratchet.
- A coverage threshold — the suite still skips the real-data contract.
- The factory `check` bundle as one CI job — its parts already run as `test`,
  `ruff`, `mypy` and `local-links`; the bundle stays local for now.
- Live data on pull requests — the card API is an external dependency.
- `pre-commit` — optional local convenience after the CI checks are stable.
