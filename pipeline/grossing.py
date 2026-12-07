"""Top-grossing Games charts (genre 6014): a monetization signal, never a discovery source.

    https://itunes.apple.com/{cc}/rss/topgrossingapplications/limit=100/genre=6014/json

Per run, the charts of `appstore.grossing_countries` are fetched and cached (data/cache/grossing.json). With
--no-fetch the cached charts are reused. Only items already found in the top-free charts are annotated:
  metrics.top_grossing = {"best_rank", "country", "ranks": {CC: rank}}
and every publisher gets the list of its apps present in a top-grossing chart (publisher_data.grossing_apps).
"""
from __future__ import annotations

import json
import re
import time
from typing import Dict, List, Optional

from common import DATA, http_json, now_iso

URL = "https://itunes.apple.com/{cc}/rss/topgrossingapplications/limit={n}/genre=6014/json"
CACHE = DATA / "cache" / "grossing.json"


def fetch(countries: List[str], n: int = 100) -> dict:
    charts, errors = {}, []
    for cc in countries:
        try:
            entries = http_json(URL.format(cc=cc, n=n))["feed"].get("entry", [])
            rows = []
            for rank, e in enumerate(entries, 1):
                art = re.search(r"/id(\d+)", e.get("im:artist", {}).get("attributes", {}).get("href", ""))
                rows.append({"app_id": e["id"]["attributes"]["im:id"], "artist_id": art.group(1) if art else None,
                             "name": e["im:name"]["label"], "rank": rank})
            charts[cc] = rows
        except Exception as exc:  # one chart failing must not kill the others
            errors.append(f"{cc}: {exc}")
        time.sleep(0.5)
    out = {"fetched_at": now_iso(), "countries": countries, "charts": charts, "errors": errors}
    if charts:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(out, indent=0, ensure_ascii=False))
    return out


def load() -> Optional[dict]:
    return json.loads(CACHE.read_text()) if CACHE.exists() else None


def index(g: Optional[dict]):
    by_app: Dict[str, dict] = {}
    by_artist: Dict[str, List[dict]] = {}
    for cc, rows in ((g or {}).get("charts") or {}).items():
        for r in rows:
            a = by_app.setdefault(str(r["app_id"]), {"name": r["name"], "artist_id": r["artist_id"], "ranks": {}})
            a["ranks"][cc.upper()] = r["rank"]
    for aid, a in by_app.items():
        cc, rk = min(a["ranks"].items(), key=lambda kv: kv[1])
        a.update(best_rank=rk, country=cc, measured_at=g["fetched_at"])
        if a["artist_id"]:
            by_artist.setdefault(str(a["artist_id"]), []).append(
                {"app_id": aid, "name": a["name"], "best_rank": rk, "country": cc})
    return by_app, by_artist


def annotate(items: List[dict], g: Optional[dict]) -> int:
    by_app, _ = index(g)
    n = 0
    for it in items:
        aid = str(it["_extra"].get("app_id") or "")
        hit = by_app.get(aid) if aid else None
        it["metrics"]["top_grossing"] = None if not hit else \
            {"best_rank": hit["best_rank"], "country": hit["country"], "ranks": hit["ranks"],
             "measured_at": hit["measured_at"]}
        n += bool(hit)
    return n
