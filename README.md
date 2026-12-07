# Voodoo Radar

Outside-in market radar for Voodoo Growth / M&A. Spec: `SPEC_Voodoo_Radar.md`.

## Run

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python pipeline/run.py      # → data/items.json, data/status.json, data/snapshots/appstore/<date>.json
```

## Phase 1 — ingestion (done 3 Dec 2026)

| Source | Status | Notes |
|---|---|---|
| Product Hunt `/feed` + `/feed?category=games` | ✅ | Games filter **works** (verified: topical game items, different from default feed; an unknown category silently falls back to the default feed). The games feed reaches back ~3 months, so it is cut to the 30-day window (~10 items). No upvotes in the feed. Outbound `/r/p/` links return 403 → product domain not resolved, not worked around. |
| Hacker News Show HN (Algolia) | ✅ | Last 7 days, ≥ 5 points. Mostly dev tools → filtered by the LLM classifier in phase 2. Identity = product domain (platform hosts like github.com excluded). |
| App Store top free, overall + Games, US/FR/GB | ✅ | Daily snapshot in `data/snapshots/appstore/`; `chart_rank_delta_7d` stays `null` until a snapshot from 7–9 days earlier exists. Apps released in the last 30 days → `launches`, older chart apps → `studios`. Apple's feed occasionally returns a non-JSON body → retried. |
| BetaList | ✅ added | Public Atom feed `https://feeds.feedburner.com/BetaList` (linked in betalist.com `<head>`), 25 latest entries. |
| Google Play charts | ❌ dropped | Python `google-play-scraper` has no top-charts function anymore; the Node lib would need Node (not installed) and its `list()` is unofficial. Revisit in phase 6. |

Dedupe: exact id (App Store id / product domain), then exact normalized name across *different* sources only (≥ 5 chars). Multi-signal = `also_seen_in` non-empty.
A failing source is recorded in `data/status.json` as `ok: false`; nothing is back-filled.
