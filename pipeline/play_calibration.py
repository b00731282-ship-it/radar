"""Google Play installs/day → App Store ratings/day equivalent (v1.2, 8 Dec 2026).

Play-only games had their own velocity scale (installs/day) while App Store games are scored on US+GB+FR
ratings/day: the two were never calibrated, and 4 of the 5 Publishing places went to Play-only games (v1.1).

Calibration population: this run's App Store GAMES with a measured US+GB+FR ratings/day AND a Google Play listing
of the same game (the Play chart entry merged into the App Store item, or the matched listing of play.py), whose
Play realInstalls and release date are known. For each pair:

    ratio = App Store US+GB+FR ratings/day since App Store release / Play realInstalls/day since Play release

By Play genre (the genre a Play-only game carries): median ratio of the genre if it has ≥ min_pairs pairs, else the
median of all pairs ("all games"). A Play-only game's equivalent ratings/day = its installs/day (recent if measured,
else since release) × ratio. From there it is scored exactly like an App Store game (same formula, same genre
normalisation by genre name). Only the conversion is estimated: it is labelled "estimate" with the ratio, its genre
and n, next to the measured installs/day.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from statistics import median
from typing import Dict, List, Optional

from common import DATA, now_iso, parse_iso

DETAILS_CACHE = DATA / "cache" / "play_details.json"
GAME_GENRE_IDS = ("6014",)          # App Store Games and its sub-genres (70xx)


def play_app_id(it: dict) -> Optional[str]:
    """Play package of an App Store item: merged Play chart entry, else the matched listing (play.py)."""
    for ch in ((it.get("metrics") or {}).get("play_charts") or {}).values():
        if ch.get("app_id"):
            return ch["app_id"]
    pl = it.get("play") or {}
    return pl.get("app_id") if pl.get("status") == "matched" else None


def _is_game(it: dict) -> bool:
    gk = ((it.get("velocity") or {}).get("genre_key") or [None])[0]
    return bool(gk) and (str(gk) in GAME_GENRE_IDS or str(gk).startswith("70"))


def _fetch(pkg: str) -> Optional[dict]:
    from google_play_scraper import app
    try:
        d = app(pkg, lang="en", country="us")
    except Exception:
        return None
    time.sleep(0.3)
    return {"real_installs": d.get("realInstalls"), "min_installs": d.get("minInstalls"), "genre": d.get("genre"),
            "released_raw": d.get("released"), "calib_at": now_iso(), "title": d.get("title"),
            "developer": d.get("developer")}


def _released(e: dict) -> Optional[date]:
    r = e.get("released")
    if r:
        try:
            return date.fromisoformat(r[:10])
        except ValueError:
            pass
    raw = e.get("released_raw")
    if raw:
        try:
            return datetime.strptime(raw, "%b %d, %Y").date()
        except ValueError:
            return None
    return None


def ratio_of(as_rpd: float, installs: int, play_age: int) -> Optional[float]:
    """Pure (tested): App Store ratings/day ÷ Play installs/day."""
    if as_rpd is None or not installs or play_age <= 0:
        return None
    return as_rpd / (installs / play_age)


def build_table(pairs: List[dict], min_pairs: int) -> dict:
    """Pure (tested): {"all": {...}, "genres": {genre: {...}}} from pairs [{genre, ratio}]."""
    if not pairs:
        return {"all": None, "genres": {}}
    allm = {"ratio": median(p["ratio"] for p in pairs), "n": len(pairs), "genre": "all games"}
    by: Dict[str, list] = {}
    for p in pairs:
        by.setdefault(p["genre"] or "?", []).append(p["ratio"])
    genres = {g: {"ratio": median(v), "n": len(v), "genre": g} for g, v in by.items() if len(v) >= min_pairs}
    return {"all": allm, "genres": genres, "min_pairs": min_pairs,
            "small_genres": {g: len(v) for g, v in by.items() if len(v) < min_pairs}}


def ratio_for(table: dict, genre: Optional[str]) -> Optional[dict]:
    return (table.get("genres") or {}).get(genre or "") or table.get("all")


def calibrate(items: List[dict], cfg: dict, offline: bool = False) -> dict:
    """Pairs → ratio table; sets it["play_velocity"]["equivalent"] on Play-only items. Returns the table + stats."""
    cache = json.loads(DETAILS_CACHE.read_text()) if DETAILS_CACHE.exists() else {}
    now = datetime.now(timezone.utc)
    cand = [(it, play_app_id(it)) for it in items if it.get("source") == "appstore" and _is_game(it)
            and (it.get("velocity") or {}).get("ratings_per_day") is not None]
    cand = [(it, pk) for it, pk in cand if pk]

    def stale(e):
        if not e or not (e.get("real_installs") and _released(e)):
            ts = e.get("calib_at") if e else None
            return not ts or (now - parse_iso(ts)).total_seconds() / 86400 >= cfg["refresh_days"]
        ts = e.get("calib_at") or e.get("stats_at") or e.get("fetched_at")
        return not ts or (now - parse_iso(ts)).total_seconds() / 86400 >= cfg["refresh_days"]

    todo = sorted({pk for _, pk in cand if stale(cache.get(pk))})
    fetched = 0
    if todo and not offline:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for pk, r in zip(todo, pool.map(_fetch, todo)):
                if r:
                    e = cache.setdefault(pk, {})
                    e.update({k: v for k, v in r.items() if v is not None})
                    fetched += 1
        DETAILS_CACHE.write_text(json.dumps(cache, indent=0, ensure_ascii=False, sort_keys=True))
    pairs = []
    for it, pk in cand:
        e = cache.get(pk) or {}
        rel, inst = _released(e), e.get("real_installs")
        v = it["velocity"]
        if not rel or not inst:
            continue
        play_age = (now.date() - rel).days
        if play_age < cfg["min_age_days"] or (v.get("days_since_release") or 0) < cfg["min_age_days"]:
            continue
        r = ratio_of(v["ratings_per_day"], inst, play_age)
        if r is None:
            continue
        pairs.append({"name": it["name"], "genre": e.get("genre"), "ratio": r, "as_rpd": v["ratings_per_day"],
                      "play_ipd": round(inst / play_age, 1), "play_app_id": pk})
    table = build_table(pairs, cfg["min_pairs"])
    # App Store genre normalisation by genre NAME (genre_norm.annotate keys by App Store genre id)
    gn_by_name = {}
    for it in items:
        g = (it.get("velocity") or {}).get("genre_norm")
        if g and g.get("genre"):
            gn_by_name.setdefault(g["genre"], g)
    n_eq = 0
    for it in items:
        pv = it.get("play_velocity")
        if it.get("source") != "googleplay" or not pv:
            continue
        genre = ((it.get("_extra") or {}).get("play_details") or {}).get("genre") \
            or ((it.get("_extra") or {}).get("genres") or [None])[0]
        eq = equivalent(pv, table, genre)
        if eq:
            pv["equivalent"] = eq
            if genre in gn_by_name:
                pv["genre_norm"] = gn_by_name[genre]
            n_eq += 1
    return {"pairs": len(pairs), "fetched": fetched, "candidates": len(cand), "play_only_converted": n_eq,
            "all_games_ratio": round(table["all"]["ratio"], 5) if table.get("all") else None,
            "genres": {g: {"ratio": round(t["ratio"], 5), "n": t["n"]} for g, t in table["genres"].items()},
            "small_genres": table.get("small_genres"), "pair_list": pairs}


def equivalent(pv: dict, table: dict, genre: Optional[str]) -> Optional[dict]:
    """Pure (tested): equivalent App Store ratings/day of a Play-only game."""
    r = ratio_for(table, genre)
    if not r:
        return None
    rec = pv.get("recent") or {}
    if rec.get("installs_per_day") is not None:
        ipd, over = rec["installs_per_day"], f"over the last {rec['interval_days']} days"
    elif pv.get("installs_per_day") is not None:
        ipd, over = pv["installs_per_day"], "since release"
    else:
        return None
    rpd = round(ipd * r["ratio"], 2)
    scope = f"{r['genre']} median" if r["genre"] != "all games" else "all-games median (genre sample too small)"
    return {"ratings_per_day": rpd, "installs_per_day": ipd, "ratio": round(r["ratio"], 5), "ratio_genre": r["genre"],
            "ratio_n": r["n"], "recent": bool(rec.get("installs_per_day") is not None),
            "why": (f"{ipd:,.0f} Google Play installs/day {over} ({pv.get('installs_basis')}) × {r['ratio']:.5f} "
                    f"App Store ratings per install ({scope}, n={r['n']} games on both stores) = "
                    f"{rpd:,} equivalent ratings/day (estimate)")}
