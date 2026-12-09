"""Voodoo Fit score — pure code, weights from config/scoring.yaml.

Each sub-score is {"value": 0-100 or None, "why": str, "basis": "data"|"data (App Store)"|"ai_judgement"|"ai_estimate"|"n/a"}.
None means n/a: its weight is dropped and the other weights are re-normalized. No value is ever invented.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Optional

from common import load_config, today as run_today

GAME_CATEGORIES = ("hybrid-casual game", "casual/puzzle game", "midcore game")

NA = lambda why: {"value": None, "why": why, "basis": "n/a"}  # noqa: E731


def _clamp(x: float) -> int:
    return int(round(max(0.0, min(100.0, x))))


def momentum(item: dict, c: dict, ma: bool = False) -> dict:
    """ma=True (v1.3, M&A / Relationships section score): the best rank of the last `ma_best_rank_days` days on the
    scored charts replaces today's rank, and the rank-trend bonus is left out."""
    m = item["metrics"]
    parts, reasons = [], []

    charts = m.get("charts") or {}
    b7 = item.get("best_rank_7d") if ma else None
    if charts or b7:
        best_key, best = min(charts.items(), key=lambda kv: kv[1]["rank"]) if charts else (None, None)
        b7_note = ""
        if b7 and (best is None or b7["rank"] < best["rank"]):
            best_key, best = b7["chart"], {"rank": b7["rank"]}
            b7_note = f", best rank of the last {c.get('ma_best_rank_days', 7)} days ({b7['at']})"
        span = c["chart_rank_top"] - c["chart_rank_floor"]
        v = c["chart_rank_top"] - (best["rank"] - 1) * span / 24
        why = f"#{best['rank']} on App Store top free ({best_key}){b7_note}"
        if len(charts) > 1:
            why += f", on {len(charts)} charts"
        if any(ch.get("new_entry") for ch in charts.values()):
            v += c["chart_new_entry_bonus"]
            why += ", new chart entry this week"
        fr = fast_riser(item, c)
        if fr:
            v += c["velocity_bonus"]
            why += f", fast riser ({fr})"
        parts.append(v)
        reasons.append(why)

    pts = m.get("hn_points")
    if pts:
        parts.append(c["hn_base"] + c["hn_log_mult"] * math.log10(max(pts, 1)))
        reasons.append(f"{pts} points / {m.get('hn_comments') or 0} comments on Show HN")

    dc = (m.get("discovery_charts") or m.get("publishing_charts") or m.get("social_charts")
          or m.get("play_charts") or {})   # never the local / deep rank itself
    if dc and not charts:
        k, best = min(dc.items(), key=lambda kv: kv[1]["rank"])
        vel = item.get("velocity") or {}
        rec, rpd, age = vel.get("recent"), vel.get("ratings_per_day"), vel.get("days_since_release")
        if rec or rpd is not None:   # discovery-only: momentum from US+GB+FR velocity, never from the local rank
            f = lambda x: c["velocity_momentum_base"] + c["velocity_momentum_log_mult"] * math.log10(max(x, 1))
            found = f"found via #{best['rank']} on {k}, local rank not scored"
            from genre_norm import adjusted
            if rec:      # recent velocity available: used for every app, whatever its age
                x, gn = adjusted(vel, rec["ratings_per_day"])
                v = f(x)
                why = (f"{rec['ratings_per_day']:,} ratings/day over the last {rec['interval_days']} days on US+GB+FR"
                       f"{gn} ({found})")
            else:
                x, gn = adjusted(vel, rpd)
                v = f(x)
                why = f"{rpd:,} ratings/day since release on US+GB+FR{gn}, app {age} days old ({found})"
                if age is None or age > c["discovery_lifetime_velocity_max_days"]:
                    if v > c["discovery_old_app_momentum_cap"]:
                        v = c["discovery_old_app_momentum_cap"]
                        why += (f"; capped at {c['discovery_old_app_momentum_cap']}: lifetime velocity of an app "
                                f"older than {c['discovery_lifetime_velocity_max_days']} days")
            fr = fast_riser(item, c)
            if fr:
                v += c["velocity_bonus"]
                why += f", fast riser ({fr})"
            parts.append(v)
            reasons.append(why)

    pv = item.get("play_velocity")
    eq = (pv or {}).get("equivalent")
    if eq and item.get("source") == "googleplay" and not parts:
        # v1.2: Play-only game — Google Play installs/day converted into equivalent App Store ratings/day (ratio per
        # genre measured on games on both stores, play_calibration.py), then the same formula as App Store
        # discovery items (genre normalisation, cap on lifetime velocity of old apps). The Play rank is never scored.
        from genre_norm import adjusted
        k, best = min(dc.items(), key=lambda kv: kv[1]["rank"]) if dc else ("—", {"rank": None})
        x, gn = adjusted(pv, eq["ratings_per_day"])
        v = c["velocity_momentum_base"] + c["velocity_momentum_log_mult"] * math.log10(max(x, 1))
        why = f"{eq['why']}{gn} (found via #{best['rank']} on {k}, rank not scored)"
        age = pv.get("days_since_release")
        if not eq.get("recent") and (age is None or age > c["discovery_lifetime_velocity_max_days"]) \
                and v > c["discovery_old_app_momentum_cap"]:
            v = c["discovery_old_app_momentum_cap"]
            why += (f"; capped at {c['discovery_old_app_momentum_cap']}: lifetime velocity of an app older than "
                    f"{c['discovery_lifetime_velocity_max_days']} days")
        parts.append(v)
        reasons.append(why)

    if not parts:
        if dc:
            k, best = min(dc.items(), key=lambda kv: kv[1]["rank"])
            return NA(f"Discovery chart only (#{best['rank']} on {k}) and no US/GB/FR velocity: not scored.")
        return NA("No traction metric in the sources (Product Hunt/BetaList feeds carry no votes).")

    v = max(parts)
    tb = None if ma else rank_trend_bonus(item, c["rank_trend"])   # 8 Dec 2026: replaces the 7-day delta
    if tb:
        v += tb["value"]
        reasons.append(tb["why"])
    if item.get("also_seen_in"):
        v += c["multi_signal_bonus"]
        reasons.append(f"multi-signal: also seen on {', '.join(item['also_seen_in'])}")
    basis = "data (Google Play)" if item.get("source") == "googleplay" else "data"
    return {"value": _clamp(v), "why": "; ".join(reasons) + ".", "basis": basis}


def rank_trend_bonus(item: dict, c: dict) -> Optional[dict]:
    """Momentum bonus from the rank trend between snapshots (rank_trend.py): places gained in the best chart, plus
    each extra country where the app climbs; capped. A fall or no reference gives no bonus (never a malus)."""
    t = item.get("rank_trend") or {}
    gain, up = t.get("best_gain") or 0, t.get("countries_up") or []
    if gain <= 0 and len(up) <= 1:
        return None
    b = min(c["cap"], gain * c["per_place"] + max(len(up) - 1, 0) * c["per_extra_country"])
    if b <= 0:
        return None
    why = (f"+{gain} places on {t['best_chart']} over {t['interval_days']} days" if gain > 0 else "rank trend")
    if up:
        why += f", climbing in {len(up)} {'country' if len(up) == 1 else 'countries'} ({', '.join(up)})"
    return {"value": b, "why": why + f" (+{b:g} momentum)"}


def fast_riser(item: dict, c: dict) -> Optional[str]:
    """Reason string if the item is a young App Store game with strong velocity, else None."""
    v = item.get("velocity") or {}
    days = v.get("days_since_release")
    charts = {**(item["metrics"].get("charts") or {}), **(item["metrics"].get("discovery_charts") or {})}
    is_game = any(k.endswith("-games") for k in charts) or bool(item["metrics"].get("publishing_charts")) \
        or "Games" in ((item.get("_extra") or {}).get("genres") or [])
    if not is_game or days is None or days > c["velocity_recent_days"]:
        return None
    reasons = []
    if (v.get("ratings_per_day") or 0) >= c["velocity_strong_ratings_per_day"]:
        reasons.append(f"{v['ratings_per_day']:,.0f} ratings/day over {days} days since release")
    if (v.get("chart_rank_delta_prev") or 0) >= c["velocity_strong_climb_since_prev_run"]:
        reasons.append(f"+{v['chart_rank_delta_prev']} places since the previous run")
    return "; ".join(reasons) or None


def category_fit(item: dict, table: dict) -> dict:
    llm = item.get("llm")
    if not llm:
        return NA("Not classified yet.")
    cat = llm["category"]
    return {"value": table.get(cat, 0), "why": f"{cat}: {llm['category_why']}", "basis": "ai_judgement"}


def monetization(item: dict, table: dict, tg: Optional[dict] = None) -> dict:
    """Measured first: a game in a top-grossing Games chart has proven monetization (basis data, value by best
    rank from config). Otherwise the AI judgement of the format."""
    g = item["metrics"].get("top_grossing")
    if g and tg:
        v = next(r["value"] for r in tg["monetization_by_rank"] if g["best_rank"] <= r["max_rank"])
        return {"value": v, "basis": "data",
                "why": f"Measured: #{g['best_rank']} top-grossing Games {g['country']} (ranks {g['ranks']}): monetization is proven."}
    if tg:  # not in any top-grossing chart: not measured, never a low score (young games are not penalized)
        return NA(f"Not in a top-grossing Games chart ({'/'.join(c.upper() for c in tg['countries'])}): monetization not measured.")
    llm = item.get("llm")
    if not llm or llm["monetization"]["level"] == "unknown":
        return NA(llm["monetization"]["why"] if llm else "Not assessed yet.")
    lvl = llm["monetization"]["level"]
    return {"value": table[lvl], "why": f"{lvl}: {llm['monetization']['why']}", "basis": "ai_judgement"}


def growth_leverage(item: dict, c: dict) -> dict:
    m = item["metrics"]
    funding, heads = m.get("total_funding_usd"), m.get("headcount")
    if funding is None and heads is None:
        return NA("No funding or headcount data yet (Specter, phase 4).")
    pts, why = [], []
    if funding is not None:
        pts.append(100 if funding < c["funding_small_usd"] else 30)
        why.append(f"total funding ${funding/1e6:.1f}M")
    if heads is not None:
        pts.append(100 if heads < c["headcount_small"] else 30)
        why.append(f"headcount {heads}")
    return {"value": _clamp(sum(pts) / len(pts)), "why": ", ".join(why) + ".", "basis": "data"}


def acquirability(item: dict, mom: dict, c: dict) -> dict:
    """Traction relative to money raised; traction = momentum sub-score, reused as-is.

    When total funding is unknown, the AI-estimated owner scale stands in for it (an equivalent
    amount from the config) and goes through the same formula; basis becomes "ai_estimate".
    """
    funding = item["metrics"].get("total_funding_usd")
    basis, label = "data", None
    pd = item.get("publisher_data")
    if funding is None and pd and pd["scale"] != "voodoo":
        lvl = {"giant": "large", "known_group": "large"}.get(pd["scale"], pd["scale"])
        funding = c["owner_scale_equivalent_funding_usd"][lvl]
        basis = "data (App Store)"
        label = (f"Measured publisher size (funding unknown): {pd['seller_name']}, {pd['scale']}: {pd['why']} "
                 f"Treated as ~${funding/1e6:g}M raised.")
    elif funding is None and (item.get("play_publisher") or {}).get("scale") in ("indie", "small"):
        pp = item["play_publisher"]                       # v1.1: Play-only game, size from its Play catalogue
        funding = c["owner_scale_equivalent_funding_usd"][pp["scale"]]
        basis = "data (Google Play)"
        label = (f"Measured developer size on Google Play (funding unknown): {pp['scale']}, {pp['why']}. "
                 f"Treated as ~${funding/1e6:g}M raised.")
    elif funding is None:
        owner = ((item.get("llm") or {}).get("owner_scale")) or {}
        lvl = owner.get("level")
        if not lvl or lvl == "unknown":
            return NA("Total funding unknown and owner scale could not be estimated.")
        funding = c["owner_scale_equivalent_funding_usd"][lvl]
        basis = "ai_estimate"
        label = f"AI estimate (funding unknown): owner looks {lvl}, treated as ~${funding/1e6:g}M raised. {owner.get('why', '')}".strip()
    if mom["value"] is None:
        return NA("No traction measure (momentum n/a), so traction per dollar raised cannot be computed.")
    decades = math.log10(max(funding, c["funding_floor_usd"]) / c["funding_floor_usd"])
    factor = max(0.0, 100 - c["funding_drop_per_decade"] * decades)
    v = mom["value"] * factor / 100
    why = (label + " " if label else "") + f"Momentum {mom['value']} against ${funding/1e6:g}M (funding factor {factor:.0f}/100)"
    if basis.startswith("data") and mom["value"] >= c["strong_traction_momentum"] and v < c["strong_traction_floor"]:
        v = c["strong_traction_floor"]
        why += f"; floored at {c['strong_traction_floor']} because traction is strong"
    if basis == "ai_estimate" and v > c["ai_estimate_cap"]:
        v = c["ai_estimate_cap"]
        why += f"; capped at {c['ai_estimate_cap']} because it is an estimate"
    return {"value": _clamp(v), "why": why + ".", "basis": basis}


def score_item(item: dict, cfg: Optional[dict] = None) -> dict:
    cfg = cfg or load_config("scoring.yaml")
    w = cfg["weights"]
    mom = momentum(item, cfg["momentum"])
    subs = {
        "momentum": mom,
        "category_fit": category_fit(item, cfg["category_fit"]),
        "monetization_headroom": monetization(item, cfg["monetization_headroom"], cfg.get("top_grossing")),
        "growth_leverage": growth_leverage(item, cfg["growth_leverage"]),
        "acquirability": acquirability(item, mom, cfg["acquirability"]),
    }
    avail = {k: v for k, v in subs.items() if v["value"] is not None}
    wsum = sum(w[k] for k in avail)
    total = _clamp(sum(w[k] * v["value"] for k, v in avail.items()) / wsum) if wsum else None
    out = {"total": total, "coverage": round(wsum, 2), **subs}
    # v1.3: Voodoo Fit of the M&A and Relationships sections: momentum with the best rank of the last 7 days and no
    # rank-trend bonus (and acquirability, which divides momentum by funding), so an established studio does not
    # enter or leave for a few chart places. "total" keeps today's rank and the trend.
    mom_ma = momentum(item, cfg["momentum"], ma=True)
    s2 = {**subs, "momentum": mom_ma, "acquirability": acquirability(item, mom_ma, cfg["acquirability"])}
    a2 = {k: v for k, v in s2.items() if v["value"] is not None}
    ws2 = sum(w[k] for k in a2)
    out["total_ma"] = _clamp(sum(w[k] * v["value"] for k, v in a2.items()) / ws2) if ws2 else None
    out["momentum_ma"] = {"value": mom_ma["value"], "why": mom_ma["why"]}
    return out


def _norm(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def voodoo_owner(publisher: Optional[str], portfolio: dict) -> Optional[str]:
    """Return the portfolio entry name if the publisher is Voodoo-owned, else None."""
    n = _norm(publisher)
    if not n:
        return None
    for entry in portfolio.get("publishers", []):
        for alias in entry["aliases"]:
            a = _norm(alias)
            if n == a:  # exact match only: "Voodoo Doll Games" must not match "voodoo"
                return entry["name"]
    return None


def category_lever(lever: Optional[str], category: Optional[str], rk: dict) -> Optional[str]:
    """Lever after the category rules: out-of-scope categories → no clear lever; social / dating → Social."""
    if lever in ("M&A", "Publishing", "New Apps", "Social") and category in rk.get("out_of_scope_categories", []):
        return "No clear Voodoo lever"
    if lever == "M&A" and category in rk.get("social_categories", ["social app"]):
        return "Social"
    return lever


def lever_violation(it: dict, rk: Optional[dict] = None) -> Optional[str]:
    """Code-side check of the lever rules the LLM must follow. A violating item is flagged and kept
    out of the top/digest; its LLM text is left untouched."""
    llm = it.get("llm") or {}
    lever, owner = llm.get("voodoo_lever"), (llm.get("owner_scale") or {}).get("level")
    pd = it.get("publisher_data")
    on_chart = it["metrics"].get("charts") or it["metrics"].get("discovery_charts") or it["metrics"].get("publishing_charts")
    if pd and llm.get("relevant") and on_chart and pd.get("lever_rule"):
        want = category_lever(pd["lever_rule"]["lever"], it.get("category"),
                              rk or {"social_categories": ["social app"]})
        if lever != want:
            return f"chart item: measured rule gives {want}, LLM gave {lever}"
        return None
    if lever == "Publishing" and it.get("source") == "googleplay":
        # v1.1: Play-only game — the size measured on its Play catalogue replaces the AI owner_scale; until the
        # catalogue is read the section keeps it "pending" (sections.candidate), a solo developer always qualifies
        pp = it.get("play_publisher")
        if pp and pp["scale"] not in ("indie", "small") and (it.get("owner") or {}).get("type") != "individual":
            return f"Publishing with Google Play developer size '{pp['scale']}' (must be indie or small)"
        return None
    if lever == "Publishing":
        if owner not in ("indie", "small"):
            return f"Publishing with owner_scale '{owner}' (must be indie or small)"
    return None


SCALE_ORDER = ["indie", "small", "mid", "giant"]


def funding_tag(it: dict, c: dict) -> Optional[str]:
    """The company is known (Specter / hand search) and has NO recorded round ("no_rounds") → "pre-funding"
    (indie/small) or "bootstrapped" (scale ≥ threshold). "not_in_specter" (no company found) gives no tag (v1.3)."""
    scale = (it.get("publisher_data") or {}).get("scale")
    if (it.get("funding") or {}).get("status") != "no_rounds" or scale not in SCALE_ORDER:
        return None
    big = SCALE_ORDER.index(scale) >= SCALE_ORDER.index(c["bootstrapped_min_scale"])
    return c["bootstrapped"] if big else c["pre_funding"]


def contact_domain_tag(domain: str, owner: dict) -> str:
    """v1.3, pure (tested): the contact e-mail is on the PARENT's domain (owner of type label / group / publisher whose
    name is in the domain, e.g. Spyke Games ← spykegames.com: evidence of the owner) or on another company's domain
    (an alert: who really runs the account?)."""
    root = re.sub(r"[^a-z0-9]", "", domain.split(".")[0].lower())
    name = re.sub(r"[^a-z0-9]", "", (owner.get("owner") or "").lower())
    if owner.get("type") in ("label", "group", "publisher") and root and name and (root in name or name in root):
        return f"Contact email on parent company domain ({domain})"
    return f"Contact email on another company's domain ({domain})"


def is_real_money(it: dict, cfg: dict) -> bool:
    text = " ".join([it.get("name") or "", it.get("tagline") or "", (it.get("_extra") or {}).get("summary") or ""]).lower()
    pub = _norm((it.get("publisher_data") or {}).get("seller_name") or it.get("publisher"))
    return any(k in text for k in cfg["keywords"]) or pub in {_norm(p) for p in cfg["publishers"]}


def strategic_shareholders(it: dict, sr: dict, blocking: Optional[dict]) -> list:
    """Strategic investors in any round (lead or not) other than the blocking recent lead: informative only."""
    names = {_norm(x): x for x in sr["investors"]}
    out = []
    for r in (it.get("funding") or {}).get("rounds", []):
        for x in (r.get("lead") or []) + (r.get("others") or []):
            if _norm(x) in names and x not in out and not (blocking and x in blocking["investors"]):
                out.append(x)
    return out


def strategic_round(it: dict, sr: dict, today: Optional[date] = None) -> Optional[dict]:
    """Most recent round led or co-led by a strategic investor within the window, else None."""
    today = today or run_today()
    names = {_norm(x) for x in sr["investors"]}
    best = None
    for r in (it.get("funding") or {}).get("rounds", []):
        try:
            d = date.fromisoformat(str(r.get("date")))
        except ValueError:
            continue                      # year-only dates cannot prove a round inside the window
        leads = [x for x in (r.get("lead") or []) if _norm(x) in names]
        if leads and 0 <= (today - d).days <= sr["window_days"] and (best is None or d > best["date"]):
            best = {"date": d, "investors": leads, "amount_usd": r.get("amount_usd")}
    return best


def owner_block(it: dict, orules: dict) -> Optional[str]:
    """App Store items need an identified owner to enter the top (Singapore / Hong Kong entities: same rule,
    named explicitly)."""
    o = it.get("owner")
    if not it.get("publisher_data") or not orules.get("require_resolved_owner") or not o:
        return None
    if o["status"] == "resolved":
        return None
    c = (o.get("entity_country") or "").split(" (")[0]
    if c in orules["sg_hk_countries"]:
        return f"{c} entity without an identified owner"
    return "owner unresolved" + ("" if o.get("researched") else " (not researched yet)")


def exclusion(it: dict, rk: dict, orules: Optional[dict] = None) -> Optional[str]:
    """Why an item is kept out of the top / digest (it always stays in the feeds). None = eligible."""
    llm, sc = it.get("llm"), it.get("score") or {}
    pf = it.get("prefilter")
    if pf and not pf.get("keep_llm"):
        return f"pre-filter ({pf['rule']}): {pf['reason']}"
    if not llm or not llm["relevant"]:
        return "not relevant"
    if "real-money gaming" in it["tags"]:
        return "real-money gaming: outside Voodoo's model"
    if sc.get("total") is None or sc["coverage"] < rk["min_coverage_for_top"]:
        return f"coverage {sc.get('coverage')} below {rk['min_coverage_for_top']}"
    if it["voodoo_lever"] in rk["non_target_levers"]:
        return f"lever: {it['voodoo_lever']}"
    if it["voodoo_lever"] == "M&A" and it["category"] in rk["ineligible_ma_categories"]:
        return f"M&A target in category '{it['category']}'"
    if it.get("lever_rule_violation"):
        return f"lever rule violation: {it['lever_rule_violation']}"
    if orules:
        ob = owner_block(it, orules)
        if ob:
            return ob
    return None


def big_recent_round(it: dict, realism: dict, today: Optional[date] = None) -> Optional[dict]:
    """Largest round above realism.max_round_usd in the window, whatever the investor."""
    today = today or run_today()
    best = None
    for r in (it.get("funding") or {}).get("rounds", []):
        try:
            d = date.fromisoformat(str(r.get("date")))
        except ValueError:
            continue
        amt = r.get("amount_usd") or 0
        if amt > realism["max_round_usd"] and 0 <= (today - d).days <= realism["window_days"] \
                and (best is None or amt > best["amount_usd"]):
            best = {"date": str(d), "amount_usd": amt, "lead": r.get("lead") or []}
    return best


def ma_block(it: dict, cfg: dict) -> Optional[str]:
    """Realism rule: a fresh large round, or a fresh round led by a strategic → not M&A, a relationship to build."""
    big = big_recent_round(it, cfg["sections"]["ma"]["realism"])
    if big:
        return (f"${big['amount_usd']/1e6:.0f}M round on {big['date']}"
                + (f" led by {', '.join(big['lead'])}" if big["lead"] else "") + " (< 12 months)")
    sr = it.get("strategic_round")
    if sr:
        return f"round led by strategic {', '.join(sr['investors'])} on {sr['date']} (< 12 months)"
    return None


RATING_NUM = re.compile(r"(\d[\d,.]*)\s*(k\b)?\s*(?:[A-Z+]{2,8}\s+)?(?:\w+\s+)?(ratings?|reviews?|avis|/day|per day)", re.I)


THRESHOLD_BEFORE = re.compile(r"(>|≥|<|≤|\bmore than|\bless than|\bover|\babove|\bunder|\bbelow|\bat least)\s*$", re.I)


def _all_numbers(d) -> set:
    out = set()
    if isinstance(d, dict):
        for v in d.values():
            out |= _all_numbers(v)
    elif isinstance(d, list):
        for v in d:
            out |= _all_numbers(v)
    elif isinstance(d, (int, float)) and not isinstance(d, bool):
        out.add(float(d))
    return out


def unverified_rating_numbers(it: dict) -> list:
    """Numbers of ratings (or ratings/day) cited in why_voodoo that are in neither the input sent to the LLM nor the
    traction block it was given: the "why" must never cite a count it was not given (e.g. "10 ratings" for a game
    with 2,227 local ratings). Rounding of ±6% is tolerated ("~2.2k")."""
    why = it.get("why_voodoo") or ""
    if not why or not it.get("llm"):
        return []
    from enrich import _llm_input
    known = (_all_numbers(_llm_input(it)) | _all_numbers((it.get("llm") or {}).get("traction_sent"))
             | _all_numbers((it.get("llm") or {}).get("input_sent")))
    if it.get("why_voodoo_original"):           # a reviewed rewrite: its writer saw the review input (section reason…)
        from auto_review import review_input
        known |= _all_numbers(review_input(it))
    # 9 Dec 2026: a rule threshold written as a threshold (">100,000 ratings", "more than 100,000 ratings") is not a
    # count: it is never flagged. Only the thresholds of the written rules qualify, and only after ">"-like words.
    lv = load_config("scoring.yaml")["chart_levers"]
    thresholds = {float(lv["ma"]["min_hit_ratings"]), float(lv["established_app"]["min_ratings"])}
    bad = []
    for m in RATING_NUM.finditer(why):
        try:
            v = float(m.group(1).replace(",", "").rstrip(".")) * (1000 if m.group(2) else 1)
        except ValueError:
            continue
        if v in thresholds and THRESHOLD_BEFORE.search(why[max(0, m.start() - 14):m.start()]):
            continue
        if not any(k == v or (k and abs(k - v) / abs(k) <= 0.06) for k in known):
            bad.append(m.group(0))
    return bad


def traction_scope(it: dict, c: dict) -> Optional[dict]:
    """v1.1, informative tag on every game: where its measured ratings come from. Shares over the App Store
    storefronts US, GB, FR and the chart countries measured locally (velocity["local"]). Pure (tested).
    Play-only games: Google Play ratings are worldwide (no country split) → scope unknown."""
    if it.get("source") == "googleplay":
        return {"tag": "traction scope: unknown (Google Play, worldwide ratings)", "scope": "unknown",
                "why": "Google Play gives one worldwide ratings count, no split by country."}
    v = it.get("velocity") or {}
    counts = {cc.lower(): n for cc, n in (v.get("ratings_by_storefront") or {}).items() if n is not None}
    for cc, r in (v.get("local") or {}).items():
        counts[cc.lower()] = r["ratings"]
    total = sum(counts.values())
    if not total:
        return None
    from publishers import chart_countries
    disc = [cc for cc in chart_countries(it) if cc not in c.get("not_local", [])]
    shares = {cc: n / total for cc, n in counts.items()}
    loc = max(((cc, shares.get(cc, 0)) for cc in disc), key=lambda x: x[1], default=(None, 0))
    base = sum(shares.get(cc, 0) for cc in c["base"])
    pct = {cc.upper(): round(100 * x) for cc, x in sorted(shares.items(), key=lambda kv: -kv[1]) if x >= 0.005}
    if loc[0] and loc[1] > c["local_share"]:
        return {"tag": f"local hit ({loc[0].upper()})", "scope": "local", "country": loc[0].upper(),
                "shares_pct": pct, "ratings": total}
    if base > 0.5:
        return {"tag": "international", "scope": "international", "shares_pct": pct, "ratings": total}
    return {"tag": "spreading abroad", "scope": "exporting", "shares_pct": pct, "ratings": total}


def score_all(items: list) -> None:
    cfg = load_config("scoring.yaml")
    portfolio = load_config("voodoo_portfolio.yaml")
    assert abs(sum(cfg["weights"].values()) - 1.0) < 1e-6, "weights must sum to 1"
    rk = cfg["ranking"]
    for it in items:
        llm = it.get("llm")
        it["category"] = llm["category"] if llm else None
        it["relevant"] = llm["relevant"] if llm else None
        it["why_voodoo"] = llm["why_voodoo"] if llm else ""
        it["why_voodoo_original"] = None
        ar = it.get("auto_review") or {}
        # 8 Dec 2026: a "rewrite" verdict whose rewrite that Opus re-reviewed as OK replaces the displayed why, for the
        # section it was reviewed in; the original stays in llm.why_voodoo and why_voodoo_original (traceability).
        # Audit (9 Dec 2026): a rewrite with a backstage sentence ("input is thin…") is never displayed.
        from enrich import _BACKSTAGE
        if llm and ar.get("why_final") and ar.get("section_reviewed") == (it.get("section") or {}).get("section") \
                and not _BACKSTAGE.search(ar["why_final"]):
            it["why_voodoo_original"], it["why_voodoo"] = llm["why_voodoo"], ar["why_final"]
        it["voodoo_lever"] = llm["voodoo_lever"] if llm else (it.get("prefilter") or {}).get("lever")
        new = category_lever(it["voodoo_lever"], it["category"], cfg["ranking"])
        it["lever_override"] = None
        if llm and new != it["voodoo_lever"]:
            it["lever_override"] = f"{it['voodoo_lever']} → {new} (category '{it['category']}')"
            it["voodoo_lever"] = new
        if llm and not it.get("tagline"):
            it["tagline"] = llm["one_liner"]
            it["tagline_is_ai"] = True

        pd = it.get("publisher_data") or {}
        owner = pd.get("matched") if pd.get("scale") == "voodoo" else voodoo_owner(it.get("publisher"), portfolio)
        it["tags"] = ["early prototype"] if it["source"] == "hackernews" else []
        it["voodoo_portfolio"] = owner
        if owner:
            it["score"] = None            # never scored: it is already Voodoo's
            it["top_eligible"] = False
            continue
        it["score"] = score_item(it, cfg)
        sc = it["score"]
        cap_p = rk["early_prototype_cap"]
        if "early prototype" in it["tags"] and sc["total"] is not None and sc["total"] > cap_p:
            sc["uncapped_total"], sc["total"] = sc["total"], cap_p
            sc["total_ma"] = min(sc.get("total_ma") or cap_p, cap_p)
            sc["cap_note"] = f"Early prototype: score capped at {cap_p} (was {sc['uncapped_total']})."
        it["lever_rule_violation"] = lever_violation(it, rk)
        if is_real_money(it, rk["real_money_gaming"]):
            it["tags"].append("real-money gaming")
        if fast_riser(it, cfg["momentum"]):
            it["tags"].append("fast riser")
        rt = (it.get("rating") or {}).get("weighted")
        if rt is not None and rt < cfg["ratings"]["low_rating_alert"]:
            it["tags"].append("low rating")   # alert only: not in the score
        orules = cfg.get("owner_rules")
        o = it.get("owner") or {}
        if it.get("publisher_data") and o.get("status") == "unresolved":
            it["tags"].append("owner unresolved")
        for d in o.get("foreign_contact_domains") or []:
            it["tags"].append(contact_domain_tag(d, o))
        sr = strategic_round(it, orules["strategic_round"]) if orules else None
        it["strategic_round"] = {**sr, "date": str(sr["date"])} if sr else None
        if sr:
            it["tags"].append("recently funded by strategic")
        for x in (strategic_shareholders(it, orules["strategic_round"], sr) if orules else []):
            it["tags"].append(f"strategic shareholder: {x}")   # informative: no blocking
        if "sections" in cfg:
            it["ma_block"] = ma_block(it, cfg)
            if big_recent_round(it, cfg["sections"]["ma"]["realism"]):
                it["tags"].append(f"recent round > ${cfg['sections']['ma']['realism']['max_round_usd']/1e6:.0f}M")
        g = it["metrics"].get("top_grossing")
        if g and re.search(r"\b(no|without (a|any)) (real )?hit|no hit yet|not yet a hit", it.get("why_voodoo") or "", re.I):
            it["lever_rule_violation"] = it.get("lever_rule_violation") or \
                f"why_voodoo says 'no hit' but the game is #{g['best_rank']} top-grossing {g['country']}"
        if it.get("why_voodoo"):              # v1.3: candidate label, nothing said about what Voodoo would do
            from enrich import why_wording_ok
            it["why_wording_ok"] = why_wording_ok(it["why_voodoo"])
        bad = unverified_rating_numbers(it)
        it["why_unverified_numbers"] = bad or None
        if bad:
            it["tags"].append("why cites unmeasured ratings")
        it["exclusion"] = exclusion(it, rk, orules)
        it["top_eligible"] = it["exclusion"] is None
        if it["source"] == "googleplay":
            it["tags"].append("source: Google Play")
        ts = traction_scope(it, cfg["traction_scope"]) if it.get("category") in GAME_CATEGORIES else None
        it["traction_scope"] = ts
        if ts:
            it["tags"].append(ts["tag"])
        ft = funding_tag(it, cfg["funding_tags"])
        if ft:  # informative only: set after score and eligibility, changes neither
            it["tags"].append(ft)


def _is_chart_ma(i: dict) -> bool:
    return i.get("voodoo_lever") == "M&A" and bool(i["metrics"].get("charts")) and bool(i.get("publisher_data"))


def rank(pool: list) -> list:
    """Order by score, except that an early prototype is never placed ahead of an M&A target measured
    in the App Store charts."""
    others = sorted((i for i in pool if "early prototype" not in i.get("tags", [])),
                    key=lambda i: i["score"]["total"], reverse=True)
    protos = sorted((i for i in pool if "early prototype" in i.get("tags", [])),
                    key=lambda i: i["score"]["total"], reverse=True)
    # Everything up to the last chart M&A target keeps its order; prototypes may only enter after it,
    # merged by score with the remaining items (stable sort keeps non-prototypes first on ties).
    cut = max((k for k, i in enumerate(others) if _is_chart_ma(i)), default=-1) + 1
    tail = sorted(others[cut:] + protos, key=lambda i: i["score"]["total"], reverse=True)
    return others[:cut] + tail


def select_top(items: list, n: int, cfg: Optional[dict] = None) -> list:
    """Up to n targets (variable length: only score >= ranking.top_gate.min_score with a resolved owner), with diversity: at least one item per required feed (when one is eligible), at most
    max_per_category per category, max_per_source per source, max_per_publisher per known publisher.
    Used for the top list and the digest proposals."""
    cfg = cfg or load_config("scoring.yaml")
    div = cfg["ranking"]["diversity"]
    cap, src_cap, pub_cap = div["max_per_category"], div.get("max_per_source", {}), div.get("max_per_publisher", n)
    gate = cfg["ranking"].get("top_gate") or {}
    pool = rank([i for i in items if i.get("top_eligible")
                 and i["score"]["total"] >= gate.get("min_score", 0)
                 and (not gate.get("require_resolved_owner") or (i.get("owner") or {}).get("status") == "resolved")])
    chosen, per_cat, per_src, per_pub = [], {}, {}, {}

    def ok(i):
        pub = i.get("publisher") if i.get("publisher_data") else None
        return (per_cat.get(i["category"], 0) < cap
                and per_src.get(i["source"], 0) < src_cap.get(i["source"], n)
                and (pub is None or per_pub.get(pub, 0) < pub_cap))

    def take(i):
        chosen.append(i)
        per_cat[i["category"]] = per_cat.get(i["category"], 0) + 1
        per_src[i["source"]] = per_src.get(i["source"], 0) + 1
        if i.get("publisher_data"):
            per_pub[i["publisher"]] = per_pub.get(i["publisher"], 0) + 1

    for feed in div.get("require_each_feed", []):
        if len(chosen) >= n:
            break
        best = next((i for i in pool if i["feed"] == feed and ok(i)), None)
        if best:
            take(best)
    for i in pool:
        if len(chosen) >= n:
            break
        if i not in chosen and ok(i):
            take(i)
    return rank(chosen)
