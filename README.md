# edIAr SWU Decklab

An open-source, data-grounded toolkit for **Star Wars: Unlimited (SWU) Premier**
deck analysis and review.

**Status:** early development. See the [roadmap](docs/ROADMAP.md).

## Goals

Deck reviews that are:

- grounded in the real card database;
- explicit about legality;
- honest about data freshness and time windows;
- reproducible from a decklist.

## Repository layout

A *skill* is a portable bundle of instructions and scripts that an AI agent
(OpenCode, Claude Code, etc.) can load when the task matches. `swu-review`
will hold the review workflow, reference material and generic scripts.

Some paths are planned; files are added as the project grows.

```
skills/swu-review/   # portable AI skill: SKILL.md, scripts, reference
factory/             # software factory: backlog, worktrees, checks, packet
cases/               # case studies (decklists + notes)
docs/                # rules, metrics, data sources, roadmap
```

Card data is cached locally in `data/` and is not published. The software
factory under [`factory/`](factory/README.md) tracks work items, creates isolated
worktrees and produces the evidence packet for review.

## Development

Install the dev tools and run the checks:

```bash
python3 -m pip install ".[dev]"
python3 -m unittest discover -s skills/swu-review/tests
python3 -m unittest discover -s factory/tests
python3 -m ruff check .
python3 -m mypy
python3 -m mypy skills/swu-review/scripts
python3 -m mypy factory/factory.py factory/oracle.py factory/config.py
python3 -m coverage run -m unittest discover -s skills/swu-review/tests
python3 -m coverage report -m
```

See [`docs/ci.md`](docs/ci.md) for the workflows, required checks and the
optional live-data job.

## Principles

1. **No invented cards.** Every card, cost and ability comes from the card
   database.
2. **Legality is pass/fail.** See [`docs/rules.md`](docs/rules.md).
3. **Label the meta window.** Meta data is regional and temporal; an
   unlabelled usage number is not evidence.
4. **Off-meta is not automatically a defect.** A deck is judged by what it is
   trying to do, using staple density and innovation as separate measures, both
   defined in [`docs/metrics.md`](docs/metrics.md).
5. **Matchup claims require recorded data.** A deck that does not appear in the
   recorded archetypes gets "no recorded matchup data"; every claim cites its
   sample size and window.
6. **Reports are reproducible.** Every report states its inputs: card-database
   retrieval date, meta dataset, region, window and sample size.

## Legal

- **Code:** MIT, see [`LICENSE`](LICENSE).
- **Card data, text and images:** © Fantasy Flight Games / Asmodee / Lucasfilm.
  Not included in this repository.
- **Unofficial fan project:** not affiliated with, endorsed by, or sponsored by
  Fantasy Flight Games, Asmodee or Lucasfilm.

A personal project by **[edysanchez](https://github.com/edysanchez)**. The
`edIAr-` prefix marks AI-related projects.
