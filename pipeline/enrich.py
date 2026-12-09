"""LLM enrichment with the LLM: taxonomy, judgements and one-line justifications.

Two tiers (8 Dec 2026):
  1. classify(): bulk classification (relevant, category, lever, levels, global-ready level, one-liner) of every
     item the pre-filter keeps, with CLASSIFY_MODEL, no "why" sentences. Cached on a STABLE input (the payload
     without the counts that move every day: ratings totals, chart ranks, HN points, traction), so an item is
     re-classified only when what it is changes (name, description, genre, publisher scale, measured lever, owner…).
  2. enrich(): the full judgement with the "why" sentences, with MODEL (Opus), ONLY for the items that enter a
     section (run.py calls it after a first build of the sections). Its result replaces the classification.

The LLM only classifies and writes text. It never produces the score: levels it returns
(e.g. monetization "high") are mapped to numbers in score.py.

Results are cached in data/cache/enrich.json keyed by item id + a hash of the exact input
sent, so unchanged items are never re-billed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel

from common import DATA, load_config, now_iso, parse_iso

MODEL = "claude-opus-5-5"
PROMPT_VERSION = "v16"   # audit 9 Dec 2026: no backstage sentence in why_voodoo (only the why rule changed)
# (v15, v1.3: candidate wording of why_voodoo)
# Irrelevant items from these versions are carried over unchanged: v4 and v5 only changed the lever list,
# the lever rules and the game taxonomy rules, none of which can make an out-of-scope item relevant.
CARRY_OVER_IRRELEVANT_FROM = ("v3", "v4", "v5")
# Any item (relevant or not) whose exact input is unchanged is carried over: v7-v9 only changed the rules for
# App Store chart items (and v9 adds verified funding), so the items they affect always get a different input.
CARRY_OVER_ANY_FROM = ("v6", "v7", "v8", "v9", "v10", "v11", "v12", "v13", "v14", "v15")
# v16 (audit) only changed the why rule (no backstage sentence): v15 judgements are carried over unchanged
# v15 (v1.3) only changed the wording rule of why_voodoo: v14 judgements are carried over unchanged (an entrant
# whose why has the old wording is re-written first, see why_wording_ok)
# v13 adds measured traction (US+GB+FR and local) and the global_ready judgement for young games on the Publishing
# path: those items get a new input and are re-classified; the others keep their v12 result (unchanged input).
# Cached results with lever "Publishing" but no global_ready are never carried over (they must be judged).
CARRY_OVER_ANY_CATEGORY_FROM = ("v12", "v13", "v14", "v15")
# v14 only adds the Google Play rule (items of source "googleplay", new): every other input is carried over.
# Measured traction changes every run: a cached result whose only difference is the traction block is reused while
# that block is younger than this, so daily runs do not re-bill every young game (the why then cites the counts
# "as of" the date sent, which is in the block).
TRACTION_REFRESH_DAYS = 7
# v1.3: a cached why that speaks for Voodoo or lacks the candidate label is never reused for a section entrant
WHY_PREFIXES = ("Publishing candidate:", "M&A candidate:", "Social candidate:", "New Apps candidate:", "Market signal:",
                "No clear Voodoo lever:", "Studios to watch candidate:", "Relationships candidate:")
_VOODOO_ACTS = re.compile(r"\b(Voodoo|we)\s+(would|could|should|will|can|might|may)\b|\bworth signing\b", re.I)
# v16 (audit, 9 Dec 2026): no backstage sentence about what the model was given ("input is thin beyond a tagline",
# "data provided"): a why states facts about the app, never about its input.
_BACKSTAGE = re.compile(r"\binput\b|\b(data|information|details?) (provided|given|supplied|sent)\b"
                        r"|\bbeyond (a|the|its) (tagline|title|description)\b|\b(only|just) (a|the|its) tagline\b", re.I)


def why_wording_ok(why: Optional[str]) -> bool:
    """Pure (tested): candidate label first, no sentence about what Voodoo would do, no backstage sentence."""
    w = (why or "").strip()
    return bool(w) and w.startswith(WHY_PREFIXES) and not _VOODOO_ACTS.search(w) and not _BACKSTAGE.search(w)
# v11 adds owner / top-grossing fields and their rules: only items carrying them get a new input.
# v10 only changed the lever of social apps (Social instead of M&A): those are never carried over.
# v12 changed the category of game-companion utilities and the lever of dating apps: games and dating apps are
# re-classified rather than carried over.
NO_CARRY_CATEGORIES = ("social app", "dating/friendship", "casual/puzzle game", "hybrid-casual game")
USAGE_LOG = DATA / "cache" / "usage.jsonl"
# USD per million tokens (the LLM API list prices, Dec 2026). Unknown models are logged without a cost.
# Haiku 5.5: prompts ≤ 100,000 tokens (ours are ~15k); above, $0.50 / $2.50 (docs, 8 Dec 2026).
PRICES = {"claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_write": 5.00, "cache_read": 0.20},
          "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
          "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write": 0.125, "cache_read": 0.01}}
# Sample of 20 cached Opus results (8 Dec 2026): Haiku 5.5 agreed on relevant 20/20, lever 20/20, category 17/20
# (casual Publishing candidates called "midcore"), global-ready 4/6, $0.004; Sonnet 5.5 agreed 20/20 on all four,
# 6/6 global-ready, $0.05. Category drives the category-fit score, so Haiku's misses can drop a Publishing candidate
# before Opus sees it → Sonnet.
CLASSIFY_MODEL = "claude-sonnet-5-5"
CLASSIFY_VERSION = "c1"
CLASSIFY_BATCH = 25
NO_LEVER = "No clear Voodoo lever"
BATCH_SIZE = 15
WORKERS = 4
CACHE_PATH = DATA / "cache" / "enrich.json"

Category = Literal[
    "hybrid-casual game", "casual/puzzle game", "midcore game", "social app", "dating/friendship",
    "consumer AI – creative", "consumer AI – companion", "consumer AI – utility", "learning",
    "health/wellness", "adtech/monetization tooling", "other",
]
Lever = Literal["UA / performance marketing", "Ad monetization", "Helix", "Publishing", "New Apps", "Social", "M&A",
                "Market signal", "No clear Voodoo lever"]


class MonetizationJudgement(BaseModel):
    level: Literal["high", "medium", "low", "unknown"]
    why: str


class OwnerJudgement(BaseModel):
    level: Literal["indie", "small", "mid", "large", "unknown"]
    why: str


class GlobalReady(BaseModel):
    level: Literal["yes", "no", "unknown"]
    why: str


class ItemEnrichment(BaseModel):
    id: str
    relevant: bool
    category: Category
    category_why: str
    one_liner: str
    monetization: MonetizationJudgement
    owner_scale: OwnerJudgement
    voodoo_lever: Lever
    why_voodoo: str
    global_ready: Optional[GlobalReady] = None


class BatchResult(BaseModel):
    results: List[ItemEnrichment]


SYSTEM = """You are an analyst on the Growth & M&A team of Voodoo, the Paris-based mobile games and apps publisher \
(hyper-casual and hybrid-casual games, a large in-house UA and ad-monetization machine, a publishing model for \
third-party studios, and consumer apps such as BeReal, bought pre-revenue and scaled with Voodoo's growth engine).

You receive a JSON list of items (products, apps, games, startups) seen in public sources. For EACH item return:

- id: copy it exactly.
- relevant: true only for consumer products (games, consumer apps, consumer AI apps, social/dating, learning, \
wellness) or for adtech/monetization tooling. false for developer tools, B2B SaaS, infrastructure, hardware, \
enterprise software, government or banking apps, and anything a mobile consumer publisher would not buy or publish.
- category: exactly one value from the fixed taxonomy. Use "other" when none fits. Game categories are strict:
  * A game category applies only to something actually playable as a game. Interactive toys, visualizations, \
simulations of real-world data, web experiments and demos are NOT games: use "other".
  * Utilities around games (solvers, timers, trackers, guides, cheats, scorekeepers) are not games: use "other".
  * Tools for making games are not games: "consumer AI – creative" if it is a consumer-facing AI creation app, otherwise "other".
  * "hybrid-casual game": simple core mechanic (arcade, runner, physics, io, idle, simple sports or action) with light \
progression or meta layers. Simple arcade, sports and action casual games go here.
  * "casual/puzzle game": puzzle, match, sort, merge, word, hidden-object, casual board or card games only.
  * "midcore game": deeper games (strategy, RPG, shooters, city builders, competitive fighting with depth).
- category_why: one short sentence explaining the category, based only on the input.
- one_liner: a neutral description of the product in at most 12 words, based only on the input.
- monetization: how much monetization headroom a publisher like Voodoo could add.
  high = ad- or IAP-friendly format with no visible monetization yet; medium = monetizable format but already \
monetized or unclear; low = format that is hard to monetize with ads/IAP; unknown = the input does not allow a judgement.
- owner_scale: who is behind the product. indie = solo maker or tiny team; small = small studio/startup; \
mid = established mid-size company; large = big tech or a major publisher (e.g. Google, Meta, TikTok/ByteDance, \
Microsoft, OpenAI, a top-10 game publisher). Use the developer/maker field and widely known public facts only; \
"unknown" when you cannot tell. This is an estimate and will be shown as one.
- voodoo_lever: the Voodoo lever MOST specific to this item, from this closed list:
  * "UA / performance marketing": Voodoo's paid user acquisition machine and playable/video ad creative production.
  * "Ad monetization": rewarded and interstitial ads, eCPM and fill-rate optimisation across games and apps.
  * "Helix": Voodoo's in-house ad network. It runs ad campaigns sold directly to advertisers inside Voodoo's own \
apps (e.g. BeReal), and aims to work directly with external game publishers, AppLovin-style. Programmatic demand \
goes through AppLovin mediation, not Helix. Helix is NOT a prototyping tool.
  * "Publishing": partnering with external studios to take hybrid-casual games from prototype to global launch.
  * "New Apps": Voodoo's zero-to-one team building mass-market consumer AI apps (social entertainment, fitness, health, learning).
  * "Social": Voodoo's social apps portfolio (BeReal, Wizz). Every relevant item in the "social app" or \
"dating/friendship" category takes "Social" rather than a generic "M&A".
  * Out of scope: a non-game product in category "other" or "consumer AI – utility" fits no Voodoo lever (New Apps \
covers only social entertainment, fitness, health and learning): "No clear Voodoo lever", whatever \
publisher_measured.lever says.
  * A solo developer (owner.type "individual") is never "M&A": publisher_measured.lever already applies this.
  * "M&A": buying an app or studio whose product is proven but whose growth or monetization is underexploited.
  * "Market signal": a hit from a large or established player. Not a target, but a trend benchmark.
  Rules for choosing between them:
  * Who is behind the product: for App Store and Google Play items, developer_or_maker is the PUBLISHER; for \
Product Hunt, BetaList and Hacker News items it is an individual maker, so there is no known publisher. Google Play \
items (source "googleplay") are chart items without publisher_measured: apply the rules for items NOT in the App \
Store charts; google_play_measured.installs is a public bucket ("1,000,000+"), cite it as such.
  * For items NOT in the App Store charts: "Market signal" when the product is a hit AND its owner is a giant: \
owner_scale "large", or a known game publisher (e.g. Playrix, Moon Active, Dream Games, \
Scopely, Supersonic, CrazyLabs, Rollic, SayGames, Homa, Kwalee, Azur Games, Century Games, Microfun) or big tech.
  * For items NOT in the App Store charts (Show HN, Product Hunt, BetaList), "Publishing" ONLY when it is a game, \
owner_scale is "indie" or "small" (never "unknown", "mid" or "large") and no known publisher is behind it.
  * App Store chart items come with "publisher_measured" (number of apps and total ratings of the publisher, measured on the \
App Store, with a size class). Use it, do not estimate: set owner_scale.level to "indie", "small" or "mid" when \
publisher_measured.scale is that value, and to "large" when it is "giant" or "known_group". For a relevant chart \
item, the lever is already decided from measured data in publisher_measured.lever: use exactly that value \
(exceptions: when it is "M&A" and the category is "social app" or "dating/friendship", use "Social"; when the \
category is "other" or "consumer AI – utility", use "No clear Voodoo lever"), and \
base why_voodoo on publisher_measured.lever_reason. "Publishing" there means Voodoo would sign the game, not buy \
the studio; "M&A" means the studio already has a real hit and a small catalogue. If the item is irrelevant, use \
"No clear Voodoo lever" as usual.
  * For items NOT in the App Store charts: "M&A" for an indie, small or mid owner whose product is already proven \
(strong traction) and whose growth or monetization looks underexploited from the input.
  * "No clear Voodoo lever": use it when no lever clearly applies. Never force a lever, and do not fall back on a \
generic one by default. Irrelevant items always get "No clear Voodoo lever".
- why_voodoo: ONE sentence (max 30 words) stating the measured facts that make the item a candidate for its lever. \
Start with the lever as a candidate label: "Publishing candidate:", "M&A candidate:", "Social candidate:", \
"New Apps candidate:", "Market signal:"; if the lever is "No clear Voodoo lever", start with "No clear Voodoo lever:" \
and say briefly why nothing applies. State facts only: never say what Voodoo would, could, should or will do (no \
"Voodoo would sign it", "Voodoo could scale it", "worth signing", "a studio to buy"). Never comment on the input \
itself or on what it lacks (no "input is thin", "the input only gives a tagline", "no data provided"): state the \
facts you have about the app and nothing else.
- global_ready: ONLY for a relevant game whose voodoo_lever is "Publishing" (null for every other item). Can the \
game be published worldwide as it is, or with a re-skin? level "yes" when ALL three hold: a universal core \
mechanic (no rules tied to one language), an adaptable theme (a local setting can be re-skinned), and no dependency \
on a local language, culture, humour, celebrities or real-world local knowledge for the gameplay itself (e.g. a \
word or trivia game in one language, a game about one country's daily life, slang or politics is "no"). "unknown" \
when the input does not tell (e.g. only a title). why: ONE line (max 20 words) naming the deciding element, from \
the input only.

Hard rules:
- Never invent facts: no download counts, revenue, funding, team size, ratings or dates that are not in the input.
- Ratings: cite a number of ratings or a ratings/day ONLY if that exact number is in the input, with its \
storefronts ("US+GB+FR" or the country of traction_measured.local). Never cite publisher_measured.best_app_ratings \
or ratings_total as the game's own ratings. When traction_measured.local beats the US+GB+FR velocity, the game is a \
local hit: say so with the local numbers and the country, "as of" traction_measured.measured_on.
- Funding: only "funding_verified" may be cited (amount, ticket, investors). When it is absent, say nothing about funding.
- "owner" (researched by hand) names who really owns the App Store account. When owner.type is "label", "group" or "publisher", name the owner in why_voodoo (e.g. "Combo, a label of Spyke Games"); funding_verified then belongs to that owner, say so. Never present such an account as a small independent studio.
- "top_grossing" (measured) means the game is in a top-grossing Games chart: never describe it, or its publisher, as having "no hit" or "no real hit yet"; cite its best rank and country.
- Each "why" must be grounded in the input fields; if the input is thin, say so ("Input only gives a tagline; …").
- For irrelevant items keep every field short; why_voodoo may say it is out of scope.
- Return exactly one result per input item, same ids."""


def _llm_input(item: dict) -> dict:
    """The exact, minimal payload sent to the LLM for one item (also the cache key)."""
    ex = item.get("_extra", {})
    payload = {
        "id": item["id"],
        "name": item["name"],
        "tagline": (item.get("tagline") or None) if not item.get("tagline_is_ai") else None,  # never our own AI text
        "source": item["source"],
        "also_seen_in": item.get("also_seen_in") or None,
        "developer_or_maker": ex.get("developer") or (ex.get("maker") if item["source"] != "hackernews" else None) or None,
        "genres": ex.get("genres") or None,
        "release_date": ex.get("release_date") or None,
        "description": (ex.get("summary") or ex.get("description") or ex.get("story_text") or "")[:500] or None,
        "product_url": ex.get("product_url") or None,
        "hn_points": item["metrics"].get("hn_points"),
        "ph_category_feeds": ex.get("ph_feeds") or None,
    }
    pd = item.get("publisher_data")
    if pd:  # measured on the App Store (iTunes Lookup API)
        payload["publisher_measured"] = {"seller_name": pd["seller_name"], "apps_count": pd["apps_count"],
                                         "ratings_total": pd["ratings_total"], "scale": pd["scale"],
                                         "best_app": pd.get("top_app_name"), "best_app_ratings": pd.get("max_app_ratings"),
                                         "lever": (pd.get("lever_rule") or {}).get("lever"),
                                         "lever_reason": (pd.get("lever_rule") or {}).get("why")}
    o = item.get("owner") or {}
    if pd and o.get("status") == "resolved":
        payload["owner"] = {"name": o["owner"], "type": o["type"], "country": o.get("country")}
    g = item["metrics"].get("top_grossing")
    if g:
        payload["top_grossing"] = {"best_rank": g["best_rank"], "country": g["country"]}
    if pd and pd.get("grossing_apps"):
        payload.setdefault("publisher_measured", {})["apps_in_top_grossing"] = \
            [{"name": a["name"], "best_rank": a["best_rank"], "country": a["country"]} for a in pd["grossing_apps"][:3]]
    if item["source"] == "googleplay":    # measured on Google Play (chart entry + listing details)
        pc = item["metrics"].get("play_charts") or {}
        best = min(pc.items(), key=lambda kv: kv[1]["rank"]) if pc else None
        payload["google_play_measured"] = {"installs": ex.get("play_installs"),
                                           "best_chart": f"#{best[1]['rank']} {best[0][3:]}" if best else None}
    t = traction(item)
    if t:
        payload["traction_measured"] = t
    f = item.get("funding") or {}
    if f.get("status") == "verified":  # only verified funding is ever sent; unknown funding is simply absent
        payload["funding_verified"] = {"total_usd": f["total_usd"], "ticket": f["ticket"],
                                       "key_investors": f["key_investors"]}
        if f["total_usd"] is None:     # 9 Dec 2026: a verified round with an undisclosed amount (never estimated)
            payload["funding_verified"]["rounds"] = [
                {"date": str(r.get("date")), "type": r.get("type") or r.get("label"),
                 "amount": r.get("amount_text") or "undisclosed", "investors": (r.get("lead") or []) + (r.get("others") or [])}
                for r in f.get("rounds") or []]
        if f.get("matched_via") == "owner":
            payload["funding_verified"]["funded_entity"] = f["funded_entity"]
    return {k: v for k, v in payload.items() if v not in (None, [], "")}


def traction(item: dict) -> Optional[dict]:
    """Measured ratings of a young game on the Publishing path (publisher_measured.lever "Publishing", released less
    than sections.publishing.max_age_days ago): US+GB+FR and, where the game is charted outside that base, local."""
    v, pd = item.get("velocity") or {}, item.get("publisher_data") or {}
    age = v.get("days_since_release")
    max_age = load_config("scoring.yaml")["sections"]["publishing"]["max_age_days"]
    pv = item.get("play_velocity")
    if item.get("source") == "googleplay" and pv:     # v1.1: Play-only game, measured on Google Play only
        out = {"source": "Google Play (no App Store listing used)", "measured_on": (pv.get("measured_at") or "")[:10] or None,
               "days_since_release": pv["days_since_release"], "google_play_real_installs": pv["real_installs"],
               "google_play_installs_per_day": pv["installs_per_day"],
               "google_play_ratings_worldwide": pv.get("ratings_worldwide"),
               "google_play_ratings_per_day": pv.get("ratings_per_day")}
        if pv.get("recent"):
            out["google_play_recent"] = {k: pv["recent"][k] for k in ("installs_per_day", "ratings_per_day", "interval_days")}
        pp = item.get("play_publisher")
        if pp:
            out["google_play_developer_size"] = {"scale": pp["scale"], "apps": pp["apps"],
                                                 "best_other_app_installs": pp["best_other_installs"]}
        return {k: x for k, x in out.items() if x is not None}
    if age is None or age > max_age or (pd.get("lever_rule") or {}).get("lever") != "Publishing":
        return None
    out = {"measured_on": (v.get("measured_at") or "")[:10] or None, "days_since_release": age,
           "ratings_us_gb_fr": v.get("app_ratings"), "ratings_per_day_us_gb_fr": v.get("ratings_per_day")}
    if v.get("recent"):
        out["recent_ratings_per_day_us_gb_fr"] = v["recent"]["ratings_per_day"]
    loc = {cc.upper(): {"ratings": r["ratings"], "ratings_per_day": r["ratings_per_day"],
                        **({"recent_ratings_per_day": r["recent"]["ratings_per_day"]} if r.get("recent") else {})}
           for cc, r in (v.get("local") or {}).items()}
    if loc:
        out["local"] = loc
    return out


def _without_traction(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k != "traction_measured"}


def _key(payload: dict, version: str = PROMPT_VERSION) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False) + version + MODEL
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _load_cache() -> Dict[str, dict]:
    return json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}


def _save_cache(cache: Dict[str, dict]) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))


def _call(client, batch: List[dict]) -> List[ItemEnrichment]:
    import anthropic  # noqa: F401  (imported lazily so score-only runs need no SDK)

    resp = client.beta.messages.parse(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "medium"},
        system=SYSTEM,
        messages=[{"role": "user", "content": json.dumps(batch, ensure_ascii=False)}],
        output_format=BatchResult,
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"refusal: {getattr(resp, 'stop_details', None)}")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("max_tokens reached; lower BATCH_SIZE")
    return resp.parsed_output.results, _usage(resp)


def _usage(resp) -> dict:
    u = resp.usage
    out = {"model": resp.model,
           "input_tokens": u.input_tokens or 0,
           "output_tokens": u.output_tokens or 0,
           "cache_write_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
           "cache_read_tokens": getattr(u, "cache_read_input_tokens", 0) or 0}
    p = PRICES.get(resp.model)
    out["cost_usd"] = None if p is None else round(
        (out["input_tokens"] * p["input"] + out["output_tokens"] * p["output"]
         + out["cache_write_tokens"] * p["cache_write"] + out["cache_read_tokens"] * p["cache_read"]) / 1e6, 4)
    return out


def _add_usage(total: dict, u: dict) -> None:
    for k in ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens"):
        total[k] = total.get(k, 0) + u[k]
    if u["cost_usd"] is None:
        total["cost_unknown_calls"] = total.get("cost_unknown_calls", 0) + 1
    else:
        total["cost_usd"] = round(total.get("cost_usd", 0) + u["cost_usd"], 4)
    total.setdefault("models", [])
    if u["model"] not in total["models"]:
        total["models"].append(u["model"])


def enrich(items: List[dict], *, offline: bool = False) -> dict:
    """Full judgement with "why" sentences (MODEL) for `items` (the section entrants). Returns stats."""
    cache = _load_cache()
    todo, stats = [], {"cached": 0, "called": 0, "failed": 0, "skipped_offline": 0}
    for it in items:
        payload = _llm_input(it)
        k = _key(payload)
        hit = cache.get(it["id"])
        if hit and hit.get("data") and hit["data"].get("tier") != "classification" \
                and hit["data"].get("prompt_version") != PROMPT_VERSION \
                and not why_wording_ok(hit["data"].get("why_voodoo")):    # once per item: never a re-billing loop
            todo.append((it, payload, k))            # v1.3: regenerated (old wording), then reviewed
            stats["regenerated_wording"] = stats.get("regenerated_wording", 0) + 1
            continue
        needs_gr = bool(hit) and hit["data"].get("voodoo_lever") == "Publishing" and not hit["data"].get("global_ready")
        older = [v for v in CARRY_OVER_ANY_FROM if v not in CARRY_OVER_ANY_CATEGORY_FROM]
        full = hit and hit.get("data") and hit["data"].get("tier") != "classification" and hit["data"].get("input_sent_on")
        # v1.1 fix: a classification-only result (no "why") is never reused as a full judgement
        is_full = bool(hit and hit.get("data") and hit["data"].get("tier") != "classification")
        if hit and hit.get("key") == k:
            it["llm"] = hit["data"]
            stats["cached"] += 1
        elif full and hit.get("class_key") == _class_key(payload) \
                and (parse_iso(now_iso()) - parse_iso(hit["data"]["input_sent_on"])).days < TRACTION_REFRESH_DAYS:
            # 8 Dec 2026: same item (stable input unchanged), only daily counts moved: the why is kept for up to
            # TRACTION_REFRESH_DAYS and cites its counts "as of" the date they were sent (input_sent keeps them)
            it["llm"] = dict(hit["data"], traction_as_of=hit["data"]["input_sent_on"][:10])
            stats["cached_as_of"] = stats.get("cached_as_of", 0) + 1
        elif hit and is_full and "traction_measured" in payload \
                and hit.get("traction_key") in {_key(_without_traction(payload), v) for v in (PROMPT_VERSION, "v13", "v14", "v15")} \
                and hit.get("traction_sent_on") and (parse_iso(now_iso()) - parse_iso(hit["traction_sent_on"])).days \
                < TRACTION_REFRESH_DAYS:
            it["llm"] = dict(hit["data"], traction_as_of=hit["traction_sent_on"][:10])
            stats["cached_traction_as_of"] = stats.get("cached_traction_as_of", 0) + 1
        elif hit and is_full and not needs_gr and (
                any(hit.get("key") == _key(payload, v) for v in CARRY_OVER_ANY_CATEGORY_FROM)
                or (hit["data"].get("category") not in NO_CARRY_CATEGORIES
                    and any(hit.get("key") == _key(payload, v) for v in older))):
            data = dict(hit["data"])
            data["carried_over_from"] = next(v for v in CARRY_OVER_ANY_FROM if hit["key"] == _key(payload, v))
            it["llm"] = data
            cache[it["id"]] = {**hit, "key": k, "data": data}
            stats["carried_over"] = stats.get("carried_over", 0) + 1
        elif (hit and hit["data"].get("relevant") is False
              and any(hit.get("key") == _key(payload, v) for v in CARRY_OVER_IRRELEVANT_FROM)):
            data = dict(hit["data"])
            data["voodoo_lever"] = NO_LEVER          # irrelevant items have no lever by definition (v4 rule)
            data["carried_over_from"] = next(v for v in CARRY_OVER_IRRELEVANT_FROM if hit["key"] == _key(payload, v))
            it["llm"] = data
            cache[it["id"]] = {**hit, "key": k, "data": data}
            stats["carried_over"] = stats.get("carried_over", 0) + 1
        else:
            todo.append((it, payload, k))

    if todo and offline:
        stats["skipped_offline"] = len(todo)
        return stats
    if not todo:
        return stats

    import anthropic

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY, or an `ant auth login` profile
    batches = [todo[i:i + BATCH_SIZE] for i in range(0, len(todo), BATCH_SIZE)]
    print(f"  enrich: {stats['cached']} cached, {len(todo)} to call in {len(batches)} batches ({MODEL})", flush=True)

    p_of = {it["id"]: p for it, p, _ in todo}

    def run(batch):
        return batch, _call(client, [p for _, p, _ in batch])

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(run, b): b for b in batches}
        for fut in as_completed(futures):
            batch = futures[fut]
            try:
                _, (results, usage) = fut.result()
                _add_usage(stats.setdefault("usage", {}), usage)
            except Exception as exc:  # a failed batch leaves its items un-enriched (score shows n/a)
                stats["failed"] += len(batch)
                print(f"  ✗ enrich batch failed: {str(exc)[:200]}")
                continue
            done_batches = stats.setdefault("batches_done", 0) + 1
            stats["batches_done"] = done_batches
            print(f"  enrich [{MODEL}] batch {done_batches}/{len(batches)} · {len(batch)} items · "
                  f"cumulative ${stats['usage'].get('cost_usd', 0):.3f}", flush=True)
            by_id = {r.id: r for r in results}
            for it, _, k in batch:
                r = by_id.get(it["id"])
                if r is None:
                    stats["failed"] += 1
                    continue
                data = r.model_dump()
                data.pop("id")
                data["model"] = MODEL
                data["prompt_version"] = PROMPT_VERSION
                data["generated_at"] = now_iso()
                data["input_sent_on"] = now_iso()
                data["input_sent"] = p_of[it["id"]]          # the counts this why may cite (grounding, "as of")
                it["llm"] = data
                cache[it["id"]] = {"key": k, "data": data, "class_key": _class_key(p_of[it["id"]]),
                                   "classes": kept_classes(cache.get(it["id"]))}
                p = next(p for i2, p, _ in batch if i2 is it)
                if "traction_measured" in p:
                    data["traction_sent"] = p["traction_measured"]
                    cache[it["id"]].update(traction_key=_key(_without_traction(p)), traction_sent_on=now_iso())
                stats["called"] += 1
            _save_cache(cache)
    if stats.get("usage"):
        USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(USAGE_LOG, "a") as f:
            f.write(json.dumps({"at": now_iso(), "prompt_version": PROMPT_VERSION, "items": stats["called"],
                                **stats["usage"]}) + "\n")
    return stats


def has_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or os.environ.get("ANTHROPIC_PROFILE") or os.path.isdir(os.path.expanduser("~/.config/anthropic")))


# ---------------------------------------------------------------- tier 1: bulk classification (no "why" sentences)

class ItemClass(BaseModel):
    id: str
    relevant: bool
    category: Category
    one_liner: str
    monetization: Literal["high", "medium", "low", "unknown"]
    owner_scale: Literal["indie", "small", "mid", "large", "unknown"]
    voodoo_lever: Lever
    global_ready: Optional[Literal["yes", "no", "unknown"]] = None


class ClassBatch(BaseModel):
    results: List[ItemClass]


CLASSIFY_SYSTEM = SYSTEM + """

CLASSIFICATION MODE: return ONLY the fields of the output schema, for every item: id, relevant, category, one_liner, \
monetization (the level only), owner_scale (the level only), voodoo_lever, global_ready (the level only, null unless \
the rule above asks for it). No "why" sentences: they are written later, for a few items, by another step."""

VOLATILE = ("hn_points", "traction_measured")


def _stable(payload: dict) -> dict:
    """The classification input: the payload without the counts that move every day."""
    p = {k: v for k, v in payload.items() if k not in VOLATILE}
    if "publisher_measured" in p:
        p["publisher_measured"] = {k: v for k, v in p["publisher_measured"].items()
                                   if k not in ("ratings_total", "best_app_ratings", "apps_in_top_grossing")}
    if "top_grossing" in p:
        p["top_grossing"] = {"country": p["top_grossing"]["country"]}
    if "google_play_measured" in p:
        p["google_play_measured"] = {"installs": p["google_play_measured"].get("installs")}
    return p


# 9 Dec 2026 fix (--no-fetch replay differed from its fetch run): an item classified on one input (owner = the
# App Store seller) and then written up by Opus on another (owner found through its Google Play listing) lost its
# classification when the Opus result replaced the cache entry, so the replay (and the next run) found no cached
# result for the first input: offline it became "not relevant", online it was classified again (billed).
# The earlier classifications are now kept by their input key and reused only for that exact input.
MAX_KEPT_CLASSES = 3


def kept_classes(prev: Optional[dict]) -> Dict[str, dict]:
    """Pure (tested): the classifications of a cache entry, by class key, to keep when the entry is replaced."""
    prev = prev or {}
    out = dict(prev.get("classes") or {})
    if prev.get("class_key") and prev.get("class"):
        out[prev["class_key"]] = prev["class"]
    return dict(list(out.items())[-MAX_KEPT_CLASSES:])


def class_for(hit: Optional[dict], ck: str) -> Optional[dict]:
    """Pure (tested): a kept classification of exactly this input (class key), else None."""
    return ((hit or {}).get("classes") or {}).get(ck)


def _class_key(payload: dict) -> str:
    raw = json.dumps(_stable(payload), sort_keys=True, ensure_ascii=False) + CLASSIFY_VERSION
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _as_llm(c: ItemClass, model: str) -> dict:
    """Same shape as a full result, the "why" fields left empty (never invented)."""
    return {"relevant": c.relevant, "category": c.category, "category_why": "", "one_liner": c.one_liner,
            "monetization": {"level": c.monetization, "why": ""}, "owner_scale": {"level": c.owner_scale, "why": ""},
            "voodoo_lever": c.voodoo_lever, "why_voodoo": "",
            "global_ready": {"level": c.global_ready, "why": ""} if c.global_ready else None,
            "tier": "classification", "model": model, "generated_at": now_iso()}


def _call_class(client, batch: List[dict], model: str):
    kw = {} if "haiku" in model else {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}  # no Haiku fallback
    resp = client.beta.messages.parse(
        model=model, max_tokens=16000, output_config={"effort": "low"}, system=CLASSIFY_SYSTEM,
        messages=[{"role": "user", "content": json.dumps(batch, ensure_ascii=False)}],
        output_format=ClassBatch, **kw)
    if resp.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"stop_reason {resp.stop_reason}")
    return resp.parsed_output.results, _usage(resp)


def classify(items: List[dict], *, offline: bool = False, model: str = CLASSIFY_MODEL) -> dict:
    """Tier 1 for every item not pre-filtered. Reuses, in this order: a full (Opus) result still valid for the
    exact input (enrich() rules), then any cached result whose stable input is unchanged."""
    cache = _load_cache()
    stats = {"cached": 0, "called": 0, "failed": 0, "skipped_offline": 0}
    todo = []
    for it in items:
        pf = it.get("prefilter")
        hit = cache.get(it["id"])
        if pf and not pf.get("keep_llm"):
            continue
        if pf and pf.get("keep_llm") and hit:
            it["llm"] = dict(hit["data"], prefilter_kept=True)
            stats["cached"] += 1
            continue
        payload = _llm_input(it)
        ck = _class_key(payload)
        legacy = hit and not hit.get("class_key") and hit.get("data") and (
            any(hit.get("key") == _key(payload, v) for v in CARRY_OVER_ANY_FROM)
            or hit.get("traction_key") in {_key(_without_traction(payload), v) for v in (PROMPT_VERSION, "v13", "v14", "v15")})
        if hit and hit.get("key") == _key(payload):            # full result, exact input
            it["llm"] = hit["data"]
            stats["cached"] += 1
        elif legacy:                                           # full result of an earlier prompt, same input
            it["llm"] = dict(hit["data"], full_result_input_changed=True)
            cache[it["id"]] = {**hit, "class_key": ck}
            stats["cached"] += 1
        elif hit and hit.get("class_key") == ck:               # same item, only daily counts moved
            it["llm"] = dict(hit.get("class") or hit["data"])
            if hit.get("class") is None:
                it["llm"]["full_result_input_changed"] = True  # its why may cite older counts: rewritten if it enters
            stats["cached"] += 1
        elif class_for(hit, ck):                               # kept classification of this exact input
            it["llm"] = dict(class_for(hit, ck))
            stats["cached"] += 1
        else:
            todo.append((it, payload, ck))
    _save_cache(cache)
    if todo and offline:
        stats["skipped_offline"] = len(todo)
        return stats
    if not todo:
        return stats
    import anthropic
    client = anthropic.Anthropic()
    batches = [todo[i:i + CLASSIFY_BATCH] for i in range(0, len(todo), CLASSIFY_BATCH)]
    print(f"  classify: {stats['cached']} cached, {len(todo)} to call in {len(batches)} batches ({model})", flush=True)
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(_call_class, client, [p for _, p, _ in b], model): b for b in batches}
        for fut in as_completed(futs):
            b = futs[fut]
            done += 1
            try:
                results, usage = fut.result()
                _add_usage(stats.setdefault("usage", {}), usage)
            except Exception as exc:
                stats["failed"] += len(b)
                print(f"  ✗ classify batch {done}/{len(batches)} failed: {str(exc)[:160]}", flush=True)
                continue
            by_id = {r.id: r for r in results}
            for it, _, ck in b:
                r = by_id.get(it["id"])
                if r is None:
                    stats["failed"] += 1
                    continue
                data = _as_llm(r, model)
                it["llm"] = data
                prev = cache.get(it["id"]) or {}
                cache[it["id"]] = {**prev, "class_key": ck, "class": data, "data": prev.get("data") or data,
                                   "classes": kept_classes(prev),
                                   "key": prev.get("key") if prev.get("data") else None}
                stats["called"] += 1
            print(f"  classify [{model}] batch {done}/{len(batches)} · {len(b)} items · "
                  f"cumulative ${(stats.get('usage') or {}).get('cost_usd', 0):.3f}", flush=True)
            _save_cache(cache)
    if stats.get("usage"):
        with open(USAGE_LOG, "a") as f:
            f.write(json.dumps({"at": now_iso(), "tier": "classify", "prompt_version": CLASSIFY_VERSION,
                                "items": stats["called"], **stats["usage"]}) + "\n")
    return stats
