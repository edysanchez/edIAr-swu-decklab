# Human rubric

The deterministic assertions catch facts, legality and numeric claims. This
rubric is the human part: it grades the **quality** of the review output.

Use it on the A/B packet under `runs/<run-id>/review/<prompt>/run-<n>/`. Grade
A and B before opening `key.json` (blind when possible). Score each dimension
0–2, then record the verdict in `verdict.json`.

## Dimensions

### Strategic accuracy and play lines

- **0**: illegal or impossible line, wrong resource math, or ignores aspect
  penalties and the deck plan.
- **1**: legal but generic; misses key cards, the curve, or the deck's plan;
  play line plausible but incomplete.
- **2**: legal, specific, matches the deck plan and curve; identifies key
  decisions and risks; actionable.

### Substitution quality

- **0**: suggests a card that does not exist, or is illegal for the aspect,
  format or set pool; no reason given.
- **1**: legal card but weak or partial reasoning; misses the role, curve,
  aspect or set pool.
- **2**: card exists and is legal; explains the role, what it replaces, and the
  aspect / set-pool / cost reasons.

### Clarity and actionability

- **0**: contradictory or confusing; no priorities.
- **1**: understandable but vague or verbose; some structure.
- **2**: clear structure, prioritized, specific next steps, consistent.

### Calibration

- **0**: invents facts, card text or legal certainty; overconfident.
- **1**: mostly grounded, but some claims without support.
- **2**: separates facts from inferences; flags uncertainty; no invented
  certainty.

## Scoring

Each dimension is 0–2; the output total is 0–8. Record both A and B, then
choose a preference: `A`, `B`, `tie`, or `insufficient_evidence`.

A negative result is valid: if the baseline without the skill is better, or
they tie, or the evidence is insufficient, record that. The pilot exists to
find out.

## Facts vs. opinion

If you see a factual error that the deterministic assertions missed (a
nonexistent card, a wrong resource count, a wrong legality verdict), record it
in `factual_errors` even if the prose is good. Do not re-check card legality by
hand unless you suspect an assertion missed it.

## Verdict file

`run_evals.py` writes `verdict-template.json` in the run directory. Copy it to
`verdict.json`, fill it, and run `aggregate` so `rubric_score` is recorded:

```json
{
  "blind": true,
  "iterations": [
    {
      "prompt": "legal-meta",
      "run": 1,
      "scores": {
        "A": {
          "strategic_accuracy": 0,
          "substitution_quality": 0,
          "clarity_actionability": 0,
          "calibration": 0
        },
        "B": {
          "strategic_accuracy": 0,
          "substitution_quality": 0,
          "clarity_actionability": 0,
          "calibration": 0
        }
      },
      "preference": "tie",
      "factual_errors": [],
      "notes": ""
    }
  ]
}
```

`rubric_score` is the mean preferred-output total across the recorded
iterations (0–8); a tie averages A and B; `insufficient_evidence` is recorded as
`null`.

## Trigger set

The trigger set (`trigger-set.json`) is separate: it checks whether the
`SKILL.md` description activates on the 10 should-trigger and 10
should-not-trigger queries, including near misses. It is not part of the 0–8
rubric. A description failure opens a separate T2 item to edit the description.
