# Skill evals (F2c pilot)

Manual/scheduled pilot that compares `swu-review` **without** the skill against
the same prompt **with** `SKILL.md`. It is not a CI gate and does not change
production behaviour, the metric model or the oracle.

- `evals.json` — the five prompts, conditions, matrix and deterministic
  assertions.
- `trigger-set.json` — 10 should-trigger and 10 should-not-trigger queries
  (including near misses) for the description.
- `rubric.md` — the human rubric, scoring and `verdict.json` format.
- `fixtures/` — synthetic decks and card catalogue (no card text).
- `run_evals.py` — the thin manual runner.

## Conditions and sandbox

Each run builds a disposable workspace **outside the repository** containing the
synthetic card catalogue at `data/swudb/cards_normalized.json`, the deck at
`inputs/deck.<ext>`, the scripts and docs. The **skill** condition includes
`skills/swu-review/SKILL.md` plus `.opencode/opencode.json` with
`{"skills": ["./skills"]}` so OpenCode advertises the skill; the **no_skill**
condition omits both. The workspace is outside the repo so OpenCode does not
discover the repository's `AGENTS.md` or skill through ancestor search. Grader
files (`evals/`, `tests/`) are not copied into the sandbox.

The default agent command is:

```bash
opencode run --archived --format json --auto --model <model>
```

Use `--agent-cmd` to swap the harness. The command receives the prompt as its
last argument. The runner parses OpenCode's NDJSON events (text, tokens, cost)
and falls back to plain stdout for another harness.

## Commands

Start with one A/B pair (the pilot only needs one recorded human verdict):

```bash
python3 skills/swu-review/evals/run_evals.py run \
  --model <provider/model> --runs 1 --prompts legal-meta
```

Run the base 3-deck × 2-condition × N=3 matrix (18 runs) when the pilot is
useful; the text-format and substitution prompts are additional runs:

```bash
python3 skills/swu-review/evals/run_evals.py run \
  --model <provider/model> --prompts legal-meta,off-aspect,illegal-sideboard
```

Run the trigger set:

```bash
python3 skills/swu-review/evals/run_evals.py trigger --model <provider/model>
```

The trigger run uses 4 workers by default (`--workers`), records whether the
OpenCode `skill` tool loaded `swu-review` (`triggered`), and writes a
`passed`/`failed`/`unknown` summary in `trigger-results.json`. Should-trigger
queries declare a `deck` fixture; should-not queries run without one. A query
that times out before the skill tool is seen is `unknown`; if the skill tool
was already called, it still counts as triggered.

After grading the A/B packet (`review/<prompt>/run-<n>/A.md`, `B.md`), copy
`verdict-template.json` to `verdict.json`, fill it, and record the score. If the
output itself reveals which condition is which (for example, the agent names
the skill), record `blind: false` in the verdict:

```bash
cp skills/swu-review/evals/runs/<run-id>/verdict-template.json \
   skills/swu-review/evals/runs/<run-id>/verdict.json
# edit verdict.json
python3 skills/swu-review/evals/run_evals.py aggregate \
  --run-dir skills/swu-review/evals/runs/<run-id>
```

## Outputs

Everything under `skills/swu-review/evals/runs/` is gitignored. Each run writes:

- `workspace/` — the disposable sandbox;
- `output.md` and `meta.json` — the final text, metadata and assertions;
- `results.json` — per-run results and the five metrics: factual error rate,
  legality/numeric accuracy, rubric score, report consistency, latency/token
  cost;
- `review/<prompt>/run-<n>/A.md`, `B.md`, `key.json` — the A/B packet;
- `verdict-template.json` — the human record.

Trigger runs write `trigger-results.json` plus `trigger/<query-id>/output.md`.
The `triggered` result comes from the OpenCode `skill` tool call for
`swu-review`; the trigger-set decision is human: a description failure opens a
separate T2 item.

## Boundaries

- Manual/scheduled; no CI job.
- No LLM judge as the primary grader; the deterministic assertions and the
  human rubric are the graders.
- No tracked card data; decks and catalogue are synthetic.
- The runner lives here, not in `factory/factory.py`.
- The pilot's done condition is one recorded iteration with the maintainer's
  verdict, not the full matrix.
