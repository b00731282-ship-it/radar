"""Human review sheet of the current top 10 → review/top10.md

    .venv/bin/python review/make_top10.py
"""
import json
import re

import yaml
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
from common import DATA, load_config  # noqa: E402
from score import select_top  # noqa: E402

SUBS = [("momentum", "Momentum"), ("category_fit", "Category fit"), ("monetization_headroom", "Monetization headroom"),
        ("growth_leverage", "Growth leverage"), ("acquirability", "Acquirability")]


def md_source(src: str) -> str:
    """'Specter https://…' → [Specter](https://…); plain text stays as is."""
    m = re.search(r"https?://\S+", src)
    if not m:
        return src
    label = src[:m.start()].strip() or m.group(0)
    rest = src[m.end():].strip()
    return f"[{label}]({m.group(0)})" + (f" {rest}" if rest else "")


def esc(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ")


data = json.loads((DATA / "items.json").read_text())
items, fcfg = data["items"], load_config("funding.yaml")
weights = load_config("scoring.yaml")["weights"]
top = select_top(items, 10)
rv_path = ROOT / "review" / "analyst_review.yaml"
rv = yaml.safe_load(rv_path.read_text()) if rv_path.exists() else {}
reviews = {str(k): v for k, v in (rv.get("items") or {}).items()}
out = [f"# Voodoo Radar — top 10 review",
       "",
       f"Data from the run of {data['generated_at']}. Scores are computed in code; every sentence marked "
       f"*(AI summary)* was written by the LLM from the item's measured data only.",
       ""]
if rv:
    out += [f"## Analyst review ({rv.get('reviewed_at')}, {rv.get('reviewer')})", "", rv.get("summary", "").strip(), "",
            "**Look at first:**", ""]
    out += [f"{n}. {p}" for n, p in enumerate(rv.get("priorities", []), 1)]
    out += ["", "| # | Item | Proposed lever | Analyst verdict | One-line reason |", "|---|---|---|---|---|"]
    for k, i in enumerate(top, 1):
        r = reviews.get(str(i["_extra"].get("app_id")), {})
        out.append(f"| {k} | {esc(i['name'])} | {i['voodoo_lever']} | **{r.get('verdict', '—')}** | {esc(r.get('justification', ''))} |")
    out += ["", "---", ""]
out += [
       "| # | Item | Publisher | Lever | Ticket | Score |",
       "|---|---|---|---|---|---|"]
for k, i in enumerate(top, 1):
    f = i.get("funding") or {}
    out.append(f"| {k} | [{esc(i['name'])}](#{k}) | {esc(i.get('publisher') or '—')} | {i['voodoo_lever']} | "
               f"{f.get('ticket', 'unknown')} | {i['score']['total']} |")

for k, i in enumerate(top, 1):
    sc, pd, f = i["score"], i.get("publisher_data") or {}, i.get("funding") or {}
    v, rt, m = i.get("velocity") or {}, i.get("rating") or {}, i["metrics"]
    out += ["", "---", "", f'<a id="{k}"></a>', f"## {k}. {i['name']}", ""]
    out.append(f"- **Publisher:** {i.get('publisher') or '—'}"
               + (f" — {pd['apps_count']} apps, {pd['ratings_total']:,} ratings (US+GB+FR), scale **{pd['scale']}**"
                  if pd else ""))
    out.append(f"- **Lever:** {i['voodoo_lever']} · **Ticket:** {f.get('ticket', 'unknown')} · "
               f"**Score:** {sc['total']} (coverage {sc['coverage']})")
    out.append(f"- **Category:** {i['category']} · **Feed:** {i['feed']} · **Tags:** {', '.join(i.get('tags') or []) or '—'}")
    if v:
        out.append(f"- **Age:** {v['days_since_release']} days (released {v['release_date']}) · **Velocity:** "
                   f"{v['ratings_per_day']:,} ratings/day since release (US+GB+FR)")
    if rt:
        out.append(f"- **Weighted rating:** {rt.get('weighted')} over {rt.get('ratings_count') or 0:,} ratings (US+GB+FR)")
    if m.get("discovered_in"):
        out.append(f"- **Discovered in:** {', '.join(m['discovered_in'])}")
    out += ["", f"**Why it matters** *(AI summary)*: {i['why_voodoo']}", "",
            "| Sub-score | Weight | Value | Basis | Justification |", "|---|---|---|---|---|"]
    for key, label in SUBS:
        s = sc[key]
        out.append(f"| {label} | {weights[key]:.2f} | {s['value'] if s['value'] is not None else 'n/a'} | {s['basis']} | {esc(s['why'])} |")
    if pd.get("lever_rule"):
        out += ["", f"**Lever rule (code, measured data):** {pd['lever_rule']['why']}"]
    out += ["", "**Links**", ""]
    aid = i["_extra"].get("app_id")
    if aid:
        out.append(" · ".join(f"[App Store {cc.upper()}](https://apps.apple.com/{cc}/app/id{aid})" for cc in ("us", "gb", "fr")))
        if pd.get("source_url"):
            out.append(f"\n[Publisher page]({pd['source_url']})")
    else:
        out.append(" · ".join(f"[{src}]({url})" for src, url in i["source_urls"].items()))
    out += ["", "**Funding**", ""]
    if f.get("status") == "verified":
        out.append(f"${f['total_usd'] / 1e6:.2f}M raised — key investors: {', '.join(f['key_investors'])}")
        for r in f.get("rounds", []):
            kind = r["type"] if r.get("type") and r.get("type") != "None" else r.get("label", "round")
            lead = ("backed by " if r.get("lead_disputed") else "led by ") + ", ".join(r["lead"]) if r.get("lead") else ""
            out.append(f"- {r['date']}: {kind}, ${r['amount_usd'] / 1e6:g}M{', ' + lead if lead else ''}")
        out.append("")
        out += [f"- Source: {md_source(s)}" for s in f.get("sources", [])]
    elif f.get("status") == "searched_none":
        out.append(f"Funding: unknown — searched, nothing found. {f.get('note', '')}")
    else:
        out.append("Funding: unknown — not checked yet.")
    r = reviews.get(str(aid))
    if r:
        out += ["", "### Analyst review", ""]
        for key, label in (("studio", "Studio"), ("country", "Country"), ("size", "Real size"),
                           ("other_games", "Other games"), ("funding", "Funding"), ("publisher", "Publisher / group")):
            if r.get(key):
                out.append(f"- **{label}:** {r[key]}")
        out += ["", f"**Lever ({i['voodoo_lever']}) — credible?** {r['lever_judgement']}", ""]
        out.append("**\"Why it matters\" wording:** " + (r.get("wording_issues") or "no unsourced superlative or generic phrase."))
        if r.get("rewrite"):
            out += ["", f"> Proposed rewrite: *{r['rewrite']}*"]
        out += ["", f"**Analyst verdict: {r['verdict']}** — {r['justification']}", "", "Sources:", ""]
        out += [f"- {md_source(s)}" for s in r.get("sources", [])]
    out += ["", "**Your verdict :** ☐ OK  ☐ KO  ☐ à reformuler", "", "Commentaire : ", ""]

(ROOT / "review" / "top10.md").write_text("\n".join(out) + "\n")
print(f"review/top10.md: {len(top)} items")
