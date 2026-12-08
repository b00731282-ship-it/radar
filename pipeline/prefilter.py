"""Deterministic pre-filter (8 Dec 2026): items that no section can take never reach the LLM.

Rules (config/scoring.yaml → prefilter), applied in code, each with its reason kept on the item (it["prefilter"]):
  store scope (after the App Store app lookup, before the publisher lookups):
    1. store genre out of scope: the primary store genre is not a game, social, dating, photo, entertainment or
       lifestyle genre (Finance, Shopping, Utilities, Productivity…) → no section can take it;
    2. age: a non-game store app released more than sections.social.max_age_days ago (the Social section's limit);
  publisher (after the publisher lookups, before the LLM):
    3. known group / giant publisher (measured scale "giant" or "known_group") → Market signal by rule;
       Voodoo's own apps → Voodoo portfolio;
    4. a store game older than sections.publishing.max_age_days whose measured lever is not M&A: only Publishing
       (young games) and M&A (no age limit) take games;
  cache:
    5. an item the LLM already classified Market signal keeps that result, even when its input changed.
Unknown genre or unknown release date → the rule does not apply (unknown stays unknown, the item goes on).
A pre-filtered item stays in data/items.json (seen by the radar, counted by the recall test) with its reason; it gets
no LLM text, no score and no section.
"""
from __future__ import annotations

from typing import Optional

GAME_GENRE_IDS = {"6014"}                      # Games; its sub-genres are 7001-7019


def _is_game_genre(gid: str) -> bool:
    return gid in GAME_GENRE_IDS or (gid.isdigit() and 7000 <= int(gid) <= 7099)


def store_scope(it: dict, primary_genre_id: Optional[str], genre_name: Optional[str], age_days: Optional[int],
                cfg: dict) -> Optional[dict]:
    """Rules 1-2 for an App Store item. Pure (tested)."""
    pf = cfg["prefilter"]
    if primary_genre_id is None:
        return None
    gid = str(primary_genre_id)
    if _is_game_genre(gid):
        return None
    if gid not in {str(g) for g in pf["app_store_genres_in_scope"]}:
        return {"rule": "store genre", "reason": f"App Store genre {genre_name or gid} is out of scope "
                                                 f"(no section takes it)"}
    max_age = cfg["sections"]["social"]["max_age_days"]
    if age_days is not None and age_days >= max_age:
        return {"rule": "age", "reason": f"non-game app released {age_days} days ago (≥ {max_age}, the Social limit)"}
    return None


def play_scope(it: dict, cfg: dict) -> Optional[dict]:
    """Rule 1 for a Google Play-only item (its genre comes from the chart entry or the listing)."""
    o = it.get("owner") or {}
    if o.get("known_group"):
        return {"rule": "known group", "lever": "Market signal",
                "reason": f"Play developer owned by {o.get('owner')}, an established group: Market signal by rule"}
    g = ((it.get("_extra") or {}).get("play_details") or {}).get("genre") or ((it["_extra"].get("genres") or [None])[0])
    if not g or it["_extra"].get("play_is_game"):
        return None
    if g not in cfg["prefilter"]["play_genres_in_scope"]:
        return {"rule": "store genre", "reason": f"Google Play genre {g} is out of scope (no section takes it)"}
    return None


def publisher_rule(it: dict, cfg: dict) -> Optional[dict]:
    """Rules 3-4, from measured publisher data. Pure (tested)."""
    pd = it.get("publisher_data") or {}
    if not pd:
        return None
    if pd.get("scale") == "voodoo":
        return {"rule": "voodoo", "reason": "Voodoo's own app", "lever": None}
    if pd.get("scale") in ("giant", "known_group"):
        return {"rule": "known group", "lever": "Market signal",
                "reason": f"publisher {pd.get('matched') or pd.get('seller_name')} is a {pd['scale'].replace('_', ' ')}"
                          f": Market signal by rule"}
    lever = (pd.get("lever_rule") or {}).get("lever")
    age = (it.get("velocity") or {}).get("days_since_release")
    max_age = cfg["sections"]["publishing"]["max_age_days"]
    from publishers import is_game
    if is_game(it) and age is not None and age >= max_age and lever != "M&A":
        return {"rule": "age", "reason": f"game released {age} days ago (≥ {max_age}) and measured lever {lever}: "
                                         f"neither Publishing (young games) nor M&A"}
    return None


def apply(items: list, cfg: dict, cache: dict) -> dict:
    """Rules 2-5 on every item not filtered yet; returns counts by rule."""
    out = {}
    for it in items:
        if it.get("prefilter"):
            out[it["prefilter"]["rule"]] = out.get(it["prefilter"]["rule"], 0) + 1
            continue
        r = play_scope(it, cfg) if it["source"] == "googleplay" else publisher_rule(it, cfg)
        hit = (cache.get(it["id"]) or {}).get("data") or {}
        if not r and hit.get("voodoo_lever") == "Market signal":
            r = {"rule": "cached Market signal", "reason": "already classified Market signal", "keep_llm": True}
        if r:
            it["prefilter"] = r
            out[r["rule"]] = out.get(r["rule"], 0) + 1
    return out
