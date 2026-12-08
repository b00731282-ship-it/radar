"""Google Play installs of the Publishing candidates (google-play-scraper), kept only for a listing MATCHED to the
App Store app (8 Dec 2026). See RELIABILITY.md → Google Play.

Matching (never on the title alone):
  1. candidate listings: the Play search page (play.google.com/store/search, parsed for details?id=… links) for the
     App Store name and for the seller / copyright company, in the storefronts where the game is charted, then US.
     The library's own search() is not used to pick ids: in v1.2.7 its first ("featured") hit often has appId None.
  2. details of each candidate with google_play_scraper.app().
  3. matched = the Play developer is the App Store seller or the company in its copyright line (same normalized
     name), or shares its website / e-mail domain, AND (similar title OR release dates within 21 days).
     A developer match with neither is "developer_match_title_differs" (shown, never used by a rule).
Stored per item in it["play"]: status, app_id, url, title, developer (+ e-mail, website), installs (public bucket,
e.g. "10,000,000+"), min_installs (its lower bound, used by rules) and real_installs (undocumented, informative).
Cached in data/cache/play.json for `cache_days`.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import requests

from common import DATA, domain_of, now_iso, parse_iso

CACHE_PATH = DATA / "cache" / "play.json"
SEARCH = "https://play.google.com/store/search"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
                         "Version/17.0 Safari/605.1.15", "Accept-Language": "en-US,en;q=0.8"}
PAUSE_S = 1.0
MAX_CANDIDATES = 8
RELEASE_GAP_DAYS = 21
CACHE_DAYS = 7
STOP = {"the", "a", "of", "and", "game", "games", "mobile", "3d", "2d", "io"}


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def _company_norm(s: Optional[str]) -> str:
    """Name without legal form: "Mobsmile Games AS" ≈ "Mobsmile Games"."""
    words = [w for w in _norm(s).split() if w not in {"as", "ltd", "limited", "inc", "llc", "sas", "gmbh", "co",
                                                       "corp", "pte", "jsc", "bv", "ab", "oy", "srl", "sarl"}]
    return " ".join(words)


def title_similarity(a: str, b: str) -> float:
    ta = {w for w in _norm(a).split() if w not in STOP}
    tb = {w for w in _norm(b).split() if w not in STOP}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)          # symmetric: "Skins Projeto Grau 2" is not "Projeto Grau 2"


def _search_ids(q: str, cc: str) -> List[str]:
    r = requests.get(SEARCH, params={"q": q, "c": "apps", "hl": "en", "gl": cc}, headers=HEADERS, timeout=20)
    r.raise_for_status()
    time.sleep(PAUSE_S)
    return list(dict.fromkeys(re.findall(r"details\?id=([\w.]+)", r.text)))[:5]


LANG = {"kr": "ko", "tr": "tr", "vn": "vi", "br": "pt", "fr": "fr", "jp": "ja"}


def _details(app_id: str, cc: str) -> Optional[dict]:
    """English details (dates parse, installs) plus the local-language title, which is the one the App Store
    usually shows in that storefront (e.g. Korean). Falls back to the US store when the listing is not in cc."""
    from google_play_scraper import app
    from google_play_scraper.exceptions import NotFoundError
    d = None
    for c in dict.fromkeys([cc, "us"]):
        try:
            d = app(app_id, lang="en", country=c)
            time.sleep(PAUSE_S)
            break
        except NotFoundError:
            continue
    if d is None:
        return None
    d["titles"] = [d.get("title")]
    if LANG.get(cc):
        try:
            d["titles"].append(app(app_id, lang=LANG[cc], country=cc).get("title"))
            time.sleep(PAUSE_S)
        except NotFoundError:
            pass
    return d


def _released(s: Optional[str]) -> Optional[datetime]:
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(s or "", fmt)
        except ValueError:
            pass
    return None


def match(it: dict, d: dict, linked: frozenset = frozenset()) -> dict:
    """Why a Play listing is (or is not) the App Store app. Pure function (tested)."""
    pd, o = it.get("publisher_data") or {}, it.get("owner") or {}
    ev = o.get("evidence") or {}
    names = {_company_norm(pd.get("seller_name")), _company_norm(pd.get("artist_name")),
             _company_norm(o.get("copyright_company"))} - {""}
    dev = _company_norm(d.get("developer"))
    site_dom = {domain_of(ev.get(k)) for k in ("developer_site", "privacy_policy")} - {None, ""}
    mail_dom = {e.split("@", 1)[1] for e in ev.get("emails") or [] if "@" in e}
    play_dom = {domain_of(d.get("developerWebsite"))} | ({d["developerEmail"].split("@", 1)[1]}
                                                         if "@" in (d.get("developerEmail") or "") else set())
    play_dom -= {None, ""}
    dev_how = ("developer name" if dev and dev in names else
               "developer website / e-mail domain" if play_dom & (site_dom | mail_dom) - {"gmail.com", "outlook.com"}
               else "same Play developer as a listing linked by name or domain" if dev and dev in linked else None)
    sim = max([title_similarity(it["name"], t or "") for t in d.get("titles") or [d.get("title")]] + [0.0])
    rel_store = (it.get("velocity") or {}).get("release_date")
    rel_play = _released(d.get("released"))
    gap = abs((datetime.fromisoformat(rel_store) - rel_play).days) if rel_store and rel_play else None
    title_how = ("similar title" if sim >= 0.5 else
                 f"release dates {gap} days apart" if gap is not None and gap <= RELEASE_GAP_DAYS else None)
    status = ("matched" if dev_how and title_how else "developer_match_title_differs" if dev_how else
              "title_match_only" if sim >= 0.8 else "no_match")
    return {"status": status, "basis": " + ".join(x for x in (dev_how, title_how) if x) or None, "developer_link": dev_how,
            "title_similarity": round(sim, 2), "release_gap_days": gap}


def lookup(it: dict, countries: List[str]) -> dict:
    o, pd = it.get("owner") or {}, it.get("publisher_data") or {}
    queries = [it["name"]] + [q for q in (o.get("copyright_company"), pd.get("seller_name")) if q]
    seen, rows = set(), []
    for cc in countries:
        for q in queries:
            for aid in _search_ids(q, cc):
                if aid in seen or len(seen) >= MAX_CANDIDATES * len(countries):
                    continue
                seen.add(aid)
                d = _details(aid, cc)
                if not d:
                    continue
                rows.append((d, {"app_id": aid, "url": f"https://play.google.com/store/apps/details?id={aid}",
                                 "title": d.get("title"), "titles": d["titles"], "developer": d.get("developer"),
                                 "developer_email": d.get("developerEmail"), "developer_id": d.get("developerId"),
                                 "developer_website": d.get("developerWebsite"), "installs": d.get("installs"),
                                 "min_installs": d.get("minInstalls"), "real_installs": d.get("realInstalls"),
                                 "released": d.get("released"), "country": cc, **match(it, d)}))
        if any(r["status"] == "matched" and r["title_similarity"] >= 0.99 for _, r in rows):
            break
    # A Play developer account linked by name or domain through ANY listing links its other listings too
    # (e.g. the studio's companion app shares the domain, the game itself only a gmail address).
    linked = frozenset(_company_norm(r["developer"]) for _, r in rows
                       if r["developer_link"] in ("developer name", "developer website / e-mail domain"))
    rows = [{**r, **match(it, d, linked)} for d, r in rows]
    order = {"matched": 0, "developer_match_title_differs": 1, "title_match_only": 2}
    rows = [r for r in rows if r["status"] in order]
    rows.sort(key=lambda r: (order[r["status"]], -r["title_similarity"]))
    out = rows[0] if rows else {"status": "not_found", "searched": queries, "countries": countries}
    out["candidates_checked"] = len(seen)
    out["checked_at"] = now_iso()
    return out


def annotate(items: List[dict], offline: bool = False) -> dict:
    """it["play"] for the given items (Publishing candidates), from cache or live."""
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    limit = datetime.now(timezone.utc) - timedelta(days=CACHE_DAYS)
    stats = {"cached": 0, "looked_up": 0, "matched": 0, "errors": []}
    from concurrent.futures import ThreadPoolExecutor
    from publishers import chart_countries
    todo = []
    for it in items:
        aid = str((it.get("_extra") or {}).get("app_id") or "")
        if not aid:
            continue
        e = cache.get(aid)
        stale = e and e.get("status") == "matched" and "developer_id" not in e      # older cache format
        if not (e and parse_iso(e["checked_at"]) > limit and not stale) and not offline:
            todo.append(it)
        elif e:
            stats["cached"] += 1

    def one(it):   # 8 Dec 2026: 4 candidates at a time (each keeps its 1 s pause between its own requests)
        # every storefront where the game is charted (a French-only game is searched in FR), then US
        ccs = list(dict.fromkeys([c for c in chart_countries(it) if c != "us"] + ["us"]))[:4]
        try:
            return it, lookup(it, ccs), None
        except Exception as exc:          # Play unreachable: no value, nothing invented
            return it, None, f"{it['name'][:30]}: {str(exc)[:80]}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        for it, e, err in pool.map(one, todo):
            if err:
                stats["errors"].append(err)
                cache.pop(str(it["_extra"]["app_id"]), None)
            else:
                cache[str(it["_extra"]["app_id"])] = e
                stats["looked_up"] += 1
    for it in items:
        aid = str((it.get("_extra") or {}).get("app_id") or "")
        if not aid:
            continue
        e = cache.get(aid)
        it["play"] = e
        stats["matched"] += bool(e and e.get("status") == "matched")
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
    return stats
