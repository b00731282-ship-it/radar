"""Funding of the section entrants that Specter does not know (8 Dec 2026): trade press + the studio's own site.

For every entrant whose owner is "not_in_specter" (pipeline/specter.py), cached 7 days per owner:
  1a. PocketGamer.biz, Mobilegamer.biz and the owner's own website domain(s): the LLM web search restricted to those
     domains (PocketGamer.biz renders its own search in JavaScript, so a script cannot read it). The model only
     proposes candidates: page URL + the exact sentence that states the round.
  1b. GamesIndustry.biz blocks Anthropic's crawler (the API refuses the domain) and its search is Google CSE
     (JavaScript): its "investment" topic archive (10 pages × 25 articles, back to 2019) is read by this module,
     titles and straplines matched on the studio name, matching articles read and their sentences that name the
     studio with an amount and a funding word taken as candidates. No model involved.
  2. Verification in code, never by the model: the page is fetched by this module; the sentence must be on the page,
     contain the amount (parsed here, `parse_amount`) and name the studio (or the page title must). The date kept is
     the page's publication date (meta tags), else a date written in the sentence; both are labelled.
  3. Company found = a verified page of an allowed domain that names the studio (press article or its own site),
     or the studio's own site answering with its name (fetched here).
Final status (`finalize`, pure, tested):
  "verified"  : at least one amount verified on a page (source URL, sentence, date kept);
  "no_rounds" : the company was found (Specter, press or its own site) and no round was found anywhere, every
                search having completed;
  "unknown"   : nothing found anywhere, or a search failed / was not run (never read as "no round").
"""
from __future__ import annotations

import html
import json
import re
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from common import DATA, USER_AGENT, now_iso, parse_iso, utcnow

CACHE = DATA / "cache" / "press_funding.json"
CACHE_DAYS = 7
PRESS = ("pocketgamer.biz", "mobilegamer.biz", "gamesindustry.biz")
SEARCHED = ("pocketgamer.biz", "mobilegamer.biz")          # by the web search tool
PRESS_NAMES = "PocketGamer.biz, Mobilegamer.biz, GamesIndustry.biz"
SEARCH_NAMES = "PocketGamer.biz and Mobilegamer.biz"
GI_ARCHIVE = "https://www.gamesindustry.biz/topics/investment"
GI_PAGES = 10
GI_CACHE_HOURS = 20
MODEL = "claude-opus-5-5"
WEB_SEARCH_USD = 0.01                       # $10 per 1,000 searches
FUND_WORDS = re.compile(r"\b(rais\w*|fund\w*|seed|series [a-e]|invest\w*|round|backed|backing|financ\w*|capital)\b", re.I)
MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}
CUR = {"$": "USD", "us$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR", "euros": "EUR", "£": "GBP", "gbp": "GBP"}
AMOUNT = re.compile(
    r"(?P<pre>us\$|\$|€|£|usd|eur|gbp)\s?(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)\s?(?P<m>million|billion|thousand|mn|bn|m|b|k)?\b"
    r"|(?P<n2>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)\s?(?P<m2>million|billion|thousand|mn|bn|m|b|k)?\s?(?P<post>usd|eur|euros|gbp|dollars)\b",
    re.I)


def parse_amount(s: str) -> List[dict]:
    """Pure (tested): every money amount written in `s` → [{"value", "currency", "text"}] ("$5.2M", "€3 million",
    "USD 1.5m", "2 million dollars"). A comma is a decimal mark only when followed by 1-2 digits ("€2,5 M")."""
    out = []
    for m in AMOUNT.finditer(s or ""):
        n = m.group("n") or m.group("n2")
        mult = (m.group("m") or m.group("m2") or "").lower()
        cur = (m.group("pre") or m.group("post") or "").lower()
        cur = "USD" if cur == "dollars" else CUR.get(cur)
        if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", n):
            n = n.replace(",", "")
        v = float(n.replace(",", "."))
        v *= MULT.get(mult, 1)
        if cur and v >= 1000:               # "$5" alone is never a round
            out.append({"value": v, "currency": cur, "text": m.group(0).strip()})
    return out


def norm(s: Optional[str]) -> str:
    from specter import norm_name
    return norm_name(s)


def named(name: str, text: str) -> bool:
    """Pure (tested): the studio's normalized name appears as whole words in `text` ("amo" not in "amount")."""
    n = norm(name)
    return bool(n) and f" {n} " in f" {norm(text)} "


def page_text(raw: str) -> Tuple[str, str, Optional[str]]:
    """Pure (tested): (visible text, title, publication date YYYY-MM-DD or None) of an HTML page."""
    date = None
    for pat in (r'property=["\']article:published_time["\'][^>]*content=["\']([^"\']+)',
                r'content=["\']([^"\']+)["\'][^>]*property=["\']article:published_time',
                r'"datePublished"\s*:\s*"([^"]+)"', r'<time[^>]*datetime=["\']([^"\']+)'):
        m = re.search(pat, raw, re.I)
        if m and re.match(r"\d{4}-\d{2}-\d{2}", m.group(1)):
            date = m.group(1)[:10]
            break
    t = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    title = html.unescape(re.sub(r"\s+", " ", t.group(1))).strip() if t else ""
    body = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    return re.sub(r"\s+", " ", body).strip(), title, date


def _squash(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def host_ok(url: str, allowed: List[str]) -> bool:
    h = (urlparse(url).hostname or "").lower()
    return any(h == d or h.endswith("." + d) for d in allowed)


def _get(url: str) -> Optional[str]:
    import requests
    try:
        r = requests.get(url, timeout=20, headers={"User-Agent": USER_AGENT})
        if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
            return None
        return r.text
    except Exception:
        return None


def verify_round(cand: dict, name: str, allowed: List[str], raw: Optional[str]) -> Tuple[Optional[dict], str]:
    """Pure given the fetched page (tested): a candidate {url, quote} → a verified round or the reason it is not."""
    url, quote = cand.get("url") or "", cand.get("quote") or ""
    if not host_ok(url, allowed):
        return None, "domain not allowed"
    if raw is None:
        return None, "page not readable"
    text, title, pub = page_text(raw)
    if not quote or _squash(quote) not in _squash(text):
        return None, "sentence not on the page"
    if not (named(name, quote) or named(name, title)):
        return None, "studio not named in the sentence or the title"
    if not FUND_WORDS.search(quote):
        return None, "no funding word in the sentence"
    amts = parse_amount(quote)
    if not amts:
        return None, "no amount in the sentence"
    a = max(amts, key=lambda x: x["value"])
    m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", quote)
    date, basis = (pub, "article publication date") if pub else ((m.group(1), "date in the sentence") if m else
                                                                  (None, "no date on the page"))
    rtype = cand.get("round_type") if cand.get("round_type") and _squash(cand["round_type"]) in _squash(quote) else None
    return {"date": date, "date_basis": basis, "amount_usd": a["value"] if a["currency"] == "USD" else None,
            "amount": a["value"], "currency": a["currency"], "amount_text": a["text"], "type": rtype,
            "type_source": "the sentence" if rtype else None, "lead": [], "others": [],
            "source_url": url, "quote": quote, "page_title": title}, "ok"


def names_studio(raw: Optional[str], name: str) -> bool:
    if raw is None:
        return False
    text, title, _ = page_text(raw)
    return named(name, title) or named(name, text[:20000])


def gi_archive(cache: dict) -> Tuple[List[dict], Optional[str]]:
    """GamesIndustry.biz investment archive [{url, title, strap, date}] (cached GI_CACHE_HOURS in `cache`)."""
    import time
    e = cache.get("_gamesindustry_archive")
    if e and (utcnow() - parse_iso(e["fetched_at"])).total_seconds() / 3600 < GI_CACHE_HOURS:
        return e["entries"], e.get("error")
    out, err = [], None
    for page in range(1, GI_PAGES + 1):
        raw = _get(GI_ARCHIVE + (f"?page={page}" if page > 1 else ""))
        if raw is None:
            err = f"page {page} not readable"
            break
        for art in re.findall(r"(?s)<h2 class=\"archive__title\">(.*?)</article", raw):
            u = re.search(r'href="(https://www\.gamesindustry\.biz/[^"]+)"', art)
            t = re.search(r"(?s)<a[^>]*>(.*?)</a>", art)
            st = re.search(r'(?s)class="archive__strapline">(.*?)</div>', art)
            d = re.search(r'datetime="(\d{4}-\d{2}-\d{2})', art)
            if u and t:
                out.append({"url": u.group(1), "title": html.unescape(re.sub(r"\s+", " ", t.group(1))).strip(),
                            "strap": html.unescape(re.sub(r"\s+", " ", st.group(1))).strip() if st else "",
                            "date": d.group(1) if d else None})
        time.sleep(1.0)
    if out and not err:
        cache["_gamesindustry_archive"] = {"fetched_at": now_iso(), "entries": out}
    return out, err


def gi_candidates(name: str, entries: List[dict], get=None) -> Tuple[List[dict], List[str]]:
    """Articles of the archive naming the studio → (round candidates {url, quote}, article URLs naming it)."""
    get = get or _get
    cands, pages = [], []
    for e in entries:
        if not (named(name, e["title"]) or named(name, e["strap"])):
            continue
        pages.append(e["url"])
        raw = get(e["url"])
        if raw is None:
            continue
        text, title, _ = page_text(raw)
        for sent in re.split(r"(?<=[.!?])\s+", text):
            if len(sent) < 400 and (named(name, sent) or named(name, title)) and FUND_WORDS.search(sent) \
                    and parse_amount(sent):
                cands.append({"url": e["url"], "quote": sent.strip(), "round_type": None})
    return cands[:6], pages


PROMPT = """Find funding rounds (equity investment: seed, Series A/B/..., strategic investment) raised by the mobile games
company below. Search only {press} and the company's own website{own}. Then answer with ONE JSON object and nothing
after it:
{{"rounds": [{{"url": "<page URL>", "quote": "<one sentence copied EXACTLY from that page, naming the company and
stating the amount>", "round_type": "<e.g. seed, Series A, as written in the sentence, or null>"}}],
 "pages_naming_company": ["<URL of a page of those sites that names the company>"],
 "searches_done": <number of searches you ran>}}
Copy sentences character for character; never paraphrase, convert or estimate an amount. An empty list is a valid
answer. A homonym (another company with the same name) does not count: check the games or the country.

Company: {name}
Games on the stores: {games}
Country hint: {country}
Own website: {sites}"""


def _parse_json(text: str) -> Optional[dict]:
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        return None
    for k in range(i, j):                    # first parseable object ending at the last brace
        if text[k] != "{":
            continue
        try:
            return json.loads(text[k:j + 1])
        except ValueError:
            continue
    return None


def search(name: str, games: List[str], domains: List[str], country: Optional[str]) -> dict:
    """One the LLM call with web search restricted to the press domains + own domains. Raises on API failure."""
    import anthropic
    from enrich import PRICES
    allowed = list(SEARCHED) + [d for d in domains if d not in PRESS]
    client = anthropic.Anthropic()
    msgs = [{"role": "user", "content": PROMPT.format(
        press=SEARCH_NAMES, own=f" ({', '.join(domains)})" if domains else " (none known)", name=name,
        games=", ".join(games[:4]) or "unknown", country=country or "unknown", sites=", ".join(domains) or "none")}]
    tools = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 4, "allowed_domains": allowed}]
    usage = {"input_tokens": 0, "output_tokens": 0, "searches": 0, "cost_usd": 0.0}
    text, errors = "", []
    for _ in range(3):                       # pause_turn: send the paused turn back
        resp = client.beta.messages.create(model=MODEL, max_tokens=8000, messages=msgs, tools=tools,
                                           output_config={"effort": "low"},
                                           betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        if resp.stop_reason == "refusal":
            raise RuntimeError(f"refusal: {getattr(resp, 'stop_details', None)}")
        u = resp.usage
        usage["input_tokens"] += u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
        usage["output_tokens"] += u.output_tokens
        st = getattr(u, "server_tool_use", None)
        usage["searches"] += (getattr(st, "web_search_requests", 0) or 0) if st else 0
        for b in resp.content:
            if b.type == "text":
                text += b.text
            elif b.type == "web_search_tool_result" and not isinstance(b.content, list):
                errors.append(getattr(b.content, "error_code", "search error"))
        if resp.stop_reason != "pause_turn":
            break
        msgs = msgs + [{"role": "assistant", "content": resp.content}]
    p = PRICES.get(MODEL) or {}
    usage["cost_usd"] = round(usage["input_tokens"] / 1e6 * p.get("input", 0) + usage["output_tokens"] / 1e6
                              * p.get("output", 0) + usage["searches"] * WEB_SEARCH_USD, 4)
    out = _parse_json(text)
    if out is None:
        raise RuntimeError("search answer not parseable")
    out["errors"], out["usage"], out["allowed_domains"] = errors, usage, allowed
    return out


def research(name: str, games: List[str], domains: List[str], country: Optional[str], gi: List[dict],
             gi_error: Optional[str] = None) -> dict:
    """Search + verification in code. Never cached when the search failed."""
    allowed = list(PRESS) + [d for d in domains if d not in PRESS]
    res = search(name, games, domains, country)
    gi_c, gi_pages = gi_candidates(name, gi)
    res["rounds"] = (res.get("rounds") or [])[:6] + gi_c
    res["pages_naming_company"] = (res.get("pages_naming_company") or [])[:4] + gi_pages[:2]
    if gi_error:
        res.setdefault("errors", []).append(f"GamesIndustry.biz archive: {gi_error}")
    pages: Dict[str, Optional[str]] = {}

    def page(u):
        if u not in pages:
            pages[u] = _get(u) if host_ok(u, allowed) else None
        return pages[u]
    rounds, rejected = [], []
    for c in res["rounds"]:
        r, why = verify_round(c, name, allowed, page(c.get("url") or ""))
        (rounds.append(r) if r else rejected.append({"url": c.get("url"), "quote": c.get("quote"), "reason": why}))
    found = []
    for u in res["pages_naming_company"]:
        if host_ok(u, allowed) and names_studio(page(u), name):
            found.append({"where": "own site" if not host_ok(u, list(PRESS)) else "trade press", "url": u})
    for d in domains:                        # the studio's own site, read here
        u = f"https://{d}/"
        same = lambda x: x.replace("://www.", "://").rstrip("/")
        if not any(same(f["url"]) == same(u) for f in found) and names_studio(page(u), name):
            found.append({"where": "own site", "url": u})
    for r in rounds:
        if not any(f["url"] == r["source_url"] for f in found):
            found.append({"where": "own site" if not host_ok(r["source_url"], list(PRESS)) else "trade press",
                          "url": r["source_url"]})
    return {"checked_at": now_iso(), "name": name, "domains": domains, "allowed_domains": allowed,
            "rounds": rounds, "rejected": rejected, "found": found, "search_errors": res.get("errors") or [],
            "searches": res["usage"]["searches"], "usage": res["usage"]}


def finalize(specter_f: dict, press: Optional[dict], tcfg: dict) -> dict:
    """Pure (tested): Specter's "not_in_specter" + the press / site research → verified / no_rounds / unknown."""
    from publishers import ticket
    base = {"specter": {k: specter_f.get(k) for k in ("status", "source", "checked_at", "note")}, "searched": True,
            "searched_in": ["Specter"]}
    if not press:
        return {**base, "status": "unknown", "total_usd": None, "ticket": "unknown",
                "note": "not in Specter; trade press and studio site not searched (" + (specter_f.get("note") or "")
                        + ")"}
    base["searched_in"] = ["Specter", "PocketGamer.biz, Mobilegamer.biz (web search)",
                           "GamesIndustry.biz (investment archive)"] + (
        ["own site " + ", ".join(press["domains"])] if press["domains"] else [])
    base["press_checked_at"] = press["checked_at"]
    seen, rounds = set(), []
    for r in press["rounds"]:
        k = (r["amount"], r["currency"], r["date"])
        if k not in seen:
            seen.add(k)
            rounds.append(r)
    if rounds:
        usd = [r["amount_usd"] for r in rounds if r["amount_usd"] is not None]
        total = sum(usd) if usd else None
        f = {**base, "status": "verified", "total_usd": total, "ticket": ticket(total, tcfg) if total else "unknown",
             "matched_via": "press", "funded_entity": press["name"], "key_investors": [], "rounds": rounds,
             "sources": sorted({r["source_url"] for r in rounds}),
             "source": "trade press / studio site: " + ", ".join(sorted({r["source_url"] for r in rounds})),
             "checked_at": press["checked_at"],
             "last_round_date": max((r["date"] for r in rounds if r["date"]), default=None)}
        if len(usd) < len(rounds):
            f["note"] = (f"{len(rounds) - len(usd)} amount(s) not in US dollars, not converted"
                         + ("; total = the USD amounts only" if usd else ""))
        return f
    if press["search_errors"]:
        return {**base, "status": "unknown", "total_usd": None, "ticket": "unknown",
                "note": f"search incomplete ({', '.join(press['search_errors'])}): not read as no round"}
    if press["found"]:
        return {**base, "status": "no_rounds", "total_usd": None, "ticket": "unknown", "found_in": press["found"],
                "source": "; ".join(f"{f['where']}: {f['url']}" for f in press["found"]),
                "note": "company found (" + ", ".join(sorted({f["where"] for f in press["found"]}))
                        + "), no funding round in Specter, the trade press or its own site"}
    return {**base, "status": "unknown", "total_usd": None, "ticket": "unknown",
            "note": f"not in Specter, no page of {PRESS_NAMES}" + (" or of its own site" if press["domains"] else "")
                    + " names the company"}


def annotate(items: List[dict], tcfg: dict, offline: bool = False) -> dict:
    """Items with funding status "not_in_specter" → final status (verified / no_rounds / unknown)."""
    import specter
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    now = utcnow()
    stats = {"owners": 0, "searched": 0, "cached": 0, "errors": [], "verified": 0, "no_rounds": 0, "unknown": 0,
             "cost_usd": 0.0, "searches": 0}
    groups: Dict[str, list] = {}
    for it in items:
        if (it.get("funding") or {}).get("status") != "not_in_specter":
            continue
        ids = specter.identifiers(it)
        k = norm(ids["name"])
        if k:
            groups.setdefault(k, []).append((it, ids))
    stats["owners"] = len(groups)
    fresh = lambda e: e and (now - parse_iso(e["checked_at"])).days < CACHE_DAYS
    todo = [k for k in groups if not fresh(cache.get(k))]
    if todo and not offline:
        gi, gi_err = gi_archive(cache)
        stats["gamesindustry_archive"] = {"articles": len(gi), "error": gi_err}
        for k in todo:
            it, ids = groups[k][0]
            games = sorted({i["name"] for i, _ in groups[k]})
            from publishers import chart_countries
            country = ", ".join(c.upper() for c in chart_countries(it)) or None
            try:
                cache[k] = research(ids["name"], games, ids["domains"], country, gi, gi_err)
                stats["searched"] += 1
                stats["cost_usd"] += cache[k]["usage"]["cost_usd"]
                stats["searches"] += cache[k]["searches"]
            except Exception as exc:          # failed search: not cached, the entrant stays unknown this run
                stats["errors"].append(f"{ids['name']}: {str(exc)[:100]}")
                cache.pop(k, None)
        CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
        if stats["cost_usd"]:
            with open(DATA / "cache" / "usage.jsonl", "a") as f:
                f.write(json.dumps({"at": now_iso(), "tier": "press_funding", "model": MODEL,
                                    "owners": stats["searched"], "searches": stats["searches"],
                                    "cost_usd": round(stats["cost_usd"], 4)}) + "\n")
    for k, g in groups.items():
        e = cache.get(k) if fresh(cache.get(k)) else None
        stats["cached"] += bool(e) and k not in todo
        for it, _ in g:
            f = finalize(it["funding"], e, tcfg)
            it["funding"] = f
            it["metrics"]["total_funding_usd"] = f.get("total_usd") if f["status"] == "verified" else None
            stats[f["status"]] += 1
    stats["cost_usd"] = round(stats["cost_usd"], 4)
    return stats


def final_status(f: Optional[dict]) -> Optional[dict]:
    """Pure (tested): the three final statuses for every item. "not_in_specter" left (not a section entrant, or the
    press search not run) and "not_checked" → "unknown" with the reason; verified / no_rounds unchanged."""
    if not f:
        return f
    st = f.get("status")
    if st in ("verified", "no_rounds", "unknown"):
        return {**f, "searched": f.get("searched", True)}
    if st == "not_in_specter":
        return {**f, "status": "unknown", "searched": True, "specter_status": st,
                "note": (f.get("note") or "no matching company in Specter")
                        + " (automatic trade-press search: section entrants only)"}
    return {**f, "status": "unknown", "searched": False, "specter_status": st,
            "note": f.get("note") or "funding not searched"}
