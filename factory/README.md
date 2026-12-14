# Factory spike

A deliberately small software factory for `edIAr-swu-decklab`. It is a spike,
not a platform: one tracked backlog, one worktree per item, one verification
bundle, one review packet, and an **optional** project-specific domain oracle.
There is no orchestrator, no LLM call and no auto-merge.

The design follows the 2026-11-26 council: the bottleneck is domain truth and
review, not code generation. The factory starts with the check bundle, then adds
a worktree and a packet; the project integration adds the human-frozen oracle.

Core vs integration:

- **Core:** CLI, worktree, check, packet, templates, core tooling tests and an
  example backlog. It is self-contained.
- **Integration:** the path-level check config (`.factory.toml`), the real
  backlog, the oracle runner and the project-specific cases. For this repo,
  the SWU integration adds `.factory.toml`, `backlog.json`, `oracle.py`,
  `oracle_cases/legality.json` and `factory/tests/test_oracle.py`.

The core entrypoint is `factory/factory.py`; the implementation is split across
`cli.py`, `backlog.py`, `checks.py`, `worktree.py`, `packet.py`,
`oracle_gate.py`, `config.py`, `quality.py`, `common.py` and `gitutil.py`.

New to software factories? Read the illustrated introduction:
[Software Factories 101](docs/software-factories-101.md).

Working as an agent? Read the [agent playbook](docs/agent-playbook.md) and fill
the [agent task template](docs/templates/agent-task.md) before starting.

## The loop

```text
tracked backlog
  -> short design (human approves)
  -> worktree from origin/main
  -> failing test first
  -> implementation
  -> check bundle
  -> adversarial oracle
  -> factory review (doing -> review)
  -> review packet
  -> required CI
  -> human merge
  -> factory done (cleanup + metrics)
```

WIP is configured by `wip_limit` (currently one). A council runs only on a
trigger: legality, rules, schema, cross-cutting, scope, or a failing oracle.

## Quick start

From the control worktree — the worktree that owns the queue:

```bash
# During the spike, name it explicitly. After the factory lands on main,
# the first `git worktree list` entry is the control.
export FACTORY_CONTROL=/path/to/control
```

The `--allow-skip` flags below belong to the shipped example only. For a real
item, install `.[dev]`, ensure `data/` is present (or fetch it), and pass `check`
without a waiver.

```bash
python3 factory/factory.py list
python3 factory/factory.py show example-path-config
test -e factory/backlog.json || cp factory/backlog.example.json factory/backlog.json
python3 factory/factory.py new example-path-config --base origin/main
python3 factory/factory.py check --allow-skip \
  --worktree /tmp/opencode/factory-worktrees/example-path-config
python3 factory/factory.py review example-path-config
python3 factory/factory.py packet example-path-config --allow-skip \
  --worktree /tmp/opencode/factory-worktrees/example-path-config
# The oracle requires the project integration; run it against the item worktree:
# python3 factory/factory.py oracle \
#   --worktree /tmp/opencode/factory-worktrees/example-path-config
# After the merge:
# python3 factory/factory.py done example-path-config
```

Create an item worktree. The shipped example is read-only, so copy it once (the
integration ships its own `factory/backlog.json`):

```bash
test -e factory/backlog.json || cp factory/backlog.example.json factory/backlog.json
python3 factory/factory.py new example-path-config --base origin/main
```

That command:

- refuses to start unless the item is `ready` and the configured `wip_limit` is
  not reached (`doing` and `review` both count);
- creates branch `factory/example-path-config` from `origin/main`;
- creates a worktree under `/tmp/opencode/factory-worktrees/example-path-config`
  (override with `FACTORY_WORKTREES` or `--worktree-dir`);
- symlinks `data/` from the control worktree when it exists, so the real-data
  tests can run (`--no-data-link` to skip);
- marks the item `doing` in the resolved backlog (`factory/backlog.json` or
  `FACTORY_BACKLOG`; the example is read-only).

`new` preflights the branch, worktree, base and backlog. If any step fails, it
rolls back the worktree, branch, data link and queue status.

`new` holds `.factory-backlog.lock` next to the resolved backlog. A second
`new` waits for it; do not call `new` recursively from a hook.

## Workflow commands

```bash
# doing -> review; prints the exact packet command
python3 factory/factory.py review <id>

# doing -> review and generate the packet in the temp directory
python3 factory/factory.py review <id> --packet

# review -> done; removes the item worktree and branch, appends one metric line
python3 factory/factory.py done <id>

# prove the regression test is red on the base revision
python3 factory/factory.py prove-red <id> --test <path> --base origin/main
```

`done` finds the worktree by its `factory/<id>` branch, removes it, deletes the
branch, marks the item `done`, and appends a placeholder metrics line to
`FACTORY_METRICS` (default `factory/metrics.log`). Fill the review columns by
hand.

`prove-red` creates a temporary worktree at the base, copies the test there and
runs it. Exit `0` means the test failed on base (good); exit `1` means it passed
on base and therefore does not reproduce the bug. The test must import only
code that exists on the base.

The item worktree is a clean checkout; the factory control plane stays in the
control worktree. Queue commands (`list`, `show`, `new`, `review`, `done`,
`packet`, `oracle`, `prove-red`) refuse to run from an item worktree. Run
checks against an item worktree with `--worktree`:

```bash
python3 factory/factory.py check --worktree /tmp/opencode/factory-worktrees/example-path-config
python3 factory/factory.py packet example-path-config --worktree /tmp/opencode/factory-worktrees/example-path-config
python3 factory/factory.py status --worktree /tmp/opencode/factory-worktrees/example-path-config
# The oracle requires the project integration:
# python3 factory/factory.py oracle --worktree /tmp/opencode/factory-worktrees/example-path-config
```

Without `--worktree`, `packet` looks in `$FACTORY_WORKTREES/<id>` (default
`/tmp/opencode/factory-worktrees/<id>`) and exits `3` if that worktree is
missing. It never falls back to the control worktree. If the branch is not
`factory/<id>`, the packet is stamped `NOT THE ITEM WORKTREE` and is never
green: the gate is `2` (NOT RUN) unless a check or oracle failure already
raised it to `1` or `3`.

## Control worktree

The control worktree owns the queue. `FACTORY_CONTROL` overrides the default;
otherwise the first entry of `git worktree list --porcelain` is the control.
`list`, `show`, `new`, `packet` and `oracle` refuse to run outside it and print
the resolved backlog. `check` and `status` can run from any worktree.

## Backlog

The resolved backlog is the only queue. The core ships
`factory/backlog.example.json` as a template; the project integration adds
`factory/backlog.json`; `FACTORY_BACKLOG` can point to a private file. `new`
refuses to write into the example: copy it or set `FACTORY_BACKLOG` first. Each
item has:

- `id` (a lowercase noun slug), `title`, `status`
  (`ready`, `doing`, `review`, `done`);
- `priority`: `now`, `next`, `later`;
- `risk`: `T0`–`T4` (internal process tier; the CLI shows a process label);
- `data_touch`: `true` when the change touches card or snapshot data;
- `milestone`: `functional-core`, `shareable`, `distributable`,
  `optional-extensions`, or `null`;
- `scope`, `acceptance`, `oracle`, `source`, `notes`.

The field set is intentionally small. If an item needs a second question, split
it. The old-to-new vocabulary table is in
[`docs/vocabulary.md`](docs/vocabulary.md); it is reference only, not an alias
mechanism.

## Verification bundle

`check` mirrors the deterministic CI jobs as far as the local environment
allows:

| Check | What it runs |
|---|---|
| `tests` | `unittest discover` on `product.tests` from `.factory.toml` |
| `data-guard` | `git ls-files data skills/data` must be empty |
| `tooling-tests` | `python3 -m unittest discover -s factory/tests` when present |
| `ruff` | `python3 -m ruff check .` if available |
| `mypy-core` | `python3 -m mypy` if available |
| `mypy-scripts` | `python3 -m mypy` on `product.scripts` from `.factory.toml` if available |
| `mypy-factory` | `python3 -m mypy factory/*.py` when present |
| `links` | local Markdown links resolve (offline approximation of lychee) |
| `quality-advisory` | configured Ruff advisory baseline; fails when either category is above baseline |

The check inputs live in `.factory.toml`:

```toml
[product]
tests = "skills/swu-review/tests"
scripts = "skills/swu-review/scripts"

[quality]
advisory_command = [
  "{python}", "-m", "ruff", "check", ".",
  "--select", "I,C90,PLR0911,PLR0912,PLR0913,PLR0915",
  "--output-format=json",
]
baseline = "factory/quality-baseline.json"
```

`{python}` resolves to the interpreter running the factory; any other `{...}`
token is a config error. `quality.py --findings <path>` writes the CI findings
file from the same configured command. The Ruff select list lives in this file
and the category map lives in `factory/quality.py`; register a new code in the
map before adding it to `--select`. `quality.py --summary-line <path>` renders
the one-line summary used by the workflow's run summary. The ratchet is
per-category: it runs separately and fails when either category is above the
tracked baseline, even if the total falls. A run with every category at or
below the baseline is a pass; update the baseline manually after a reviewed
cleanup. The ratchet treats uncategorised codes as ERROR; `--findings` renders
them as `other`. Missing `[quality]` leaves the check `SKIP`.

The core builds the commands. If the file is missing, `tests` and
`mypy-scripts` are `SKIP` (NOT RUN); do not add product test or script paths
back to the core modules.

Worktrees created before `.factory.toml` existed do not have it. Rebase the
worktree or copy the file from the control worktree; without it `tests` and
`mypy-scripts` are `SKIP` and `check` is `NOT RUN`.

A missing file is `SKIP` with the migration hint. An existing file without a
`[product]` table, or with unknown keys, is `ERROR`; an empty `[product]` table
is a valid "no product checks" configuration.

This config covers the product **test and script paths** and the **quality
policy** (advisory command and baseline). The data-guard and oracle-case paths
remain in the core/integration; a generic command-level configuration layer is
a later step.

If `ruff` or `mypy` is missing, the check is `SKIP`, not `PASS`. A test command
that exits `0` but reports skipped tests is also `SKIP`, not `PASS`. By default
`check` and `packet` exit `2` (NOT RUN) when any check is a `SKIP`; use
`--allow-skip` to accept the waiver explicitly. The waiver covers skipped
checks only: `packet --no-check` is `2`, `--no-oracle` on an item with declared
cases (or T3) is `2`, and a red oracle is `1` for every item. Exit codes:
`0` PASS, `1` FAIL, `2` NOT RUN, `3` ERROR. Install the declared tools with:

```bash
python3 -m pip install ".[dev]"
```

`check` does not run the live-data Poggle job. A data-touching change needs a
targeted live run, as [`docs/templates/pr.md`](docs/templates/pr.md) says.

`product.scripts` is the check-bundle path. The oracle keeps its own integration
paths in `factory/oracle.py`; changing this key does not move the oracle runner.

## Domain oracle (integration)

The core exposes `factory.py oracle` as a hook. The SWU integration adds:

- `factory/oracle.py`, the differential runner;
- `factory/oracle_cases/legality.json`, the adversarial cases;
- the Poggle fixture dependency and the real-data expectations.

The core command returns `2` until that integration is installed:

```bash
python3 factory/factory.py oracle
python3 factory/factory.py oracle --json
```

### Runner contract

The core runs the integration as a **subprocess**; it never imports it:

```bash
python3 factory/oracle.py --worktree <path> --cases <path> [--json]
```

The core always passes `--cases`, using `FACTORY_ORACLE_CASES` when set and
`factory/oracle_cases/legality.json` otherwise. A new integration only has to
implement this CLI.

With `--json`, the runner prints one JSON object:

```json
{
  "results": [
    {"id": "case-id", "status": "PASS", "detail": "optional"},
    {"id": "other-case", "status": "FAIL", "detail": "optional"}
  ]
}
```

Allowed result statuses are `PASS`, `FAIL` and `ERROR`. A runner that cannot
run may return `{"status": "skip", "reason": "..."}` instead. The core maps
`PASS` to exit `0`, `FAIL` to `1`, `ERROR` to `3`, and `skip` to `2`. Invalid
JSON is `3` (ERROR).

An empty `results` list is `2` (NOT RUN), not a green oracle. An unknown result
status, or a result that is not an object, is `3` (ERROR). A runner that exits
nonzero while reporting all `PASS` is also `3` (ERROR); a red oracle is `1` for
every item.

For T3 items, a passing oracle is only green when the cases file has a
`frozen_by` value that is not a `proposed...` marker. `packet
--allow-unfrozen` waives that check explicitly. Every case ID declared by the
item must exist in the cases file; a missing ID is `3` (ERROR).

The SWU integration's first run is expected to be **red**: `leader-count-2`,
`unit-in-leader-slot` and `secondleader` fail on `main` before the P0-2 fix.
That is not a core bug; it is the product gap the oracle exposes. After #13,
all four cases pass.

**The expected values are a human freeze, not generated truth.** A human must
review and re-freeze them whenever a rule or case changes. The runner never
regenerates expected values from the implementation; that would turn the bug into
the spec.

## Risk tiers and human gates

| Process label | Tier (internal) | Examples |
|---|---|---|
| quick review | T0 / T1 | docs, typos, tests, tooling |
| council + differential tests | T2 | engine behaviour |
| domain sign-off | T3 | rules, legality, data |
| human-led design | T4 | scope, architecture |

`data_touch: true` marks the item for the manual live case. The data guard runs
in every `check`, not only for data-touching items.

Humans approve the design and the merge. Agents implement, run checks and
assemble evidence. **Agents never merge.** There is no separate autonomy scale
in this spike.

## Metrics

`python3 factory/factory.py done <id>` appends one placeholder line per item:

```text
date | item | risk | lead_time | review_rounds | ci_first_pass | rework_commits | escaped_defects | cost
```

The review columns are filled by hand; definitions are in
[`software-factories-101.md`](docs/software-factories-101.md) §8. Set
`FACTORY_METRICS` to choose the file; the default is `factory/metrics.log`.

Success for the first three items: the pilot closes with tests, the domain
oracle (when present) agrees, median issue-to-merge ≤ 2 days, median
`review_rounds` ≤ 2 across the first three merged items (report `n`), zero
factual corrections, zero stale-doc mismatches. Kill the factory if the product
does not move in two weeks or if the overhead exceeds the time saved.

## Limits of this spike

- The repository's `main` is protected. The factory and its oracle are not part
  of the required checks yet.
- It does not call an LLM, open PRs or merge.
- It does not run the full mutation-testing suite.
- The link check is a local approximation, not lychee.
- The backlog is a file, not GitHub Issues. One queue, deliberately.
- The production version should be smaller than this spike after the loop is
  proven; the council cap is roughly 100 LOC and one tracked document.

## Cleanup

`python3 factory/factory.py done <id>` removes the worktree and branch for you. The manual
fallback is:

```bash
git worktree remove /tmp/opencode/factory-worktrees/example-path-config
git branch -D factory/example-path-config
```

If you ran `new`, restore the resolved backlog status (`git checkout --
factory/backlog.json`, or edit the copy you created).
