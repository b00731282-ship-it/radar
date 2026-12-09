"""Games found only on Google Play (v1.1, 8 Dec 2026): owner, size and velocity from Google Play data, so they can
enter the Publishing / Studios to watch sections. Everything here is labelled "Google Play".

  owner     the Play developer: owners.yaml first (research wins), else a person's name → solo developer, else the
            developer account itself as the studio (inferred, source = the Play listing). A Play address in
            Singapore / Hong Kong → unresolved (same gate as the App Store).
  velocity  realInstalls / day and Play ratings / day since release, and recent values from daily snapshots
            (data/snapshots/play/), re-read once a day for the Play-only games on the Publishing path.
            Google Play ratings are WORLDWIDE: the same count is returned in every country (checked 8 Dec 2026:
            Hold The Wall 757 in US / FR / PH, 751 in TR), so no local split exists on Play.
  size      the developer's Play catalogue (studio.play_catalogue): number of apps and best other app's installs
            → indie / small / larger (thresholds: scoring.yaml → sections.publishing.play_scale).
Never mixed with App Store counts: the App Store "ratings US+GB+FR" fields stay empty for these items.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import List, Optional

from common import DATA, now_iso, parse_iso, utcnow

DETAILS_CACHE = DATA / "cache" / "play_details.json"
SNAP_DIR = DATA / "snapshots" / "play"
SOURCE_LABEL = "Google Play"
SG_HK = ("singapore", "hong kong", "hongkong")


def is_play_only(it: dict) -> bool:
    return it.get("source") == "googleplay"


def resolve_owner(it: dict, ocfg: dict) -> dict:
    """Owner of a Play-only item from its Play developer (pure apart from owners.resolve)."""
    import owners
    ex = it.get("_extra") or {}
    pd = ex.get("play_details") or {}
    dev = pd.get("developer") or ex.get("developer")
    o = owners.resolve(dev, ocfg)
    if o["status"] == "resolved":
        o.setdefault("basis", "owners.yaml" if not o.get("inferred") else "Google Play developer (person's name)")
        return o
    if o.get("researched") or not dev:          # researched and left unresolved on purpose, or no developer at all
        return o
    addr = (pd.get("developer_address") or "").lower()
    if any(s in addr for s in SG_HK):
        return {"status": "unresolved", "owner": "unresolved", "researched": False, "entity_country": "SG/HK",
                "note": f"Google Play developer address in Singapore / Hong Kong ({pd.get('developer_address')}): "
                        "same gate as the App Store, owner not identified."}
    return {"status": "resolved", "owner": dev, "type": "studio", "inferred": True, "country": None,
            "basis": "Google Play developer account",
            "note": "Inferred from the Google Play developer account (Play-only game, not researched).",
            "sources": [u for u in (it.get("source_url"), pd.get("developer_website")) if u]}


def _read(pkg: str, cc: str) -> Optional[dict]:
    from google_play_scraper import app
    for c in dict.fromkeys(["us", cc]):
        try:
            d = app(pkg, lang="en", country=c)
        except Exception:
            continue
        time.sleep(0.5)
        if d.get("realInstalls") is not None or d.get("ratings") is not None:
            return {"real_installs": d.get("realInstalls"), "ratings": d.get("ratings"),
                    "min_installs": d.get("minInstalls"), "stats_read_in": c, "stats_at": now_iso()}
    return None


def refresh(items: List[dict], offline: bool = False, refresh_days: float = 1.0) -> dict:
    """Re-read installs and ratings of the Play-only games on the Publishing path (once a day), snapshot them and
    set it["play_velocity"]. Returns stats."""
    cache = json.loads(DETAILS_CACHE.read_text()) if DETAILS_CACHE.exists() else {}
    now = utcnow()
    todo = []
    for it in items:
        e = cache.get(it["_extra"]["play_app_id"]) or {}
        if not e.get("stats_at") or (now - parse_iso(e["stats_at"])).total_seconds() / 86400 >= refresh_days:
            todo.append(it)
    stats = {"games": len(items), "refreshed": 0, "cached": len(items) - len(todo), "errors": 0}
    if todo and not offline:
        def one(it):
            pc = it["metrics"].get("play_charts") or {}
            cc = min(pc.items(), key=lambda kv: kv[1]["rank"])[0].split(":")[1] if pc else "us"
            return it, _read(it["_extra"]["play_app_id"], cc)
        with ThreadPoolExecutor(max_workers=4) as pool:
            for it, r in pool.map(one, todo):
                if r:
                    cache.setdefault(it["_extra"]["play_app_id"], {}).update(r)
                    stats["refreshed"] += 1
                else:
                    stats["errors"] += 1
        DETAILS_CACHE.write_text(json.dumps(cache, indent=0, ensure_ascii=False, sort_keys=True))
    snaps = sorted(SNAP_DIR.glob("*.json")) if SNAP_DIR.exists() else []
    cur = {}
    for it in items:
        pkg = it["_extra"]["play_app_id"]
        e = cache.get(pkg) or {}
        pv = velocity(it, e, snaps, now)
        if pv:
            it["play_velocity"] = pv
            if e.get("stats_at") and (now - parse_iso(e["stats_at"])).total_seconds() < 3600:
                cur[pkg] = {"real_installs": e.get("real_installs"), "ratings": e.get("ratings")}
    if cur and not offline:
        SNAP_DIR.mkdir(parents=True, exist_ok=True)
        (SNAP_DIR / f"{now:%Y-%m-%dT%H%M}.json").write_text(json.dumps(cur, indent=0))
    return stats


def velocity(it: dict, e: dict, snaps: list, now: datetime, min_gap: float = 2.0) -> Optional[dict]:
    """Installs/day and ratings/day since release, plus recent values vs a snapshot ≥ min_gap days old."""
    rel = (it.get("_extra") or {}).get("release_date")
    inst = e.get("real_installs") or e.get("min_installs") or (it.get("play") or {}).get("real_installs")
    if not rel or inst is None:
        return None
    age = max((now.date() - date.fromisoformat(rel[:10])).days, 1)
    out = {"source": SOURCE_LABEL, "days_since_release": age, "real_installs": inst,
           "installs_basis": "realInstalls" if e.get("real_installs") else "installs bucket lower bound",
           "installs_per_day": round(inst / age, 1), "ratings_worldwide": e.get("ratings"),
           "ratings_per_day": round(e["ratings"] / age, 2) if e.get("ratings") is not None else None,
           "measured_at": e.get("stats_at") or e.get("fetched_at")}
    pkg = it["_extra"]["play_app_id"]
    for p in reversed(snaps):
        t = datetime.strptime(p.stem, "%Y-%m-%dT%H%M").replace(tzinfo=timezone.utc)
        gap = (now - t).total_seconds() / 86400
        if gap < min_gap:
            continue
        old = json.loads(p.read_text()).get(pkg)
        if old and old.get("real_installs") is not None:
            out["recent"] = {"installs_per_day": round(max(inst - old["real_installs"], 0) / gap, 1),
                             "ratings_per_day": (round(max(e["ratings"] - old["ratings"], 0) / gap, 2)
                                                 if e.get("ratings") is not None and old.get("ratings") is not None
                                                 else None),
                             "interval_days": round(gap, 1), "since": p.stem}
            break
    return out


def play_scale(cat: dict, cfg: dict) -> Optional[dict]:
    """indie / small / larger from the developer's Play catalogue (pure, tested)."""
    if not cat or not cat.get("apps"):
        return None
    best = (cat.get("best_other_app") or {}).get("min_installs") or 0
    for name in ("indie", "small"):
        t = cfg[name]
        if cat["apps"] <= t["max_apps"] and best < t["max_best_other_installs"]:
            return {"scale": name, "apps": cat["apps"], "best_other_installs": best, "basis": SOURCE_LABEL,
                    "why": f"{cat['apps']} apps on Google Play, best other app {best:,}+ installs "
                           f"(≤ {t['max_apps']} apps and < {t['max_best_other_installs']:,})", "url": cat.get("url")}
    return {"scale": "larger", "apps": cat["apps"], "best_other_installs": best, "basis": SOURCE_LABEL,
            "why": f"{cat['apps']} apps on Google Play, best other app {best:,}+ installs: above the small-studio "
                   "thresholds", "url": cat.get("url")}


def apply_catalogue(items: List[dict], cfg: dict) -> int:
    """it["play_publisher"] for Play-only items whose developer catalogue was read (studio.annotate)."""
    n = 0
    for it in items:
        if is_play_only(it):
            s = play_scale(((it.get("studio") or {}).get("catalogue") or {}), cfg)
            it["play_publisher"] = s
            n += bool(s)
    return n
