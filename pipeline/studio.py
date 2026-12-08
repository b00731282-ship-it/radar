"""Publishing realism (8 Dec 2026): who the studio already is, and where the traction comes from.

For the Publishing candidates only (same set as play.py):
  1. track record — the studio's catalogue on Google Play (developer page of the MATCHED listing, play.py): number of
     apps, first release, best OTHER app by installs. Cached (data/cache/play_details.json, release dates never
     change). An analyst-documented track record (review/analyst_review.yaml → track_record, with sources) counts
     too: the stores do not always show it (Mobsmile's 10M+ hit Trap Master is not under its current Play account).
  2. review signals — the most recent App Store reviews (US and GB, up to 100; Google Play for Play-only items):
     - ad discovery: a reviewer says they found the game through an ad ("saw an ad", "downloaded it from an ad",
       "not like the ad", "fake ad") → share of reviews; "paid traction" when ≥ min_ad_reviews AND ≥ min_ad_share;
     - cash-out complaints: "cash out", "withdraw", "PayPal", "never paid", "scam"… → "cash-out complaints".
Every count keeps its examples and sources; thresholds in config/scoring.yaml → sections.publishing.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timezone
from typing import Dict, List, Optional
from urllib.parse import unquote_plus

import requests

from common import DATA, now_iso

REVIEWS_RSS = "https://itunes.apple.com/{cc}/rss/customerreviews/page={page}/id={id}/sortby=mostrecent/json"
DEV_PAGE = "https://play.google.com/store/apps/{kind}"
DETAILS_CACHE = DATA / "cache" / "play_details.json"
SIGNALS_CACHE = DATA / "cache" / "studio_signals.json"
HEADERS = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US"}
CACHE_DAYS = 7
AD = re.compile(
    r"\b(saw|seen|watched) (an|the|this|a|your|ur|that) (ad|advert|advertisement|commercial)\b"
    r"|\b(downloaded|found|got|came|installed|here)\b[^.!?]{0,25}\b(from|after|through|via|thanks to|because of) "
    r"(an|the|this|a|your|ur|that) (ad|advert|advertisement)\b"
    r"|\b(not|nothing|isn.t|is not|doesn.t look) (like|what) (the|in the|shown in the) (ad|ads|advert)\b"
    r"|\b(fake|misleading|false|lying) (ad|ads|advert|advertising|advertisement)\b", re.I)
CASH = re.compile(r"cash ?out|withdraw|paypal|cash ?app\b|never (got |been )?paid|payout|real money|\bscam", re.I)


def _norm(s):
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


_REVIEWS_LOCK = __import__("threading").Lock()


def app_store_reviews(app_id: str, ccs=("us", "gb"), pages=(1, 2)) -> List[dict]:
    """Most recent reviews (RSS). 8 Dec 2026: Apple throttles this feed (parallel calls came back empty, so the run
    of 10:12 read 0 reviews for every candidate): one call at a time (lock), 1 s apart, one retry on an empty page 1;
    if no page answered at all, raise (the caller then caches nothing: unknown, not "0 reviews")."""
    out, answered = [], 0
    for cc in ccs:
        for page in pages:
            got = None
            for attempt in range(2):
                with _REVIEWS_LOCK:
                    try:
                        d = requests.get(REVIEWS_RSS.format(cc=cc, page=page, id=app_id), timeout=20).json()
                    except Exception:
                        d = None
                    time.sleep(1.0)
                if d is not None and "feed" in d:
                    ents = d["feed"].get("entry", [])
                    ents = [ents] if isinstance(ents, dict) else ents
                    got = [{"cc": cc, "text": (e.get("title", {}).get("label", "") + " — " + e["content"]["label"])}
                           for e in ents if "content" in e]
                    if got or page > 1:
                        break
                time.sleep(2.0)
            if got is None:
                continue
            answered += 1
            out += got
            if len(got) < 50:
                break
    if not answered:
        raise RuntimeError("App Store reviews feed did not answer")
    return out


def play_reviews(pkg: str) -> List[dict]:
    from google_play_scraper import Sort, reviews
    try:
        rows, _ = reviews(pkg, lang="en", country="us", sort=Sort.NEWEST, count=100)
    except Exception:
        return []
    return [{"cc": "play", "text": r.get("content") or ""} for r in rows]


def review_signals(texts: List[dict], cfg: dict) -> dict:
    """Pure function (tested): counts, shares, examples and the two flags."""
    n = len(texts)
    ad = [t for t in texts if AD.search(t["text"])]
    cash = [t for t in texts if CASH.search(t["text"])]
    out = {"reviews": n, "ad_discovery": len(ad), "cash_out": len(cash),
           "ad_share": round(len(ad) / n, 3) if n else None, "cash_share": round(len(cash) / n, 3) if n else None,
           "ad_examples": [t["text"][:160] for t in ad[:3]], "cash_examples": [t["text"][:160] for t in cash[:3]]}
    pt, co = cfg["paid_traction"], cfg["cash_out_complaints"]
    out["paid_traction"] = bool(n) and len(ad) >= pt["min_ad_reviews"] and len(ad) / n >= pt["min_ad_share"]
    out["cash_out_complaints"] = bool(n) and len(cash) >= co["min_reviews"] and len(cash) / n >= co["min_share"]
    return out


def play_catalogue(developer_id: str, own_pkg: str, details_cache: dict) -> dict:
    """The developer's Play catalogue: apps, first release, best other app by installs (lower bound)."""
    from google_play_scraper import app
    did = unquote_plus(developer_id)
    kind = "dev" if did.isdigit() else "developer"
    html = requests.get(DEV_PAGE.format(kind=kind), params={"id": did, "hl": "en", "gl": "us"}, headers=HEADERS,
                        timeout=20).text
    pkgs = list(dict.fromkeys(re.findall(r"details\?id=([\w.]+)", html)))[:40]
    apps = []
    for p in pkgs:
        d = details_cache.get(p)
        if not d or d.get("transient") or "min_installs" not in d:
            try:
                x = app(p, lang="en", country="us")
                time.sleep(0.3)
            except Exception:
                continue
            rel = None
            for fmt in ("%b %d, %Y", "%B %d, %Y"):
                try:
                    rel = datetime.strptime(x.get("released") or "", fmt).date().isoformat()
                    break
                except ValueError:
                    pass
            d = {"released": rel, "developer": x.get("developer"), "title": x.get("title"),
                 "min_installs": x.get("minInstalls"), "real_installs": x.get("realInstalls"), "genre": x.get("genre"),
                 "fetched_at": now_iso()}
            details_cache[p] = d
        apps.append({"app_id": p, "title": d.get("title"), "released": d.get("released"),
                     "min_installs": d.get("min_installs") or 0})
    others = [a for a in apps if a["app_id"] != own_pkg]
    best = max(others, key=lambda a: a["min_installs"], default=None)
    rels = [a["released"] for a in apps if a["released"]]
    first = min(rels) if rels else None
    return {"source": "Google Play developer page", "url": f"{DEV_PAGE.format(kind=kind)}?id={did.replace(' ', '+')}",
            "apps": len(apps), "first_release": first,
            "years_active": round((date.today() - date.fromisoformat(first)).days / 365.25, 1) if first else None,
            "best_other_app": best, "checked_at": now_iso()}


def experienced_self_publisher(it: dict, cfg: dict, analyst: Optional[dict] = None) -> Optional[str]:
    """Reason string when the studio already self-publishes with a big hit for years, else None. Pure (tested)."""
    c = cfg["experienced_self_publisher"]
    tr = (analyst or {}).get("track_record")
    since = date.fromisoformat(str(tr["self_publishing_since"])) if tr and tr.get("self_publishing_since") else None
    if tr and since and (tr.get("hit_installs_min") or 0) >= c["min_hit_installs"] \
            and (date.today() - since).days / 365.25 >= c["min_years"]:
        return (f"experienced self-publisher (analyst, sourced): {tr['hit']} ≥ {tr['hit_installs_min']:,} installs, "
                f"self-publishing since {tr['self_publishing_since']}")
    cat = (it.get("studio") or {}).get("catalogue") or {}
    b = cat.get("best_other_app") or {}
    if (b.get("min_installs") or 0) >= c["min_hit_installs"] and (cat.get("years_active") or 0) >= c["min_years"]:
        return (f"experienced self-publisher (measured on Google Play): {b['title']} {b['min_installs']:,}+ installs, "
                f"{cat['apps']} apps since {cat['first_release']}")
    return None


def annotate(items: List[dict], cfg: dict, offline: bool = False) -> dict:
    """it["studio"] = {"catalogue", "reviews"} for the Publishing candidates (cache 7 days)."""
    cache = json.loads(SIGNALS_CACHE.read_text()) if SIGNALS_CACHE.exists() else {}
    details = json.loads(DETAILS_CACHE.read_text()) if DETAILS_CACHE.exists() else {}
    stats = {"looked_up": 0, "cached": 0, "paid_traction": 0, "cash_out_complaints": 0, "errors": []}
    now = datetime.now(timezone.utc)
    from concurrent.futures import ThreadPoolExecutor
    todo = [it for it in items if not offline and not (cache.get(it["id"]) and
            (now - datetime.fromisoformat(cache[it["id"]]["checked_at"])).days < CACHE_DAYS)]

    def one(it):   # 8 Dec 2026: 4 candidates at a time; timeouts 20 s per request
        try:
            aid, pl = (it.get("_extra") or {}).get("app_id"), it.get("play") or {}
            texts = app_store_reviews(str(aid)) if aid else play_reviews(pl.get("app_id")) if pl.get("app_id") else []
            if not texts and aid:
                raise RuntimeError("0 reviews read (feed empty or throttled): not cached")
            e = {"reviews": review_signals(texts, cfg), "checked_at": now_iso(),
                 "reviews_source": "App Store customer reviews RSS (US, GB; most recent)" if aid
                 else "Google Play reviews (US; newest)"}
            if pl.get("status") == "matched" and pl.get("developer_id"):
                e["catalogue"] = play_catalogue(pl["developer_id"], pl["app_id"], details)
            return it, e, None
        except Exception as exc:
            return it, None, f"{it['name'][:30]}: {str(exc)[:80]}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        for it, e, err in pool.map(one, todo):
            if err:
                stats["errors"].append(err)
            else:
                cache[it["id"]] = e
                stats["looked_up"] += 1
    stats["cached"] = len(items) - len(todo)
    for it in items:
        e = cache.get(it["id"])
        if e:
            it["studio"] = e
            stats["paid_traction"] += bool(e["reviews"].get("paid_traction"))
            stats["cash_out_complaints"] += bool(e["reviews"].get("cash_out_complaints"))
    SIGNALS_CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
    DETAILS_CACHE.write_text(json.dumps(details, indent=0, ensure_ascii=False, sort_keys=True))
    return stats
