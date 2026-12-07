"""Product Hunt public Atom feed (default + games category).

The feed has no upvote count, so PH items carry no momentum metric of their own.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import List
from urllib.parse import urlparse

from common import http_get, make_item, parse_iso, to_iso
from sources._atom import parse_atom, strip_html

SOURCE = "producthunt"


def _clean_url(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}{p.path}"


def fetch(cfg: dict, lookback_days: int) -> List[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    items: dict = {}
    for feed_name, url in cfg["feeds"].items():
        entries = parse_atom(http_get(url).text)
        for e in entries:
            published = parse_iso(e["published"])
            if published < cutoff:
                continue
            m = re.search(r"Post/(\d+)", e["id"])
            post_id = m.group(1) if m else e["link"]
            slug = urlparse(e["link"]).path.rstrip("/").split("/")[-1]
            tagline = strip_html(e["content_html"]).split(" Discussion")[0].strip()
            key = f"producthunt:{slug}"
            if key in items:
                items[key]["_extra"]["ph_feeds"].append(feed_name)
                continue
            items[key] = make_item(
                id=key,
                name=e["title"],
                tagline=tagline,
                source=SOURCE,
                source_url=_clean_url(e["link"]),
                seen_at=to_iso(published),
                feed="launches",
                extra={"ph_post_id": post_id, "ph_feeds": [feed_name], "maker": e["author"]},
            )
    return list(items.values())
