# Voodoo Radar

An outside-in market radar for a mobile games publisher's Growth and M&A teams. Every day it reads public store charts and launch sites, finds young games, studios and social apps worth a look, and explains why each one is there.

**Live site: https://radar-ghita.vercel.app**

## What the app shows

- **Publishing (hidden gems):** young games (under 180 days) from small studios or solo developers, with no real hit yet and under $5M raised. These are candidates to sign and scale. Up to 5.
- **M&A (established studios):** identified companies with a real hit (an app in a top-grossing Games chart, or more than 100,000 US+UK+France ratings on one game). Up to 5. A studio with a round above $50M, or a round led by a strategic investor in the last 12 months, moves to **Relationships** instead.
- **Social (young social apps):** social and dating apps under 3 years old. Up to 3.
- **Digest:** the weekly page. It holds the week's read and picks, the three sections, Studios to watch (real local traction, not ready for a global launch) and the Trend of the week.

A section is never padded: it shows only candidates above its minimum score.

## Sources read

- **Apple:** RSS top free charts, Games sub-genres and four non-game categories, in 9 countries (US, UK, France, Türkiye, Vietnam, South Korea, Canada, Australia, the Philippines); top grossing Games charts in 6 of them (US, UK, France, South Korea, Türkiye, Vietnam). Also the iTunes Lookup API (ratings, release date, seller, catalogue) and the App Store product page (developer site, privacy policy, copyright line).
- **Google Play:** top charts (games, social, dating) in the same countries, via `google-play-scraper`.
- **Launch sites:** Product Hunt, Show HN (Hacker News, via Algolia) and BetaList.
- **Funding of section entrants:** hand-verified rounds in `config/funding.yaml` (these always win), then the Specter API, then the trade press and the studio's own site.
- **LLM:** one model classifies items and a stronger one writes and reviews the one-sentence "why" (model ids in `pipeline/enrich.py`).

## How the score is computed

All weights and thresholds live in [`config/scoring.yaml`](config/scoring.yaml); the code holds no magic numbers.

- Publishing score = velocity 0.5 (pace of new ratings) + chart climb 0.3 + category fit 0.2.
- Social score = velocity 0.6 + category fit 0.4.
- M&A uses the Voodoo Fit score: momentum 0.30, category fit 0.25, monetization headroom 0.20, growth leverage 0.15, acquirability 0.10.

Scores are computed in code only. The LLM classifies and writes sentences, never scores, and every AI sentence is labelled. Unknown data stays unknown: a missing sub-score is shown as "n/a" and the other weights are re-normalized. Nothing is estimated silently.

## Measured reliability

Figures from the runs of 7 to 9 December 2026, read from the files the checks write (`data/` stays local and is not in this repo):

| Check | Result |
|---|---|
| Coverage (recall) against two reference lists of titles from outside sources (`tests/check_recall.py`) | 54% of the 65 titles that are on a store (35 found): trade press 14 of 29 (48%), analytics blogs 21 of 36 (58%). Objective: 60%. |
| Stability of the sections between consecutive runs (`tests/check_stability.py`) | 89% average overlap over 31 runs (30 pairs) |
| Automated tests (`python -m unittest discover -s tests`) | 84 tests, all passing (1 skipped) |
| Live accuracy, 10 random items re-checked against iTunes (`tests/check_accuracy.py`) | 8 of 10 match; both misses are Apple count jumps between two reads (8 Dec) |
| Grounding of the "why" sentences (`tests/check_grounding.py`) | 0 unsourced numbers in 30 sentences (8 Dec) |
| Volume read in one run (9 Dec) | App Store 1,193 items, Google Play 3,093, Hacker News 144, Product Hunt 58, BetaList 25 |
| Cost and time of a normal daily run | under $0.50 and about 6 minutes (8 Dec) |

Known limits are listed in [`docs/RELIABILITY.md`](docs/RELIABILITY.md) and the independent audit in [`docs/AUDIT.md`](docs/AUDIT.md).

## How to run

Python 3.9. Put `ANTHROPIC_API_KEY` (and optionally `SPECTER_API_KEY`) in a `.env` file at the root; it is git-ignored.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python pipeline/run.py              # fetch, classify, score, sections → data/
.venv/bin/python pipeline/run.py --no-fetch   # replay the last fetch (caches only)
.venv/bin/python pipeline/trend.py            # weekly digest
.venv/bin/python ui/build.py                  # site data → ui/app/data.js
.venv/bin/python -m unittest discover -s tests
```

`scripts/daily.sh` chains the run, the digest, the review sheet and the checks; `launchd/` schedules it at 08:00 on a Mac.

## Repository layout

| Path | Contents |
|---|---|
| `pipeline/` | the engine: sources (`sources/`), enrichment, owners, funding, scoring, sections, digest |
| `config/` | every threshold and weight, researched owners, hand-verified funding |
| `tests/` | rule tests, recall reference lists, accuracy, grounding and stability checks |
| `review/` | hand analyst review and the generated review sheet |
| `ui/` | the static site (`ui/app/`), its build script and the weekly picks |
| `docs/` | reliability report (`RELIABILITY.md`) and independent audit (`AUDIT.md`) |
| `scripts/`, `launchd/` | the daily run |

## Next steps

- Move the daily run to a GitHub Actions cron, so it no longer depends on a Mac being awake.
- Measure recall over the daily history, not only today's charts, and add India and the top-paid chart.
- Count ratings in each game's home market before calling a studio "no hit".
- Give games found only on Google Play a path into Publishing.
- Add signals: Meta Ad Library ad counts, and labelled download and revenue estimates for section entrants.
