"""Funding of every section entrant from the Specter API (v1.3, 8 Dec 2026).

Key: SPECTER_API_KEY in .env (loaded by common.load_dotenv), sent only in the X-API-Key header; never printed,
logged or cached. Base https://app.tryspecter.com/api/v1 (docs: https://api.tryspecter.com/llms-full.txt).

Per entrant, on its OWNER (the company that owns the store account, owners.py), cached 7 days:
  1. match: POST /companies/resolve (free). A website domain of the owner (its own site: never a store, a hosting
     sub-domain or a press site) is tried first, an exact match; else the owner's name, accepted only when Specter's
     company name is the same name once legal forms are removed. Nothing accepted → "not_in_specter".
  2. rounds: GET /companies/{id}/funding-rounds (1 credit per page of 50).
Status: "verified" (source "Specter API", company id, rounds with date, amount, lead investors, checked date),
"no_rounds" (a Specter company matched, with no recorded round) or "not_in_specter" (no company matched: says
nothing about funding; never counted as "no round"). A hand-verified entry of
config/funding.yaml stays the reference; Specter's result is kept next to it (funding["specter"]) and any
difference is flagged.
Credits: GET /organization/credits (free) before the run; requests stop cleanly on HTTP 402 (OUT_OF_CREDITS,
DAILY_CREDIT_CAP_REACHED, CREDIT_LIMIT_REACHED) or when the balance would not cover the next call; the entrants left
are reported "not_checked (Specter quota reached)". Credits used = balance before − balance after.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import urlparse

from common import DATA, now_iso, parse_iso, utcnow

BASE = "https://app.tryspecter.com/api/v1"
CACHE = DATA / "cache" / "specter.json"
CACHE_DAYS = 7
NOT_OWN_DOMAINS = ("apple.com", "google.com", "tryspecter.com", "pocketgamer.biz", "mobidictum.com", "gamigion.com",
                   "builtin.com", "investgame.net", "prtimes.jp", "dealroom.co", "company-information.service.gov.uk",
                   "linkedin.com", "crunchbase.com", "facebook.com", "instagram.com", "x.com", "twitter.com",
                   "tiktok.com", "youtube.com", "medium.com", "notion.site", "sifted.eu", "techcrunch.com", "tech.eu",
                   "egirisim.com", "webrazzi.com")
HOSTING = ("netlify.app", "web.app", "firebaseapp.com", "github.io", "app-ads-txt.com", "wixsite.com", "carrd.co",
           "vercel.app", "pages.dev", "herokuapp.com", "blogspot.com", "wordpress.com", "itch.io", "glitch.me")
LEGAL = r"\b(inc|llc|ltd|limited|corp|co|gmbh|sas|sarl|bv|ab|oy|as|a s|anonim sirketi|as|pte|plc|srl|spa|kk|jsc)\b"


class QuotaReached(Exception):
    pass


def _key() -> str:
    k = os.environ.get("SPECTER_API_KEY")
    if not k:
        raise RuntimeError("SPECTER_API_KEY missing from the environment / .env")
    return k


def _req(method: str, path: str, **kw):
    import requests
    for attempt in range(4):
        r = requests.request(method, BASE + path, headers={"X-API-Key": _key(), "Content-Type": "application/json"},
                             timeout=30, **kw)
        if r.status_code == 429 or r.status_code == 503:
            wait = float(r.headers.get("X-RateLimit-Reset") or r.headers.get("Retry-After") or 2 ** attempt)
            time.sleep(min(max(wait, 1.0), 30.0))
            continue
        if r.status_code == 402:
            code = (r.json() or {}).get("errorCode") if r.headers.get("content-type", "").startswith("application/json") else None
            raise QuotaReached(code or "402")
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"Specter {path}: still rate-limited after retries")


def credits() -> dict:
    """Free call: {credit_limit, used, remaining, unlimited, daily_cap, daily_used, daily_remaining}."""
    return _req("GET", "/organization/credits")


def norm_name(s: Optional[str]) -> str:
    """Pure (tested): lower case, accents and legal forms removed, e.g. 'Thrive Games, LLC' → 'thrive games'."""
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c)).replace("ı", "i")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(LEGAL, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def owner_name(it: dict) -> Optional[str]:
    o = it.get("owner") or {}
    n = o.get("owner")
    if not n or o.get("status") != "resolved":
        return None
    return re.sub(r"\s*\([^)]*\)\s*$", "", n).strip()      # "(seller account: …)", "(Devin Doty)", …


def own_domain(url: Optional[str]) -> Optional[str]:
    """Pure (tested): the registrable domain of a company's own site, or None for stores, press, hosting sub-domains."""
    if not url:
        return None
    m = re.search(r"https?://\S+", url)
    host = (urlparse(m.group(0)).hostname if m else urlparse("http://" + url.strip()).hostname) or ""
    host = host.lower().removeprefix("www.") if hasattr(str, "removeprefix") else re.sub(r"^www\.", "", host.lower())
    if not host or "." not in host:
        return None
    if any(host == d or host.endswith("." + d) for d in NOT_OWN_DOMAINS + HOSTING):
        return None
    labels = host.split(".")
    two_level = len(labels) >= 3 and labels[-2] in ("co", "com", "net", "org", "ac") and len(labels[-1]) == 2
    if len(labels) > (3 if two_level else 2):
        return None                     # a sub-domain (e.g. ocean-joy.yalegame.com): not proof of the company's domain
    return host


def identifiers(it: dict) -> dict:
    o = it.get("owner") or {}
    pl = (it.get("_extra") or {}).get("play_details") or {}
    urls = list(o.get("sources") or []) + [pl.get("developer_website"), (it.get("play") or {}).get("developer_website")]
    doms = []
    for u in urls:
        d = own_domain(u)
        if d and d not in doms:
            doms.append(d)
    return {"name": owner_name(it), "domains": doms[:3], "person": o.get("type") == "individual",
            "researched": bool(o.get("checked_at")) and not o.get("inferred")}   # owners.yaml, sourced by hand


def match(ids: dict) -> Optional[dict]:
    """Free: a Specter company for the owner, or None. Domain (exact) first, then the same normalized name."""
    queries = [{"domain": d} for d in ids["domains"]]
    if ids["name"] and len(ids["name"]) >= 3:
        queries.append({"name": ids["name"]})
    if not queries:
        return None
    res = _req("POST", "/companies/resolve", json={"to_resolve": queries})
    for q, grp in zip(queries, res):
        for c in grp.get("matches") or []:
            if "domain" in q and (c.get("match_confidence") or 0) >= 0.99:
                return {**c, "matched_on": f"domain {q['domain']}"}
            if "name" in q and norm_name(c.get("name")) == norm_name(q["name"]) and norm_name(q["name"]):
                # a name alone can be a homonym: accepted only for an owner researched by hand (owners.yaml), or
                # when the Specter company's domain is one of the owner's own domains
                if ids.get("researched") or (c.get("domain") and c["domain"] in ids["domains"]):
                    return {**c, "matched_on": f"name {q['name']!r} (Specter: {c.get('name')!r}, "
                                              f"confidence {c.get('match_confidence')})"}
                ids.setdefault("homonyms", []).append(f"{c.get('name')} ({c.get('domain') or 'no domain'}, {c['id']})")
    return None


def rounds(company_id: str) -> List[dict]:
    out, page = [], 0
    while True:
        got = _req("GET", f"/companies/{company_id}/funding-rounds", params={"limit": 50, "page": page})
        out += got
        if len(got) < 50:
            return out
        page += 1


def to_funding(company: Optional[dict], rds: List[dict], tcfg: dict, checked_at: str,
               homonyms: Optional[List[str]] = None) -> dict:
    """Pure (tested): Specter result → it["funding"] (status verified / no_rounds / not_in_specter)."""
    from publishers import ticket
    if not company:
        return {"status": "not_in_specter", "total_usd": None, "ticket": "unknown", "source": "Specter API",
                "checked_at": checked_at, "note": "no Specter company matched the owner's domain or exact name"
                + (f"; homonym(s) not used: {', '.join(homonyms)}" if homonyms else "")}
    src = f"Specter API, company {company['id']} ({company.get('name')}), matched on {company['matched_on']}"
    if not rds:
        return {"status": "no_rounds", "total_usd": None, "ticket": "unknown", "source": src,
                "checked_at": checked_at, "note": "Specter company with no recorded funding round"}
    rounds_ = []
    for r in rds:
        inv = r.get("investors") or []
        rounds_.append({"date": r.get("announced_on"), "type": r.get("investment_type"), "type_source": "Specter API",
                        "amount_usd": r.get("raised_amount_usd"),
                        "lead": [i["investor_name"] for i in inv if i.get("is_lead_investor")],
                        "others": [i["investor_name"] for i in inv if not i.get("is_lead_investor")],
                        "specter_round_id": r.get("funding_round_id")})
    amounts = [r["amount_usd"] for r in rounds_ if r["amount_usd"]]
    total = sum(amounts) if amounts else None
    leads = []
    for r in rounds_:
        for x in r["lead"] + r["others"]:
            if x not in leads:
                leads.append(x)
    f = {"status": "verified", "total_usd": total, "ticket": ticket(total, tcfg), "funded_entity": company.get("name"),
         "matched_via": "specter", "key_investors": leads[:3], "rounds": rounds_, "source": src,
         "checked_at": checked_at, "last_round_date": max((r["date"] for r in rounds_ if r["date"]), default=None)}
    if len(amounts) < len(rounds_):
        f["note"] = (f"{len(rounds_) - len(amounts)} of {len(rounds_)} rounds without a disclosed amount: total is the "
                     "sum of the disclosed ones" if amounts else "rounds found, no amount disclosed")
    return f


def annotate(items: List[dict], tcfg: dict, offline: bool = False) -> dict:
    """Sets it["funding"] for the section entrants `items`. Returns stats incl. credits."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    now = utcnow()
    stats = {"entrants": len(items), "owners": 0, "cached": 0, "checked": 0, "verified": 0, "no_rounds": 0,
             "not_in_specter": 0,
             "not_checked": 0, "kept_funding_yaml": 0, "differences": [], "requests_charged": 0, "stopped": None}
    groups: Dict[str, List[dict]] = {}
    for it in items:
        ids = identifiers(it)
        k = norm_name(ids["name"]) or (ids["domains"][0] if ids["domains"] else None)
        if not k:
            it["funding"] = {**(it.get("funding") or {}), "status": "not_checked", "total_usd": None,
                             "ticket": "unknown", "note": "owner not identified: nothing to look up"}
            stats["not_checked"] += 1
            continue
        groups.setdefault(k, []).append((it, ids))
    stats["owners"] = len(groups)
    before = None
    todo = [k for k, g in groups.items()
            if not (cache.get(k) and (now - parse_iso(cache[k]["checked_at"])).days < CACHE_DAYS)]
    if todo and not offline:
        before = credits()
        stats["credits_before"] = {x: before.get(x) for x in ("credit_limit", "used", "remaining", "unlimited")}
        rem = None if before.get("unlimited") else before.get("remaining")
        for k in todo:
            ids = groups[k][0][1]
            if rem is not None and rem < 1:
                stats["stopped"] = "credit balance exhausted before the next lookup"
                break
            try:
                comp = match(ids)
                rds = rounds(comp["id"]) if comp else []
            except QuotaReached as q:
                stats["stopped"] = f"Specter quota reached ({q})"
                break
            if comp:
                stats["requests_charged"] += 1
                rem = rem - 1 if rem is not None else None
            cache[k] = {"checked_at": now_iso(), "company": comp, "rounds": rds, "identifiers": ids}
            stats["checked"] += 1
        CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
        after = credits()
        stats["credits_after"] = {x: after.get(x) for x in ("used", "remaining")}
        stats["credits_used"] = (after.get("used") or 0) - (before.get("used") or 0)
    for k, g in groups.items():
        e = cache.get(k)
        fresh = e and (now - parse_iso(e["checked_at"])).days < CACHE_DAYS
        for it, _ in g:
            cur = it.get("funding") or {}
            if not fresh:
                it["funding"] = {**cur, "status": cur.get("status") if cur.get("status") == "verified" else "not_checked",
                                 "note": stats["stopped"] or "Specter not reachable (offline)"}
                stats["not_checked"] += cur.get("status") != "verified"
                continue
            stats["cached"] += k not in todo
            sp = to_funding(e["company"], e["rounds"], tcfg, e["checked_at"], (e.get("identifiers") or {}).get("homonyms"))
            if cur.get("status") == "verified" and cur.get("matched_via") not in ("specter", "press"):
                # hand-verified (config/funding.yaml) stays the reference; Specter's view kept and compared
                it["funding"] = {**cur, "specter": {k2: sp.get(k2) for k2 in ("status", "total_usd", "source",
                                                                              "checked_at", "last_round_date")}}
                stats["kept_funding_yaml"] += 1
                if sp["status"] != "verified" or (sp.get("total_usd") or 0) != (cur.get("total_usd") or 0):
                    stats["differences"].append(f"{it['name'][:30]}: funding.yaml ${cur.get('total_usd') or 0:,.0f} "
                                                f"vs Specter {sp['status']} ${sp.get('total_usd') or 0:,.0f}")
                stats["verified"] += 1
            else:
                it["funding"] = sp
                stats[sp["status"]] += 1
            f = it["funding"]
            it["metrics"]["total_funding_usd"] = f.get("total_usd") if f["status"] == "verified" else None
    return stats
