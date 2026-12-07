"""BetaList public Atom feed (FeedBurner, linked from betalist.com)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import List
from urllib.parse import urlparse

from common import http_get, make_item, parse_iso, to_iso
from sources._atom import parse_atom, strip_html

SOURCE = "betalist"


def fetch(cfg: dict, lookback_days: int) -> List[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    out = []
    for e in parse_atom(http_get(cfg["feed"]).text):
        published = parse_iso(e["published"] or e["updated"])
        if published < cutoff:
            continue
        p = urlparse(e["link"])
        slug = p.path.rstrip("/").split("/")[-1]
        # Title is "Name – tagline"
        parts = re.split(r"\s[–—-]\s", e["title"], maxsplit=1)
        name = parts[0].strip()
        tagline = parts[1].strip() if len(parts) > 1 else ""
        img = re.search(r"<img src='([^']+)'", e["content_html"])
        out.append(make_item(
            id=f"betalist:{slug}",
            name=name,
            tagline=tagline,
            icon_url=img.group(1) if img else "",
            source=SOURCE,
            source_url=f"https://betalist.com/startups/{slug}",
            seen_at=to_iso(published),
            feed="launches",
            extra={"description": strip_html(e["content_html"])[:600]},
        ))
    return out
