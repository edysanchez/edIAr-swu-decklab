# Software Factories 101

This guide explains what a **software factory** is, why it exists, how this
repo's factory works, and how the skill is developed with it. No prior knowledge
of factories, orchestrators, or agents is required.

> This guide covers the core factory. Examples use the SWU integration
> (`legality-parity`) to make the flow concrete; the core ships
> `backlog.example.json` and an optional oracle hook instead of the SWU queue
> and cases. The old-to-new vocabulary table is in
> [`vocabulary.md`](vocabulary.md); it is reference only, not an alias
> mechanism.

## 1. What is a software factory?

A **software factory** is a repeatable way to turn a request into verified
software. It is not a magic tool or a team of robots: it is a set of steps,
artifacts, and quality gates that make every change small, traceable, and
reviewable.

**Short definition:**

> A software factory is the process and tooling that turn a backlog item into a
> small, verified, mergeable PR with evidence and human gates.

**Analogy:** a factory does not "think" the product; it organizes the flow, the
parts, and quality control. The factory does not decide what is correct; it
organizes how correctness is demonstrated.

**It is not:**

- an LLM that writes code alone;
- a replacement for CI;
- a replacement for tests;
- a replacement for human judgment;
- a goal in itself.

**It is:**

- one backlog;
- one worktree per item;
- tests that fail before the implementation;
- a verification bundle;
- an optional domain oracle (integration);
- a review packet;
- human gates for design and merge.

## 2. Why it exists

The bottleneck in agent-assisted development is not writing code. It is
**deciding what to build, verifying that it is correct, and reviewing it**.

A factory attacks that bottleneck with:

- **small batches**: one item, one question, one PR;
- **WIP=1**: one thing in progress at a time;
- **evidence**: check, oracle (when integrated), packet;
- **gates**: green means green, and everything else blocks;
- **traceability**: every change has an item, a branch, and a metric.

## 3. The four layers

```text
+--------------------------------------------------------------+
| 1. HUMAN                                                     |
|    decides what, approves design, freezes the oracle, merges  |
+--------------------------------------------------------------+
| 2. FACTORY (control plane)                                   |
|    backlog, worktrees, checks, optional oracle, packets      |
+--------------------------------------------------------------+
| 3. SKILL (product)                                           |
|    domain/, infrastructure/, scripts/, tests/, schema         |
+--------------------------------------------------------------+
| 4. CI                                                        |
|    required checks on a clean clone                          |
+--------------------------------------------------------------+
```

The **factory** does not change a single deck verdict. If you delete
`factory/`, the skill still works exactly the same. That is the proof that it is
meta-work, not the product.

## 4. The flow, step by step

```mermaid
flowchart LR
  A[Backlog ready] --> B[Human approves scope and oracle]
  B --> C[factory new: worktree + branch]
  C --> D[Failing test]
  D --> E[Product implementation]
  E --> F[factory check]
  F --> G[factory oracle]
  G -->|fail| E
  G -->|pass| H[Packet]
  H --> I[Council if triggered]
  I --> J[PR + required CI]
  J --> K[Human merge]
  K --> L[Status done + metric + cleanup]
```

The same flow with the current gates and exit codes:

```mermaid
flowchart TD
    A["Backlog: item ready"] --> B{"Run from control worktree?"}
    B -- "no" --> B1["exit 3: run from control"]
    B -- "yes" --> C["factory new ID"]
    C --> C1{"Resolved backlog is the example?"}
    C1 -- "yes" --> C2["exit 3: copy it or set FACTORY_BACKLOG"]
    C1 -- "no" --> C3["lock backlog + preflight"]
    C3 --> C4{"ready, WIP below limit, base/branch/worktree valid?"}
    C4 -- "no" --> C5["exit 3: no side effects"]
    C4 -- "yes" --> C6["branch factory/ID + worktree + data link + status doing"]
    C6 --> D["Red test in item worktree"]
    D --> E["Implement the product change"]
    E --> F["factory check --worktree ITEM"]
    F --> F1{"FAIL?"}
    F1 -- "yes" --> F2["exit 1: fix"]
    F1 -- "no" --> F3{"SKIP?"}
    F3 -- "yes" --> F4["exit 2: install data/tools or --allow-skip"]
    F3 -- "no" --> G["factory oracle --worktree ITEM"]
    G --> G1{"Oracle result"}
    G1 -- "fail" --> G2["exit 1: fix"]
    G1 -- "error" --> G3["exit 3: fix runner"]
    G1 -- "skip / not installed" --> G4["exit 2: NOT RUN"]
    G1 -- "pass / no cases" --> H["factory packet ID --worktree ITEM"]
    H --> H1{"Branch is factory/ID?"}
    H1 -- "no" --> H2["stamp NOT THE ITEM WORKTREE; never green"]
    H1 -- "yes" --> H3{"Final gate"}
    H3 -- "PASS" --> I["exit 0: review packet"]
    H3 -- "FAIL / NOT RUN / ERROR" --> I2["exit 1 / 2 / 3"]
    H2 --> I2
    I --> J{"Council trigger?"}
    J -- "yes" --> J1["Human council"]
    J -- "no" --> K["PR + CI"]
    J1 --> K
    K --> L{"CI green and human review?"}
    L -- "no" --> E
    L -- "yes" --> M["Human merge (no auto-merge)"]
    M --> N["Cleanup worktree/branch + item done + metrics"]
```

### 4.1 Intake

An item enters the backlog only when it is **ready**:

- one question;
- reproduction or evidence;
- acceptance test;
- an oracle row for T3; other tiers may declare one;
- a risk tier and a priority (`now`, `next`, `later`);
- a milestone and the current blocker, if any;
- not blocked.

```bash
python3 factory/factory.py list
python3 factory/factory.py show legality-parity
```

### 4.2 Start

Run queue commands from the **control worktree**. During the spike, set
`FACTORY_CONTROL` to it; after the factory lands on `main`, the first
`git worktree list --porcelain` entry is the control.

```bash
export FACTORY_CONTROL=/path/to/control
test -e factory/backlog.json || cp factory/backlog.example.json factory/backlog.json
python3 factory/factory.py new legality-parity --base origin/main
```

`new` refuses to write into the shipped `backlog.example.json`; the queue must
be `factory/backlog.json` or a `FACTORY_BACKLOG` path.

This creates:

- branch `factory/legality-parity`;
- worktree `/tmp/opencode/factory-worktrees/legality-parity`;
- a `data/` link when the control worktree has `data/` (`--no-data-link` to
  skip);
- the item marked as `doing`.

`new` is transactional: it preflights the branch, worktree, base and backlog,
and rolls back the worktree, branch, data link and queue status if any step
fails.

### 4.3 Design and oracle

- **quick review (T0/T1):** the acceptance test is enough.
- **council + differential tests (T2):** a short design and a test plan.
- **domain sign-off (T3):** a human freezes the expected values in
  `factory/oracle_cases/legality.json` (change `frozen_by` and add the exact
  source to `source`). The agent must not change the expected value to make the
  test pass.
- **human-led design (T4):** the factory only records the decision.

Both `oracle` and `packet` run the integration through one CLI contract:

```bash
python3 factory/oracle.py --worktree <path> --cases <path> --json
```

The core passes `FACTORY_ORACLE_CASES` (or the default cases file) via
`--cases`; it never imports the runner. See
[`../README.md`](../README.md#runner-contract).

### 4.4 Red test

Before implementing, write the failing test:

```bash
cd /tmp/opencode/factory-worktrees/legality-parity
# edit skills/swu-review/tests/...
```

And confirm it is red:

```bash
python3 <control>/factory/factory.py check --worktree /tmp/opencode/factory-worktrees/legality-parity
python3 <control>/factory/factory.py oracle --worktree /tmp/opencode/factory-worktrees/legality-parity
python3 <control>/factory/factory.py prove-red legality-parity \
  --base origin/main --test skills/swu-review/tests/test_legality_parity.py
```

`prove-red` copies the test to a temporary worktree at the base and runs it.
Exit `0` means the test failed on base (good); exit `1` means it passed on base
and does not reproduce the bug. The test must import only code that exists on
the base.

If everything is already green, you have not written the right test.

### 4.5 Implementation

Inside the worktree, change **only the product**:

```text
skills/swu-review/domain/...
skills/swu-review/infrastructure/...
skills/swu-review/scripts/...
skills/swu-review/tests/...
```

Do not mix `factory/` changes into this PR. If you need a new tool, that is a
separate item.

### 4.6 Verification

```bash
python3 <control>/factory/factory.py check --worktree /tmp/opencode/factory-worktrees/legality-parity
python3 <control>/factory/factory.py oracle --worktree /tmp/opencode/factory-worktrees/legality-parity
```

A test command that exits `0` with skipped tests is `SKIP`, so the gate is `2`.
Install `data/` or pass `--allow-skip` explicitly.

- `check` = mechanical gates: product tests, tooling tests, data-guard, ruff,
  mypy, links.
- `oracle` = domain gates: both CLIs against the expected values.
- **For items with oracle cases (T3 always), both must be green.** A green
  `check` with a red `oracle` blocks. Items without oracle cases only need
  `check`.
- If the change touches data, run the live Poggle case; the local `check` does
  not do it.

### 4.7 Packet

```bash
python3 <control>/factory/factory.py packet legality-parity \
  --worktree /tmp/opencode/factory-worktrees/legality-parity \
  --out /tmp/opencode/legality-parity-packet.md
```

The packet contains:

- scope and acceptance;
- branch, HEAD, base and merge-base;
- commits and committed diff (`base...HEAD`);
- uncommitted status and diff;
- check table with PASS/FAIL/SKIP;
- oracle status (`pass`, `fail`, `error`, `not run`, `not installed`,
  `not requested`);
- failure output;
- human gates and council triggers.

Use `--base <ref>` to choose the base (default `origin/main`). It is the PR body
or the evidence for the reviewer.

The gate is fail-closed:

- `--no-check` is `2` (NOT RUN), never green.
- `--no-oracle` is `2` when the item declares oracle cases or is T3.
- `--allow-skip` waives `SKIP` checks, never the oracle.
- A red oracle is `1` for every item, not only T3; an oracle `error` is `3`.
- For T3, a passing oracle is `2` (NOT RUN) while `frozen_by` is still a
  `proposed...` marker. `--allow-unfrozen` waives that check explicitly.
- A case ID declared by the item but missing from the cases file is `3`.
- Without `--worktree`, the packet resolves `$FACTORY_WORKTREES/<id>` and
  exits `3` if it is missing. It never falls back to the control worktree.
- A branch other than `factory/<id>` is stamped `NOT THE ITEM WORKTREE` and
  is never green. The final gate is `2` (NOT RUN) unless a check or oracle
  failure already raised it to `1` or `3`.

### 4.8 Council

Only when triggered:

- council + differential tests, domain sign-off, or human-led design;
- legality, rules, schema, cross-cutting, or scope;
- red oracle.

Lenses: architect, operator, quality/factual risk, product/scope. Output:
consensus, disagreements, findings, recommendation. The human decides; the
council is advisory.

### 4.9 PR, CI, and merge

```bash
cd /tmp/opencode/factory-worktrees/legality-parity
git add skills/swu-review
git commit -m "fix(legality): share one Deck model across both CLIs"
git push -u origin factory/legality-parity
gh pr create --base main --head factory/legality-parity \
  --title "fix(legality): unify validate_deck and swu_analyze" \
  --body-file /tmp/opencode/p0-2-packet.md
```

- Required CI: `test`, `ruff`, `mypy`, `local-links`.
- Human review.
- Human merge; **no auto-merge** for council, domain-sign-off or human-led work.

### 4.10 Command matrix

| Command | Control worktree | Reads backlog | Writes | Exit codes |
|---|---|---|---|---|
| `list` | yes | yes | no | 0 / 3 |
| `list --all` | yes | yes | no | 0 / 3 |
| `show <id>` | yes | yes | no | 0 / 3 |
| `new <id>` | yes | yes | branch, worktree, data link, backlog (not the example) | 0 / 3 |
| `review <id>` | yes | yes | backlog status (optional packet) | 0 / 3 |
| `done <id>` | yes | yes | worktree, branch, backlog, metrics | 0 / 3 |
| `prove-red <id>` | yes | no | temporary base worktree | 0 / 1 / 3 |
| `status` | no | no | no | 0 / 3 |
| `check` | no | no | no | 0 / 1 / 2 / 3 |
| `oracle` | yes | no | no | 0 / 1 / 2 / 3 |
| `packet <id>` | yes | yes | optional file | 0 / 1 / 2 / 3 |

`check` and `packet` are fail-closed: `SKIP` is `2` unless `--allow-skip` is
explicit. `packet` adds the oracle to the gate for every item that declares
cases, and T3 items must have one; `--no-check`, `--no-oracle` on those items,
and a red oracle are never green. `new` preflights and rolls back on failure.
`review` moves `doing -> review`; `done` moves `review -> done`, removes the
worktree and branch, and records a metrics line. `prove-red` exits `0` when the
test is red on the base and `1` when it passes there.

### 4.11 Close and learn

Before the review packet:

```bash
python3 <control>/factory/factory.py review legality-parity
# or generate the packet in the temp directory:
python3 <control>/factory/factory.py review legality-parity --packet
```

After the merge:

```bash
python3 <control>/factory/factory.py done legality-parity
```

`done` removes the worktree and branch, marks the item `done`, and appends one
metrics line. Fill the review columns by hand:

```text
date | item | risk | lead_time | review_minutes | ci_first_pass | rework_commits | escaped_defects | cost
```

If a defect escaped, create a new item and add the missing case to the oracle.
Do not rewrite the expected value to hide it.

## 5. The quality gates

```text
1. Unit tests       -> the code does what it says, branch by branch
2. Local check      -> product and tooling tests + lint + types + links + data-guard
3. Oracle           -> domain truth + parity between CLIs
4. CI               -> tests, lint, types, links and data-guard on a clean clone
                       (the oracle is not wired yet)
5. Human            -> design, domain, merge
```

### Why green CI is not enough

`main` has 84 product tests (13 skip without `data/`) and `legality-parity` is
still open (defect P0-2 in `code-health.md`): `validate_deck` and `swu_analyze`
return different answers. No isolated unit test sees that divergence unless you
wrote the case. The oracle sees it because it runs both full paths and compares
them with the domain expectation.

## 6. Risk and human gates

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

## 7. The domain oracle

### What is an oracle

In testing, an **oracle** is the part that decides what the correct result is.
If the test is `assert result == expected`, the oracle is how we know that
`expected` is correct.

A **domain oracle** is the external source that says what is correct according
to SWU rules:

- `docs/rules.md`;
- `docs/metrics.md`;
- an independent manual calculation;
- a second implementation (differential testing);
- a mathematical invariant.

It is not the current code. If the expected value comes from the code, the
oracle is a snapshot of current behaviour, bugs included.

### Unit test vs oracle

| | Unit test | Oracle |
|---|---|---|
| Scope | one function or module | both CLIs end to end |
| Input | synthetic, mocks | adversarial fixtures |
| Expected | code behaviour/spec | SWU rules, frozen by a human |
| Catches | branches, local errors | CLI divergence, missing rules |
| If it fails | the code broke | the domain contract broke |

### Example row

```json
{
  "id": "leader-count-2",
  "description": "A leader entry with count 2 is illegal in Premier.",
  "mutation": { "type": "set_leader_count", "value": 2 },
  "expected": {
    "validate.valid": false,
    "analyze.legality.ok": false
  },
  "source": "docs/rules.md: exactly one leader"
}
```

### Synthetic vs live

**Status:** the oracle is not in CI yet. It runs locally against `data/`. The
synthetic PR gate below is the target, not the current pipeline.

- **Target PR gate:** synthetic catalogue and deck, offline, deterministic.
- **Target live job:** real catalogue, weekly/manual, advisory; catches drift.

The `legality-parity` cases are structural (leader count, slot type, sideboard,
`secondleader`), so they do not need real cards. A synthetic catalogue can
exercise the same rules.

### Data licensing

The repo does not redistribute card texts, images, or database dumps
([`docs/data-sources.md`](../../docs/data-sources.md)). Committed fixtures with
real names/stats are a trademark/copyright/database-rights risk. Therefore:

- PR gate with synthetic data;
- live job with real data, local cache, never committed;
- user decklists local or anonymized.

This is a risk assessment, not legal advice.

## 8. Metrics

One line per item:

```text
date | item | risk | lead_time | review_minutes | ci_first_pass | rework_commits | escaped_defects | cost
```

Why:

- **lead time**: how long an item takes from ready to merge;
- **review minutes**: how much human time it consumes;
- **ci first pass**: whether the PR arrives green or needs cycles;
- **rework**: commits after the first review;
- **escaped defects**: bugs that reach `main`;
- **cost**: tokens and CI minutes.

Without metrics, the factory is an act of faith.

## 9. Common mistakes

| Mistake | Why it is wrong | What to do |
|---|---|---|
| Building a platform before a product | It becomes the next meta-project | One small loop, one pilot |
| 100% coverage/MSI as the goal | It rewards trivial tests and exclusions | Diff coverage + ratchet + MSI on critical modules |
| The agent writes the expected values | It turns the bug into the spec | Human-frozen oracle |
| Auto-merge | Domain truth is not deterministic | Human merge for council, domain and human-led work |
| Council on every change | Review fatigue | Council by trigger |
| Mixing factory and product in one PR | No one knows what changed behaviour | One PR, one question |
| Real card data in fixtures | Legal risk | Synthetic in PR; live in the job |
| Green check with a red oracle | The check knows nothing about domain truth | Block the merge |

## 10. FAQ

**Is the factory the same as CI?**
No. CI is one of the gates. The factory also includes the backlog, worktree,
oracle, and packet.

**Is it the same as tests?**
No. Unit tests prove the code; the oracle proves the domain verdict.

**Is it an AI orchestrator?**
Not in this spike. It makes no LLM calls. Agents may run the flow, but the
factory is the process and the tooling.

**Could it be a separate project?**
Yes, later. First the loop must work in this repo; then, if there is a second
consumer, extract the generic part with a `.factory.toml`. The oracle cases stay
in the product repo.

**What is a spike?**
A small, time-boxed, usually throwaway implementation for learning. It is not
production. This `factory/` is a spike.

**Why WIP=1?**
Because the limit is human review, not generation. One item at a time reduces
context switching and makes the bottleneck visible.

**Why worktrees?**
So every item has a clean, isolated checkout without mixing changes or
dependencies.

**Why branch protection?**
Because a check that is not required is only a notification. `main` is already
protected; the oracle is not a required check yet.

## 11. Where to start

From the control worktree:

```bash
python3 factory/factory.py list
python3 factory/factory.py show example-path-config
test -e factory/backlog.json || cp factory/backlog.example.json factory/backlog.json
python3 factory/factory.py new example-path-config --base origin/main
python3 factory/factory.py check --allow-skip   # no data/ in a core clone
python3 factory/factory.py packet example-path-config --allow-skip \
  --worktree /tmp/opencode/factory-worktrees/example-path-config
# The oracle requires the project integration:
# python3 factory/factory.py oracle
```

Files to read:

- [`../README.md`](../README.md) — the factory contract;
- [`../backlog.example.json`](../backlog.example.json) — the core example queue;
- [`../factory.py`](../factory.py) — the CLI;
- [`templates/pr.md`](templates/pr.md) — the PR packet.

The SWU integration adds `factory/backlog.json`, `factory/oracle.py` and
`factory/oracle_cases/legality.json`. The core does not ship them.

## 12. Spike status

_Status as of 2026-12-01; branch names and counts drift._

- The core is PR #10 (draft) on `spike/software-factory` (mirrored as
  `spike/factory-core`); the SWU integration is stacked in PR #12 on
  `spike/swu-integration`.
- `main` is protected, but the oracle is not a required check.
- The core ships an example backlog; the SWU integration ships the real queue.
- The core has 127 tooling tests and an 8-check verification bundle.
- `check` and `packet` are fail-closed: `0` PASS, `1` FAIL, `2` NOT RUN,
  `3` ERROR. `SKIP` is not green unless `--allow-skip` is explicit, and that
  waiver never covers the oracle.
- The SWU integration oracle is 2/4 red (`leader-count-2`, `secondleader`);
  that is the expected result.
- The expected values are **proposals** (`frozen_by` awaiting human review).
- The vocabulary is plain: `priority` is `now`/`next`/`later`, `risk` is an
  internal tier with a process label, and `milestone` uses product names. The
  old values are in [`vocabulary.md`](vocabulary.md).
- The CLI is about 1,587 lines; the council recommended about 100 LOC for the
  production version.
- The next step is the **P0-2 pilot** (manual or shadow-run). After that, a
  **synthetic fixture** makes the oracle PR-safe, then CI in advisory mode.
