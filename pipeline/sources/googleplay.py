"""Google Play top charts (8 Dec 2026, recall). See RELIABILITY.md → Google Play charts.

How: one POST per chart to Google Play's own web-app endpoint (batchexecute, rpc "vyAe2"), the request used by
the Node library google-play-scraper (MIT, lib/list.js, v10.1.4); its body is kept verbatim in
gplay_list_body.txt with {num}, {collection}, {category} placeholders. The Python library (google-play-scraper 1.2.7)
has no list() and Node is not needed. Each entry gives: package id, title, developer, genre, installs bucket,
description. No release date: it comes from the app's details page (google_play_scraper.app), fetched once per
package and cached for good (data/cache/play_details.json: a release date never changes).

Two steps, because a Play entry may be an app the App Store charts already have:
  1. fetch(): one item per package, id "googleplay:<package>", ranks in metrics.play_charts
     ("gp:<cc>:<collection>:<category>" → {"rank", "app_id"}). run.py's dedupe merges an entry into the App Store
     item of the same name (the App Store item keeps its id and gains metrics.play_charts).
  2. complete(items) after dedupe: the Play-only items get their details (release date, developer contact); only
     young ones are kept (games ≤ max_age_days_games, others ≤ max_age_days_social); unknown release date → dropped.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import requests

from common import DATA, make_item, to_iso

SOURCE = "googleplay"
BODY = (Path(__file__).with_name("gplay_list_body.txt")).read_text()
URL = ("https://play.google.com/_/PlayStoreUi/data/batchexecute?rpcids=vyAe2&source-path=%2Fstore%2Fapps"
       "&f.sid=-4178618388443751758&bl=boq_playuiserver_20220612.08_p0&authuser=0&soc-app=121&soc-platform=1"
       "&soc-device=1&_reqid=82003&rt=c")
DETAILS_CACHE = DATA / "cache" / "play_details.json"
DETAIL_WORKERS = 4
DETAIL_PAUSE_S = 0.5


def chart(collection: str, category: str, cc: str, num: int = 100) -> List[dict]:
    r = requests.post(URL, params={"hl": "en", "gl": cc}, timeout=30,
                      data=BODY.format(num=num, collection=collection, category=category),
                      headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
    r.raise_for_status()
    obj = json.loads(json.loads(r.text.split("\n")[3])[0][2])
    rows = []
    for rank, a in enumerate(obj[0][1][0][28][0], start=1):
        e = a[0]
        rows.append({"app_id": e[0][0], "rank": rank, "name": e[3], "developer": e[14], "genre": e[5],
                     "installs": e[15], "summary": ((e[13] or [None, ""])[1] or "")[:600].replace("<br>", " ")})
    return rows


def min_installs(bucket: Optional[str]) -> Optional[int]:
    try:
        return int((bucket or "").replace(",", "").replace("+", "").replace(".", ""))
    except ValueError:
        return None


def fetch(cfg: dict, lookback_days: int) -> List[dict]:
    items: Dict[str, dict] = {}
    errors = []
    now = to_iso(datetime.now(timezone.utc))
    jobs = [(cc, coll, cat) for cc in cfg["countries"] for coll, cats in cfg["charts"].items() for cat in cats]

    def one(job):        # 8 Dec 2026: 4 threads, 30 s timeout per chart, order of the results kept
        cc, coll, cat = job
        try:
            return job, chart(coll, cat, cc, cfg.get("limit", 100)), None
        except Exception as exc:          # one chart failing must not kill the others
            return job, None, f"gp:{cc}:{coll}:{cat}: {str(exc)[:100]}"

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, jobs))
    for (cc, coll, cat), rows, err in results:
        key = f"gp:{cc}:{coll}:{cat}"
        if err:
            errors.append(err)
            continue
        for r in rows:
            iid = f"{SOURCE}:{r['app_id']}"
            url = f"https://play.google.com/store/apps/details?id={r['app_id']}"
            if iid not in items:
                items[iid] = make_item(
                    id=iid, name=r["name"], source=SOURCE, source_url=url, seen_at=now, feed="studios",
                    icon_url="", metrics={"play_charts": {}},
                    extra={"play_app_id": r["app_id"], "developer": r["developer"],
                           "genres": [r["genre"]] if r["genre"] else [], "summary": r["summary"],
                           "play_installs": r["installs"],
                           "play_is_game": cat.startswith("GAME") or (r["genre"] or "") in GAME_GENRES})
            items[iid]["metrics"]["play_charts"][key] = {"rank": r["rank"], "app_id": r["app_id"]}
    if not items:
        raise RuntimeError("all Google Play charts failed: " + "; ".join(errors[:5]))
    snap_dir = DATA / "snapshots" / "googleplay"          # ordered package ids per chart (recall diagnostics)
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap = {}
    for it in items.values():
        for k, v in it["metrics"]["play_charts"].items():
            snap.setdefault(k, []).append((v["rank"], v["app_id"]))
    (snap_dir / f"{datetime.now(timezone.utc):%Y-%m-%dT%H%M}.json").write_text(
        json.dumps({k: [a for _, a in sorted(v)] for k, v in snap.items()}, indent=0))
    out = list(items.values())
    for it in out:
        it["metrics"]["discovered_in"] = sorted({k.split(":")[1].upper() for k in it["metrics"]["play_charts"]})
        if errors:
            it["_extra"]["chart_errors"] = errors
    return out


GAME_GENRES = {"Action", "Adventure", "Arcade", "Board", "Card", "Casino", "Casual", "Educational", "Music", "Puzzle",
               "Racing", "Role Playing", "Simulation", "Sports", "Strategy", "Trivia", "Word"}


def _details(job) -> dict:
    """Listing details read in English from the US store, then GB, then the chart's own country: a game sold only in
    Korea or Vietnam has no release date (or no listing) when read from the US (8 Dec 2026: Zeus, SOL: enchant)."""
    from google_play_scraper import app
    from google_play_scraper.exceptions import NotFoundError
    pkg, local = job
    d = None
    for cc in dict.fromkeys(["us", "gb", local]):
        try:
            d = app(pkg, lang="en", country=cc)
        except NotFoundError:
            continue
        except Exception as exc:
            return {"error": str(exc)[:100], "transient": True, "fetched_at": to_iso(datetime.now(timezone.utc))}
        if d.get("released"):
            d["_read_in"] = cc
            break
    if d is None:
        return {"error": f"not found in {'/'.join(dict.fromkeys(['US', 'GB', local.upper()]))} listings",
                "fetched_at": to_iso(datetime.now(timezone.utc)), "tried_local": local}
    time.sleep(DETAIL_PAUSE_S)
    rel = None
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            rel = datetime.strptime(d.get("released") or "", fmt).date().isoformat()
            break
        except ValueError:
            pass
    return {"released": rel, "released_raw": d.get("released"), "developer": d.get("developer"),
            "developer_id": d.get("developerId"), "title": d.get("title"),
            "developer_email": d.get("developerEmail"), "developer_website": d.get("developerWebsite"),
            "developer_address": d.get("developerAddress"), "genre": d.get("genre"),
            "min_installs": d.get("minInstalls"), "real_installs": d.get("realInstalls"),
            "read_in": d.get("_read_in"), "tried_local": local, "fetched_at": to_iso(datetime.now(timezone.utc))}


def complete(items: List[dict], cfg: dict, offline: bool = False) -> dict:
    """Details for the Play-only items, then keep only the young ones. Returns stats; mutates the list."""
    cache = json.loads(DETAILS_CACHE.read_text()) if DETAILS_CACHE.exists() else {}
    play_only = [i for i in items if i["source"] == SOURCE]
    def local_cc(it):        # the chart country where the app ranks best
        pc = it["metrics"]["play_charts"]
        return min(pc.items(), key=lambda kv: kv[1]["rank"])[0].split(":")[1]

    def need(e):             # not cached, transient error, or no release date and the local store not tried yet
        return e is None or e.get("transient") or (not e.get("released") and "tried_local" not in e)
    todo = [(i["_extra"]["play_app_id"], local_cc(i)) for i in play_only if need(cache.get(i["_extra"]["play_app_id"]))]
    stats = {"play_only": len(play_only), "details_cached": len(play_only) - len(todo), "details_fetched": 0,
             "merged_into_app_store": sum(1 for i in items if i["source"] != SOURCE and i["metrics"].get("play_charts"))}
    if todo and not offline:
        with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
            for (pkg, _), d in zip(todo, pool.map(_details, todo)):
                cache[pkg] = d
        stats["details_fetched"] = len(todo)
        DETAILS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        DETAILS_CACHE.write_text(json.dumps(cache, indent=0, ensure_ascii=False, sort_keys=True))
    today = datetime.now(timezone.utc).date()
    keep_ids, dropped = set(), {"old": 0, "no_release_date": 0}
    for it in play_only:
        d = cache.get(it["_extra"]["play_app_id"]) or {}
        rel = d.get("released")
        if not rel:
            dropped["no_release_date"] += 1
            continue
        age = (today - date.fromisoformat(rel)).days
        game = it["_extra"]["play_is_game"] or (d.get("genre") or "") in GAME_GENRES
        if age > (cfg["max_age_days_games"] if game else cfg["max_age_days_social"]):
            dropped["old"] += 1
            continue
        ex = it["_extra"]
        ex.update(release_date=rel, play_details=d, play_is_game=game)
        mi = min_installs(ex.get("play_installs")) or d.get("min_installs")
        # 8 Dec 2026: realInstalls is filled for every listing tested (3,085/3,085), always inside its public
        # bucket and stable between reads → the size measure; the bucket floor only when it is missing
        size = d.get("real_installs") or mi
        ex["play_installs_per_day"] = round(size / max(age, 1), 1) if size else None
        ex["play_installs_basis"] = "realInstalls" if d.get("real_installs") else "bucket lower bound"
        it["feed"] = "launches" if age <= 30 else "studios"
        it["play"] = {"status": "matched", "basis": "Google Play chart entry (the item is the Play listing)",
                      "app_id": ex["play_app_id"], "url": it["source_url"], "title": it["name"],
                      "developer": d.get("developer") or ex.get("developer"), "developer_id": d.get("developer_id"),
                      "installs": ex.get("play_installs"),
                      "min_installs": mi, "real_installs": d.get("real_installs"), "released": rel}
        keep_ids.add(it["id"])
    items[:] = [i for i in items if i["source"] != SOURCE or i["id"] in keep_ids]
    stats.update(kept_young=len(keep_ids), dropped=dropped)
    return stats
