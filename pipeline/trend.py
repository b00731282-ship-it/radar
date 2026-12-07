"""Weekly digest: "Trend of the week".

    python pipeline/trend.py

Facts are computed in code from data/items.json (publisher countries by legal form, categories of the chart
games, recent releases and fast risers, funding tickets of the top targets). the LLM then writes 2-3 sentences
from those facts only. Every number in the text must appear in the facts, otherwise the text is rejected.
Also "Rising this week": the 3-5 games released in the last 60 days with the highest velocity (ratings per day since
release, US+GB+FR), whatever their place in the top 10. Computed in code, no LLM.
Output: data/digest/trend-<ISO week>.json (the trend text is labelled as an AI summary).
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pydantic import BaseModel  # noqa: E402

from common import DATA, load_config, now_iso  # noqa: E402
from enrich import MODEL, PRICES, _usage  # noqa: E402
from publishers import funding_for, is_game  # noqa: E402
from sections import build_rows  # noqa: E402


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def country_of(seller: str, patterns: list) -> str:
    n = _norm(seller)
    for p in patterns:
        if re.search(p["match"], n):
            return p["country"]
    return "unknown"


def rising(items: list, n: int = 5, days: int = 60) -> list:
    """Young games by velocity. Excludes Voodoo's own apps and real-money gaming; giants are kept and labelled."""
    rows = [i for i in items if i.get("publisher_data") and is_game(i) and not i.get("voodoo_portfolio")
            and "real-money gaming" not in (i.get("tags") or [])
            and (i.get("velocity") or {}).get("days_since_release") is not None
            and i["velocity"]["days_since_release"] <= days]
    rows.sort(key=lambda i: i["velocity"]["ratings_per_day"] or 0, reverse=True)
    out = []
    for i in rows[:n]:
        v, pd = i["velocity"], i["publisher_data"]
        out.append({"name": i["name"], "publisher": display_name(pd["seller_name"], load_config("funding.yaml")), "publisher_scale": pd["scale"],
                    "category": i["category"], "lever": i.get("voodoo_lever"),
                    "released": v["release_date"], "days_since_release": v["days_since_release"],
                    "ratings_us_gb_fr": v["app_ratings"], "ratings_by_storefront": v["ratings_by_storefront"],
                    "ratings_per_day": v["ratings_per_day"], "chart_rank_best": i["metrics"].get("chart_rank"),
                    "chart_places_since_prev_run": v.get("chart_rank_delta_prev"),
                    "funding": (i.get("funding") or {}).get("ticket", "unknown"),
                    "tags": i.get("tags", []), "url": i["source_url"]})
    return out  # fewer than 3 young games: show what exists, never pad


def discovery_picks(items: list, exclude: frozenset = frozenset()) -> list:
    """Games found in TR/VN/KR charts, absent or nearly absent from US/GB/FR. No score shown.
    Excludes non-relevant items, Voodoo's own apps, real-money gaming and known groups / giants (Market signal)."""
    c = load_config("scoring.yaml")["discovery_picks"]
    rows = []
    for i in items:
        m = i["metrics"]
        dg = {k: v for k, v in (m.get("discovery_charts") or {}).items() if k.endswith("-games")}
        n_us = (i.get("rating") or {}).get("ratings_count") or 0
        if i["id"] in exclude:            # already in a section: an item appears in one place only
            continue
        if not dg or m.get("charts") or not i.get("relevant") or i.get("voodoo_portfolio") \
                or "real-money gaming" in (i.get("tags") or []) or i.get("voodoo_lever") == "Market signal" \
                or n_us >= c["max_ratings_us_gb_fr"]:
            continue
        best_k, best = min(dg.items(), key=lambda kv: kv[1]["rank"])
        rows.append({"name": i["name"], "country": best_k.split("-")[0].upper(), "local_rank": best["rank"],
                     "local_charts": {k: v["rank"] for k, v in (m.get("discovery_charts") or {}).items()},
                     "publisher": display_name(i.get("publisher") or "", load_config("funding.yaml")), "category": i.get("category"),
                     "lever": i.get("voodoo_lever"), "ratings_us_gb_fr": n_us if i.get("rating") else "not available",
                     "one_liner": (i.get("llm") or {}).get("one_liner"), "url": i["source_url"]})
    rows.sort(key=lambda r: r["local_rank"])
    return rows[:c["count"]]


SMALL = {"ve", "and", "of", "de"}


def display_name(seller: str, fcfg: dict) -> str:
    """Readable publisher name: the short name from funding.yaml when the publisher is there, else the
    sellerName with ALL-CAPS normalized to title case (GRAND GAMES OYUN... → Grand Games Oyun...)."""
    n = _norm(seller)
    for e in fcfg.get("publishers", []):
        if n in {_norm(a) for a in e["aliases"]}:
            return e["name"]
    if seller and seller.upper() == seller:
        return " ".join(w.lower() if w.lower() in SMALL else w.capitalize() for w in seller.split())
    return seller


def facts(items: list) -> dict:
    pats = load_config("legal_forms.yaml")["patterns"]
    chart_games = [i for i in items if i.get("relevant") and i.get("publisher_data") and is_game(i)]
    targets = [i for i in chart_games if i.get("voodoo_lever") in ("M&A", "Publishing")]
    secs = build_rows(items)
    ids = {r["id"] for k in ("publishing", "ma", "social") for r in secs[k]["items"]}
    top = [i for i in items if i["id"] in ids]          # this week's section targets (no forced places)

    def countries(rows):
        pubs = {i["publisher_data"]["seller_name"]: country_of(i["publisher_data"]["seller_name"], pats) for i in rows}
        return dict(Counter(pubs.values()).most_common()), len(pubs)

    t_c, t_n = countries(targets)
    a_c, a_n = countries(chart_games)
    recent = [i for i in chart_games if (i.get("velocity") or {}).get("days_since_release") is not None
              and i["velocity"]["days_since_release"] <= 60]
    funded = [i for i in top if (i.get("funding") or {}).get("total_usd") is not None]
    inv = Counter(x for i in funded for x in i["funding"]["key_investors"])
    # Lead investors of verified rounds (config/funding.yaml, with sources) across target publishers
    # (M&A / Publishing / Social, chart items), whatever their place in the top 10.
    fcfg = load_config("funding.yaml")
    tgt = {}
    for i in items:
        f = i.get("funding") or {}
        if f.get("status") == "verified" and i.get("relevant") and i.get("voodoo_lever") in ("M&A", "Publishing", "Social"):
            tgt.setdefault(i["publisher"], f)
    leads = {}
    for pub, f in tgt.items():
        for r in f.get("rounds", []):
            ls = r.get("lead") or []
            for lead in ls:
                amt = r["amount_usd"] / 1e6
                e = {"publisher": display_name(pub, fcfg), "date": r["date"], "year": r["date"][:4],
                     # round type only when a funding.yaml source states it; else the neutral label
                     "round": r["type"] if r.get("type") and r.get("type") != "None" and r.get("type_source")
                     else (r.get("label") or "funding round"),
                     "role": "backed (sources disagree on the lead)" if r.get("lead_disputed") else
                     "led" if len(ls) == 1 else "co-led with " + ", ".join(x for x in ls if x != lead),
                     "amount_usd_m": int(amt) if amt == int(amt) else round(amt, 2)}
                leads.setdefault(lead, []).append(e)
    multi_leads = {k: sorted(v, key=lambda x: x["date"]) for k, v in leads.items() if len({x["publisher"] for x in v}) > 1}
    return {
        "date": datetime.now(timezone.utc).date().isoformat(),
        "lead_investors_in_several_target_publishers (verified rounds, config/funding.yaml)": multi_leads,
        "scope": "App Store top-25 free charts (overall + games) in US, FR, GB (scored) and TR, VN, KR (discovery only), plus Show HN / Product Hunt / BetaList",
        "chart_games_relevant": len(chart_games),
        "chart_game_publishers": a_n,
        "chart_game_publishers_by_country_legal_form": a_c,
        "target_publishers_M&A_or_Publishing": t_n,
        "target_publishers_by_country_legal_form": t_c,
        "chart_games_by_category": dict(Counter(i["category"] for i in chart_games).most_common()),
        "target_games_by_category": dict(Counter(i["category"] for i in targets).most_common()),
        "games_released_last_60_days": [
            {"name": i["name"], "category": i["category"], "days": i["velocity"]["days_since_release"],
             "ratings_per_day": i["velocity"]["ratings_per_day"], "lever": i["voodoo_lever"]} for i in recent],
        "targets_per_section": {secs[k]["title"]: len(secs[k]["items"]) for k in ("publishing", "ma", "social")},
        "studios_to_watch (real local traction, game not global-ready)": [
            {"studio": r["owner"], "game": r["name"], "local_velocity": r["local_velocity"], "reason": r["reason"]}
            for r in secs["studios_to_watch"]["items"]],
        "relationships_to_build (not M&A: fresh large or strategic-led round)": [
            {"owner": r["owner"], "reason": r["reason"]} for r in secs["relationships"]["items"]],
        "section_targets_tickets_verified": [{"publisher": display_name(i["publisher"], fcfg), "total_usd_m": round(i["funding"]["total_usd"] / 1e6, 2),
                                   "ticket": i["funding"]["ticket"], "investors": i["funding"]["key_investors"]} for i in funded],
        "section_targets_funding_unknown": sum(1 for i in top if (i.get("funding") or {}).get("total_usd") is None),
        "investors_in_more_than_one_section_target": {k: v for k, v in inv.items() if v > 1},
        "caveats": ["publisher country inferred from legal form only; 'unknown' when ambiguous",
                    "one day of data: categories are a snapshot, not a trend over time",
                    "ratings are the sum of the US, GB and FR storefronts, not worldwide"],
    }


class Trend(BaseModel):
    text: str


SYSTEM = """You write the "Trend of the week" box of a weekly market radar for Voodoo's Growth & M&A team.
From the JSON facts only, write 2 or 3 sentences (max 70 words) on ONE pattern worth noticing (for example where the
target publishers come from, which game categories dominate or are launching, the funding tickets and investors, or
the studios listed as relationships to build).
Rules: use exact figures from the facts, never round, never add a number that is not in the facts, never add outside
knowledge. If you mention publisher countries, say they come from legal forms. If the facts list a lead investor
in several target publishers, that is a strong pattern: mention it with the exact rounds, dates and amounts given,
and keep each "role" exactly: "backed" when the role says backed (never led/co-led then), "co-led" (and with whom)
when it says co-led, "led" only when it says led. Cite each round with its year. Write publisher names exactly as
given in the facts.
Name a round only by its "round" value; never relabel it (e.g. never call a "funding package" a seed round). Do not call a one-day snapshot a trend
over time. Plain English, no bullet points."""


def numbers(s: str) -> set:
    return {x.rstrip(".,").replace(",", "") for x in re.findall(r"\d[\d,]*\.?\d*", s)}


def main() -> int:
    import anthropic

    items = json.loads((DATA / "items.json").read_text())["items"]
    # Funding is re-read from config/funding.yaml so a digest-only run reflects the latest verified data.
    fcfg, tcfg = load_config("funding.yaml"), load_config("scoring.yaml")["tickets"]
    for i in items:
        if i.get("publisher_data"):
            o = i.get("owner") or {}
            i["funding"] = funding_for(i["publisher_data"].get("seller_name"), fcfg, tcfg,
                                       owner=o.get("owner") if o.get("status") == "resolved" else None)
    f = facts(items)
    allowed = numbers(json.dumps(f))
    client = anthropic.Anthropic()
    text, usage = None, None
    for attempt in range(2):
        resp = client.beta.messages.parse(
            model=MODEL, max_tokens=4000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "medium"}, system=SYSTEM,
            messages=[{"role": "user", "content": json.dumps(f, ensure_ascii=False)}], output_format=Trend)
        usage = _usage(resp)
        cand = resp.parsed_output.text.strip()
        bad = numbers(cand) - allowed
        if not bad:
            text = cand
            break
        print(f"  ✗ attempt {attempt + 1} rejected, numbers not in facts: {sorted(bad)}")
    week = datetime.now(timezone.utc).strftime("%G-W%V")
    secs = build_rows(items)
    picks = discovery_picks(items, frozenset(r["id"] for v in secs.values() for r in v["items"]))
    out = {"week": week, "generated_at": now_iso(), "label": "AI summary", "model": MODEL,
           "text": text, "status": "ok" if text else "rejected: numbers not grounded", "facts": f, "usage": usage,
           # Three sections, each with its own logic (pipeline/sections.py), plus the studios to build a relationship
           # with instead of buying. "Rising this week" is superseded by the Publishing section.
           "sections": {k: {**v, "label": "scored in code (config/scoring.yaml → sections)"} for k, v in secs.items()},
           "discovery_picks": {"label": "data (App Store TR/VN/KR charts), no score", "items": picks}}
    p = DATA / "digest" / f"trend-{week}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for key in ("publishing", "studios_to_watch", "ma", "social", "relationships"):
        sec = secs[key]
        print(f"\n{sec['title']} ({len(sec['items'])}):")
        for k, r in enumerate(sec["items"], 1):
            print(f"  {k}. [{r['section_score']}] {r['name']} — {r['owner']}"
                  + (f" · {r['ticket']}" if key in ("ma", "relationships") else "")
                  + (f"\n     why not M&A: {r['reason']}" if key == "relationships" else
                     f"\n     {r['reason']}" if key == "studios_to_watch" else f"\n     {r['why_voodoo']}"))
    print(f"\nDiscovery picks (TR/VN/KR games, < 1,000 ratings on US+GB+FR, no score):")
    for k, r in enumerate(picks, 1):
        print(f"  {k}. {r['name']} — {r['country']} #{r['local_rank']} {r['local_charts']} · {r['publisher']} · "
              f"{r['category']} · US+GB+FR ratings: {r['ratings_us_gb_fr']} · {r['lever']}\n     {r['one_liner']}")
    print(f"\nTrend of the week ({week}, AI summary):\n{text or '— rejected, nothing published —'}")
    print(f"\ncost ${usage['cost_usd']}  → {p}")
    return 0 if text else 1


if __name__ == "__main__":
    sys.exit(main())
