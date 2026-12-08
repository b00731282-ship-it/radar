"""Automatic analyst review of the section entrants (8 Dec 2026), with claude-opus-5-5.

Every item a section selects gets a verdict, from its own data only (no web, no outside facts):
  OK            placement and "why" are consistent with the data and the section rules;
  à reformuler  the placement holds but the "why" is wrong or misleading (a rewrite is proposed, from the data);
  KO            the item does not belong in this section per the data and the rules → sections.build takes it out,
                with the justification as the reason, and the next item enters (reviewed in turn, up to 3 rounds).
A hand-made review (review/analyst_review.yaml, web-sourced) takes precedence: those items are not auto-reviewed.
Cached per item on a stable input (classification key, section, why, tags, review flags): re-reviewed only when one of
those changes, or after REVIEW_DAYS.
"""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from typing import List, Literal, Optional

from pydantic import BaseModel

from common import DATA, now_iso, parse_iso

MODEL = "claude-opus-5-5"
REVIEW_VERSION = "r1"
REVIEW_DAYS = 7
CACHE_PATH = DATA / "cache" / "auto_review.json"


class Review(BaseModel):
    id: str
    verdict: Literal["OK", "KO", "à reformuler"]
    justification: str
    issues: List[str]
    rewrite: Optional[str] = None


class ReviewBatch(BaseModel):
    results: List[Review]


SYSTEM = """You are a senior analyst on Voodoo's Growth & M&A team. Voodoo publishes hybrid-casual games (Publishing: \
it signs a young game from a small studio WITHOUT a real hit and scales it), buys proven studios and apps (M&A), and \
runs social apps (BeReal, Wizz). A radar placed each item below in a section; your job is to review that placement \
before it goes to the team.

Section rules (applied by code, from measured data):
- publishing: a young game (released < 180 days) from an indie/small studio or a solo developer, no real hit, < $5M \
raised, global-ready (universal mechanic, re-skinnable theme, no local-language dependency), traction not bought \
(no "paid traction"), no cash-out complaints, not already scaled (< 10M Google Play installs), not an experienced \
self-publisher with a 10M+ hit.
- studios_to_watch: a game with real local execution that is NOT global-ready, or an experienced self-publisher \
too small for M&A.
- ma: a game studio (a company, not a person) with a real hit (≥ 100,000 US+GB+FR ratings on one game or an app in a \
top-grossing chart) and ≤ 15 apps; or an experienced self-publisher. Not owned by a known group.
- social: a young (< 3 years) social or dating mobile app from a small owner.
- relationships: an M&A-type studio blocked by a strategic investor or group ownership.

For EACH item return:
- id: copy it.
- verdict: "OK" when the placement and the "why" are consistent with the data and the rules; "à reformuler" when the \
placement holds but the "why" states something wrong, misleading or contradicted by the data (e.g. calls the studio \
"indie, no hit" while the section reason says it has a 10M+ hit); "KO" ONLY when the data shows the item does not \
belong in this section under the rules (e.g. not a game in a game section, a known group or giant behind it, \
cash-out / scam signals, traction bought, already scaled, a web-only product in Social, contradictory owner data). \
Thin data alone is not a KO.
- justification: ONE sentence (max 40 words) naming the deciding fields.
- issues: short list of concrete problems (empty if none).
- rewrite: for "à reformuler" only, a corrected one-sentence why (max 30 words), using ONLY numbers and names present \
in the input; null otherwise.

Hard rules: use only the input. Never add facts, numbers, funding or names that are not in it. Never contradict a \
measured field with an opinion."""


def review_input(it: dict) -> dict:
    from enrich import _llm_input
    llm = it.get("llm") or {}
    s = it.get("section") or {}
    st = it.get("studio") or {}
    rs = st.get("reviews") or {}
    o = it.get("owner") or {}
    return {
        "id": it["id"], "section": s.get("section"),
        "section_reason": s.get("why"), "section_score": s.get("score"),
        "section_parts": {k: (p or {}).get("why") for k, p in (s.get("parts") or {}).items()},
        "item_data": llm.get("input_sent") or _llm_input(it),
        "llm_judgement": {"category": llm.get("category"), "lever": it.get("voodoo_lever"),
                          "why": llm.get("why_voodoo"), "global_ready": llm.get("global_ready")},
        "owner": {"name": o.get("owner"), "type": o.get("type"), "status": o.get("status"),
                  "basis": o.get("basis"), "country": o.get("country") or o.get("entity_country")},
        "google_play": {k: (it.get("play") or {}).get(k) for k in ("status", "installs", "real_installs", "developer")}
        if it.get("play") else None,
        "review_signals": {k: rs.get(k) for k in ("reviews", "ad_discovery", "cash_out", "paid_traction",
                                                     "cash_out_complaints")} if rs else None,
        "play_catalogue": (st.get("catalogue") or {}).get("best_other_app") and {
            "apps": st["catalogue"].get("apps"), "first_release": st["catalogue"].get("first_release"),
            "best_other_app": st["catalogue"].get("best_other_app")},
        "tags": it.get("tags") or [],
        "funding": {k: (it.get("funding") or {}).get(k) for k in ("status", "total_usd", "ticket")},
        "rank_trend": it.get("rank_trend"),
    }


def _stable_key(it: dict) -> str:
    from enrich import _class_key, _llm_input
    llm, s = it.get("llm") or {}, it.get("section") or {}
    rs = ((it.get("studio") or {}).get("reviews") or {})
    raw = json.dumps({"c": _class_key(_llm_input(it)), "s": s.get("section"), "r": s.get("why"),
                      "w": llm.get("why_voodoo"), "g": llm.get("global_ready"), "t": sorted(it.get("tags") or []),
                      "f": [rs.get("paid_traction"), rs.get("cash_out_complaints")],
                      "o": (it.get("owner") or {}).get("owner")}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256((raw + REVIEW_VERSION).encode()).hexdigest()[:16]


def review(items: List[dict], *, offline: bool = False) -> dict:
    """Sets it["auto_review"] on each item (cached or new). Returns stats with usage."""
    from enrich import _add_usage, _usage
    cache = json.loads(CACHE_PATH.read_text()) if CACHE_PATH.exists() else {}
    stats = {"cached": 0, "called": 0, "failed": 0, "ko": 0, "reformulate": 0, "ok": 0}
    todo = []
    for it in items:
        k = _stable_key(it)
        e = cache.get(it["id"])
        if e and e["key"] == k and (parse_iso(now_iso()) - parse_iso(e["data"]["reviewed_at"])).days < REVIEW_DAYS:
            it["auto_review"] = e["data"]
            stats["cached"] += 1
        else:
            todo.append((it, k))
    if todo and not offline:
        import anthropic
        client = anthropic.Anthropic()
        batches = [todo[i:i + 8] for i in range(0, len(todo), 8)]
        print(f"  auto review: {stats['cached']} cached, {len(todo)} to review in {len(batches)} batches ({MODEL})",
              flush=True)

        def call(b):
            resp = client.beta.messages.parse(
                model=MODEL, max_tokens=8000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": "medium"}, system=SYSTEM, output_format=ReviewBatch,
                messages=[{"role": "user", "content": json.dumps([review_input(i) for i, _ in b], ensure_ascii=False)}])
            if resp.stop_reason in ("refusal", "max_tokens"):
                raise RuntimeError(f"stop_reason {resp.stop_reason}")
            return b, resp.parsed_output.results, _usage(resp)

        with ThreadPoolExecutor(max_workers=4) as pool:
            for n, fut in enumerate([pool.submit(call, b) for b in batches], start=1):
                try:
                    b, results, u = fut.result()
                except Exception as exc:
                    stats["failed"] += len(batches[n - 1])
                    print(f"  ✗ auto review batch {n}/{len(batches)} failed: {str(exc)[:160]}", flush=True)
                    continue
                _add_usage(stats.setdefault("usage", {}), u)
                by = {r.id: r for r in results}
                for it, k in b:
                    r = by.get(it["id"])
                    if not r:
                        stats["failed"] += 1
                        continue
                    d = {**r.model_dump(), "model": MODEL, "reviewed_at": now_iso(),
                         "section_reviewed": (it.get("section") or {}).get("section")}
                    d.pop("id")
                    it["auto_review"] = d
                    cache[it["id"]] = {"key": k, "data": d}
                    stats["called"] += 1
                print(f"  auto review [{MODEL}] batch {n}/{len(batches)} · cumulative "
                      f"${(stats.get('usage') or {}).get('cost_usd', 0):.3f}", flush=True)
        CACHE_PATH.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
    for it in items:
        v = (it.get("auto_review") or {}).get("verdict")
        if v:
            stats[{"KO": "ko", "à reformuler": "reformulate", "OK": "ok"}[v]] += 1
    return stats
