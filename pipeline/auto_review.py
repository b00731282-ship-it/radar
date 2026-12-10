"""Automatic analyst review of the section entrants (8 Dec 2026), by the LLM (model: MODEL below).

Every item a section selects gets a verdict, from its own data only (no web, no outside facts):
  OK            placement and "why" are consistent with the data and the section rules;
  rewrite       the placement holds but the "why" is wrong or misleading (a rewrite is proposed, from the data);
  KO            the item does not belong in this section per the data and the rules → sections.build takes it out,
                with the justification as the reason, and the next item enters (reviewed in turn, up to 3 rounds).
A hand-made review (review/analyst_review.yaml, web-sourced) takes precedence for placement (its KO / move wins; an auto
KO is ignored on those items), but their "why" is auto-reviewed too (8 Dec 2026: Coin Bounce!'s why still said
Publishing after the track-record rule moved it to M&A).
"rewrite" (8 Dec 2026): the rewrite is reviewed again by the same model, as the "why" of the item; up to
MAX_REWRITE_ROUNDS. The first rewrite judged OK becomes `why_final`, which replaces the displayed why (score.score_all);
the original stays in llm.why_voodoo and it["why_voodoo_original"]. A rewrite never judged OK is not displayed.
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
REVIEW_VERSION = "r6"   # v1.3: candidate wording, English verdict "rewrite", section names (never "ma")
MAX_REWRITE_ROUNDS = 2
REVIEW_DAYS = 7
CACHE_PATH = DATA / "cache" / "auto_review.json"


class Review(BaseModel):
    id: str
    verdict: Literal["OK", "KO", "rewrite"]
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
- Publishing: a young game (released < 180 days) from an indie/small studio or a solo developer, no real hit, < $5M \
raised, global-ready (universal mechanic, re-skinnable theme, no local-language dependency), traction not bought \
(no "paid traction"), no cash-out complaints, not already scaled (< 10M Google Play installs), not an experienced \
self-publisher with a 10M+ hit.
- Studios to watch: a game with real local execution that is NOT global-ready, or an experienced self-publisher \
too small for M&A.
- M&A: a game studio (a company, not a person) with a real hit (≥ 100,000 US+GB+FR ratings on one game or an app in a \
top-grossing chart) and ≤ 15 apps; or an experienced self-publisher. Not owned by a known group.
- Social: a young (< 3 years) social or dating mobile app from a small owner.
- Relationships: an M&A-type studio (real hit) that M&A realism blocks for now: a round > $50M from ANY investor (VC included) in the last 12 months, or a round LED by a strategic investor in the last 12 months. The section_reason names the blocking round. An older or minority strategic shareholder ("strategic shareholder: X" tag) does not block M&A; an owner of type "label" is the studio behind the account, not a blocking group.

Google Play-only games (source "googleplay", v1.1): there is no App Store data by design; installs, ratings (worldwide: Google Play has no per-country count) and the developer's size come from Google Play (traction_measured, play data). Missing App Store fields are not a reason for KO.

The why must argue for the section the item is in NOW (field "section"), naming that section's logic: a why that pitches another section (e.g. "Publishing candidate: …" for an item in Studios to watch, M&A or Relationships; "M&A" for an item in Relationships) is "rewrite", even if every number in it is right.
Wording (v1.3): the why states facts, never what Voodoo would, could, should or will do (no "Voodoo would sign it", \
"Voodoo could scale it", "a studio Voodoo could buy"). It starts with the current section as a candidate label: \
"Publishing candidate:", "Studios to watch candidate:", "M&A candidate:", "Social candidate:", \
"Relationships candidate:". A why that breaks either rule is "rewrite", \
and the rewrite follows both rules.
When "placement_decided_by_analyst" is true, a human analyst placed the item from sourced web research (the section_reason carries it, e.g. a hit on a sister App Store account, so publisher_measured can differ without being contradictory): never return KO for it; judge only the why ("OK" or "rewrite" with a rewrite).

For EACH item return:
- id: copy it.
- verdict: "OK" when the placement and the "why" are consistent with the data and the rules; "rewrite" when the \
placement holds but the "why" states something wrong, misleading or contradicted by the data (e.g. calls the studio \
"indie, no hit" while the section reason says it has a 10M+ hit); "KO" ONLY when the data shows the item does not \
belong in this section under the rules (e.g. not a game in a game section, a known group or giant behind it, \
cash-out / scam signals, traction bought, already scaled, a web-only product in Social, contradictory owner data). \
Thin data alone is not a KO.
- justification: ONE sentence (max 40 words) naming the deciding fields.
- issues: short list of concrete problems (empty if none).
- rewrite: for "rewrite" only, a corrected one-sentence why (max 30 words), using ONLY numbers and names present \
in the input; null otherwise.

Write section names exactly as Publishing, Studios to watch, M&A, Social, Relationships in every text you return \
(justification, issues, rewrite).
Hard rules: use only the input. Never add facts, numbers, funding or names that are not in it. Never contradict a \
measured field with an opinion."""


# v1.3: the reviewer only ever sees the display names, so no internal code ("ma", "studios_to_watch") can leak
# into a justification, an issue or a rewrite
SECTION_NAMES = {"publishing": "Publishing", "studios_to_watch": "Studios to watch", "ma": "M&A",
                 "social": "Social", "relationships": "Relationships"}


def review_input(it: dict, why: Optional[str] = None) -> dict:
    from enrich import _llm_input
    llm = it.get("llm") or {}
    s = it.get("section") or {}
    st = it.get("studio") or {}
    rs = st.get("reviews") or {}
    o = it.get("owner") or {}
    from sections import analyst_entries, review_key
    return {
        "id": it["id"], "section": SECTION_NAMES.get(s.get("section"), s.get("section")),
        "placement_decided_by_analyst": review_key(it) in analyst_entries(),
        "section_reason": s.get("why"), "section_score": s.get("score"),
        "section_parts": {k: (p or {}).get("why") for k, p in (s.get("parts") or {}).items()},
        "item_data": llm.get("input_sent") or _llm_input(it),
        "llm_judgement": {"category": llm.get("category"), "lever": it.get("voodoo_lever"),
                          "why": why if why is not None else llm.get("why_voodoo"),
                          "global_ready": llm.get("global_ready")},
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
    todo, pending = [], []
    for it in items:
        k = _stable_key(it)
        e = cache.get(it["id"])
        if e and e["key"] == k and (parse_iso(now_iso()) - parse_iso(e["data"]["reviewed_at"])).days < REVIEW_DAYS:
            it["auto_review"] = e["data"]
            stats["cached"] += 1
            # 9 Dec 2026: a cached "rewrite" whose rewrite was never re-reviewed (e.g. the second look failed) gets
            # its second look now; until then it is not displayed (Smash Fest!, proposed 8 Dec, never re-reviewed)
            d = e["data"]
            if d.get("verdict") == "rewrite" and d.get("rewrite") and not d.get("rewrite_chain"):
                pending.append((it, k))
        else:
            todo.append((it, k))
    if (todo or pending) and not offline:
        import anthropic
        client = anthropic.Anthropic()
        batches = [todo[i:i + 8] for i in range(0, len(todo), 8)]
        print(f"  auto review: {stats['cached']} cached, {len(todo)} to review in {len(batches)} batches ({MODEL})",
              flush=True)

        def call(b, whys=None):
            payload = [review_input(i, (whys or {}).get(i["id"])) for i, _ in b]
            resp = client.beta.messages.parse(
                model=MODEL, max_tokens=8000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config={"effort": "medium"}, system=SYSTEM, output_format=ReviewBatch,
                messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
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
        # Second look: every proposed rewrite is reviewed as the item's why (same model, same rules, same input).
        nxt_why = {it["id"]: it["auto_review"]["rewrite"] for it, _ in todo + pending
                   if (it.get("auto_review") or {}).get("verdict") == "rewrite" and it["auto_review"].get("rewrite")}
        by_id = {it["id"]: (it, k) for it, k in todo + pending}
        for rnd in range(1, MAX_REWRITE_ROUNDS + 1):
            if not nxt_why:
                break
            print(f"  auto review: re-reviewing {len(nxt_why)} rewrite(s), round {rnd}", flush=True)
            try:
                _, results, u = call([by_id[i] for i in nxt_why], nxt_why)
            except Exception as exc:
                print(f"  ✗ rewrite review failed: {str(exc)[:160]}", flush=True)
                break
            _add_usage(stats.setdefault("usage", {}), u)
            by, after = {r.id: r for r in results}, {}
            for i, why in nxt_why.items():
                r, d = by.get(i), by_id[i][0]["auto_review"]
                if not r:
                    continue
                d.setdefault("rewrite_chain", []).append(
                    {"why": why, "verdict": r.verdict, "justification": r.justification, "issues": r.issues})
                if r.verdict == "OK":
                    d["why_final"] = why
                elif r.verdict == "rewrite" and r.rewrite and r.rewrite != why:
                    after[i] = r.rewrite              # reviewed next round (if any); never displayed unreviewed
            nxt_why = after
        for it, k in todo + pending:
            if it.get("auto_review"):
                cache[it["id"]] = {"key": k, "data": it["auto_review"]}
        CACHE_PATH.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True))
    for it in items:
        v = (it.get("auto_review") or {}).get("verdict")
        if v:
            stats[{"KO": "ko", "rewrite": "reformulate", "OK": "ok"}[v]] += 1
    return stats
