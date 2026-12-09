"""Owner resolution: who really owns an App Store seller account.

Two parts, kept apart on purpose:
  1. Curated, sourced research in config/owners.yaml (company registries, studio sites, press). It is the ONLY way
     an owner becomes resolved: `owner` = the identified group (or the independent studio itself), else "unresolved".
  2. Evidence collected automatically, shown next to it and used for flags, never to resolve on its own:
     the App Store product page (developer website, privacy-policy URL), the e-mail addresses found on those two
     pages, and mentions of Singapore / Hong Kong. Cached in data/cache/owner_evidence.json.

Flags:
  - "Contact email on parent company domain (<domain>)" when the domain is the owner's (label / group), else
    "Contact email on another company's domain (<domain>)" (v1.3 labels): an e-mail on the developer site or privacy policy whose
    domain is neither the seller's own site, nor a mail provider, nor a known third party (SDK, ad network,
    policy host), and does not contain a word of the seller's name. E.g. Combo Yazılım → [email removed].
  - entity_country: from the legal form (config/legal_forms.yaml), else the curated country, else a Singapore /
    Hong Kong mention on the seller's own pages (only for "Ltd/Limited" sellers, whose form says nothing).
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from common import DATA, domain_of, http_get, load_config, now_iso, parse_iso, utcnow

EV_CACHE = DATA / "cache" / "owner_evidence.json"
APP_PAGE = "https://apps.apple.com/us/app/id{id}"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")
LEGAL_WORDS = {"ltd", "limited", "inc", "llc", "pte", "co", "corp", "company", "anonim", "sirketi", "as", "sas",
               "gmbh", "bilisim", "yazilim", "teknoloji", "teknolojileri", "ve", "and", "games", "game", "studio",
               "studios", "mobile", "apps", "app", "oyun", "ticaret", "pazarlama", "the", "of", "sanayi"}


def _norm(s: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def base_domain(d: str) -> str:
    p = d.lower().strip(".").split(".")
    if len(p) >= 3 and p[-2] in {"co", "com", "net", "org", "ac", "gov", "or", "ne"} and len(p[-1]) == 2:
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def country_of(seller: Optional[str], patterns: list) -> Optional[str]:
    n = _norm(seller)
    for p in patterns:
        if re.search(p["match"], n):
            return p["country"]
    return None


# ── 1. curated research ────────────────────────────────────────────────────────────────────────────────────────
def resolve(seller: Optional[str], ocfg: dict) -> dict:
    n = _norm(seller)
    for e in ocfg.get("owners", []):
        if n and n in {_norm(a) for a in e["seller_aliases"]}:
            return {"status": "resolved", "owner": e["owner"], "type": e["type"], "country": e.get("country"),
                    "note": e.get("note"), "sources": e.get("sources", []), "checked_at": str(e.get("checked_at")),
                    "known_group": bool(e.get("known_group"))}
    for e in ocfg.get("unresolved", []):
        if n and n == _norm(e["seller"]):
            return {"status": "unresolved", "owner": "unresolved", "researched": True, "note": e.get("note"),
                    "sources": e.get("sources", []), "checked_at": str(e.get("checked_at"))}
    if looks_like_person(seller):
        return {"status": "resolved", "owner": f"{seller} (self-publishing developer)", "type": "individual",
                "inferred": True, "country": None,
                "note": "Inferred: the App Store seller is a person's name with no company form (a self-publishing "
                        "developer). Not researched.", "sources": []}
    return {"status": "unresolved", "owner": "unresolved", "researched": False,
            "note": "Not researched yet (no entry in config/owners.yaml)."}


COMPANY_WORDS = LEGAL_WORDS | {"labs", "lab", "technology", "technologies", "tech", "software", "media", "digital",
                               "interactive", "entertainment", "group", "holdings", "sarl", "bv", "ab", "oy", "srl",
                               "spa", "kk", "soft", "network", "networks", "solutions", "systems", "ventures",
                               "fzco", "fze", "llp", "plc", "ug", "kft", "sro", "doo", "jsc", "ooo", "corporation",
                               "incorporated", "team", "dev", "developers", "agency", "online", "global", "ai",
                               "stüdyo", "stüdyosu", "studyo", "studyosu", "atelier", "works", "factory", "lab",
                               "labs", "play", "playground", "pixel", "pixels", "fun", "arts", "craft", "forge"}


def looks_like_person(seller: Optional[str]) -> bool:
    """A seller name of 2-4 alphabetic words and no company word ("Dai Nguyen", "IBRAHIM OZCAN")."""
    if not seller or re.search(r"[^\w\s'’-]", seller):
        return False
    words = re.sub(r"[^\w]+", " ", seller.lower()).split()      # Unicode-aware: "Kapı Stüdyo" keeps "stüdyo"
    return 2 <= len(words) <= 4 and all(w.isalpha() for w in words) and not (set(words) & COMPANY_WORDS)


def apply_play_company(items: List[dict]) -> int:
    """Same for the developer name of a MATCHED Google Play listing (play.py): "Foster Lab" behind "Thien Nguyen"."""
    n = 0
    for it in items:
        o, pl = it.get("owner") or {}, it.get("play") or {}
        dev = pl.get("developer")
        if pl.get("status") != "matched" or o.get("type") != "individual" or not o.get("inferred") or not dev:
            continue
        seller = o["owner"].replace(" (self-publishing developer)", "")
        comp = company_in_copyright(dev, seller)
        if comp:
            set_company(o, comp, f"the matched Google Play developer name (“{dev}”, {pl['basis']})", pl["url"])
            n += 1
    return n


# ── 2. evidence ────────────────────────────────────────────────────────────────────────────────────────────────
COPYRIGHT = re.compile(r'"title":"Copyright","summary":"((?:[^"\\]|\\.)*)"')


def copyright_line(html: str) -> Optional[str]:
    m = COPYRIGHT.search(html)
    return json.loads(f'"{m.group(1)}"').strip() if m else None


def company_in_copyright(line: Optional[str], seller: Optional[str], app_name: Optional[str] = None) -> Optional[str]:
    """The holder named in an App Store copyright line, when it is NOT the seller (a person) and does not look like
    a person either: "© 2026 RyuAtelier" for the seller "Batn Yuksel" → "RyuAtelier". Pure function (tested)."""
    if not line:
        return None
    h = re.sub(r"(?i)\b(copyright|all rights reserved\.?|tüm hakları saklıdır\.?)\b|[©®™]|\(c\)", " ", line)
    h = re.sub(r"\b(19|20)\d{2}\s*(-|–)?\s*((19|20)\d{2})?\b", " ", h)
    h = re.sub(r"\s+", " ", h).strip(" ,.-–")
    if not h or _norm(h) == _norm(seller) or looks_like_person(h) or len(h) > 60:
        return None
    if app_name and _norm(h) and _norm(h) in _norm(app_name):      # "© Wealth Roll": the app, not a company
        return None
    sw = set(_norm(seller).split())
    if sw and set(_norm(h).split()) <= sw:         # "Yuksel" for "Batn Yuksel": still the person
        return None
    return h


def set_company(o: dict, company: str, basis: str, source: str) -> None:
    """A person-named seller account published under a company or brand found in public listings. Recorded as
    inferred with its basis and source; owners.yaml research always wins (only inferred individuals change)."""
    seller = o["owner"].replace(" (self-publishing developer)", "")
    o.update(owner=f"{company} (seller account: {seller})", type="studio", inferred=True, company=company,
             seller_person=seller, company_basis=basis,
             note=f"The App Store seller is a person ({seller}); {basis} names {company}: the game is published under "
                  f"that company or brand. Inferred from public listings, not checked in a company registry.",
             sources=list(dict.fromkeys((o.get("sources") or []) + [source])))


def _links(html: str) -> dict:
    out = {}
    m = re.search(r'aria-label="Developer.{1,8}s Privacy Policy"[^>]*?href="([^"]+)"', html)
    if m:
        out["privacy_policy"] = m.group(1)
    for href in re.findall(r'product-link-container[^>]*>\s*<a[^>]*?href="([^"]+)"', html):
        if href != out.get("privacy_policy") and "apple.com" not in href:
            out.setdefault("developer_site", href)
    return out


def _text(url: str, timeout: int = 15) -> str:
    r = http_get(url, retries=1, timeout=timeout)
    return r.content.decode(r.apparent_encoding if r.encoding is None else "utf-8", errors="replace")


def _page_facts(url: str) -> dict:
    try:
        t = _text(url)
    except Exception as exc:
        return {"url": url, "error": str(exc)[:120]}
    emails = sorted({re.sub(r"^u003e", "", m.group(0).lower()) for m in EMAIL.finditer(t)
                     if not re.search(r"\.(png|jpe?g|gif|svg|webp|css|js)$", m.group(0), re.I)})[:20]
    return {"url": url, "emails": emails,
            "mentions": [c for c in ("Hong Kong", "Singapore") if c.lower() in t.lower()]}


def collect_evidence(items: List[dict], days: int = 30, pause_s: float = 0.6, workers: int = 4) -> dict:
    """App page (+ the developer site / privacy policy it links) per candidate app. 8 Dec 2026: fetched by
    `workers` threads (each pausing `pause_s` between apps; different hosts per app), timeouts 15-20 s."""
    from concurrent.futures import ThreadPoolExecutor
    cache = json.loads(EV_CACHE.read_text()) if EV_CACHE.exists() else {}
    limit = utcnow() - timedelta(days=days)
    stats = {"fetched": 0, "cached": 0, "errors": 0}
    todo = []
    for it in items:
        aid = str(it["_extra"].get("app_id") or "")
        if not aid or aid in todo:
            continue
        e = cache.get(aid)
        person = (it.get("owner") or {}).get("type") == "individual"
        if e and parse_iso(e["fetched_at"]) > limit and not (person and "copyright" not in e and not e.get("error")):
            stats["cached"] += 1
            continue
        todo.append(aid)

    def one(aid):
        try:
            page = _text(APP_PAGE.format(id=aid), timeout=20)
            links = _links(page)
            links["copyright"] = copyright_line(page)
        except Exception as exc:
            return aid, {"fetched_at": now_iso(), "error": str(exc)[:120]}
        pages = {k: _page_facts(u) for k, u in links.items()}
        time.sleep(pause_s)
        return aid, {"fetched_at": now_iso(), "app_page": APP_PAGE.format(id=aid), **links, "pages": pages}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for aid, e in pool.map(one, todo):
            cache[aid] = e
            stats["errors" if e.get("error") else "fetched"] += 1
    EV_CACHE.parent.mkdir(parents=True, exist_ok=True)
    EV_CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
    return stats


def foreign_contact_domains(seller: Optional[str], ev: dict, ocfg: dict, app_name: Optional[str] = None) -> List[str]:
    """Domains of the contact e-mails when NONE of them is the seller's own (own site domain, or a domain carrying
    a word of the seller or app name). Privacy policies also list vendors' contacts (SDKs, cloud, AI APIs): a page
    that gives its own contact address is never flagged for them."""
    ecfg = ocfg.get("evidence", {})
    generic = {base_domain(d) for d in ecfg.get("generic_mail_domains", [])}
    third = {base_domain(d) for d in ecfg.get("third_party_domains", [])}
    own = {base_domain(domain_of(ev[k])) for k in ("developer_site", "privacy_policy") if domain_of(ev.get(k))}
    own -= third
    words = {w for w in (_norm(seller) + " " + _norm(app_name)).split() if len(w) >= 4 and w not in LEGAL_WORDS}
    out, has_own = set(), False
    for page in (ev.get("pages") or {}).values():
        for em in page.get("emails", []):
            b = base_domain(em.split("@", 1)[1])
            label = b.split(".")[0].replace("-", "")
            if b in own or any(w in label for w in words):
                has_own = True
            elif b not in generic and b not in third:
                out.add(b)
    return [] if has_own else sorted(out)


def apply_evidence(items: List[dict], ocfg: Optional[dict] = None) -> None:
    ocfg = ocfg or load_config("owners.yaml")
    pats = load_config("legal_forms.yaml")["patterns"]
    cache = json.loads(EV_CACHE.read_text()) if EV_CACHE.exists() else {}
    for it in items:
        o, pd = it.get("owner"), it.get("publisher_data")
        if not o or not pd:
            continue
        ev = cache.get(str(it["_extra"].get("app_id")))
        seller = pd["seller_name"]
        country = country_of(seller, pats) or o.get("country")
        if ev and not ev.get("error"):
            mentions = sorted({m for p in (ev.get("pages") or {}).values() for m in p.get("mentions", [])})
            o["evidence"] = {"app_page": ev["app_page"], "developer_site": ev.get("developer_site"),
                             "privacy_policy": ev.get("privacy_policy"),
                             "emails": sorted({re.sub(r"^u003e", "", e) for p in (ev.get("pages") or {}).values()
                                               for e in p.get("emails", [])}),
                             "mentions": mentions, "fetched_at": ev["fetched_at"]}
            o["foreign_contact_domains"] = foreign_contact_domains(seller, ev, ocfg, it.get("name"))
            o["evidence"]["copyright"] = ev.get("copyright")
            comp = company_in_copyright(ev.get("copyright"), seller, it.get("name")) if o.get("type") == "individual" \
                and o.get("inferred") else None
            if comp:
                o["copyright_company"] = comp
                set_company(o, comp, f"the App Store copyright line (“{ev['copyright']}”)", ev["app_page"])
            if not country and re.search(r"\b(ltd|limited)\b", _norm(seller)) and len(mentions) == 1:
                country = mentions[0] + " (mentioned on the seller's own pages)"
        o["entity_country"] = country
