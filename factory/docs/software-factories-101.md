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

### Core vs integration

| Layer | Files | Responsibility |
|---|---|---|
| **Core** | `factory/*.py` except `factory/oracle.py`, `backlog.example.json`, `README.md`, this guide, `factory/tests/test_factory.py`, `factory/tests/test_config.py` | Backlog, worktrees, checks, config, packet, process gates |
| **Integration** | `.factory.toml`, `factory/backlog.json`, `factory/oracle.py`, `factory/oracle_cases/`, `factory/tests/test_oracle.py`, product fixtures | Project-specific check paths, queue, oracle and expected values |
| **Product** | `skills/swu-review/**` | Domain code, tests and schema |
| **CI** | `.github/workflows/`, `docs/ci.md` | Required checks on a clean clone; workflow triggers and baselines |
| **Data** | `data/`, `skills/data` | Local card cache; never tracked or redistributed |
| **Human governance** | backlog statuses, `frozen_by`, merge | Scope, tier, freeze, review and merge decisions |
| **Artifacts** | worktrees, packets, `factory/metrics.log` | Local or disposable evidence, not the product |
| **External runners** | `factory/oracle.py`, product fetchers, live data jobs | Pluggable execution outside the core; never imported by it |

Examples using `legality-parity`, `Poggle`, `origin/main`, `/tmp/opencode` or
`data/` are **SWU integration examples**, not core requirements. Paths, remotes,
base branches and worktree roots are configurable; see
[`../README.md`](../README.md).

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

The **factory does not review decks**. It manages changes to the skill that
does. Deleting `factory/` removes development tooling, not deck analysis; the
skill still produces its own reports. That is the intended boundary, not a
claim that every command path is identical after deletion.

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

The diagrams are illustrative. §4.10 contains the authoritative gate and exit
reference; if the prose and the matrix disagree, the matrix wins.

### 4.1 Intake

An item enters the backlog only when it is **ready**:

- one question;
- reproduction or evidence;
- acceptance test;
- an oracle row for T3; other tiers may declare one;
- a risk tier and a priority (`now`, `next`, `later`);
- a milestone and the current blocker in `notes`, if any;
- no `blocked` status: keep a blocked item out of the ready queue, or leave it
  `ready` with an explicit blocker note. Do not start it.

```bash
python3 factory/factory.py list
python3 factory/factory.py show legality-parity
```

### 4.2 Start

Run queue commands from the **control worktree**. The durable way is to set
`FACTORY_CONTROL` explicitly. If it is unset, the first
`git worktree list --porcelain` entry is used as a fallback; that ordering is an
operational convention, not a stable identity, so do not rely on it for
automation or scripts. If the set of worktrees changes, set `FACTORY_CONTROL`.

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

`new` is transactional **within one invocation**. It preflights the branch,
worktree, base and backlog, holds a backlog lock, and rolls back the worktree,
branch, data link and queue status if an ordinary step fails.

Boundaries:

- an existing branch or worktree fails before any mutation;
- concurrent `new` calls are serialized by the backlog lock, but manual edits
  to the queue can still race;
- it is **not crash-safe**: after a kill, power loss or interrupted hook,
  inspect the worktree, branch and backlog and clean up manually;
- if rollback itself fails, the command prints recovery commands and exits
  non-zero;
- pre-existing user changes in a worktree are out of scope.

The lock is a file named `.factory-backlog.lock` next to the **resolved**
backlog target, so a symlink and its target share the same lock. The same lock
serializes `new`, `review` and `done`. It is an exclusive `flock`:

- acquired before loading the backlog and held through the save/rollback;
- released when the process exits; there is no stale-lock timeout;
- the lock file itself may remain, but an unlocked file is harmless;
- there is no PID/owner file and no wait timeout; a second process blocks and
  prints a waiting message;
- manual edits to the backlog are not detected and can still race;
- a crash can leave a worktree/branch behind; the lock is released, but cleanup
  is manual.

### 4.3 Design and oracle

- **quick review (T0/T1):** the acceptance test is enough.
- **council + differential tests (T2):** a short design and a test plan.
- **domain sign-off (T3):** a human freezes the expected values in
  `factory/oracle_cases/legality.json` (change `frozen_by` and add the exact
  source to `source`). The agent must not change the expected value to make the
  test pass.
- **human-led design (T4):** the factory only records the decision.

#### When the oracle is required

| Item state | Oracle in the packet? | Packet if it does not pass |
|---|---|---|
| No cases declared, not T3 | No | `check` only |
| No cases declared, T3 | Yes, required | **NOT RUN** (T3 policy; no evidence) |
| Cases declared, not T3 | Yes, required | NOT RUN / FAIL / ERROR |
| Cases declared, T3 | Yes, required | NOT RUN / FAIL / ERROR |
| T3 passing, `frozen_by` still `proposed...` | Yes, required | **NOT RUN** unless `--allow-unfrozen` |
| Manual oracle outside the packet | No | Does not change the packet gate |
| Runner or data unavailable | Yes, if required | NOT RUN or ERROR, never PASS |
| Foreign worktree | Depends on the item | NOT RUN; never green |

An oracle that the **packet runs** must pass. An item without cases does not run
one in the packet; a manual `factory oracle` run is advisory and must not be
presented as packet evidence. Declaring cases makes the oracle required.

#### Who may freeze

The **domain owner** (a human) reviews each `expected` and `source`, then sets a
non-`proposed` value in `frozen_by`, for example:

```json
"frozen_by": "human: <name>, <date>"
```

- The agent may propose cases, mutations and sources, but must not author the
  expected verdicts or sign `frozen_by`.
- A change to an existing `expected` value is a separate human-reviewed change.
  It is never made just to turn the code green.
- `--allow-unfrozen` is for local or shadow runs only. It is not a merge
  decision and must be disclosed in the PR if used.
- A passing run against unfrozen values is **not** domain approval; the packet
  reports NOT RUN.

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
The command succeeds when the test itself is red:

| `prove-red` exit | Meaning | Proof |
|---|---|---|
| `0` | The test command failed on base | `PROVED_RED` **only** if the failure is the intended assertion |
| `1` | `NOT_PROVED`: the test passed on base | It does not reproduce the bug |
| `3` | ERROR: fixture, base, copy or execution setup failed | Fix the proof |

`prove-red` returns `0` for any non-zero test exit, so inspect the output. An
`ImportError`, setup error or fixture error is **not** `PROVED_RED`; treat it as
`ERROR`/`NOT_RED` even if the command exits zero. `NOT_RED` means the test did
not run to the intended assertion. A machine-readable classification is future
work.

The test must import only code that exists on the base. If everything is
already green, you have not written the right test.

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

The authoritative gate/exit model is the state matrix in §4.10. The bullets
below explain the intent.

- `check` = mechanical gates: product tests, tooling tests, data-guard, ruff,
  mypy, links.
- `oracle` = domain gates: both CLIs against the expected values.
- **For items with required oracle cases (cases declared, and always T3), both
  must be green.** A green `check` with a red oracle blocks. Items without a
  required oracle only need `check`.
- An item without cases does not run an oracle in the packet. Declaring cases
  makes the oracle required; a manual `factory oracle` run outside the packet
  is advisory, not packet evidence.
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

#### Packet safety

No secret scanning or redaction is implemented in this spike. Packet safety is
**manual and advisory**, not a guarantee; a scanner is future work.

The packet can contain committed and uncommitted diffs, file paths, branch
names, test output, fixture content, private URLs, signed URLs, CI logs and
infrastructure identifiers. Before sharing it:

- do not include secrets, tokens, personal data, private URLs, signed URLs, CI
  logs or infrastructure identifiers;
- review the diff and failure output;
- write it to a private location with `--out`; treat the default stdout as
  sensitive;
- clean up temporary packet files when they are no longer needed;
- if the packet is attached to a PR, assume it is public.

The packet-specific overrides are fail-closed; §4.10 is the authoritative state
model:

- `--no-check` is `2` (NOT RUN), never green.
- `--no-oracle` is `2` when the item declares oracle cases or is T3.
- `--allow-skip` waives `SKIP` checks, never the oracle.
- When the packet runs the oracle, a red result is `1` for every item, not only
  T3; an oracle `error` is `3`.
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

### 4.10 Gate and exit model

This table is the authoritative state model. If prose elsewhere disagrees, this
table wins.

| Condition | Check/oracle status | Packet status | Exit | Merge? |
|---|---|---|---:|---|
| All required checks pass; oracle not required, or required oracle pass and frozen | PASS | PASS | 0 | Yes, subject to human review |
| Required check fails, or an oracle the packet ran fails | FAIL | FAIL | 1 | No |
| Required check skipped, required oracle absent or unfrozen, `--no-check`, `--no-oracle`, or foreign worktree | SKIP / NOT RUN | NOT RUN | 2 | No, unless the specific waiver applies |
| Required check SKIP + `--allow-skip`; required oracle evidence present and passing | PASS WITH WAIVER | PASS WITH WAIVER | 0 | Yes, only with explicit human approval and the waiver recorded |
| T3 oracle pass + `--allow-unfrozen` while `frozen_by` is proposed | PASS (freeze waived) | PASS (shadow) | 0 | No; shadow/local only, not domain approval |
| Malformed config, missing path, runner crash or invalid JSON | ERROR | ERROR | 3 | No |

`gate_result()` only evaluates the check sub-gate. The packet composes it with
`oracle_status()` before returning the final gate: `PASS WITH WAIVER` is only
possible when every required oracle case is present and passing. A required
oracle that is missing, unfrozen, red or errored raises the packet to NOT RUN,
FAIL or ERROR even if `--allow-skip` waived a check.

Status vocabulary:

- **PASS**: every required check and required oracle case passed. An item with
  no declared cases needs only `check`; that is still PASS.
- **PASS WITH WAIVER**: a required check was `SKIP`, `--allow-skip` was used,
  and required oracle evidence is present and passing. It is a deliberate
  exception, not a default green. Merge only with explicit human approval and
  the waiver recorded in the PR.
- **FAIL**: a required check failed, or an oracle the packet ran failed.
- **SKIP**: a check could not run. `SKIP` is not `PASS`.
- **NOT RUN**: required evidence was not produced (`--no-check`, `--no-oracle`,
  missing required oracle, T3 unfrozen, missing data, foreign worktree).
- **NOT INSTALLED**: the integration or runner is absent; the packet reports NOT
  RUN.
- **NOT REQUESTED**: verification was skipped by an explicit flag; the packet
  reports NOT RUN.
- **ERROR**: the runner or configuration is broken. This is never a domain
  verdict.

Waivers:

- `--allow-skip` turns a `SKIP` **check** into PASS WITH WAIVER. It never covers
  a required oracle. A waivered packet is mergeable only with explicit human
  approval, and the waiver must be recorded in the PR.
- `--allow-unfrozen` waives only the T3 freeze check. It never covers a red
  oracle or an ERROR, and it is not a domain sign-off or a merge decision.
- `--no-check` and `--no-oracle` are explicit NOT RUN, not waivers.
- A foreign worktree is never green; its base gate is NOT RUN, raised to FAIL or
  ERROR if a check or oracle already failed.

Gate precedence, highest wins:

```text
ERROR > FAIL > NOT RUN > PASS WITH WAIVER > PASS
```

A foreign worktree sets a floor of `NOT RUN`; a check or oracle `FAIL`/`ERROR`
outranks it. The packet records both the provenance warning and the failure.

#### Why a packet is NOT RUN

The final packet collapses several source states into `NOT RUN`. The detailed
Check and Oracle lines retain the cause:

| Source state | Typical cause | Where the reason appears |
|---|---|---|
| `SKIP` | a test skipped or a tool is missing | check table + summary detail |
| `NOT INSTALLED` | oracle runner or cases absent | `Oracle:` line |
| `NOT REQUESTED` | `--no-check` or `--no-oracle` | gate / `Oracle:` line |
| `NOT RUN` | required oracle has no cases, missing data, or is unfrozen | `Oracle:` detail |
| `NOT RUN` (foreign) | branch is not `factory/<id>` | provenance warning + gate |
| `ERROR` | malformed config, runner crash, invalid JSON | error detail |

A structured machine-readable reason code is **not implemented** in this spike;
the packet and `check --json` expose the status and detail, not a stable code.
Treat the detailed line as authoritative and do not infer the cause from the
final `NOT RUN` alone.

### 4.10.1 Command matrix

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
test command fails on the base; only an intended assertion failure is
`PROVED_RED`. Inspect the output: an import/setup/fixture failure is not proof.
It exits `1` when the test passes on the base.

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
metrics line. Fill the review columns by hand; definitions are in §8:

```text
date | item | risk | lead_time | review_rounds | ci_first_pass | rework_commits | escaped_defects | cost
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

Tier assignment and escalation is based on **behaviour and domain truth**, not
on file location:

- **T3** when the item changes domain truth, legality, rules, expected oracle
  values or public data semantics.
- **T2** when the item changes engine behaviour but not the domain truth
  (differential tests/council still apply).
- **T1/T0** when the item is type-only, docs, tests or an internal refactor
  with no behaviour change, even if it touches a file that also contains T3
  code.
- If a change is ambiguous or cross-cutting, use the highest applicable tier.
- A human assigns the initial tier and approves changes; an agent may propose,
  but must not lower a tier unilaterally. Reassess when scope, behaviour,
  schema, legality or data changes.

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

The expected values are frozen by the domain owner; `--allow-unfrozen` is a
shadow-run override, not domain approval. See §4.3.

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
date | item | risk | lead_time | review_rounds | ci_first_pass | rework_commits | escaped_defects | cost
```

Definitions:

- **lead_time**: wall-clock time from `ready` to merge; pause time is not
  excluded. Record the unit (hours/days).
- **review_rounds**: number of independent review cycles from packet handoff
  to merge. A cycle is all independent review activity (human or
  non-implementing agent) between two fix pushes. The initial review is round 1;
  each re-review after a fix push starts a new round; the approving review also
  counts. A council, or a human review and an agent review of the same packet
  without a fix push between them, counts as one cycle. The human merge is the
  approval of the last cycle and does not add a round.

  Do not count: the implementing agent's self-review, the `factory review`
  state transition, bot reviews or automation. If no independent review
  occurred, record `?` (the process is incomplete).

  A review is independent when it is produced by a reviewer other than the
  implementing agent and explicitly evaluates the received packet. Independence
  is determined by reviewer role and write authority, not by model family: a
  separate review-only subagent or a human counts; the implementing agent's own
  self-review, in the same or a new session, does not.
- **ci_first_pass**: `yes` if the first **completed** CI run for the
  `PR_HEAD_SHA` is green **after the PR is marked ready for review**. Draft
  runs, reruns on the same SHA, and runs before `ready for review` do not
  count. A new commit or rebase resets the metric. Use `?` when no PR/CI
  exists; record infrastructure failures separately, not as `no`.
- **rework_commits**: logical rework commits added after the initial
  post-handoff review. Include fixes from all later rounds and commits in a
  fix push that respond to findings. Exclude merge commits, CI-only commits,
  bot commits and changes unrelated to the review. A fix push may contain more
  than one commit; count each logical commit, and count an amend or squash as
  one logical commit.
- **escaped_defects**: defects found after merge and linked to this item.
- **cost**: estimated tokens plus CI minutes; state the unit.

A **fix push** is a push after handoff that changes the reviewed content after
a review round. Its commits count as logical rework, not as an additional
review round.

For the pilot, the target is median `review_rounds` ≤ 2 across the first
three merged items (or a defined cohort); report `n`. Per-item values are
tracking data, not individual success targets.

| Scenario | `review_rounds` | `rework_commits` |
|---|---:|---:|
| Clean first review | 1 | 0 |
| Initial review requests changes, fix push, re-review approves | 2 | N |
| Council plus human review of the same packet, no fix push | 1 | N |
| Two re-reviews after fix pushes | 3 | N |

Use `?` for unknown values. Do not guess, and do not compare metrics collected
with different definitions. Lines recorded before this change used
`review_minutes` in the review column; do not mix them with `review_rounds`.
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
| Unfrozen oracle pass treated as approval | The expected values were not signed | Freeze first, or record NOT RUN |
| Relying on worktree order for the control | Ordering is not a stable identity | Set `FACTORY_CONTROL` |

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
consumer, extract the generic part. The path-level `.factory.toml` is already
the first seam; command-level configuration is later. The oracle cases stay in
the product repo.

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

The paths below (`/tmp/opencode`, `origin/main`, `example-path-config`) are
examples. Replace them with your `FACTORY_CONTROL`, `FACTORY_WORKTREES`,
remote and item; they are not universal defaults.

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
- [`../factory.py`](../factory.py) — the thin entrypoint;
- [`../cli.py`](../cli.py) — the command parser;
- [`../backlog.py`](../backlog.py) — the queue implementation;
- [`templates/pr.md`](templates/pr.md) — the PR packet.

The SWU integration adds `factory/backlog.json`, `factory/oracle.py`,
`factory/oracle_cases/legality.json` and `factory/tests/test_oracle.py`. The
core does not ship them.

## 12. Status

Current spike status — PRs, branches, counts, oracle state and next steps — is
tracked in [`status.md`](status.md). It is volatile and explicitly **not part of
the contract** in this guide.
