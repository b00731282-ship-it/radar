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
from sections import build, owner_identified  # noqa: E402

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
cfg = load_config("scoring.yaml")
secs = build(items, cfg)
ORDER = ("publishing", "ma", "social", "studios_to_watch", "relationships")
top = [i for k in ORDER for i in secs[k]]
SEC = {i["id"]: k for k in ORDER for i in secs[k]}


def rkey(i):
    return str(i["_extra"].get("app_id") or i["id"])


rv_path = ROOT / "review" / "analyst_review.yaml"
rv = yaml.safe_load(rv_path.read_text()) if rv_path.exists() else {}
reviews = {str(k): v for k, v in (rv.get("items") or {}).items()}
n_t = sum(len(secs[k]) for k in ORDER[:3])
out = [f"# Voodoo Radar — {n_t} targets this week, in 3 sections, + {len(secs['studios_to_watch'])} studios to watch "
       f"and {len(secs['relationships'])} relationships to build",
       "",
       "Each section has its own logic (config/scoring.yaml → sections); an item is in one section only and no "
       "section is padded: it shows only the candidates above its threshold. "
       f"Data from the run of {data['generated_at']}. Scores are computed in code; every sentence marked "
       f"*(AI summary)* was written by the LLM from the item's measured data only.",
       ""]
if rv:
    out += [f"## Analyst review of the previous top 10 ({rv.get('reviewed_at')}, {rv.get('reviewer')})", "",
            rv.get("summary", "").strip(), "", "**Look at first (as of the review):**", ""]
    out += [f"{n}. {p}" for n, p in enumerate(rv.get("priorities", []), 1)]
    by_key = {rkey(i): i for i in items}
    top_ids = {rkey(i) for i in top}
    gone = [(by_key.get(a), r) for a, r in reviews.items() if a not in top_ids]
    if gone:
        out += ["", "**Reviewed items not in any section this week, and why:**", "",
                "| Item | Analyst verdict | Now |", "|---|---|---|"]
        for i, r in gone:
            now = ((i.get("section") or {}).get("reason") or "below its section's threshold") if i else "no longer in the charts"
            out.append(f"| {esc(i['name'] if i else '?')} | {r['verdict']} | {esc(now)} |")
    out += ["", "---", ""]
k = 0
for key in ORDER:
    sec = cfg["sections"][key]
    rows = secs[key]
    rule = {"publishing": f"small studios (indie/small, < ${sec.get('max_funding_usd', 0)/1e6:.0f}M raised or none), solo "
                          f"developers and self-publishing makers; games < {sec.get('max_age_days')} days; ranked on "
                          f"recent velocity and chart climb; score ≥ {sec.get('min_score')}",
            "ma": f"identified company with a real hit (top-grossing chart or > 100,000 ratings on one game); Voodoo Fit "
                  f"score ≥ {sec.get('min_score')}; ticket shown",
            "social": f"social / dating apps < {sec.get('max_age_days')} days old, identified owner; ranked on velocity "
                      f"and BeReal/Wizz fit; score ≥ {sec.get('min_score')}",
            "studios_to_watch": "Publishing candidates (same score and bar) whose game the LLM judges NOT global-ready "
                                "(local language, culture or theme): real local execution, a studio to follow",
            "relationships": "studios with a real hit but a round > $50M, or led by a strategic, in the last 12 months: "
                             "not acquirable now, worth a relationship"}[key]
    out += [f"## {sec['title']} — {len(rows)}", "", f"*{rule}. Max {sec['max']}.*", ""]
    if not rows:
        out += ["No candidate passes this week.", ""]
        continue
    out += ["| # | Item | Owner | Score | Ticket | Analyst verdict |", "|---|---|---|---|---|---|"]
    for i in rows:
        k += 1
        i["_k"] = k
        r = reviews.get(rkey(i), {})
        f = i.get("funding") or {}
        out.append(f"| {k} | [{esc(i['name'])}](#{k}) | {esc(owner_identified(i))} | {i['section']['score']} | "
                   f"{f.get('ticket', 'unknown')} | **{r.get('verdict', 'not reviewed yet')}** {esc(r.get('justification', ''))} |")
    out.append("")

for i in top:
    k = i["_k"]
    sc, pd, f = i["score"], i.get("publisher_data") or {}, i.get("funding") or {}
    v, rt, m = i.get("velocity") or {}, i.get("rating") or {}, i["metrics"]
    out += ["", "---", "", f'<a id="{k}"></a>', f"## {k}. {i['name']}", ""]
    out.append(f"- **Publisher:** {i.get('publisher') or '—'}"
               + (f" — {pd['apps_count']} apps, {pd['ratings_total']:,} ratings (US+GB+FR), scale **{pd['scale']}**"
                  if pd else ""))
    se = i["section"]
    out.append(f"- **Section:** {cfg['sections'][SEC[i['id']]]['title']} · **section score:** {se['score']}"
               + (f" · **why not M&A:** {se['why']}" if SEC[i["id"]] == "relationships" else ""))
    for name, part in (se.get("parts") or {}).items():
        if part and part.get("value") is not None:
            out.append(f"  - {name.replace('_', ' ')}: {part['value']} — {part['why']}")
    out.append(f"- **Owner:** {owner_identified(i)}" + (f" — basis: {i['owner']['company_basis']}"
                                                         if (i.get("owner") or {}).get("company_basis") else ""))
    gr = (i.get("llm") or {}).get("global_ready")
    if gr:
        out.append(f"- **Global-ready** *(AI judgement)*: **{gr['level']}** — {gr['why']}")
    pl = i.get("play") or {}
    if pl.get("status") == "matched":
        out.append(f"- **Google Play:** {pl['installs']} installs — [{esc(pl['title'])}]({pl['url']}) by {pl['developer']} "
                   f"(matched: {pl['basis']})")
    elif pl:
        out.append(f"- **Google Play:** no matched listing ({pl.get('status')}" + (f": {esc(pl.get('title'))} by "
                   f"{pl.get('developer')}, not used" if pl.get("title") else "") + ")")
    if i.get("why_unverified_numbers"):
        out.append(f"- ⚠ The AI summary cites ratings not in its input: {', '.join(i['why_unverified_numbers'])}")
    out.append(f"- **Lever:** {i['voodoo_lever']} · **Ticket:** {f.get('ticket', 'unknown')} · "
               f"**Voodoo Fit score:** {sc['total']} (coverage {sc['coverage']})")
    out.append(f"- **Category:** {i['category']} · **Feed:** {i['feed']} · **Tags:** {', '.join(i.get('tags') or []) or '—'}")
    if v:
        out.append(f"- **Age:** {v['days_since_release']} days (released {v['release_date']}) · **Velocity:** "
                   f"{v['ratings_per_day']:,} ratings/day since release (US+GB+FR)")
        for cc, lv in (v.get("local") or {}).items():
            out.append(f"  - local ({cc.upper()}, Publishing only): {lv['ratings']:,} ratings, {lv['ratings_per_day']:,}/day "
                       f"since release — [App Store {cc.upper()}]({lv['source_url']})")
    if rt:
        out.append(f"- **Weighted rating:** {rt.get('weighted')} over {rt.get('ratings_count') or 0:,} ratings (US+GB+FR)")
    if m.get("discovered_in"):
        out.append(f"- **Discovered in:** {', '.join(m['discovered_in'])}")
    g = m.get("top_grossing")
    gp = [a for a in pd.get("grossing_apps") or [] if str(a["app_id"]) != str(i["_extra"].get("app_id"))]
    out.append("- **Top-grossing (Games, US/GB/FR/KR/TR/VN):** "
               + (f"#{g['best_rank']} {g['country']} (all: {', '.join(f'{c} #{r}' for c, r in g['ranks'].items())})"
                  if g else "not in a top-grossing chart")
               + (" · publisher's other apps: " + ", ".join(f"{a['name']} #{a['best_rank']} {a['country']}" for a in gp[:3])
                  if gp else ""))
    o = i.get("owner")
    if o:
        out += ["", "**Owner**", ""]
        if o["status"] == "resolved":
            out.append(f"- **{o['owner']}** ({o['type']}, {o.get('country')}): {o.get('note') or ''}")
            out += [f"- Source: {md_source(x)}" for x in o.get("sources", [])]
        else:
            out.append(f"- **unresolved** — {o.get('note')}")
        if o.get("entity_country"):
            out.append(f"- Entity country: {o['entity_country']}")
        ev = o.get("evidence") or {}
        if ev:
            links = [f"[{lbl}]({ev[k]})" for k, lbl in (("developer_site", "developer site"), ("privacy_policy", "privacy policy")) if ev.get(k)]
            out.append(f"- Evidence (collected {ev['fetched_at'][:10]}): {' · '.join(links) or 'no links on the App Store page'}"
                       + (f" · contact domains: {', '.join(sorted({e.split('@', 1)[-1] for e in ev['emails'][:5]}))}"
                          if ev.get("emails") else ""))   # domains only: no personal address in a public file
        for d in o.get("foreign_contact_domains") or []:
            out.append(f"- ⚠ Contact on another company's domain: **{d}**")
    if i.get("strategic_round"):
        sr = i["strategic_round"]
        out.append(f"- ⚠ Recently funded by strategic: {', '.join(sr['investors'])} ({sr['date']})")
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
        tot = f"${f['total_usd'] / 1e6:.2f}M raised" if f.get("total_usd") is not None else "amount not in USD"
        out.append(f"{tot}" + (f" — key investors: {', '.join(f['key_investors'])}" if f.get("key_investors") else ""))
        for r in f.get("rounds", []):
            kind = r["type"] if r.get("type") and r.get("type") != "None" else r.get("label", "round")
            lead = ("backed by " if r.get("lead_disputed") else "led by ") + ", ".join(r["lead"]) if r.get("lead") else ""
            amt = (f"${r['amount_usd'] / 1e6:g}M" if r.get("amount_usd") is not None
                   else f"{r.get('amount_text') or 'amount undisclosed'}")
            src = f" ([source]({r['source_url']}), {r.get('date_basis')})" if r.get("source_url") else ""
            out.append(f"- {r['date']}: {kind}, {amt}{', ' + lead if lead else ''}{src}")
        out.append("")
        out += [f"- Source: {md_source(s)}" for s in f.get("sources", [])]
    elif f.get("status") == "no_rounds":
        out.append(f"Funding: no round found (company found). {f.get('note', '')} {f.get('source', '')}")
    elif f.get("searched", True):
        out.append(f"Funding: unknown — nothing found. {f.get('note', '')}")
    else:
        out.append(f"Funding: unknown — not searched. {f.get('note', '')}")
    r = reviews.get(rkey(i))
    if r:
        out += ["", "### Analyst review", ""]
        for key, label in (("studio", "Studio"), ("country", "Country"), ("size", "Real size"),
                           ("other_games", "Other games"), ("funding", "Funding"), ("publisher", "Publisher / group")):
            if r.get(key):
                out.append(f"- **{label}:** {r[key]}")
        out += ["", f"**Lever ({i['voodoo_lever']}) — credible?** {r['lever_judgement']}", ""]
        out.append("**\"Why it matters\" wording (sentence as reviewed; it may have been regenerated since):** " + (r.get("wording_issues") or "no unsourced superlative or generic phrase."))
        if r.get("rewrite"):
            out += ["", f"> Proposed rewrite: *{r['rewrite']}*"]
        out += ["", f"**Analyst verdict: {r['verdict']}** — {r['justification']}", "", "Sources:", ""]
        out += [f"- {md_source(s)}" for s in r.get("sources", [])]
    out += ["", "**Your verdict :** ☐ OK  ☐ KO  ☐ à reformuler", "", "Commentaire : ", ""]

(ROOT / "review" / "top10.md").write_text("\n".join(out) + "\n")
print(f"review/top10.md: {len(top)} items")
