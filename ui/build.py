"""Build ui/app/data.js from the pipeline output and my picks.

Read-only on data/: sections.json, items.json (icons, taglines, publisher data), status.json,
digest/trend-<latest week>.json. Reads ui/picks/<week>.md (weekly read, picks and takes).
Writes ui/app/data.js only. Nothing is scored or rewritten here: the UI selects
fields and formats them; English display labels live in ui/app/app.js.

    .venv/bin/python ui/build.py
"""
import datetime as dt
import glob
import json
import os
import re
import unicodedata
from urllib.parse import unquote

UI = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(UI)
DATA = os.path.join(ROOT, "data")

DROP = {"why_voodoo_original", "play_publisher"}  # not shown anywhere
TAKE_KEYS = {"my take": "take", "bull": "bull", "bear": "bear", "next step": "next"}
STORE_URL = re.compile(r"^https://apps\.apple\.com/(\w\w)/app/([^/]+)/id\d+")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def iso_week(iso_ts):
    y, w, _ = dt.datetime.fromisoformat(iso_ts).isocalendar()
    return f"{y}-W{w:02d}"


def slug(s):
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def store_name(item, src):
    """The US or GB App Store name when data/ proves it, else the name as collected (local).

    Proof: the item's store URL is a US/GB page, and a known name of this app (its own name,
    or its publisher's top app name) gives exactly that URL's slug. Nothing is looked up online.
    """
    m = STORE_URL.match(item.get("url") or "")
    if m and m.group(1) in ("us", "gb"):
        url_slug = unquote(m.group(2))
        for cand in (item["name"], (src.get("publisher_data") or {}).get("top_app_name")):
            if cand and slug(cand) == url_slug:
                return cand, m.group(1).upper()
    return item["name"], None


def _is_site(u):
    return isinstance(u, str) and u.startswith(("http://", "https://")) and not any(
        h in u for h in ("apps.apple.com", "play.google.com", "tryspecter.com", "dealroom.co"))


def studio_site(item, src):
    """The owner's website as data/ records it, else None (never guessed from an email or privacy domain).

    Order: a hand-researched owner source labelled with the owner's own name ("Mobsmile Games https://..."),
    the developer site on the App Store product page, the Google Play listing's developer website,
    then (Play-only owners) the bare URL the owner record cites besides the listing.
    """
    owner = src.get("owner") or {}
    shortname = (item.get("owner") or "").split(" (")[0].strip().lower()
    sources = owner.get("sources") or []
    for s in sources:
        label, _, url = str(s).rpartition(" ")
        if label.strip().lower() == shortname and _is_site(url):
            return url
    ev = (owner.get("evidence") or {}).get("developer_site")
    if _is_site(ev):
        return ev
    pw = (src.get("play") or {}).get("developer_website")
    if _is_site(pw):
        return pw
    if src.get("source") == "googleplay":
        for s in sources:
            if " " not in str(s) and _is_site(s):
                return s
    return None


def play_chart_countries(src):
    """Countries of the Google Play charts the item is in, best rank first (from metrics.play_charts)."""
    best = {}
    for key, v in ((src.get("metrics") or {}).get("play_charts") or {}).items():
        parts = key.split(":")
        if len(parts) >= 2 and len(parts[1]) == 2 and isinstance(v, dict) and v.get("rank") is not None:
            cc = parts[1].upper()
            best[cc] = min(best.get(cc, 10**6), v["rank"])
    return [cc for cc, _ in sorted(best.items(), key=lambda x: x[1])]


# A studio country is shown only when data/ gives exactly one country, with no qualifier
# ("Brazil / USA", "United Kingdom (founder resident in Türkiye)", "... (mentioned on the seller's own pages)" are not sure).
COUNTRY_CODE = {
    "türkiye": "TR", "turkey": "TR", "france": "FR", "usa": "US", "united states": "US", "united kingdom": "GB",
    "uk": "GB", "indonesia": "ID", "vietnam": "VN", "south korea": "KR", "ukraine": "UA", "denmark": "DK",
    "spain": "ES", "brazil": "BR", "germany": "DE", "china": "CN", "singapore": "SG", "japan": "JP",
    "canada": "CA", "israel": "IL", "finland": "FI", "sweden": "SE", "poland": "PL", "india": "IN",
}


def studio_country(src):
    """ISO code of the owner's country, or None when it is unknown, ambiguous or qualified.

    The curated owner country wins; the legal-form country is used only when no curated one exists.
    Both must name one country with nothing else, so a guess is never shown as a fact.
    """
    o = src.get("owner") or {}
    val = o.get("country") or o.get("entity_country")
    return COUNTRY_CODE.get(val.strip().lower()) if isinstance(val, str) else None


def funding_view(src):
    """Funding status as the engine gives it (verified / no_rounds / unknown) and, for a verified round
    without a USD amount, the amount as the source wrote it. Anything else is shown as unknown."""
    f = src.get("funding") or {}
    status = f.get("status") if f.get("status") in ("verified", "no_rounds") else "unknown"
    text = None
    if status == "verified" and not f.get("total_usd"):
        text = next((r.get("amount_text") for r in f.get("rounds") or [] if r.get("amount_text")), None)
    return status, text


def last_run(status):
    """Duration and the LLM cost of the run that wrote status.json, read from its own fields.

    Start = earliest source fetch (fetched_at minus its seconds); end = generated_at.
    Cost = sum of usage.cost_usd of the LLM steps. A run that did not fetch (--no-fetch)
    has old fetch times: its duration is unknown, not computed.
    """
    end = dt.datetime.fromisoformat(status["generated_at"])
    starts, cost = [], 0.0
    for s in status["sources"].values():
        if s.get("fetched_at"):
            starts.append(dt.datetime.fromisoformat(s["fetched_at"]) - dt.timedelta(seconds=s.get("seconds") or 0))
        if isinstance(s.get("usage"), dict) and s["usage"].get("cost_usd") is not None:
            cost += s["usage"]["cost_usd"]
    start = min(starts) if starts else None
    seconds = (end - start).total_seconds() if start and (end - start).total_seconds() < 3 * 3600 else None
    return {"finished_at": status["generated_at"], "seconds": seconds, "llm_cost_usd": round(cost, 4)}


def recall_view(path):
    """Recall figures as data/recall.json gives them (found / on a store, per list and combined), and the
    misses grouped by the reason it records. None when the file is missing."""
    if not os.path.exists(path):
        return None
    r = load(path)
    lists, miss = [], {"age": 0, "not_charting": 0, "no_store": 0, "other": 0}
    for name, l in r.get("lists", {}).items():
        lists.append({"name": name, "found": l.get("found_on_store"), "n": l.get("n_on_store"), "total": l.get("n")})
        for it in l.get("items", []):
            if it.get("found"):
                continue
            why = it.get("why_missed") or ""
            key = ("no_store" if not it.get("on_store") else "age" if "young-only rule" in why
                   else "not_charting" if why.startswith("not in any chart") else "other")
            miss[key] += 1
    found, n = sum(l["found"] or 0 for l in lists), sum(l["n"] or 0 for l in lists)
    return {"generated_at": r.get("generated_at"), "found": found, "n": n,
            "rate": r.get("combined_recall_on_store"), "lists": lists, "missed": miss}


def stability_view(path):
    """Run count, mean overlap, and each section's mean overlap over the consecutive runs where it existed
    on both sides (data/stability.json). None when the file is missing."""
    if not os.path.exists(path):
        return None
    st = load(path)
    per = {}
    for pair in st.get("pairs", []):
        for key, v in pair.get("sections", {}).items():
            if v.get("before") and v.get("after") and v.get("jaccard") is not None:
                per.setdefault(key, []).append(v["jaccard"])
    summ = st.get("summary", {})
    return {"runs": summ.get("runs"), "pairs": summ.get("pairs"), "mean_overlap": summ.get("mean_overlap"),
            "sections": {k: {"mean": round(sum(v) / len(v), 2), "pairs": len(v)} for k, v in per.items()}}


def read_picks(path):
    """`## Weekly` block (my weekly read), then `## Pick` blocks: an `id:` line and
    ### My take / Bull / Bear / Next step. HTML comments are ignored."""
    if not os.path.exists(path):
        return None, []
    with open(path, encoding="utf-8") as f:
        text = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
    w = re.search(r"^##\s+Weekly\s*$\n(.*?)(?=^##\s|\Z)", text, flags=re.M | re.S | re.I)
    weekly = (w.group(1).strip() or None) if w else None
    picks = []
    for block in re.split(r"^##\s+Pick\b.*$", text, flags=re.M)[1:]:
        m = re.search(r"^id:[ \t]*(\S*)[ \t]*$", block, flags=re.M)
        pick = {"id": (m.group(1) if m else "") or None}
        for head, body in re.findall(r"^###\s+(.+?)\s*$\n(.*?)(?=^###\s|\Z)", block, flags=re.M | re.S):
            key = TAKE_KEYS.get(head.strip().lower())
            if key:
                pick[key] = body.strip() or None
        picks.append(pick)
    return weekly, picks


def main():
    sections = load(os.path.join(DATA, "sections.json"))
    status = load(os.path.join(DATA, "status.json"))
    items = {it["id"]: it for it in load(os.path.join(DATA, "items.json"))["items"]}
    trends = sorted(glob.glob(os.path.join(DATA, "digest", "trend-*.json")))
    trend = load(trends[-1]) if trends else None

    out = {}
    for key, sec in sections["sections"].items():
        rows = []
        for it in sec["items"]:
            row = {k: v for k, v in it.items() if k not in DROP}
            if row.get("auto_review"):
                row["auto_review"] = {k: row["auto_review"].get(k) for k in ("verdict", "justification", "model")}
            src = items.get(it["id"], {})
            row["store_name"], row["store_name_from"] = store_name(it, src)
            row["icon_url"] = src.get("icon_url") or None
            row["tagline"] = src.get("tagline") or None
            row["tagline_is_ai"] = bool(src.get("tagline_is_ai"))
            row["studio_site"] = studio_site(it, src)
            row["play_chart_countries"] = play_chart_countries(src)
            row["funding_status"], row["raised_text"] = funding_view(src)
            row["studio_country"] = studio_country(src)
            rows.append(row)
        out[key] = {"max": sec.get("max"), "min_score": sec.get("min_score"), "items": rows}

    week = iso_week(sections["generated_at"])
    weekly, picks = read_picks(os.path.join(UI, "picks", f"{week}.md"))
    known = {r["id"] for s in out.values() for r in s["items"]}
    for p in picks:
        if p["id"] and p["id"] not in known:
            print(f"warning: pick {p['id']} is not in any section today; it will be shown as missing")

    sources = [
        {"name": n, "ok": bool(s.get("ok")), "count": s.get("count"),
         "partial_errors": len(s.get("partial_errors") or [])}
        for n, s in status["sources"].items() if "fetched_at" in s
    ]

    run_at = dt.datetime.fromisoformat(sections["generated_at"])
    view = {
        "generated_at": sections["generated_at"],
        "week": week,
        "sections": out,
        "weekly": weekly,
        "picks": picks,
        "sources": sources,
        "run": last_run(status),
        "recall": recall_view(os.path.join(DATA, "recall.json")),
        "stability": stability_view(os.path.join(DATA, "stability.json")),
        # The AI weekly read is shown only when it was written from the current run (trend.py runs after run.py).
        "trend": trend and {
            "week": trend["week"], "generated_at": trend["generated_at"], "model": trend.get("model"),
            "text": trend["text"], "status": trend.get("status"),
            "caveats": trend.get("facts", {}).get("caveats", []),
            "current": dt.datetime.fromisoformat(trend["generated_at"]) >= run_at,
        },
    }
    with open(os.path.join(UI, "app", "data.js"), "w", encoding="utf-8") as f:
        f.write("window.RADAR = " + json.dumps(view, ensure_ascii=False) + ";\n")
    n = sum(len(s["items"]) for s in out.values())
    chosen = sum(1 for p in picks if p.get("id"))
    renamed = [(r["name"], r["store_name"]) for s in out.values() for r in s["items"] if r["store_name"] != r["name"]]
    print(f"wrote ui/app/data.js: {n} entries, week {week}, {chosen}/3 picks chosen, "
          f"weekly read {'written' if weekly else 'not written'}, AI read {'current' if view['trend'] and view['trend']['current'] else 'not current'}")
    for a, b in renamed:
        print(f"  US/GB store name: {a} -> {b}")


if __name__ == "__main__":
    main()
