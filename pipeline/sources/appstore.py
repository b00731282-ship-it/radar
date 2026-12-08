"""Apple App Store top-free charts: overall + Games (genre 6014), per storefront.

Apple gives no history, so every run writes a snapshot (data/snapshots/appstore/YYYY-MM-DDTHHMM.json;
older runs wrote YYYY-MM-DD.json) and rank deltas are computed from them:
  - delta_7d:   vs the latest snapshot taken 7-9 days ago
  - delta_prev: vs the previous run's snapshot (whatever its age), with its timestamp
Delta convention: positive = climbed (previous rank - current rank).
An app absent from the reference chart is flagged `new_entry` / `new_entry_prev`, with the delta left null.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple  # noqa: F401

from common import DATA, http_json, make_item, to_iso

SOURCE = "appstore"
SNAP_DIR = DATA / "snapshots" / "appstore"

OVERALL_URL = "https://rss.marketingtools.apple.com/api/v2/{cc}/apps/top-free/{n}/apps.json"
GAMES_URL = "https://itunes.apple.com/{cc}/rss/topfreeapplications/limit={n}/genre=6014/json"
GENRE_URL = "https://itunes.apple.com/{cc}/rss/topfreeapplications/limit={n}/genre={g}/json"


def _overall(cc: str, n: int) -> List[dict]:
    data = http_json(OVERALL_URL.format(cc=cc, n=n))
    rows = []
    for rank, r in enumerate(data["feed"]["results"], start=1):
        rows.append({
            "app_id": r["id"], "rank": rank, "name": r["name"], "developer": r.get("artistName", ""),
            "icon": r.get("artworkUrl100", ""), "url": r["url"].split("?")[0],
            "release_date": r.get("releaseDate"), "genres": [g["name"] for g in r.get("genres", [])],
        })
    return rows


def _games(cc: str, n: int, genre: int = 6014) -> List[dict]:
    data = http_json(GENRE_URL.format(cc=cc, n=n, g=genre))
    rows = []
    for rank, e in enumerate(data["feed"].get("entry", []), start=1):
        link = next((l["attributes"]["href"] for l in e["link"] if l["attributes"].get("rel") == "alternate"), "")
        images = e.get("im:image", [])
        rows.append({
            "app_id": e["id"]["attributes"]["im:id"], "rank": rank, "name": e["im:name"]["label"],
            "developer": e.get("im:artist", {}).get("label", ""),
            "icon": images[-1]["label"] if images else "", "url": link.split("?")[0],
            "release_date": (e.get("im:releaseDate", {}).get("label") or "")[:10] or None,
            "genres": [e.get("category", {}).get("attributes", {}).get("label", "Games" if genre == 6014 else "")],
            "summary": (e.get("summary", {}).get("label") or "")[:600],
        })
    return rows


def _snapshot_files() -> List:
    return sorted(SNAP_DIR.glob("*.json"), key=lambda p: p.stem)


def _load_snapshot(day: date) -> Optional[dict]:
    """Latest snapshot taken on `day` (per-run files YYYY-MM-DDTHHMM, or the older daily YYYY-MM-DD)."""
    files = [p for p in _snapshot_files() if p.stem[:10] == day.isoformat()]
    return json.loads(files[-1].read_text()) if files else None


def _snapshot_days_ago(today: date, days: int, slack: int = 2) -> Tuple[Optional[dict], Optional[date]]:
    """Snapshot from `days` ago, or the closest one up to `slack` days older."""
    for extra in range(slack + 1):
        d = today - timedelta(days=days + extra)
        snap = _load_snapshot(d)
        if snap:
            return snap, d
    return None, None


def fetch(cfg: dict, lookback_days: int) -> List[dict]:
    """Scored charts (`countries`) go to metrics.charts and feed momentum. Discovery charts (`discovery_countries`)
    go to metrics.discovery_charts: they bring items in and are shown, but are never scored."""
    n = cfg.get("limit", 25)
    today = datetime.now(timezone.utc).date()
    charts: Dict[str, List[dict]] = {}
    errors = []
    discovery = set(cfg.get("discovery_countries", []))
    dg = cfg.get("discovery_genres", {"games": 6014})
    keep = set(cfg.get("discovery_overall_keep_genres", []))
    base_jobs = []
    for cc in list(cfg["countries"]) + sorted(discovery):
        kinds = [("overall", lambda c, k: _overall(c, k))]
        kinds += [(name, (lambda g: lambda c, k: _games(c, k, g))(g)) for name, g in dg.items()] \
            if cc in discovery else [("games", lambda c, k: _games(c, k))]
        base_jobs += [(cc, kind, fn) for kind, fn in kinds]

    def base_one(job):   # 8 Dec 2026: 4 threads, order kept
        cc, kind, fn = job
        try:
            rows = fn(cc, n)
            if cc in discovery and kind == "overall" and keep:  # ranks stay the real overall ranks
                rows = [r for r in rows if keep & set(r["genres"])]
            return f"{cc}-{kind}", rows, None
        except Exception as exc:  # one chart failing must not kill the others
            return f"{cc}-{kind}", None, f"{cc}-{kind}: {exc}"

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        for key, rows, err in pool.map(base_one, base_jobs):
            if err:
                errors.append(err)
            else:
                charts[key] = rows
    pd_cfg = cfg.get("publishing_discovery") or {}
    sd_cfg = cfg.get("social_discovery") or {}
    jobs = [(f"{cc}-pub-{name}", cc, pd_cfg.get("limit", 100), g)
            for cc in pd_cfg.get("countries", []) for name, g in pd_cfg.get("genres", {}).items()]
    jobs += [(f"{cc}-soc-{name}", cc, sd_cfg.get("limit", 100), g)
             for cc in sd_cfg.get("countries", []) for name, g in sd_cfg.get("genres", {}).items()]

    def one(job):        # 8 Dec 2026: deep charts fetched by 4 threads (timeouts in http_get), order kept
        key, cc, n, g = job
        try:
            return key, _games(cc, n, g), None
        except Exception as exc:
            return key, None, f"{key}: {exc}"

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        for key, rows, err in pool.map(one, jobs):
            if err:
                errors.append(err)
            else:
                charts[key] = rows
    pub_cut = today - timedelta(days=pd_cfg.get("max_age_days", 180))
    soc_cut = today - timedelta(days=sd_cfg.get("max_age_days", 1095))
    if not charts:
        raise RuntimeError("all App Store charts failed: " + "; ".join(errors))

    # Previous run's snapshot, then write this run's snapshot (ordered app ids per chart)
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    prev_files = _snapshot_files()
    prev = json.loads(prev_files[-1].read_text()) if prev_files else None
    prev_at = None
    if prev_files:
        pf = prev_files[-1]
        prev_at = pf.stem if "T" in pf.stem else \
            datetime.fromtimestamp(pf.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H%M")
    old, old_day = _snapshot_days_ago(today, 7)
    snap_now = {k: [r["app_id"] for r in rows] for k, rows in charts.items()}
    (SNAP_DIR / f"{datetime.now(timezone.utc):%Y-%m-%dT%H%M}.json").write_text(json.dumps(snap_now, indent=1))
    now = to_iso(datetime.now(timezone.utc))
    cutoff = today - timedelta(days=lookback_days)

    items: Dict[str, dict] = {}
    for chart_key, rows in charts.items():
        for r in rows:
            delta = None
            new_entry = None
            if old is not None and chart_key in old:
                if r["app_id"] in old[chart_key]:
                    delta = (old[chart_key].index(r["app_id"]) + 1) - r["rank"]
                    new_entry = False
                else:
                    new_entry = True
            d_prev, new_prev = None, None
            if prev is not None and chart_key in prev:
                if r["app_id"] in prev[chart_key]:
                    d_prev = (prev[chart_key].index(r["app_id"]) + 1) - r["rank"]
                    new_prev = False
                else:
                    new_prev = True
            chart_info = {"rank": r["rank"], "delta_7d": delta, "new_entry": new_entry,
                          "delta_prev": d_prev, "new_entry_prev": new_prev, "prev_snapshot": prev_at}

            key = f"appstore:{r['app_id']}"
            is_pub, is_soc = "-pub-" in chart_key, "-soc-" in chart_key
            if (is_pub or is_soc) and key not in items:
                rel = r.get("release_date")
                if not rel or date.fromisoformat(rel[:10]) < (pub_cut if is_pub else soc_cut):
                    continue                 # deep charts only bring in young games / young social apps
            if key not in items:
                released = r["release_date"]
                is_new = bool(released) and date.fromisoformat(released[:10]) >= cutoff
                url = r["url"]
                items[key] = make_item(
                    id=key,
                    name=r["name"],
                    tagline="",  # Apple chart feeds carry no tagline; enrich.py may summarize `summary`
                    icon_url=r["icon"],
                    source=SOURCE,
                    source_url=url,
                    seen_at=now,
                    feed="launches" if is_new else "studios",
                    metrics={"charts": {}, "discovery_charts": {}, "publishing_charts": {}, "social_charts": {}},
                    extra={"app_id": r["app_id"], "developer": r["developer"], "release_date": released,
                           "genres": r["genres"], "summary": r.get("summary", ""),
                           "snapshot_compared": old_day.isoformat() if old_day else None},
                )
            it = items[key]
            bucket = ("publishing_charts" if is_pub else "social_charts" if is_soc else
                      "discovery_charts" if chart_key.split("-")[0] in discovery else "charts")
            it["metrics"][bucket][chart_key] = chart_info
            # Prefer the US store URL as the canonical link
            if chart_key.startswith("us-"):
                it["source_url"] = r["url"]
                it["source_urls"][SOURCE] = r["url"]
            if r.get("summary") and not it["_extra"].get("summary"):
                it["_extra"]["summary"] = r["summary"]

    # Roll up (scored charts only): best rank, best 7-day climb. Discovery-only items keep these null.
    for it in items.values():
        m = it["metrics"]
        m["discovered_in"] = sorted({k.split("-")[0].upper() for k in
                                     list(m["charts"]) + list(m["discovery_charts"]) + list(m["publishing_charts"])
                                     + list(m["social_charts"])})
        ch = m["charts"].values()
        it["metrics"]["chart_rank"] = min((c["rank"] for c in ch), default=None)
        deltas = [c["delta_7d"] for c in ch if c["delta_7d"] is not None]
        it["metrics"]["chart_rank_delta_7d"] = max(deltas) if deltas else None
        dp = [c["delta_prev"] for c in ch if c["delta_prev"] is not None]
        it["metrics"]["chart_rank_delta_prev"] = max(dp) if dp else None
        it["metrics"]["chart_new_entry_prev"] = any(c.get("new_entry_prev") for c in ch)
    if errors:
        for it in items.values():
            it["_extra"]["chart_errors"] = errors
    return list(items.values())
