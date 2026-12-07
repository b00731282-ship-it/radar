"""Hacker News "Show HN" via the Algolia search API (free, no key).

Points and comment counts are real traction signals. Mostly dev tools: the phase-2
LLM classifier keeps only consumer / games / consumer-AI items.
"""
from __future__ import annotations

import re
import time
from typing import List

from datetime import datetime, timezone

from common import http_json, identity_domain, make_item, to_iso

SOURCE = "hackernews"
API = "https://hn.algolia.com/api/v1/search_by_date"


def fetch(cfg: dict, lookback_days: int) -> List[dict]:
    days = cfg.get("lookback_days", lookback_days)
    since = int(time.time()) - days * 86400
    out = []
    for page in range(cfg.get("max_pages", 10)):
        data = http_json(API, params={
            "tags": "show_hn",
            "numericFilters": f"created_at_i>{since},points>={cfg.get('min_points', 5)}",
            "hitsPerPage": 100,
            "page": page,
        })
        for h in data.get("hits", []):
            title = re.sub(r"^Show HN:\s*", "", h.get("title") or "").strip()
            if not title:
                continue
            parts = re.split(r"\s[–—-]\s|:\s", title, maxsplit=1)
            name = parts[0].strip()
            tagline = parts[1].strip() if len(parts) > 1 else ""
            hn_url = f"https://news.ycombinator.com/item?id={h['objectID']}"
            product_url = h.get("url") or ""
            dom = identity_domain(product_url)
            out.append(make_item(
                id=dom or f"hackernews:{h['objectID']}",
                name=name,
                tagline=tagline,
                source=SOURCE,
                source_url=hn_url,
                seen_at=to_iso(datetime.fromtimestamp(h["created_at_i"], tz=timezone.utc)),
                feed="launches",
                metrics={"hn_points": h.get("points"), "hn_comments": h.get("num_comments")},
                extra={"product_url": product_url, "hn_title": h.get("title"), "story_text": (h.get("story_text") or "")[:600],
                       "maker": h.get("author"), "created_at": h.get("created_at")},
            ))
        if page + 1 >= data.get("nbPages", 0):
            break
    return out
