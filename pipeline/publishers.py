"""Publisher size measured from the public iTunes Lookup API (free, no key).

For every App Store item:
  1. lookup?id=<app ids>            → artistId, artistName, sellerName   (exact match by app id, batched)
  2. lookup?id=<artist ids>&entity=software&limit=200
                                    → all apps of the publisher, with userRatingCount
Ratings are counted per storefront by Apple, so every count is measured on the SAME base for all items: the sum of
the US + GB + FR storefronts (`publisher_scale.storefronts`), each looked up by trackId / artistId.
Stored per publisher: sellerName, number of apps (union over the storefronts), total ratings (summed).
Then the size class (indie / small / mid / giant, or known_group / voodoo by name) is computed from thresholds in
config/scoring.yaml. Results are cached in data/cache/publishers.json for `cache_days`.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from common import DATA, http_json, load_config, now_iso, parse_iso, utcnow
from grossing import index as grossing_index
from owners import resolve as resolve_owner

LOOKUP = "https://itunes.apple.com/lookup"
CACHE_PATH = DATA / "cache" / "publishers.json"
RATINGS_SNAP_DIR = DATA / "snapshots" / "ratings"   # US+GB+FR ratings count per app, one file per run
PAUSE_S = 3.2          # iTunes allows ~20 calls/minute
APP_BATCH = 100
ARTIST_BATCH = 10
LIMIT = 200


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _load() -> dict:
    return json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {"apps": {}, "artists": {}}


def _save(c: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(c, indent=1, ensure_ascii=False, sort_keys=True))


def _fresh(entry: Optional[dict], days: int) -> bool:
    if days <= 0:
        return False
    if entry is not None and "apps_count" in entry and "max_app_ratings" not in entry:
        return False  # older cache format, without the per-app hit measure
    return bool(entry) and parse_iso(entry["fetched_at"]) > utcnow() - timedelta(days=days)


def _lookup_apps(ids: List[str], ccs: List[str]) -> Dict[str, dict]:
    """Per app: publisher ids from the first storefront that has it, ratings in every storefront (summed)."""
    out: Dict[str, dict] = {}
    for cc in ccs:
        for i in range(0, len(ids), APP_BATCH):
            d = http_json(LOOKUP, params={"id": ",".join(ids[i:i + APP_BATCH]), "country": cc})
            time.sleep(PAUSE_S)
            for r in d.get("results", []):
                if r.get("wrapperType") != "software":
                    continue
                e = out.setdefault(str(r["trackId"]), {
                    "artist_id": str(r["artistId"]), "artist_name": r.get("artistName"),
                    "seller_name": r.get("sellerName"), "seller_url": r.get("sellerUrl"),
                    "release_date": (r.get("releaseDate") or "")[:10] or None,
                    "primary_genre_id": str(r["primaryGenreId"]) if r.get("primaryGenreId") else None,
                    "primary_genre": r.get("primaryGenreName"),
                    "genre_ids": [str(g) for g in r.get("genreIds") or []], "genre_names": r.get("genres") or [],
                    "storefronts": list(ccs), "ratings_by_cc": {}, "avg_by_cc": {}, "fetched_at": now_iso()})
                e["ratings_by_cc"][cc] = int(r.get("userRatingCount") or 0)
                if r.get("averageUserRating") is not None:
                    e["avg_by_cc"][cc] = float(r["averageUserRating"])
    for e in out.values():
        e["app_ratings"] = sum(e["ratings_by_cc"].values())
        w = {c: e["ratings_by_cc"][c] for c in e["avg_by_cc"] if e["ratings_by_cc"].get(c)}
        e["rating_weighted"] = (round(sum(e["avg_by_cc"][c] * n for c, n in w.items()) / sum(w.values()), 2)
                                if w else None)
    return out


def _lookup_artists(ids: List[str], ccs: List[str]) -> Dict[str, dict]:
    def call(batch, cc):
        d = http_json(LOOKUP, params={"id": ",".join(batch), "entity": "software", "limit": LIMIT, "country": cc})
        time.sleep(PAUSE_S)
        apps: Dict[str, list] = {a: [] for a in batch}
        for r in d.get("results", []):
            a = str(r.get("artistId"))
            if r.get("wrapperType") == "software" and a in apps:
                apps[a].append(r)
        return apps, d.get("resultCount", 0)

    # artist -> trackId -> {"name", "game", "ratings": {cc: n}}
    acc: Dict[str, Dict[str, dict]] = {a: {} for a in ids}
    meta: Dict[str, dict] = {a: {"capped": False} for a in ids}
    for cc in ccs:
        for i in range(0, len(ids), ARTIST_BATCH):
            batch = ids[i:i + ARTIST_BATCH]
            apps, n = call(batch, cc)
            if len(batch) > 1 and n >= LIMIT:          # possibly truncated: redo one by one
                apps = {}
                for a in batch:
                    apps.update(call([a], cc)[0])
            for a, rows in apps.items():
                meta[a]["capped"] |= len(rows) >= LIMIT
                for r in rows:
                    meta[a].setdefault("seller_name", r.get("sellerName"))
                    meta[a].setdefault("artist_name", r.get("artistName"))
                    t = acc[a].setdefault(str(r["trackId"]), {
                        "name": r.get("trackName"), "ratings": {},
                        "game": "Games" in (r.get("genres") or []) or r.get("primaryGenreName") == "Games"})
                    t["ratings"][cc] = int(r.get("userRatingCount") or 0)
    out = {}
    for a, tracks in acc.items():
        tot = {k: sum(t["ratings"].values()) for k, t in tracks.items()}
        top = max(tot, key=tot.get, default=None)
        out[a] = {
            "apps_count": len(tracks),
            "games_count": sum(1 for t in tracks.values() if t["game"]),
            "max_app_ratings": tot[top] if top else 0,
            "top_app_name": tracks[top]["name"] if top else None,
            "apps_count_capped": meta[a]["capped"],
            "ratings_total": sum(tot.values()),
            "seller_name": meta[a].get("seller_name"), "artist_name": meta[a].get("artist_name"),
            "storefronts": list(ccs), "fetched_at": now_iso(),
        }
    return out


def classify(stats: dict, cfg: dict, known: dict, portfolio: dict) -> dict:
    """Size class from measured numbers. Returns {"scale", "why", "matched"}."""
    names = {_norm(stats.get("seller_name")), _norm(stats.get("artist_name"))} - {""}
    for entry in portfolio.get("publishers", []):
        if names & {_norm(a) for a in entry["aliases"]}:
            return {"scale": "voodoo", "matched": entry["name"], "why": f"Publisher is {entry['name']} (Voodoo)."}
    for entry in known.get("groups", []):
        if names & {_norm(a) for a in entry["aliases"]}:
            return {"scale": "known_group", "matched": entry["name"],
                    "why": f"Publisher belongs to {entry['name']}, an established group."}
    n, r = stats["apps_count"], stats["ratings_total"]
    for scale in ("indie", "small", "mid"):
        t = cfg[scale]
        if n <= t["max_apps"] and r <= t["max_ratings_total"]:
            return {"scale": scale, "matched": None,
                    "why": f"{n} apps and {r:,} ratings in total on the {stats['country']} App Stores "
                           f"(≤ {t['max_apps']} apps and ≤ {t['max_ratings_total']:,} ratings → {scale})."}
    return {"scale": "giant", "matched": None,
            "why": f"{n} apps and {r:,} ratings in total on the {stats['country']} App Stores "
                   f"(above the mid-size thresholds → giant)."}


def ticket(total_usd: Optional[float], cfg: dict) -> str:
    if total_usd is None:
        return "unknown"
    if total_usd < cfg["small_below_usd"]:
        return "small ticket"
    if total_usd > cfg["large_above_usd"]:
        return "large ticket (BeReal-scale)"
    return "mid ticket"


def funding_for(seller: Optional[str], fcfg: dict, tcfg: dict, owner: Optional[str] = None) -> dict:
    """Verified funding from config/funding.yaml, or status "unknown". Never estimated.
    The OWNER group (config/owners.yaml) is looked up first, then the App Store seller name: funding belongs to the
    company that owns the account (e.g. Spyke Games for the seller "Combo Yazilim")."""
    for name, via in ((owner, "owner"), (seller, "seller")):
        n = _norm(name)
        e = next((e for e in fcfg.get("publishers", []) if n and n in {_norm(a) for a in e["aliases"] + [e["name"]]}),
                 None)
        if e:
            return {"status": "verified", "total_usd": e["total_usd"], "ticket": ticket(e["total_usd"], tcfg),
                    "funded_entity": e["name"], "matched_via": via,
                    "key_investors": e.get("key_investors", []),
                    "rounds": [{**r, "date": str(r.get("date"))} for r in e.get("rounds", [])],
                    "sources": e.get("sources", []), "checked_at": str(e.get("checked_at"))}
    n = _norm(seller)
    hit = next((c for c in fcfg.get("checked_not_found", []) if _norm(c["seller"]) == n), None)
    if hit:   # searched by hand (Specter + trade press): no_rounds (in Specter, no round) or not_in_specter
        return {"status": hit["status"], "total_usd": None, "ticket": "unknown", "note": hit["note"]}
    return {"status": "not_checked", "total_usd": None, "ticket": "unknown",
            "note": "Not checked yet (Specter integration: phase 4)."}


def is_game(item: dict) -> bool:
    m = item["metrics"]
    charts = {**(m.get("charts") or {}), **(m.get("discovery_charts") or {})}
    if m.get("publishing_charts"):          # deep Games / Games sub-genre charts (Publishing discovery)
        return True
    return any(k.endswith("-games") for k in charts)  # discovery "-social" charts are not games or "Games" in (item["_extra"].get("genres") or [])


def chart_lever(item: dict, s: dict, cfg: dict, tcfg: Optional[dict] = None) -> Optional[dict]:
    """Lever of an App Store chart item, decided from measured publisher data and verified funding only."""
    return _chart_lever(item, s, cfg)


def established_app_override(item: dict, rule: Optional[dict], days_out: Optional[int], ratings: int,
                             ea: dict) -> Optional[dict]:
    """Any publisher: a non-game app older than min_age_days with more than min_ratings (US+GB+FR) is a market
    benchmark → Market signal."""
    if rule and rule["lever"] != "Market signal" and not is_game(item) \
            and days_out is not None and days_out > ea["min_age_days"] and ratings > ea["min_ratings"]:
        return {"lever": "Market signal",
                "why": (f"Established non-game app: {days_out:,} days since release (> {ea['min_age_days']:,}) "
                        f"and {ratings:,} ratings on US+GB+FR (> {ea['min_ratings']:,}): a market "
                        f"benchmark, not a target, whatever the publisher.")}
    return rule


def individual_override(item: dict, rule: Optional[dict], owner: dict, s: dict) -> Optional[dict]:
    """A solo developer (a person, not a company) is never M&A: Publishing for a game, else no clear lever."""
    if not rule or rule["lever"] != "M&A" or owner.get("status") != "resolved" or owner.get("type") != "individual":
        return rule
    game = is_game(item)
    return {"lever": "Publishing" if game else "No clear Voodoo lever", "override": "individual",
            "why": f"Solo developer ({owner['owner']}: a person, not a company): never M&A; "
                   + ("Voodoo would sign the game." if game else "not a game, so no clear lever.")
                   + f" Measured: {s['apps_count']} apps, {s['ratings_total']:,} ratings (US+GB+FR)."}


def refresh_lever_rule(item: dict, scoring: dict) -> bool:
    """Audit fix (9 Dec 2026): the lever rule is computed with the owner known at the publisher lookup. When a
    person-named seller is later found to publish under a company (copyright line, matched Google Play developer),
    the solo-developer override no longer applies: the written rule is applied again with the current owner (a
    top-grossing app is then a real hit, as for any studio). Returns True when the rule changed."""
    s, o = item.get("publisher_data"), item.get("owner") or {}
    rule = (s or {}).get("lever_rule")
    if not rule or rule.get("override") != "individual" or o.get("type") == "individual":
        return False
    v = item.get("velocity") or {}
    new = chart_lever(item, s, scoring["chart_levers"])
    new = established_app_override(item, new, v.get("days_since_release"), v.get("app_ratings") or 0,
                                   scoring["chart_levers"]["established_app"])
    new = individual_override(item, new, o, s)
    s["lever_rule"] = new
    s["lever_rule_refreshed"] = f"owner is now {o.get('owner')} ({o.get('type')}): solo-developer rule dropped"
    return new != rule


def _chart_lever(item: dict, s: dict, cfg: dict) -> Optional[dict]:
    scale = s["scale"]
    if scale == "voodoo":
        return None
    if scale in ("giant", "known_group"):
        return {"lever": "Market signal", "why": f"Publisher is {scale.replace('_', ' ')}: a trend benchmark, not a target."}
    if not is_game(item):
        return {"lever": "M&A", "why": f"Non-game chart app from a {scale} publisher."}
    ma, pub = cfg["ma"], cfg["publishing"]
    gross = s.get("grossing_apps") or []
    # A real hit = enough ratings on US+GB+FR, OR any app of the publisher in a top-grossing Games chart
    hit = s["max_app_ratings"] > ma["min_hit_ratings"] or bool(gross)
    if hit and s["apps_count"] <= ma["max_apps"]:
        g = min(gross, key=lambda a: a["best_rank"]) if gross else None
        proof = (f"{g['name']}: #{g['best_rank']} top-grossing Games {g['country']}" if g and
                 s["max_app_ratings"] <= ma["min_hit_ratings"] else
                 f"{s['top_app_name']}: {s['max_app_ratings']:,} ratings > {ma['min_hit_ratings']:,} on US+GB+FR"
                 + (f"; {g['name']} #{g['best_rank']} top-grossing Games {g['country']}" if g else ""))
        return {"lever": "M&A",
                "why": f"Studio already has a real hit ({proof}) and a small catalogue ({s['apps_count']} apps ≤ {ma['max_apps']})."}
    raised = (item.get("funding") or {}).get("total_usd")
    no_hit = (f"no real hit yet (best app {s['max_app_ratings']:,} ratings ≤ {ma['min_hit_ratings']:,} on US+GB+FR, "
              f"no app in a top-grossing chart)")
    if not hit and scale in ("indie", "small") and (raised is None or raised < pub["max_funding_usd"]):
        # 9 Dec 2026 (asked by the user): "no funding round found" only when the studio was searched and has no
        # round (no_rounds); no amount for any other reason is "funding unknown", never read as unfunded
        money = (f"${raised/1e6:.2f}M raised < ${pub['max_funding_usd']/1e6:.0f}M" if raised is not None
                 else "no funding round found" if (item.get("funding") or {}).get("status") == "no_rounds"
                 else "funding unknown")
        return {"lever": "Publishing",
                "why": (f"Small studio ({scale}: {s['apps_count']} apps, {s['ratings_total']:,} ratings in total), "
                        f"{no_hit}, {money}: Voodoo would sign the game, not the studio.")}
    if hit:
        reason = f"has a hit but a large catalogue ({s['apps_count']} apps > {ma['max_apps']})"
    else:
        why_not = [f"scale {scale}"] if scale not in ("indie", "small") else []
        why_not += [f"${raised/1e6:.2f}M raised ≥ ${pub['max_funding_usd']/1e6:.0f}M"] if raised and raised >= pub["max_funding_usd"] else []
        reason = f"{no_hit}, and not a small unfunded studio ({', '.join(why_not)})"
    return {"lever": "No clear Voodoo lever", "why": f"Neither Publishing nor M&A: {reason}."}


def genre_key(app: dict) -> Optional[Tuple[str, str]]:
    """Most specific App Store genre: the first Games sub-genre (7001-7099) for a game, else the primary genre."""
    ids, names = app.get("genre_ids") or [], app.get("genre_names") or []
    for i, g in enumerate(ids):
        if g.isdigit() and 7000 <= int(g) <= 7099:
            return g, (names[i] if i < len(names) else g)
    pg = app.get("primary_genre_id")
    return (pg, app.get("primary_genre") or pg) if pg else None


def chart_countries(it: dict) -> List[str]:
    """Countries of every chart where the item was found: App Store ("us-pub-games") and, since v1.1, Google Play
    ("gp:tr:topselling_free:GAME") and the social charts."""
    m = it["metrics"]
    out = set()
    for f in ("charts", "discovery_charts", "publishing_charts", "social_charts", "play_charts"):
        for k in (m.get(f) or {}):
            out.add(k.split(":")[1] if k.startswith("gp:") else k.split("-")[0])
    return sorted(out)


def is_game_app(app: Optional[dict]) -> bool:
    return bool(app) and "6014" in [str(g) for g in (app.get("genre_ids") or [])]


def local_velocity(store: List[dict], cache: dict, stats: dict, prev_snaps: list, now_dt, min_gap: float,
                   offline: bool = False) -> None:
    """Ratings in the storefront(s) of the charts where an app was found, outside the US+GB+FR base (in the base,
    the summed count already includes them). Sets velocity["local"] and velocity["local_best"]. The Publishing /
    Studios to watch velocity reads local_best; M&A, Social and the Voodoo Fit score never do. Young apps are
    measured every run and snapshotted as "cc:app_id"; since v1.1 older GAMES are looked up too (cached
    old_cache_days), for the traction-scope tag only, and the chart countries include Google Play charts."""
    lcfg = load_config("scoring.yaml")["sections"]["publishing"].get("local_velocity") or {}
    if not lcfg.get("enabled"):
        return
    base = set(load_config("scoring.yaml")["publisher_scale"]["storefronts"])
    old_days = lcfg.get("old_cache_days", 0)
    loc = cache.setdefault("local", {})

    def fresh(key: str) -> bool:
        e = loc.get(key)
        return bool(e) and old_days > 0 and (now_dt - parse_iso(e["fetched_at"])).total_seconds() / 86400 < old_days
    want: Dict[str, List[str]] = {}
    for it in store:
        v = it.get("velocity") or {}
        age = v.get("days_since_release")
        young = age is not None and age <= lcfg["max_age_days"]
        aid = str(it["_extra"]["app_id"])
        if not young and not is_game_app(cache["apps"].get(aid)):
            continue
        for cc in chart_countries(it):
            if cc not in base and (young or offline or not fresh(f"{cc}:{aid}")):
                want.setdefault(cc, []).append(aid)
    snap = {}
    if offline:   # replay (--no-fetch / --offline): no lookup; "measured this run" = stamped at the run clock
        for cc, ids in want.items():
            for a in set(ids):
                e = loc.get(f"{cc}:{a}")
                if e and parse_iso(e["fetched_at"]) >= now_dt:
                    snap[f"{cc}:{a}"] = e["ratings"]
        want = {}
    for cc, ids in want.items():
        ids = sorted(set(ids))
        try:
            for i in range(0, len(ids), APP_BATCH):
                d = http_json(LOOKUP, params={"id": ",".join(ids[i:i + APP_BATCH]), "country": cc})
                time.sleep(PAUSE_S)
                for r in d.get("results", []):
                    if r.get("wrapperType") == "software":
                        loc[f"{cc}:{r['trackId']}"] = {"ratings": int(r.get("userRatingCount") or 0),
                                                       "avg": r.get("averageUserRating"), "fetched_at": now_iso()}
            stats["local_looked_up"] = stats.get("local_looked_up", 0) + len(ids)
        except Exception as exc:
            stats["errors"].append(f"local {cc}: {exc}")
        for a in ids:     # only counts measured now (a failed batch keeps its older value out of the snapshot)
            e = loc.get(f"{cc}:{a}")
            if e and parse_iso(e["fetched_at"]) >= now_dt:
                snap[f"{cc}:{a}"] = e["ratings"]
    if snap and not offline:      # same per-run snapshot file as the US+GB+FR counts, keys "cc:app_id"
        f = RATINGS_SNAP_DIR / f"{now_dt:%Y-%m-%dT%H%M}.json"
        cur = json.loads(f.read_text()) if f.exists() else {}
        cur.update(snap)
        f.write_text(json.dumps(cur, indent=0))

    def recent(key: str, now_n: int) -> Optional[dict]:
        for p in reversed(prev_snaps):
            t = datetime.strptime(p.stem, "%Y-%m-%dT%H%M").replace(tzinfo=timezone.utc)
            gap = (now_dt - t).total_seconds() / 86400
            if gap < min_gap:
                continue
            old = json.loads(p.read_text()).get(key)
            if old is not None:
                return {"ratings_per_day": round(max(now_n - old, 0) / gap, 1), "interval_days": round(gap, 1),
                        "since": p.stem}
        return None

    for it in store:
        v = it.get("velocity")
        if not v or v.get("days_since_release") is None:
            continue
        aid, age = str(it["_extra"]["app_id"]), max(v["days_since_release"], 1)
        rows = {}
        for cc in chart_countries(it):
            k = f"{cc}:{aid}"
            e = loc.get(k) if cc not in base and (k in snap or fresh(k)) else None
            if e:
                rc = recent(k, e["ratings"]) if k in snap else None
                rows[cc] = {"ratings": e["ratings"], "ratings_per_day": round(e["ratings"] / age, 1), "recent": rc,
                            "measured_at": e["fetched_at"],
                            "source_url": f"https://apps.apple.com/{cc}/app/id{aid}"}
        if rows:
            v["local"] = rows
            best_cc = max(rows, key=lambda c: (rows[c]["recent"] or {}).get("ratings_per_day", rows[c]["ratings_per_day"]))
            b = rows[best_cc]
            v["local_best"] = {"country": best_cc.upper(),
                               "ratings_per_day": (b["recent"] or {}).get("ratings_per_day", b["ratings_per_day"]),
                               "basis": (f"recent, over {b['recent']['interval_days']} days" if b["recent"]
                                         else f"since release ({b['ratings']:,} {best_cc.upper()} ratings in {age} days)")}


def enrich_publishers(items: List[dict], grossing: Optional[dict] = None, offline: bool = False) -> dict:
    """offline (--no-fetch / --offline): no iTunes call, cached entries whatever their age, no snapshot written."""
    scoring = load_config("scoring.yaml")
    ocfg = load_config("owners.yaml")
    _, gross_by_artist = grossing_index(grossing)
    cfg = scoring["publisher_scale"]
    fcfg, tcfg = load_config("funding.yaml"), scoring["tickets"]
    known = load_config("known_publishers.yaml")
    portfolio = load_config("voodoo_portfolio.yaml")
    cache = _load()
    days = cfg.get("cache_days", 7)
    stats = {"apps_looked_up": 0, "artists_looked_up": 0, "errors": []}

    ccs = cfg["storefronts"]
    base = "+".join(c.upper() for c in ccs)

    def ok(e, d):  # cached on the same storefront base and fresh enough
        return bool(e) and e.get("storefronts") == ccs and _fresh(e, d)

    def ok_artist(aid, e):  # 8 Dec 2026: expiry spread over cache_days..2×cache_days-1 by artist id, so the
        return ok(e, days + (int(aid) % days if str(aid).isdigit() and days > 0 else 0))  # refresh is not all one day

    def ok_app(e, d):
        return ok(e, d) and "rating_weighted" in e and "genre_ids" in e

    store = [i for i in items if i["_extra"].get("app_id")]
    prev_snaps = sorted(RATINGS_SNAP_DIR.glob("*.json")) if RATINGS_SNAP_DIR.exists() else []
    ids = sorted({str(i["_extra"]["app_id"]) for i in store if not ok_app(cache["apps"].get(str(i["_extra"]["app_id"])),
                                                                         cfg.get("app_cache_days", 0))})
    if offline:
        ids = []
    if ids:
        try:
            cache["apps"].update(_lookup_apps(ids, ccs))
            stats["apps_looked_up"] += len(ids)
        except Exception as exc:
            stats["errors"].append(f"apps: {exc}")

    # Pre-filter rules 1-2 (store genre, age of non-game apps): out-of-scope apps get no publisher lookup
    from prefilter import store_scope
    today = utcnow().date()
    for it in store:
        app = cache["apps"].get(str(it["_extra"]["app_id"]))
        if not app:
            continue
        rel = app.get("release_date")
        r = store_scope(it, app.get("primary_genre_id"), app.get("primary_genre"),
                        (today - datetime.fromisoformat(rel).date()).days if rel else None, scoring)
        if r:
            it["prefilter"] = r
    stats["prefiltered_store_scope"] = sum(1 for i in store if i.get("prefilter"))
    store = [i for i in store if not i.get("prefilter")]

    need = []
    for it in store:
        app = cache["apps"].get(str(it["_extra"]["app_id"]))
        if app and not ok_artist(app["artist_id"], cache["artists"].get(app["artist_id"])) and app["artist_id"] not in need:
            need.append(app["artist_id"])
    if need and not offline:
        try:
            cache["artists"].update(_lookup_artists(need, ccs))
            stats["artists_looked_up"] += len(need)
        except Exception as exc:
            stats["errors"].append(f"artists: {exc}")
    _save(cache)
    # Ratings snapshot of this run (only apps refreshed now), for recent velocity in later runs
    now_dt = utcnow()
    if ids:
        RATINGS_SNAP_DIR.mkdir(parents=True, exist_ok=True)
        (RATINGS_SNAP_DIR / f"{now_dt:%Y-%m-%dT%H%M}.json").write_text(json.dumps(
            {a: cache["apps"][a]["app_ratings"] for a in ids if a in cache["apps"]}, indent=0))
    min_gap = load_config("scoring.yaml")["momentum"]["recent_velocity_min_interval_days"]

    def recent(aid: str, now_n: int) -> Optional[dict]:
        """Ratings gained per day vs the latest snapshot at least `min_gap` days old that has this app."""
        for p in reversed(prev_snaps):
            t = datetime.strptime(p.stem, "%Y-%m-%dT%H%M").replace(tzinfo=timezone.utc)
            gap = (now_dt - t).total_seconds() / 86400
            if gap < min_gap:
                continue
            old = json.loads(p.read_text()).get(aid)
            if old is not None:
                return {"ratings_per_day": round(max(now_n - old, 0) / gap, 1), "interval_days": round(gap, 1),
                        "since": p.stem}
        return None

    for it in store:
        app = cache["apps"].get(str(it["_extra"]["app_id"]))
        art = cache["artists"].get(app["artist_id"]) if app else None
        if not app or not art:
            it["publisher_data"] = None          # lookup failed: no measure, nothing invented
            continue
        s = {"artist_id": app["artist_id"], "artist_name": art["artist_name"] or app["artist_name"],
             "seller_name": app["seller_name"] or art["seller_name"],
             "apps_count": art["apps_count"], "apps_count_capped": art["apps_count_capped"],
             "ratings_total": art["ratings_total"], "country": base,
             "games_count": art["games_count"], "max_app_ratings": art["max_app_ratings"],
             "top_app_name": art["top_app_name"],
             "grossing_apps": sorted(gross_by_artist.get(str(app["artist_id"]), []), key=lambda a: a["best_rank"]),
             "source_url": f"https://apps.apple.com/us/developer/id{app['artist_id']}",
             "fetched_at": art["fetched_at"]}
        s.update(classify(s, cfg, known, portfolio))
        o = resolve_owner(s["seller_name"], ocfg)
        it["owner"] = o
        if o.get("known_group") and s["scale"] != "voodoo":   # owned by an established group (owners.yaml)
            s.update(scale="known_group", matched=o["owner"], why=f"Owned by {o['owner']}, an established group.")
        f = funding_for(s["seller_name"], fcfg, tcfg, owner=o["owner"] if o["status"] == "resolved" else None)
        it["funding"] = f
        if f["total_usd"] is not None:
            it["metrics"]["total_funding_usd"] = f["total_usd"]
        rel = app.get("release_date")
        days_out = (utcnow().date() - datetime.fromisoformat(rel).date()).days if rel else None
        s["lever_rule"] = chart_lever(it, s, scoring["chart_levers"], tcfg)
        s["lever_rule"] = established_app_override(it, s["lever_rule"], days_out, app["app_ratings"],
                                                    scoring["chart_levers"]["established_app"])
        s["lever_rule"] = individual_override(it, s["lever_rule"], o, s)
        it["velocity"] = {
            "app_ratings": app.get("app_ratings"), "release_date": rel, "days_since_release": days_out,
            "ratings_per_day": round(app["app_ratings"] / max(days_out, 1), 1) if days_out is not None else None,
            "ratings_by_storefront": app["ratings_by_cc"], "country": base, "measured_at": app["fetched_at"],
            "recent": recent(str(it["_extra"]["app_id"]), app["app_ratings"]),
            "chart_rank_delta_prev": it["metrics"].get("chart_rank_delta_prev"),
            "chart_new_entry_prev": it["metrics"].get("chart_new_entry_prev"),
            "genre_key": genre_key(app),
        }
        it["publisher_data"] = s
    import genre_norm                                 # 8 Dec 2026: genre factor of the ratings velocity
    stats["genre_norm"] = genre_norm.annotate(store, scoring["momentum"]["genre_norm"])
    local_velocity(store, cache, stats, prev_snaps, now_dt, min_gap, offline=offline)
    _save(cache)
    # Weighted rating (US+GB+FR), informative only. Set for every App Store app found in those storefronts.
    for it in store:
        app = cache["apps"].get(str(it["_extra"]["app_id"]))
        it["rating"] = None if not app else {
            "weighted": app.get("rating_weighted"), "ratings_count": app.get("app_ratings"),
            "by_storefront": {c: {"avg": app["avg_by_cc"].get(c), "count": app["ratings_by_cc"].get(c)}
                              for c in app["ratings_by_cc"]}, "base": base}
    return stats
