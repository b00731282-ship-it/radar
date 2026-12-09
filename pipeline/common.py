"""Shared helpers: HTTP with retries, item factory, id normalization."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CONFIG = ROOT / "config"

USER_AGENT = "VoodooRadar/0.1 (+personal research project)"


def load_dotenv() -> None:
    """Load KEY=VALUE lines from ./.env (gitignored) without overriding the real environment."""
    import os
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()


def load_config(name: str) -> dict:
    with open(CONFIG / name) as f:
        return yaml.safe_load(f)


def http_get(url: str, *, params: Optional[dict] = None, retries: int = 3, timeout: int = 20) -> requests.Response:
    """GET with simple exponential backoff. Raises on final failure."""
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            return r
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            time.sleep(1.5 * (2 ** attempt))
    raise RuntimeError(f"GET {url} failed after {retries} attempts: {last_exc}")


def http_json(url: str, **kw: Any) -> Any:
    """GET + JSON decode, retrying when the body is not valid JSON (seen once on Apple's feed)."""
    last_exc: Optional[Exception] = None
    for attempt in range(3):
        r = http_get(url, **kw)
        try:
            return r.json()
        except ValueError as exc:
            last_exc = exc
            time.sleep(1.5 * (2 ** attempt))
    raise RuntimeError(f"{url} did not return valid JSON: {last_exc}")


# Run clock (8 Dec 2026 fix): every computation downstream of ingestion reads utcnow(), pinned by run.py to the
# moment the sources were read. A --no-fetch run pins it to the same moment as the fetch run it replays, so ages,
# snapshot gaps and cache freshness are identical (otherwise a replay minutes or days later gives other results).
_CLOCK: Optional[datetime] = None


def set_clock(dt: Optional[datetime]) -> None:
    global _CLOCK
    _CLOCK = dt


def utcnow() -> datetime:
    return _CLOCK if _CLOCK is not None else datetime.now(timezone.utc)


def today():
    """Local calendar date of the run clock (what date.today() gave before the clock was pinned)."""
    return utcnow().astimezone().date()


def now_iso() -> str:
    return utcnow().replace(microsecond=0).isoformat()


def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def parse_iso(s: str) -> datetime:
    s = s.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def domain_of(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    host = (urlparse(url).hostname or "").lower()
    host = re.sub(r"^(www|m|app)\.", "", host)
    return host or None


# Hosts that are platforms, not the product itself: their domain must not be used as an identity.
PLATFORM_HOSTS = {
    "github.com", "gitlab.com", "producthunt.com", "betalist.com", "apps.apple.com",
    "play.google.com", "news.ycombinator.com", "youtube.com", "youtu.be", "x.com",
    "twitter.com", "itch.io", "store.steampowered.com", "chromewebstore.google.com",
    "chrome.google.com", "medium.com", "substack.com", "vercel.app", "netlify.app",
    "github.io", "huggingface.co", "reddit.com", "linkedin.com", "notion.site",
}


def identity_domain(url: Optional[str]) -> Optional[str]:
    """Domain usable as a cross-source identity, or None for platform/shared hosts."""
    d = domain_of(url)
    if not d:
        return None
    for p in PLATFORM_HOSTS:
        if d == p or d.endswith("." + p):
            return None
    return d


def norm_name(name: str) -> str:
    """Normalized product name for conservative cross-source matching.

    Cuts subtitles ("Chui: AI Meeting Notes" -> "chui", "Orbit – Meet people" -> "orbit").
    """
    n = name.lower()
    n = re.split(r"\s[:\-–—|]\s|:\s", n)[0]
    n = re.sub(r"[^a-z0-9]+", "", n)
    return n


def make_item(
    *,
    id: str,
    name: str,
    source: str,
    source_url: str,
    seen_at: str,
    feed: str = "launches",
    tagline: str = "",
    icon_url: str = "",
    metrics: Optional[dict] = None,
    extra: Optional[dict] = None,
) -> dict:
    """Build an item following the schema in SPEC section 4. Unknown values stay null."""
    if not source_url:
        raise ValueError(f"item {id} has no source_url")
    base_metrics = {
        "web_visits_growth_6m_pct": None,
        "headcount": None,
        "total_funding_usd": None,
        "chart_rank": None,
        "chart_rank_delta_7d": None,
    }
    if metrics:
        base_metrics.update(metrics)
    return {
        "id": id,
        "name": name.strip(),
        "tagline": (tagline or "").strip(),
        "icon_url": icon_url or "",
        "feed": feed,
        "category": None,          # filled by enrich.py (phase 2)
        "source": source,
        "also_seen_in": [],
        "source_url": source_url,
        "source_urls": {source: source_url},
        "seen_at": seen_at,
        "metrics": base_metrics,
        "deal": None,
        "score": None,             # filled by score.py (phase 2)
        "why_voodoo": "",
        "_extra": extra or {},     # source-specific raw fields, used for dedupe/enrichment
    }
