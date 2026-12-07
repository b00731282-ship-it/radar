# Voodoo Radar — reliability of the data sources and checks

Last updated: 8 Dec 2026. One line per source: what it measures, how far it can be trusted, what we do about it.
Numbers below come from the runs of 7–8 Dec 2026 (data/status.json, data/recall.json, data/stability.json).

## Sources

| Source | Measures | Reliability | Policy |
|---|---|---|---|
| Apple RSS charts (marketing tools) | rank in top free / grossing / Games sub-genre charts, US GB FR TR VN KR | good, but **capped at 100 entries** (limit=200 returns 100) and **no "Arcade" Games sub-genre** | depth 100; ranks used as measured |
| iTunes Lookup API | ratings count per storefront, release date, seller, publisher catalogue | good, with **jitter**: the same app returned 638 then 559 US ratings minutes apart (Tidy House, 7 Dec) | no tolerance widening; velocity from snapshots ≥ 2 days apart |
| App Store product page (HTML) | developer site, privacy policy, **copyright line** | good: the copyright line is a structured field (`"title":"Copyright","summary":…`) | evidence only; a company in it is "inferred", with the page as source |
| Google Play via `google-play-scraper` 1.2.7 | installs bucket (`installs`, `minInstalls`), `realInstalls`, developer name / e-mail / website | **kept, with conditions** (see below) | used only for a listing matched to the App Store app by its developer |
| the LLM (claude-opus-5-5) | category, lever, global-ready, one-line "why" | classification only, never a number | every number in a "why" is checked against its input (`why_unverified_numbers`) |
| Product Hunt / Show HN / BetaList | launch posts | good for what they are (makers' own posts) | — |
| Funding (`config/funding.yaml`) | rounds, investors | manual, sourced (Specter + press) | unknown stays unknown |

## Google Play (`pipeline/play.py`) — test of 8 Dec 2026

Asked: test google-play-scraper for the installs of the Publishing candidates; keep it only if reliable.

What was tested, on the 17 Publishing candidates scoring ≥ 50 (Publishing + Studios to watch, before the Play rule):

1. **Library search is not reliable**: in v1.2.7 the first ("featured") search hit often comes back with
   `appId: None` (Projeto Grau 2, Coin Bounce, 타인의 폰 on 7 Dec). → ids are taken from the Play search page itself
   (`play.google.com/store/search`, `details?id=…` links), which returned the right ids in every case checked.
2. **Details (`app()`) are consistent**: 8/8 matched listings re-fetched minutes later gave the same installs bucket
   and the same `realInstalls`.
3. **Matching is the real risk**, so a listing is used only when the Play developer is linked to the App Store seller
   (same name, or the copyright company, or same website / e-mail domain, or the same Play developer account as such a
   listing) AND the title is similar or the release dates are ≤ 21 days apart. Failures found and fixed while testing:
   - "Skins Projeto Grau 2" (a companion app, same developer) was first taken for the game → titles now compared with a
     symmetric similarity and the best match wins;
   - 타인의 폰: the Korean title matches the Play listing "Someone Else's Phone Detective" (BeomCoading), but nothing
     links the developer to the App Store seller → status `title_match_only`, **not used**;
   - local-language titles: details are read in the storefront's language too (Korean, Turkish, Vietnamese).
4. Result on the 17: **8 matched**, 1 title-only (not used), 8 not found (no listing, or none linked by developer).
   Matched installs: Projeto Grau 2 10M+, Drag Bike 10M+, Coin Bounce 1M+, Fresh Today 500K+, Build Mogul 100K+,
   Chơi Chữ / Hangi Kapı / Bi Çay? 10K+. The two 10M+ agree with the analyst reviews of 7 Dec (~44M Play installs for
   Insanity Group's games; Drag Bike 10M+).

**Verdict: kept**, for matched listings only:
- `installs` (public bucket) is shown, `min_installs` is the value rules use; `realInstalls` is undocumented by
  Google and shown as informative only.
- Rule: a Publishing candidate with ≥ 10,000,000 Play installs (`sections.publishing.max_play_installs`) is "already
  scaled", not a pépite.
- A company named by the matched Play developer (e.g. Foster Lab behind the seller Thien Nguyen) becomes the owner,
  marked inferred, with the Play URL as source.
- Not found ≠ zero installs: an unmatched game simply has no Play value.
- Fragility: scraping, not an API. If Google changes its pages, lookups fail; failures are counted in
  `status.json → google_play.errors` and the items keep no Play value (nothing invented). Polite pace: 1 s between
  requests, ~35 s per candidate; results cached 7 days (`data/cache/play.json`).

Analyst cross-check (7 Dec, web): the matched listings checked by hand were the right games (Coin Bounce 1M+, Fresh
Today 500K+, Hangi Kapı 10K+); the two "not found" checked by hand (Wealth Roll, Contractor Online) indeed have no
public Play listing (Contractor Online is in closed testing). **One false negative**: Wikicards (French-only) has a
Play listing the radar missed, because the search skipped the FR and GB storefronts; fixed (every chart storefront
is searched, then US) and found at 10K+. After the fix: 8 matched of 14 candidates, 0 wrong match found by hand.

## Checks

| Check | Command | Last result |
|---|---|---|
| Rule tests (no network) | `.venv/bin/python -m unittest tests/test_scoring.py` | 47/47 OK (8 Dec) |
| Live accuracy (10 items vs iTunes) | `tests/check_accuracy.py` | 8/10: both KO are Apple count jumps (Tidy House 1,014 → 814; Tidy Room +7.5% in hours); tolerance not widened |
| Grounding of the "why" sentences | `tests/check_grounding.py` | 0 unsourced number or name on 3 seeds × 10 sentences; 10/10 inputs proven identical to what was sent |
| Recall vs press reference | `tests/check_recall.py [--strict-window]` | found 8/30 (27%); 8/23 on the App Store (35%); expected section 1/30 |
| Stability between runs | `tests/check_stability.py` | 6 runs, mean overlap 83%, every change explained |

### Recall test (`tests/recall_reference.yaml`, `tests/check_recall.py`)
Reference: 30 games / social apps flagged by the trade press between June and December 2026 (PocketGamer.biz and
mobilegamer.biz monthly charts, Sensor Tower top-10s, Mobidictum / AppMagic, Apple, TechCrunch…), built by a research
agent that did not see the radar's data; every item has its sources and a quoted claim. Expected place: 13 publishing,
5 ma, 7 market_signal, 5 social (labels are the agent's reading of the press, not our rules).

| Measure (7 Dec run) | All | Strict launch window |
|---|---|---|
| Found in the radar's items | 8/30 = 27% | 6/28 = 21% |
| Found, among the items with an App Store listing | 8/23 = 35% | 6/21 = 29% |
| In the expected section | 1/30 = 3% | 1/28 = 4% |

Why the misses: 7 reference items have no App Store listing (Android-first); the others are not in the charts we read
(top 100 of 7 game genres in 6 countries + top free / grossing): e.g. 9 Kings, Dave the Diver (paid), Pokémon Champions,
all 5 social apps. Why found-but-not-placed: our rules disagree with the press on purpose (Rotate Rings, Top Lords:
Singapore entities with no identified owner; Smash Fest!: Tencent-led round → Relationships; Meowdoku!: Market signal).
Weak spot: social (0/5). Honest reading: the radar is a chart radar, so its recall is bounded by the charts it reads.

### Stability between runs (`data/history/`, `tests/check_stability.py`)
Each run writes `data/history/sections-<time>.json`; `check_stability.py` compares consecutive runs (items kept,
entered, left and where they went, Jaccard overlap, biggest score moves). 7 Dec: 6 runs, mean overlap 83%.
- Same rules, new fetch a few minutes apart: M&A, Social, Relationships, Studios to watch 100%; Publishing changed only
  by the analyst's KO of Wealth Roll (Rising Racer, 6th, moved up). Scores moved by ≤ 1 point.
- Changes after rule changes are expected (3 sections → local velocity → global-ready).
- One LLM instability: Hangi Kapı was re-classified after its owner name changed and went from game to "other"
  (interactive story), leaving Studios to watch. Category drift on re-classification is real; the cache keeps it from
  happening between runs with unchanged input.
- Apple's counts jump (see Sources): a threshold sitting on a jittery count can flip an item; velocity uses snapshots
  ≥ 2 days apart for that reason. To re-check after a week of daily runs.

## Daily run (launchd)
`launchd/com.voodoo-radar.daily.plist`, installed in `~/Library/LaunchAgents`, runs `scripts/daily.sh` at 08:00 local
time: run → digest → review sheet → stability → recall; log in `data/logs/run-YYYY-MM-DD.log` (gitignored). If the
Mac is asleep at 08:00, launchd runs it once at wake; if it is off, that day is skipped. The key stays in `.env`.
Cost per daily run: only new or changed items are billed; the measured traction of young Publishing games is re-sent
at most every 7 days (`TRACTION_REFRESH_DAYS`), so a quiet day costs cents and a refresh day ~$2–4.
