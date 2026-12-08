# Voodoo Radar — reliability of the data sources and checks

Last updated: 8 Dec 2026. One line per source: what it measures, how far it can be trusted, what we do about it.
Numbers below come from the runs of 7–8 Dec 2026 (data/status.json, data/recall.json, data/stability.json).
Discovery sources (what the radar reads) and reference lists (what it is measured against) never overlap: the radar
reads only store charts, Product Hunt, Show HN and BetaList; no press, no analytics blog.

## Sources

| Source | Measures | Reliability | Policy |
|---|---|---|---|
| Apple RSS charts (marketing tools) | rank in top free / grossing / Games sub-genre charts (US GB FR TR VN KR CA AU PH) and, since 8 Dec, Social Networking 6005, Photo & Video 6008, Entertainment 6016, Lifestyle 6012 in the same 9 countries | good, but **capped at 100 entries** (limit=200 returns 100) and **no "Arcade" Games sub-genre** | depth 100; ranks used as measured |
| iTunes Lookup API | ratings count per storefront, release date, seller, publisher catalogue | good, with **jitter**: the same app returned 638 then 559 US ratings minutes apart (Tidy House, 7 Dec) | no tolerance widening; velocity from snapshots ≥ 2 days apart |
| App Store product page (HTML) | developer site, privacy policy, **copyright line** | good: the copyright line is a structured field (`"title":"Copyright","summary":…`) | evidence only; a company in it is "inferred", with the page as source |
| Google Play top charts (`pipeline/sources/googleplay.py`, 8 Dec) | rank in top free (GAME + 6 sub-genres, SOCIAL, DATING) and top grossing GAME, 9 countries; installs bucket | good (see below); **no "new releases" collection**, novelty from the listing's release date | young-only items (games ≤ 180 d, social ≤ 3 y); ranks never scored |
| Google Play via `google-play-scraper` 1.2.7 | installs bucket (`installs`, `minInstalls`), `realInstalls`, developer name / e-mail / website | **kept, with conditions** (see below) | used only for a listing matched to the App Store app by its developer |
| the LLM, two tiers (8 Dec) | Sonnet 5.5: bulk classification (relevant, category, lever, levels); Opus 5.5: the "why" sentences of section entrants only | classification only, never a number; Sonnet = Opus on 20/20 sampled items (Haiku 17/20 on category) | every number in a "why" is checked against the exact input sent (`input_sent`, `why_unverified_numbers`) |
| App Store customer reviews RSS (`studio.py`, 8 Dec) | most recent reviews, US then GB, ≤ 50 per page | **weak**: throttled when called in parallel (the 10:12 run read 0 reviews for every candidate); on 8 Dec only page 1 of US answered; local games have no US/GB reviews | one call at a time, 1 s apart, one retry; an empty read is never cached (unknown, not "0 reviews"); the rules fire only on what was read (Wealth Roll: 28/50 cash-out) |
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

## Google Play charts (`pipeline/sources/googleplay.py`) — test of 8 Dec 2026

Asked: read Play collections (top free and new releases, Games and sub-genres) for US GB FR TR VN KR CA AU PH; keep
only what is reliable.
1. The Python library (`google-play-scraper` 1.2.7) has no `list()`. The Node library (`google-play-scraper` 10.1.4,
   MIT) has one: tested with Node 22 in a scratch folder, it works for TOP_FREE, TOP_PAID and GROSSING; **NEW_FREE /
   NEW_PAID no longer exist on Google Play** (the library documents them as removed). Its request (one POST to the Play
   web-app endpoint `batchexecute`, rpc `vyAe2`) was ported to Python (body kept in `gplay_list_body.txt`): no Node.
2. **Repeatable**: the same chart fetched twice minutes apart gave the same order; 90 charts (9 countries × 10
   collections) in 10–15 s with 4 threads; 0 errors on 4 runs. 200 entries max per chart; we read 100.
3. An entry gives package id, title, developer, genre, installs bucket, description. **No release date**: it comes
   from the listing (`app()`), fetched once per package and cached for good. A listing read from the US has **no
   release date when the game is sold only in Korea / Vietnam** (Zeus, SOL: enchant): 285 apps were dropped for that on
   the first run → the listing is re-read in the chart's own country; 2 left without a date (dropped, unknown).
4. Dedupe: an entry whose name matches an App Store item is merged into it (208 merges); the rest (≈2,870) are
   Play-only; **855 are young** and become items (games ≤ 180 days, social/dating ≤ 3 years).
**Verdict: kept.** Fragility: an undocumented endpoint (same risk as the scraper); a failed chart is listed in
`status.json → googleplay.partial_errors`, never filled in.

## Cost and speed (8 Dec 2026)

| | First run (backfill) | Normal day (measured) |
|---|---|---|
| Duration | 16.8 min (classification of 1,248 new items, 390 s of Play/studio lookups) | **5.9 min** (353 s, 11:13–11:19) |
| LLM cost | $3.01 (Sonnet $2.67 + Opus $0.35) | **$0.44** (Sonnet $0.10 for 45 new items + Opus $0.34) |
How:
- **Deterministic pre-filter** (`pipeline/prefilter.py`) before the LLM: store genre out of scope (37), non-game app
  older than 3 years / old game whose measured lever is not M&A (73), known group or giant → Market signal by rule
  (62), Voodoo (2), already classified Market signal (27): ≈175 of ≈2,250 items never reach the LLM. The rest
  (≈2,090: young games from 9 countries, young social apps, maker posts) are what the sections can take.
- **Two tiers**: Sonnet 5.5 classifies, cached on a STABLE input (no daily counts) → re-classified only when what
  the item is changes; Opus 5.5 writes the "why" only for the ~25 section entrants, reused for 7 days while the
  item is unchanged ("as of" the date its counts were sent; the exact input is stored with it).
- Haiku 5.5 tested on 20 items against cached Opus results: lever 20/20, relevant 20/20, **category 17/20**
  (casual Publishing candidates called "midcore"), global-ready 4/6 → not used; Sonnet 5.5: 20/20 on all.
- Speed: charts fetched by 4 threads (App Store 133 s → 49 s, Play 43 s → 10 s), Play / studio lookups by 4
  threads (390 s → 0.1 s when cached, 7 days), owner evidence by 4 threads, iTunes app lookups cached 24 h, artist
  catalogues refreshed over 7–13 days by id (no single heavy day), timeouts 15–30 s everywhere, iTunes kept at 3.2 s
  between calls (~20/minute limit).
- Progress in the log: every LLM batch prints "batch X / Y · cumulative $"; `daily.sh` runs Python unbuffered
  (`-u`) under `caffeinate -i`, so a killed run still leaves its log and the Mac does not idle-sleep mid-run (this
  morning's 08:00 run was killed silently: block-buffered output, no error line).

## Checks

| Check | Command | Last result |
|---|---|---|
| Rule tests (no network) | `.venv/bin/python -m unittest tests/test_scoring.py` | 50/50 OK (8 Dec) |
| Live accuracy (10 items vs iTunes) | `tests/check_accuracy.py` | 8/10: both KO are Apple count jumps (Tidy House 1,014 → 814; Tidy Room +7.5% in hours); tolerance not widened |
| Grounding of the "why" sentences | `tests/check_grounding.py` | 8 Dec: 0 unsourced number on 3 seeds × 10 sentences; one false positive (the word "Niche" read as a name); 8–9/10 inputs proven (the others were written before `input_sent` was stored) |
| Recall, two reference lists | `tests/check_recall.py [--strict-window]` | 8 Dec: **55%** of the items on a store (36/65): press 14/29 = 48%, analytics blogs 22/36 = 61% (7 Dec: 35% on press) |
| Stability between runs | `tests/check_stability.py` | 9 runs, mean overlap 82%; last two runs 80–100% per section |

### Recall test (`tests/check_recall.py`, two reference lists)
Method (8 Dec): the reference lists are built by a research agent that never saw the radar's data, from sources the
radar does not read, each item with sources and a quoted claim; App Store and Google Play URLs checked by hand.
- **List 1** `tests/recall_reference.yaml`: 30 items from the trade press (PocketGamer.biz, mobilegamer.biz,
  Mobidictum, TechCrunch…), June–Dec 2026. 29 on a store.
- **List 2** `tests/recall_reference_2.yaml`: 38 items from market-intelligence blogs only (Sensor Tower monthly
  top-10s, AppMagic, FoxData, GameRefinery, Deconstructor of Fun, Appfigures). 36 on a store; 17 also in list 1.
  Gap: only 1 social app (these outlets wrote about TikTok, Instagram and AI apps, no new friendship app).
- Found = an item of `data/items.json` has the App Store id, the Play package or the name (pre-filtered items count:
  the radar saw them). Main measure: found / items on the App Store or Google Play. Objective ≥ 60%.

| 8 Dec run (11:30) | Found / on a store | Expected section |
|---|---|---|
| List 1 (press) | 14/29 = **48%** (7 Dec: 8/23 = 35%) | 2/30 |
| List 2 (analytics) | 22/36 = **61%** | 1/38 |
| Both | 36/65 = **55%** | — |

Gains: Google Play charts (MemeMix, Sheru Bhai, Clicker DIY, Surprise Dumpling, Amochiroom, Steal Eggs, Keyboard
Escape, Gangster Miami RP, Zoo Prank, Lordrush, Top Force, Monster Hunter Outlanders, Zeus after the local re-read).

Every remaining miss (21 distinct titles):
- **In a chart we read, filtered by the young-only rule (5), rule applied as written**: Clash of Critters (store
  release 20 May, 202 days), Cube Land and CubeAway (store release 18 Jan / 13 Mar: the stores show the soft launch,
  the press the global launch), Jelly Busters (26 Jan), SOL: enchant (Play release 10 Jun: 181 days, 1 day over),
  Yope (social, released 2022 → > 3 years).
- **Not in any chart we read on 8 Dec (15)**: the reference covers six months, the radar reads today's charts. Games
  that broke out in summer and have left the top 100 (Painty Hide n Seek, Mystery Dumpling, Invokers, Lumi Master,
  hololive Dreams, Gangstar Mirage City, Game of Thrones: Dragonfire, Pokémon Champions, Aniimo, 9 Kings, Dave the
  Diver — paid), Indian Play hits (Joshi ji, Indian Bike Gangster City 3D, Wheelie Master: India is not among the 9
  countries), US social apps that are no longer in the Social top 100 (UpScrolled, Skylight Social, Divine).
- **Not verifiable**: Honor of Kings Chess (China-only store, CN not read; the agent's id match rests on a translated
  title), MiniMuse and World of Goblins (no verified store URL: excluded from the measure).
Honest reading: on items still charting in a market we read, the radar misses only what its age rule excludes. The
rest is a time effect: a daily radar run since June would have seen most of them; recall on today's snapshot
under-counts it. Next: keep the daily snapshots and measure recall over the history; add IN and the top-paid chart.

Found ≠ placed: Play-only games are found but cannot enter a section (Voodoo Fit coverage 0.25 < 0.6: no publisher
data and no ratings on Google Play); Singapore entities without an identified owner (Rotate Rings, Top Lords) and
known groups (Meowdoku!: OAKEVER, Bus Traffic Fever!: GOODROID) are kept out on purpose.

### Stability between runs (`data/history/`, `tests/check_stability.py`)
Each run writes `data/history/sections-<time>.json`; `check_stability.py` compares consecutive runs (items kept,
entered, left and where they went, Jaccard overlap, biggest score moves). 7 Dec: 6 runs, mean overlap 83%.
8 Dec (9 runs, mean 82%), against the last run of 7 Dec: Publishing 29%, Studios to watch 57%, M&A 67%, Social 50%,
explained by the rules added that day: Coin Bounce! → M&A (experienced self-publisher), Rising Racer out (paid
traction, analyst), Grandma: Black Sea back as a candidate, City Transport Manager / Tanik / Draw zu / Yarici new
(new countries and Play merge), frenzy out (Social age limit). Between the three runs of 8 Dec: M&A, Social,
Relationships 100%; Publishing 67–80% and Studios to watch 71–86%, all from **global-ready flips** of two
local-culture games (Grandma: Black Sea, Yarici) when Opus rewrote their judgement. Fixed since: the Opus result is
now reused for 7 days while the item is unchanged.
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
Cost per daily run (8 Dec, see Cost and speed): Sonnet classifies only new or changed items (~$0.10 for ~50), Opus
rewrites a why only for a new entrant or after 7 days: **< $0.50 and ~6 min on a normal day**.

## Automatic analyst review and traction signals (8 Dec 2026)

- Auto review (Opus) sees only the item's own data: it cannot catch what the data does not show (the hand review, web-sourced, still wins). Its KO removes an item (never a hand-placed one). Since v1.0 its "à reformuler" rewrite is re-reviewed by Opus as the item's why (≤ 2 rounds) and, once judged OK, **replaces the displayed why**; the original stays in `llm.why_voodoo` and `why_voodoo_original`, the review chain in `auto_review.rewrite_chain`. A rewrite never judged OK is never shown. Hand-placed items (analyst_review.yaml) get their why reviewed too, never a KO. The code check on cited ratings runs on the displayed why.
- The reviewer is not deterministic: Tanik's "local hit" why was "à reformuler" on the 11:18 run and OK on the three runs after (same data). The 7-day cache keeps a verdict stable between runs.
- Rank trend: needs a snapshot ≥ 3 days old for that chart; until then the trend is unknown (no bonus), not zero.
- realInstalls: undocumented field of the Play listing page; checked against the public bucket for 3,085 listings (always inside it). If Google drops it, the bucket floor is used again automatically.
- Genre factor: computed on this run's young App Store items, so it moves a little from day to day; genres with < 8 apps keep factor 1.

## v1.0 (8 Dec 2026): recall and what it misses

Engine frozen at tag `v1.0` (then `v1.1`, approved by the user): no scoring, threshold or section-rule change without the user's approval.

**Recall 55%** (36 of the 65 reference items that are on a store), measured on the v1.0 run of 8 Dec
(`tests/check_recall.py`, unchanged since the sixth pass): trade press 14/29 = 48%, analytics blogs 22/36 = 61%.
Objective 60%. "Found" means the radar read the item that day (pre-filtered items count); "placed in the expected
section" is lower (2/30 and 1/38) and measures agreement with the press, not errors (see Recall test above).

Why the 29 others are missed (21 distinct titles, every one checked):
1. **Age rule, applied as written (5)**: in a chart we read, but older than the young-only window (games ≤ 180 days,
   social ≤ 3 years): Clash of Critters, Cube Land, CubeAway, Jelly Busters (the stores date the soft launch, the press
   the global launch), SOL: enchant (181 days), Yope (social, 2022).
2. **Time effect (≈ 12)**: the references cover June–December; the radar reads today's charts. Summer hits that have
   left the top 100 (Painty Hide n Seek, Mystery Dumpling, Invokers, Lumi Master, hololive Dreams, Gangstar Mirage
   City, Game of Thrones: Dragonfire, Pokémon Champions, Aniimo, 9 Kings) and US social apps no longer in the Social
   top 100 (UpScrolled, Skylight Social, Divine).
3. **Markets and charts not read (≈ 5)**: India (Joshi ji, Indian Bike Gangster City 3D, Wheelie Master), the top-paid
   chart (Dave the Diver), China (Honor of Kings Chess).
4. **Not verifiable (2)**: MiniMuse, World of Goblins have no verified store URL (excluded from the measure).

Honest reading: among reference items still charting in a market the radar reads, it misses only what its age rule
excludes on purpose. The rest is coverage (time, India, top-paid), listed in the v2 roadmap (recall over the daily
history, IN, top-paid); none of it is fixed by changing a score.

v1.0 run (8 Dec 2026, full fetch, caches warm): **4.9 min** (291 s), **LLM $0.084** (Sonnet classification $0.013 for
3 new items, Opus "why" $0 (cached), Opus review $0.071 for 2 new reviews + 2 rewrite re-reviews). First run with the
new review prompt (r3, every section item re-reviewed, 10 rewrites re-reviewed): $0.33.

## v1.1 (8 Dec 2026): Google Play-only games and traction scope

- **Google Play ratings are worldwide**: `app()` returns the same `ratings` in every country (Hold The Wall 757 in US,
  FR, PH, 751 in TR; Coin Bounce 9,986), only the text-review count varies (undocumented, not used). So: no local
  velocity and no traction scope for a Play-only game (tag "inconnue"); a Google Play chart gives a country, whose
  ratings are counted on the App Store storefront when the game is there.
- Play-only data used: developer (owner, inferred), realInstalls (already checked: always inside the public bucket),
  ratings (worldwide), release date of the listing, developer catalogue (size). Labelled "Google Play" everywhere
  (momentum basis "data (Google Play)", tag "source: Google Play", the why's input `traction_measured.source`).
- Owner of a Play-only game is the developer account, not researched: a studio that publishes under another name, or a
  group's sub-account, is not detected (e.g. "Agave Plus" read as a person, to check against Agave Games).
- Size from the Play developer page: capped at 40 listings; the best OTHER app's installs is a lower bound (bucket).
- Velocity scales: App Store items use ratings/day, Play-only items installs/day on their own log scale; the two are
  not calibrated against each other (Play-only games took 4 of 5 Publishing places on 8 Dec).
- Local storefront lookups now cover every game in its chart countries (App Store and Play charts): 751–989 lookups
  per run (young games daily, older games every 7 days), +~40 s.
- v1.1 run: 6.7 min, $0.054. Grounding check: 3 alerts, all on old cached "why" sentences of items outside the
  sections (CashFlicks "Short-drama", Garena "#92" whose top-grossing rank has moved since the why was written).

## v1.2 (8 Dec 2026): calibrated Play velocity

- The ratio compares App Store ratings on US+GB+FR with Play installs worldwide. Local games (TR/VN/KR) have almost no
  US+GB+FR ratings, so their pairs give a ratio near 0; the median keeps them from dominating, but a local Play-only
  game's equivalent ratings/day reads like "what an international game with those installs would show". This is
  an estimate (labelled), not a measure.
- Pair matching relies on the Play chart entry merged into the App Store item or play.py's match; a wrong match gives
  a wild ratio (Smash Fest! 3.7 ratings per install); the median absorbs it.
- Genres with < 5 pairs (Arcade, Strategy, Sports, Racing, ...) use the all-games median.
- The cap (2 Play-only games in the Publishing top 5) is a rule, not a measure: it stays until Play-only games have a
  traction scope.
- Agave Plus → Agave Games is inferred from app identifiers, not from a public source: revert in owners.yaml if a
  source says otherwise.

