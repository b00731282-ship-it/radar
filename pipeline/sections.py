"""Three sections, each with its own logic, instead of a single ranking (7 Dec 2026).

  publishing  — hidden gems: small studios (indie/small, < 5M$ raised or none) and solo developers / self-publishing
                makers, games released < 180 days ago. Ranked on recent velocity and chart climb (no penalty for a
                low total of ratings).
  ma          — established studios: identified company (not a person) with a real hit (top-grossing chart, or
                > 100,000 ratings on one game). Ranked on the Voodoo Fit score. Realism rule: a round > 50M$, or a
                round led by a strategic, in the last 12 months → "Relationships to build" instead.
  social      — young social apps (< 3 years, identified owner, solo developers count). Ranked on velocity and
                BeReal/Wizz fit (category fit).

  studios_to_watch — Publishing candidates the LLM judges NOT global-ready (local language / culture / theme):
                a studio showing real local execution, to follow rather than sign now (8 Dec 2026).

An item lands in one section at most (its lever decides which); a section shows only the items above its
min_score, at most `max`: never padded. All thresholds: config/scoring.yaml → sections.
"""
from __future__ import annotations

import math
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, List, Optional

from common import load_config, parse_iso, utcnow

GAME_CATS = ("hybrid-casual game", "casual/puzzle game", "midcore game")
SOCIAL_CATS = ("social app", "dating/friendship")
MAKER_SOURCES = ("producthunt", "hackernews")


def _clamp(x: float) -> int:
    return int(round(max(0.0, min(100.0, x))))


def age_days(it: dict) -> Optional[int]:
    v = it.get("velocity") or {}
    if v.get("days_since_release") is not None:
        return v["days_since_release"]
    rel = (it.get("_extra") or {}).get("release_date")
    if it["source"] == "googleplay" and rel:                        # Play-only item: release date of the listing
        return (utcnow().date() - datetime.fromisoformat(rel[:10]).date()).days
    if it["source"] in MAKER_SOURCES and it.get("seen_at"):      # launch post date
        return (utcnow() - parse_iso(it["seen_at"])).days
    return None


def owner_identified(it: dict) -> Optional[str]:
    """Who owns it, or None. A maker who publishes their own launch (Product Hunt, Show HN) counts."""
    o = it.get("owner") or {}
    if o.get("status") == "resolved":
        return o["owner"]
    if it["source"] in MAKER_SOURCES and not it.get("publisher_data"):
        m = it["_extra"].get("maker") or ("Show HN author" if it["source"] == "hackernews" else None)
        return f"{m} (maker, self-published on {it['source']})" if m else None
    return None


def is_person(it: dict) -> bool:
    o = it.get("owner") or {}
    return o.get("type") == "individual" or (it["source"] in MAKER_SOURCES and not it.get("publisher_data"))


def _velocity_points(it: dict, m: dict, local: bool = False) -> Optional[dict]:
    """US+GB+FR velocity (recent if measured, else since release). With local=True (Publishing section only):
    the max of that and the velocity in the storefront where the game is charted (velocity["local_best"])."""
    v = it.get("velocity") or {}
    rc = v.get("recent")
    rpd = rc["ratings_per_day"] if rc else v.get("ratings_per_day")
    lb = v.get("local_best") if local else None
    pv = it.get("play_velocity") or {}
    gp = pv.get("installs_per_day") or (it.get("_extra") or {}).get("play_installs_per_day")
    if rpd is None and not lb and gp:          # Google Play-only item (v1.2): installs/day → equivalent ratings/day
        eq = pv.get("equivalent")
        if not eq:                              # no calibration available: not scored on an uncalibrated scale
            return None
        from genre_norm import adjusted
        x, gn = adjusted(pv, eq["ratings_per_day"])
        pts = _clamp(m["velocity_momentum_base"] + m["velocity_momentum_log_mult"] * math.log10(max(x, 0.1)))
        return {"value": pts, "why": eq["why"] + gn + " (Google Play)"}
    if rpd is None and not lb:
        return None
    from genre_norm import adjusted
    raw = rpd
    rpd, gn = adjusted(v, rpd)                      # 8 Dec 2026: US+GB+FR velocity normalized by genre
    label = (f"recent {rc['ratings_per_day']:,}/day over {rc['interval_days']} days" if rc
             else f"{raw:,} ratings/day since release") + " (US+GB+FR)" + gn if raw is not None else "US+GB+FR n/a"
    best, why = rpd, label
    if lb and (rpd is None or lb["ratings_per_day"] > rpd):
        best, why = lb["ratings_per_day"], (f"{lb['ratings_per_day']:,} ratings/day in {lb['country']}, "
                                            f"{lb['basis']}; local beats {label}")
    elif lb:
        why = f"{label}; {lb['country']} {lb['ratings_per_day']:,}/day is lower"
    pts = _clamp(m["velocity_momentum_base"] + m["velocity_momentum_log_mult"] * math.log10(max(best, 0.1)))
    return {"value": pts, "why": why}


def _climb_points(it: dict, c: dict) -> Optional[dict]:
    m = it["metrics"]
    charts = {**(m.get("charts") or {}), **(m.get("discovery_charts") or {}), **(m.get("publishing_charts") or {}),
              **(m.get("social_charts") or {}), **(m.get("play_charts") or {})}
    if not charts:
        return None
    key, best = min(charts.items(), key=lambda kv: kv[1]["rank"])
    deltas = [d for ch in charts.values() for d in (ch.get("delta_prev"), ch.get("delta_7d")) if d]
    climb = max(deltas + [0])
    pts = _clamp(100 - c["rank_points_per_place"] * (best["rank"] - 1) + c["climb_points_per_place"] * climb)
    return {"value": pts, "why": f"#{best['rank']} {key}" + (f", +{climb} places" if climb else "")}


def _weighted(parts: Dict[str, Optional[dict]], w: Dict[str, float]) -> Optional[int]:
    avail = {k: p for k, p in parts.items() if p and p.get("value") is not None}
    tot = sum(w[k] for k in avail)
    return _clamp(sum(w[k] * p["value"] for k, p in avail.items()) / tot) if tot else None


def publishing_score(it: dict, c: dict, cfg: dict) -> dict:
    fit = (it.get("score") or {}).get("category_fit") or {}
    vel, climb = _velocity_points(it, cfg["momentum"], local=True), _climb_points(it, c)
    if vel is None and climb is None:          # Show HN / Product Hunt: their traction (momentum sub-score)
        mom = (it.get("score") or {}).get("momentum") or {}
        vel = {"value": mom.get("value"), "why": f"launch traction: {mom.get('why', 'n/a')}"}
    parts = {"velocity": vel, "chart_climb": climb, "category_fit": {"value": fit.get("value"), "why": fit.get("why")}}
    return {"value": _weighted(parts, c["weights"]), "parts": parts}


def social_score(it: dict, c: dict, cfg: dict) -> dict:
    fit = (it.get("score") or {}).get("category_fit") or {}
    vel = _velocity_points(it, cfg["momentum"])
    if vel is None:
        mom = (it.get("score") or {}).get("momentum") or {}
        vel = {"value": mom.get("value"), "why": f"traction: {mom.get('why', 'n/a')}"}
    parts = {"velocity": vel, "fit": {"value": fit.get("value"), "why": f"BeReal/Wizz fit via category: {fit.get('why')}"}}
    return {"value": _weighted(parts, c["weights"]), "parts": parts}


STORE_HOSTS = ("apps.apple.com", "itunes.apple.com", "play.google.com")


def has_mobile_app(it: dict) -> bool:
    """An App Store item, or a maker post that links to an App Store / Google Play listing."""
    if it["source"] == "appstore":
        return True
    ex = it.get("_extra") or {}
    links = [it.get("source_url") or "", ex.get("product_url") or "", ex.get("website") or ""]
    return any(h in (l or "") for l in links for h in STORE_HOSTS)


def analyst_exclusions() -> Dict[str, str]:
    """Items an analyst reviewed online and marked KO with exclude_from_section (review/analyst_review.yaml).
    The verdict is a recorded human-style judgement with sources, applied by key (App Store id or item id)."""
    import yaml
    p = Path(__file__).resolve().parent.parent / "review" / "analyst_review.yaml"
    if not p.exists():
        return {}
    rv = yaml.safe_load(p.read_text()) or {}
    out = {}
    for k, v in (rv.get("items") or {}).items():
        if not v.get("exclude_from_section"):
            continue
        reason = f"analyst verdict {v.get('verdict')}: {v.get('justification')}"
        # 9 Dec 2026 (audit B3): a KO applies to every linked version of the same game. `linked_ids` lists the
        # other store ids of that game (e.g. its Google Play package for an App Store KO), set by hand.
        for key in [k] + list(v.get("linked_ids") or []):
            out[str(key)] = reason
    return out


def analyst_moves() -> Dict[str, dict]:
    """Analyst verdicts that move an item to another section (review/analyst_review.yaml → move_to_section), e.g. a
    game judged NOT global-ready by the analyst although the LLM said yes → Studios to watch."""
    import yaml
    p = Path(__file__).resolve().parent.parent / "review" / "analyst_review.yaml"
    if not p.exists():
        return {}
    rv = yaml.safe_load(p.read_text()) or {}
    return {str(k): {"section": v["move_to_section"], "why": f"analyst: {v.get('global_ready_check') or v.get('justification')}"}
            for k, v in (rv.get("items") or {}).items() if v.get("move_to_section")}


def analyst_entries() -> Dict[str, dict]:
    import yaml
    p = Path(__file__).resolve().parent.parent / "review" / "analyst_review.yaml"
    rv = yaml.safe_load(p.read_text()) if p.exists() else {}
    return {str(k): v for k, v in ((rv or {}).get("items") or {}).items()}


def review_key(it: dict) -> str:
    return str((it.get("_extra") or {}).get("app_id") or it["id"])


def linked_keys(it: dict) -> List[str]:
    """Every store id of the same game known from the item itself (audit B3, 9 Dec 2026): its review key, its item
    id (with and without the source prefix), its App Store id, the package of its MATCHED Google Play listing and
    the packages of the Google Play chart entries merged into it. Pure (tested)."""
    keys = [review_key(it), it["id"], it["id"].split(":", 1)[-1]]
    ex, pl = it.get("_extra") or {}, it.get("play") or {}
    keys += [ex.get("app_id"), ex.get("play_app_id")]
    if pl.get("status") == "matched":
        keys.append(pl.get("app_id"))
    keys += [v.get("app_id") for v in ((it.get("metrics") or {}).get("play_charts") or {}).values() if isinstance(v, dict)]
    return list(dict.fromkeys(str(k) for k in keys if k))


def analyst_ko_key(it: dict, ko: Dict[str, str]) -> Optional[str]:
    """The key of the hand-made KO that applies to this item (any linked version of the game), else None."""
    return next((k for k in linked_keys(it) if k in ko), None)


def ma_score(S: dict) -> Optional[int]:
    """v1.3: M&A / Relationships section score = Voodoo Fit with the best rank of the last 7 days, no rank trend."""
    v = S.get("total_ma")
    return v if v is not None else S.get("total")


def _funding_tag_for_section(it: dict, section: Optional[str], ft: dict) -> None:
    """v1.3: "pre-funding — sign before VCs arrive" only in Publishing; the same finding reads "no outside funding
    found" anywhere else (M&A, Studios to watch, ...). Informative tag only."""
    pre, neutral = ft.get("pre_funding"), ft.get("no_outside_funding")
    if not pre or not neutral or not it.get("tags"):
        return
    want, other = (pre, neutral) if section == "publishing" else (neutral, pre)
    it["tags"] = [want if t == other else t for t in it["tags"]]


def _tag(it: dict, t: str) -> None:
    it.setdefault("tags", [])
    if t not in it["tags"]:
        it["tags"].append(t)


def candidate(it: dict, cfg: dict, entries: Optional[Dict[str, dict]] = None) -> Optional[dict]:
    """{"section", "score", "why"} or {"section": None, "reason"} for one item."""
    sc, S = cfg["sections"], it.get("score")
    if it["source"] == "googleplay" and S and not it.get("play_publisher") and it.get("voodoo_lever") == "Publishing" \
            and it.get("category") in GAME_CATS and owner_identified(it) \
            and (it.get("exclusion") is None or it["exclusion"].startswith("coverage")) \
            and (age_days(it) or 0) < sc["publishing"]["max_age_days"]:
        # v1.1: a Play-only game is sized from its developer's Play catalogue, read for the candidates only
        # (run.py): until then it is "pending" with its section score, never in a section
        return {"section": None, "reason": "Google Play developer catalogue not measured yet (size unknown)",
                "pending": "publishing", "score": publishing_score(it, sc["publishing"], cfg)["value"]}
    pp = it.get("play_publisher") or {}
    if it["source"] == "googleplay" and pp and pp["scale"] not in sc["publishing"]["scales"] and not is_person(it) \
            and it.get("voodoo_lever") == "Publishing":
        return {"section": None, "reason": f"Google Play developer size {pp['scale']}: {pp['why']}"}
    if not it.get("top_eligible") or not S:
        return {"section": None, "reason": it.get("exclusion") or "not eligible"}
    lever, cat, age, own = it["voodoo_lever"], it.get("category"), age_days(it), owner_identified(it)
    if not own:
        return {"section": None, "reason": "owner not identified"}
    f = it.get("funding") or {}
    if lever == "M&A":
        if cat not in GAME_CATS:
            return {"section": None, "reason": f"M&A section is for game studios (category {cat})"}
        if is_person(it):
            return {"section": None, "reason": "solo developer: never M&A"}
        if it.get("ma_block"):
            return {"section": "relationships", "score": ma_score(S), "why": it["ma_block"]}
        return {"section": "ma", "score": ma_score(S), "why": "Voodoo Fit score (best rank of the last 7 days, no rank trend)"}
    if lever == "Publishing":
        c = sc["publishing"]
        if cat not in GAME_CATS:
            return {"section": None, "reason": f"not a game ({cat})"}
        if age is None or age >= c["max_age_days"]:
            return {"section": None, "reason": f"released {age} days ago (≥ {c['max_age_days']})"}
        if (f.get("total_usd") or 0) >= c["max_funding_usd"]:
            return {"section": None, "reason": f"raised ${f['total_usd']/1e6:.1f}M (≥ ${c['max_funding_usd']/1e6:.0f}M)"}
        scale = (it.get("publisher_data") or {}).get("scale")
        if scale and scale not in c["scales"] and not is_person(it):
            return {"section": None, "reason": f"publisher scale {scale}"}
        if it["source"] == "googleplay" and not is_person(it):   # v1.1: size from the Play catalogue, measured
            pp = it.get("play_publisher") or {}
            if pp.get("scale") not in c["scales"]:
                return {"section": None, "reason": f"Google Play developer size {pp['scale']}: {pp['why']}"}
        from studio import experienced_self_publisher
        an = (entries or {}).get(review_key(it)) or {}
        rs = (it.get("studio") or {}).get("reviews") or {}
        if rs.get("cash_out_complaints"):
            _tag(it, "cash-out complaints")
            return {"section": None, "reason": f"cash-out complaints in {rs['cash_out']}/{rs['reviews']} recent reviews "
                                               f"(e.g. “{(rs['cash_examples'] or [''])[0][:80]}”)"}
        if rs.get("paid_traction") or an.get("paid_traction"):
            _tag(it, "paid traction")
            why = (f"{rs['ad_discovery']}/{rs['reviews']} recent reviews say they came from an ad"
                   if rs.get("paid_traction") else f"analyst: {an.get('paid_traction_evidence') or an.get('lever_judgement')}")
            return {"section": None, "reason": f"paid traction: {why}"}
        exp = experienced_self_publisher(it, c, an)
        if exp:
            _tag(it, "experienced self-publisher")
            ma = sc["ma"]
            if not is_person(it) and (ma_score(S) or 0) >= ma["min_score"] and not it.get("ma_block"):
                return {"section": "ma", "score": ma_score(S), "why": f"{exp}: an established studio, not a young game"}
            return {"section": "studios_to_watch", "score": publishing_score(it, c, cfg)["value"],
                    "why": f"{exp}: not a Publishing target"
                           + (f" (Voodoo Fit {ma_score(S)} < {ma['min_score']} for M&A)" if not is_person(it) else "")}
        pl = it.get("play") or {}
        size = (pl.get("real_installs") or pl.get("min_installs") or 0) if pl.get("status") == "matched" else 0
        if c.get("max_play_installs") and size >= c["max_play_installs"]:
            return {"section": None, "reason": f"already scaled on Google Play ({size:,} installs"
                                               f"{' (realInstalls)' if pl.get('real_installs') else ''} ≥ "
                                               f"{c['max_play_installs']:,}): not a pépite"}
        ps = publishing_score(it, c, cfg)
        gr = (it.get("llm") or {}).get("global_ready") or {}
        if gr.get("level") == "no":
            return {"section": "studios_to_watch", "score": ps["value"], "parts": ps["parts"],
                    "why": f"not global-ready: {gr.get('why')}", "global_ready": gr}
        return {"section": "publishing", "score": ps["value"], "parts": ps["parts"], "global_ready": gr or None}
    if lever == "Social":
        c = sc["social"]
        if cat not in SOCIAL_CATS:
            return {"section": None, "reason": f"category {cat}"}
        if c.get("require_mobile_app") and not has_mobile_app(it):
            return {"section": None, "reason": "no mobile app (web only): the Social section is for mobile apps"}
        if age is not None and age >= c["max_age_days"]:
            return {"section": None, "reason": f"released {age} days ago (≥ {c['max_age_days']})"}
        ss = social_score(it, c, cfg)
        return {"section": "social", "score": ss["value"], "parts": ss["parts"]}
    return {"section": None, "reason": f"lever {lever}"}


def build(items: List[dict], cfg: Optional[dict] = None, analyst: Optional[Dict[str, str]] = None,
          moves: Optional[Dict[str, dict]] = None) -> Dict[str, List[dict]]:
    """Fill the sections. Sets it["section"] on every item (dict, or None with the reason)."""
    cfg = cfg or load_config("scoring.yaml")
    sc, src_cap = cfg["sections"], cfg["ranking"]["diversity"].get("max_per_source", {})
    pools: Dict[str, List[dict]] = {"publishing": [], "ma": [], "social": [], "relationships": [], "studios_to_watch": []}
    ko = analyst_exclusions() if analyst is None else analyst
    mv = (analyst_moves() if analyst is None else {}) if moves is None else moves
    entries = analyst_entries() if analyst is None else {}
    for it in items:
        c = candidate(it, cfg, entries) if not it.get("voodoo_portfolio") else {"section": None, "reason": "Voodoo portfolio"}
        m = mv.get(review_key(it))
        if c and c.get("section") in ("publishing", "studios_to_watch") and m and m["section"] != c["section"]:
            c = {**c, "section": m["section"], "why": m["why"], "moved_by_analyst_from": c["section"]}
        kk = analyst_ko_key(it, ko) if c and c.get("section") else None
        if kk:
            c = {"section": None, "reason": ko[kk], "would_be": c["section"], "score": c.get("score")}
        ar = it.get("auto_review") or {}
        if c and c.get("section") and ar.get("verdict") == "KO" and ar.get("section_reviewed") == c["section"] \
                and review_key(it) not in entries:          # a hand-made review takes precedence
            c = {"section": None, "reason": f"auto review KO ({ar.get('model')}): {ar.get('justification')}",
                 "would_be": c["section"], "score": c.get("score")}
        it["section"] = c
        _funding_tag_for_section(it, (c or {}).get("section"), cfg.get("funding_tags") or {})
        if c and c.get("section") and c.get("score") is not None:
            pools[c["section"]].append(it)
    out = {}
    for name, pool in pools.items():
        c = sc[name]
        pool.sort(key=lambda i: i["section"]["score"], reverse=True)
        chosen, owners, per_src = [], set(), {}
        # v1.2: Play-only games (traction scope unknown: worldwide Play ratings) capped in the Publishing top
        unk_cap = (c.get("play_only") or {}).get("max_in_section_unknown_scope") if name == "publishing" else None
        n_unk = 0
        for it in pool:
            if len(chosen) >= c["max"]:
                break
            if name != "relationships" and it["section"]["score"] < c["min_score"]:
                it["section"]["below_threshold"] = True
                continue
            who = owner_identified(it)
            if who in owners or per_src.get(it["source"], 0) >= src_cap.get(it["source"], c["max"]):
                continue
            unk = (it.get("traction_scope") or {}).get("scope") == "unknown" and it.get("source") == "googleplay"
            if unk_cap is not None and unk and n_unk >= unk_cap:
                it["section"]["capped"] = (f"Publishing already holds {unk_cap} Google Play-only games whose traction "
                                           "scope is unknown (cap)")
                continue
            n_unk += unk
            owners.add(who)
            per_src[it["source"]] = per_src.get(it["source"], 0) + 1
            chosen.append(it)
        for it in chosen:
            it["section"]["selected"] = True
        out[name] = chosen
    return out


def row(it: dict) -> dict:
    """Serializable summary of a section item (digest, review sheet, console)."""
    s, f, v = it["section"], it.get("funding") or {}, it.get("velocity") or {}
    g, pd = it["metrics"].get("top_grossing"), it.get("publisher_data") or {}
    return {
        "name": it["name"], "id": it["id"], "url": it["source_url"], "source": it["source"],
        "data_source": "Google Play" if it["source"] == "googleplay" else "App Store" if it["source"] == "appstore"
        else it["source"],
        "traction_scope": it.get("traction_scope"), "play_velocity": it.get("play_velocity"),
        "play_publisher": it.get("play_publisher"),
        "publisher": it.get("publisher"), "owner": owner_identified(it),
        "owner_type": (it.get("owner") or {}).get("type") or ("maker" if is_person(it) else None),
        "category": it.get("category"), "lever": it.get("voodoo_lever"),
        "section_score": s.get("score"), "voodoo_fit": (it.get("score") or {}).get("total"),
        "score_parts": {k: p for k, p in (s.get("parts") or {}).items() if p},
        "reason": s.get("why"),
        "ticket": f.get("ticket") or "unknown", "raised_usd": f.get("total_usd"),
        "key_investors": f.get("key_investors") or [],
        "age_days": age_days(it), "ratings_per_day": v.get("ratings_per_day"),
        "recent_ratings_per_day": (v.get("recent") or {}).get("ratings_per_day"),
        "local_velocity": v.get("local_best"),        # Publishing only: storefront where the game is charted
        "local_ratings": {cc.upper(): r["ratings"] for cc, r in (v.get("local") or {}).items()} or None,
        "global_ready": s.get("global_ready"),
        "play": ({k: (it.get("play") or {}).get(k) for k in ("installs", "min_installs", "real_installs", "url", "developer")}
                 if (it.get("play") or {}).get("status") == "matched" else None),
        "owner_basis": (it.get("owner") or {}).get("company_basis"),
        "why_flag": it.get("why_unverified_numbers"),
        "auto_review": {k: (it.get("auto_review") or {}).get(k) for k in ("verdict", "justification", "rewrite", "model",
                                                                             "rewrite_chain", "why_final")}
        if it.get("auto_review") else None,
        "rank_trend": it.get("rank_trend"),
        "genre_norm": (it.get("velocity") or {}).get("genre_norm"),
        "ratings_us_gb_fr": v.get("app_ratings"),
        "top_grossing": f"#{g['best_rank']} {g['country']}" if g else None,
        "publisher_scale": pd.get("scale"),
        "tags": it.get("tags") or [], "why_voodoo": it.get("why_voodoo"),
        "why_voodoo_original": it.get("why_voodoo_original"),     # set when the why shown is a reviewed rewrite
    }


def build_rows(items: List[dict], cfg: Optional[dict] = None) -> Dict[str, dict]:
    cfg = cfg or load_config("scoring.yaml")
    secs = build(items, cfg)
    return {k: {"title": cfg["sections"][k]["title"], "max": cfg["sections"][k]["max"],
                "min_score": cfg["sections"][k].get("min_score"), "items": [row(i) for i in v]}
            for k, v in secs.items()}
