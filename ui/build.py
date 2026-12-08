"""Build ui/app/data.js from the pipeline output and my picks.

Read-only on data/: sections.json, items.json (icons, taglines), status.json,
digest/trend-<latest week>.json. Reads ui/picks/<week>.md (my picks and takes).
Writes ui/app/data.js only. Nothing is scored or rewritten here: the UI selects
fields and formats them; English display labels live in ui/app/app.js.

    .venv/bin/python ui/build.py
"""
import datetime as dt
import glob
import json
import os
import re

UI = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(UI)
DATA = os.path.join(ROOT, "data")

DROP = {"why_voodoo_original", "play_publisher"}  # not shown anywhere
TAKE_KEYS = {"my take": "take", "bull": "bull", "bear": "bear", "next step": "next"}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def iso_week(iso_ts):
    y, w, _ = dt.datetime.fromisoformat(iso_ts).isocalendar()
    return f"{y}-W{w:02d}"


def parse_picks(path):
    """## Pick blocks: an `id:` line, then ### My take / Bull / Bear / Next step."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        text = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
    picks = []
    for block in re.split(r"^##\s+Pick\b.*$", text, flags=re.M)[1:]:
        m = re.search(r"^id:[ \t]*(\S*)[ \t]*$", block, flags=re.M)
        pick = {"id": (m.group(1) if m else "") or None}
        for head, body in re.findall(r"^###\s+(.+?)\s*$\n(.*?)(?=^###\s|\Z)", block, flags=re.M | re.S):
            key = TAKE_KEYS.get(head.strip().lower())
            if key:
                pick[key] = body.strip() or None
        picks.append(pick)
    return picks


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
            row["icon_url"] = src.get("icon_url") or None
            row["tagline"] = src.get("tagline") or None
            row["tagline_is_ai"] = bool(src.get("tagline_is_ai"))
            rows.append(row)
        out[key] = {"max": sec.get("max"), "min_score": sec.get("min_score"), "items": rows}

    week = iso_week(sections["generated_at"])
    picks = parse_picks(os.path.join(UI, "picks", f"{week}.md"))
    known = {r["id"] for s in out.values() for r in s["items"]}
    for p in picks:
        if p["id"] and p["id"] not in known:
            print(f"warning: pick {p['id']} is not in any section today; it will be shown as missing")

    sources = [
        {"name": n, "ok": bool(s.get("ok")), "count": s.get("count"),
         "partial_errors": len(s.get("partial_errors") or [])}
        for n, s in status["sources"].items() if "fetched_at" in s
    ]

    view = {
        "generated_at": sections["generated_at"],
        "week": week,
        "sections": out,
        "picks": picks,
        "sources": sources,
        "trend": trend and {
            "week": trend["week"], "generated_at": trend["generated_at"], "model": trend.get("model"),
            "text": trend["text"], "status": trend.get("status"),
            "caveats": trend.get("facts", {}).get("caveats", []),
        },
    }
    with open(os.path.join(UI, "app", "data.js"), "w", encoding="utf-8") as f:
        f.write("window.RADAR = " + json.dumps(view, ensure_ascii=False) + ";\n")
    n = sum(len(s["items"]) for s in out.values())
    written = sum(1 for p in picks if p.get("take"))
    print(f"wrote ui/app/data.js: {n} entries, week {week}, {written}/{len(picks)} takes written")


if __name__ == "__main__":
    main()
