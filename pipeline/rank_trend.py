"""Chart rank trend between daily snapshots (8 Dec 2026): places gained and countries where the app climbs.

Every run saves the ordered ids of every chart it reads (data/snapshots/appstore/*.json: App Store ids per chart key;
data/snapshots/googleplay/*.json: Play packages per "gp:cc:collection:category"). For each chart an item is in today,
the reference is the snapshot closest to `target_days` ago among those at least `min_interval_days` old and at most
`target_days + slack_days` old that contain that chart. No such snapshot → no trend (unknown, not zero).

Per item: it["rank_trend"] = {
  "best_gain": most places gained in one chart, "best_chart", "interval_days" of that comparison,
  "countries_up" / "countries_down": countries with at least one chart climbing / falling,
  "entered": charts where the app is new since the reference (no place count: it was outside the top read),
  "charts_compared": number of charts with a reference}.
Momentum (score.py) adds a bonus from it, config scoring.yaml → momentum.rank_trend.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from common import DATA, utcnow

DIRS = {"appstore": DATA / "snapshots" / "appstore", "googleplay": DATA / "snapshots" / "googleplay"}


def _stamp(p: Path) -> datetime:
    s = p.stem
    fmt = "%Y-%m-%dT%H%M" if "T" in s else "%Y-%m-%d"
    return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)


def _load(kind: str) -> List[Tuple[datetime, dict]]:
    d = DIRS[kind]
    return sorted(((_stamp(p), json.loads(p.read_text())) for p in d.glob("*.json")), key=lambda x: x[0]) \
        if d.exists() else []


def reference(snaps: List[Tuple[datetime, dict]], chart: str, now: datetime, cfg: dict) -> Optional[Tuple[datetime, list]]:
    """Snapshot of `chart` closest to target_days ago, within [min_interval_days, target_days + slack_days]."""
    best = None
    for t, s in snaps:
        age = (now - t).total_seconds() / 86400
        if chart not in s or age < cfg["min_interval_days"] or age > cfg["target_days"] + cfg["slack_days"]:
            continue
        if best is None or abs(age - cfg["target_days"]) < abs(best[0] - cfg["target_days"]):
            best = (age, t, s[chart])
    return (best[1], best[2]) if best else None


def trend(chart_ranks: Dict[str, Tuple[str, int]], snaps: Dict[str, list], now: datetime, cfg: dict) -> Optional[dict]:
    """chart_ranks: chart key → (kind, app id, rank today). Pure given the snapshots (tested)."""
    best_gain, best_chart, best_days = 0, None, None
    up, down, entered, compared = set(), set(), [], 0
    for chart, (kind, app_id, rank) in chart_ranks.items():
        ref = reference(snaps[kind], chart, now, cfg)
        if not ref:
            continue
        t, ids = ref
        compared += 1
        cc = chart.split(":")[1] if kind == "googleplay" else chart.split("-")[0]
        days = round((now - t).total_seconds() / 86400, 1)
        if app_id not in ids:
            entered.append(chart)
            up.add(cc.upper())
            continue
        gain = (ids.index(app_id) + 1) - rank
        if gain > 0:
            up.add(cc.upper())
        elif gain < 0:
            down.add(cc.upper())
        if gain > best_gain:
            best_gain, best_chart, best_days = gain, chart, days
    if not compared:
        return None
    return {"best_gain": best_gain, "best_chart": best_chart, "interval_days": best_days,
            "countries_up": sorted(up), "countries_down": sorted(down - up), "entered": entered,
            "charts_compared": compared}


def best_rank(app_id: str, charts_today: Dict[str, int], scored: set, snaps: List[Tuple[datetime, dict]],
              now: datetime, days: float) -> Optional[dict]:
    """v1.3: best rank of an App Store app over the last `days` days on the SCORED charts (today's ranks and every
    snapshot at most `days` old). Pure given the snapshots (tested)."""
    best = None
    for k, r in charts_today.items():
        if best is None or r < best["rank"]:
            best = {"rank": r, "chart": k, "at": "today"}
    for t, s in snaps:
        age = (now - t).total_seconds() / 86400
        if age > days:
            continue
        for k, ids in s.items():
            if k in scored and app_id in ids:
                r = ids.index(app_id) + 1
                if best is None or r < best["rank"]:
                    best = {"rank": r, "chart": k, "at": t.strftime("%Y-%m-%d")}
    return best


def annotate(items: List[dict], cfg: dict, best_days: Optional[float] = None) -> dict:
    now = utcnow()
    snaps = {k: _load(k) for k in DIRS}
    scored = {k for it in items for k in ((it.get("metrics") or {}).get("charts") or {})}
    n = 0
    for it in items:
        m, aid = it["metrics"], str((it.get("_extra") or {}).get("app_id") or "")
        cr = {}
        if aid:
            for b in ("charts", "discovery_charts", "publishing_charts", "social_charts"):
                for k, v in (m.get(b) or {}).items():
                    cr[k] = ("appstore", aid, v["rank"])
        for k, v in (m.get("play_charts") or {}).items():
            cr[k] = ("googleplay", v["app_id"], v["rank"])
        t = trend(cr, snaps, now, cfg) if cr else None
        it["rank_trend"] = t
        n += bool(t)
        if best_days and aid:              # M&A score: best rank of the last `best_days` days (scored charts)
            it["best_rank_7d"] = best_rank(aid, {k: v["rank"] for k, v in (m.get("charts") or {}).items()}, scored,
                                           snaps["appstore"], now, best_days)
    oldest = {k: (round((now - v[0][0]).total_seconds() / 86400, 1) if v else None) for k, v in snaps.items()}
    return {"items_with_trend": n, "oldest_snapshot_days": oldest}
