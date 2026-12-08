"""Ratings velocity normalized by genre (8 Dec 2026).

Players of some genres rate far less than others (a word game gets fewer ratings per download than an arcade game),
so the same ratings/day does not mean the same traction everywhere. The reference population is this run's App Store
items released at most `max_age_days` ago with a measured US+GB+FR ratings/day; for each genre (the most specific
App Store genre: Games sub-genre, else primary genre) with at least `min_apps` such apps:

    factor = median ratings/day of all those apps / median of the genre   (clamped to [1/max_factor, max_factor])
    genre-adjusted ratings/day = ratings/day × factor

A genre with fewer apps keeps factor 1 ("sample too small"). The adjusted value replaces the raw one where velocity
becomes points (score.momentum for discovery items, sections._velocity_points); the raw value and the factor are
shown next to it. Local velocity (TR/VN/KR storefronts) is not adjusted: other countries, other base.
"""
from __future__ import annotations

from statistics import median
from typing import Dict, List, Optional


def annotate(items: List[dict], cfg: dict) -> dict:
    pop = [i for i in items if (i.get("velocity") or {}).get("ratings_per_day") is not None
           and (i["velocity"].get("days_since_release") or 10 ** 6) <= cfg["max_age_days"]
           and i["velocity"].get("genre_key")]
    if not pop:
        return {"population": 0}
    all_med = median(i["velocity"]["ratings_per_day"] for i in pop)
    by: Dict[str, list] = {}
    for i in pop:
        by.setdefault(i["velocity"]["genre_key"][0], []).append(i["velocity"]["ratings_per_day"])
    table = {}
    for g, vals in by.items():
        gm = median(vals)
        if len(vals) < cfg["min_apps"] or gm <= 0:
            table[g] = {"n": len(vals), "median": gm, "factor": 1.0, "note": "sample too small"}
        else:
            f = max(1 / cfg["max_factor"], min(cfg["max_factor"], all_med / gm))
            table[g] = {"n": len(vals), "median": gm, "factor": round(f, 2)}
    for i in items:
        v = i.get("velocity") or {}
        gk = v.get("genre_key")
        if not gk or v.get("ratings_per_day") is None:
            continue
        t = table.get(gk[0]) or {"n": 0, "median": None, "factor": 1.0, "note": "no app of this genre in the sample"}
        v["genre_norm"] = {"genre": gk[1], "factor": t["factor"], "genre_median": t["median"], "all_median": all_med,
                           "n": t["n"], **({"note": t["note"]} if t.get("note") else {})}
    return {"population": len(pop), "all_median": all_med,
            "genres": {k: {"n": t["n"], "factor": t["factor"]} for k, t in table.items() if t["n"] >= cfg["min_apps"]}}


def adjusted(v: dict, rpd: Optional[float]) -> tuple:
    """(adjusted ratings/day, suffix for the why). Pure (tested)."""
    g = (v or {}).get("genre_norm") or {}
    f = g.get("factor") or 1.0
    if rpd is None or f == 1.0:
        return rpd, ""
    return round(rpd * f, 1), (f" → {rpd * f:,.1f}/day genre-adjusted (×{f:g}: {g['genre']} median "
                               f"{g['genre_median']:,.1f}/day vs all {g['all_median']:,.1f}, n={g['n']})")
