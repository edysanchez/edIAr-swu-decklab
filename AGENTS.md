# AGENTS.md

## Autonomy and Confirmations
- When given a task, proceed autonomously through necessary local steps without asking routine confirmation for each individual action.
- External, reversible actions within the explicit scope of the request may be executed without re-prompting.
- Prompt for confirmation only when critical information is missing, an action is irreversible, or system security requires explicit user approval.
- Never attempt to bypass access controls or permission checks; if the harness requests approval, explain briefly what action needs permission.

## Project
`edIAr-swu-decklab` - Star Wars: Unlimited Premier deck review tools.

## Software factory
This repository is also run as a small software factory. Before factory work,
read:

- `factory/README.md` — commands and the loop.
- `factory/docs/software-factories-101.md` — process, gates and exit codes.
- `factory/docs/agent-playbook.md` — the agent contract.
- `factory/docs/templates/agent-task.md` — the per-item brief.

Rules:

- WIP is configured by `wip_limit` (currently 1). Start from the control
  worktree with `python3 factory/factory.py new <id> --base origin/main`.
- Work only in the item worktree, on branch `factory/<id>`.
- Do not edit the resolved backlog (`factory/backlog.json` or
  `FACTORY_BACKLOG`) by hand, freeze or edit oracle values, change `expected`
  data, lower a risk tier, or close an item by hand. Use `new`/`review` for the
  agent-side status transitions; `done` runs after a human merge.
- From the control worktree, run
  `python3 factory/factory.py check --worktree <item-worktree>`, then
  `python3 factory/factory.py oracle --worktree <item-worktree>` when the item
  declares cases **or is T3**, then
  `python3 factory/factory.py review <id>` and
  `python3 factory/factory.py packet <id> --worktree <item-worktree>`.
  A T3 with no declared/frozen oracle case is NOT RUN; stop instead of treating
  a whole-file oracle pass as evidence. Stop after a green packet and a draft PR.
- Do not approve or dismiss a review of your own PR, and do not count your own
  packet check as an independent review. A separate human or review-only agent
  must review the packet.
- Never merge. Manual backlog edits, `--force` WIP exceptions,
  `--allow-unfrozen` oracle waivers, design/oracle freeze/domain sign-off and
  merge are human decisions.
- The factory does not invoke agents or call an LLM; it creates worktrees, runs
  checks and assembles evidence.

## Skill: swu-review
Location: `skills/swu-review/`
For strategic deck reviews, always read `skills/swu-review/SKILL.md` first. It contains the full review protocol, resource model, play lines guidance, substitution analysis, and council rules.

### Commands
- Full analysis & report (recommended): `python3 skills/swu-review/scripts/swu_analyze.py <deck> --json out.json --report out.md`
- Fetch card DB: `python3 skills/swu-review/scripts/fetch_cards.py`
- Validate deck (standalone): `python3 skills/swu-review/scripts/validate_deck.py <deck.json|deck.txt>`
- Analyze composition (standalone): `python3 skills/swu-review/scripts/analyze_deck.py <deck.json|deck.txt>`
- Draw odds (standalone): `python3 skills/swu-review/scripts/draw_odds.py <deck.json|deck.txt>`

### Tests
- Install dev tools: `python3 -m pip install ".[dev]"`
- Run test suite: `python3 -m unittest discover -s skills/swu-review/tests`
- Run lint: `python3 -m ruff check .`
- Run type checks: `python3 -m mypy` and `python3 -m mypy skills/swu-review/scripts`
- Run coverage: `python3 -m coverage run -m unittest discover -s skills/swu-review/tests && python3 -m coverage report -m`
- Skill evals (manual/scheduled, not CI): `python3 skills/swu-review/evals/run_evals.py --help`; see [`skills/swu-review/evals/README.md`](skills/swu-review/evals/README.md) and `rubric.md`.
- CI: `.github/workflows/` runs the tests, lint, types, docs links and an optional live-data job. See `docs/ci.md`.

### Notes
- Card DB is cached in `data/swudb/` (gitignored). If missing, run `fetch_cards.py` first.
- Rules are in `docs/rules.md` (source of truth).
- Metrics in `docs/metrics.md` (draw model: +2 per regroup, leader/base not drawn).
- Resource model: a game starts with 2 prepared resources (+1 per regroup). First action phase is 2 resources, not 1.
- Supports SWUDB JSON, SWUDB text, case format (`mainDeck`/`sideboard`), and ID-based exports.
- Card identity is `name + subtitle`. Aspect penalty is reported but never blocks legality.
