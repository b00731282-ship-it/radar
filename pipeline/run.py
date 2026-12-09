"""Voodoo Radar pipeline entry point.

    python pipeline/run.py

fetch -> normalize -> dedupe -> enrich (the LLM) -> score -> write data/items.json + data/status.json.

Flags:
  --no-fetch    replay the last fetch run: same ingested items (data/ingested.json), same clock, no network
                read (iTunes, Google Play, owner pages, Specter, press: caches only); gives the same sections
                and scores as that run (tests/test_no_fetch.py)
  --offline     skip LLM calls (cached enrichments are still used)
  --top N       print the top N relevant items (default 10)
  --sample N    print N random items with their justifications, for review (default 0)
  --simulate-failure NAME   make source NAME fail (robustness test): its items from the last run are kept,
                            flagged stale, and the source is marked stale in data/status.json
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA, load_config, norm_name, now_iso, set_clock, to_iso  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
import copy  # noqa: E402
from enrich import enrich, has_credentials  # noqa: E402
import grossing  # noqa: E402
import owners  # noqa: E402
from publishers import enrich_publishers  # noqa: E402
from score import score_all, select_top  # noqa: E402
from sections import build_rows  # noqa: E402
from sources import appstore, betalist, googleplay, hackernews, producthunt  # noqa: E402

INGESTED = DATA / "ingested.json"      # post-ingestion items of the last fetch run (gitignored), for --no-fetch

SOURCES = [
    ("producthunt", producthunt),
    ("hackernews", hackernews),
    ("appstore", appstore),
    ("googleplay", googleplay),
    ("betalist", betalist),
]

# When two records merge, the one from the higher-priority source keeps its id.
ID_PRIORITY = {"appstore": 0, "hackernews": 1, "producthunt": 2, "betalist": 3, "googleplay": 4}


def merge_into(primary: dict, other: dict) -> None:
    for src in [other["source"], *other["also_seen_in"]]:
        if src != primary["source"] and src not in primary["also_seen_in"]:
            primary["also_seen_in"].append(src)
    primary["source_urls"].update({k: v for k, v in other["source_urls"].items() if k not in primary["source_urls"]})
    for k, v in other["metrics"].items():
        if primary["metrics"].get(k) is None and v is not None:
            primary["metrics"][k] = v
    for k in ("tagline", "icon_url"):
        if not primary[k] and other[k]:
            primary[k] = other[k]
    if other["feed"] == "launches":
        primary["feed"] = "launches"
    primary["seen_at"] = min(primary["seen_at"], other["seen_at"])
    primary["_extra"].setdefault("merged", []).append({"id": other["id"], **other["_extra"]})


def dedupe(items: list) -> tuple:
    # 1) exact id (app store id, product domain, or source-specific id)
    by_id: dict = {}
    for it in items:
        if it["id"] in by_id:
            if by_id[it["id"]]["source"] == it["source"]:
                continue  # same source listed twice (e.g. two HN posts for one domain): keep the first
            merge_into(by_id[it["id"]], it)
        else:
            by_id[it["id"]] = it

    # 2) conservative name match across *different* sources only
    records = sorted(by_id.values(), key=lambda x: ID_PRIORITY.get(x["source"], 9))
    by_name: dict = {}
    out, merges = [], []
    for it in records:
        key = norm_name(it["name"])
        prev = by_name.get(key)
        if prev and len(key) >= 5 and it["source"] not in [prev["source"], *prev["also_seen_in"]]:
            merge_into(prev, it)
            merges.append((prev["name"], prev["source"], it["name"], it["source"]))
            continue
        by_name.setdefault(key, it)
        out.append(it)
    return out, merges


def assign_publisher(items: list) -> None:
    """Publisher = the store's developer/artist field. Makers on PH/BetaList/HN are people, not publishers."""
    for it in items:
        pubs = [it["_extra"].get("developer")] + [m.get("developer") for m in it["_extra"].get("merged", [])]
        pd = it.get("publisher_data")
        it["publisher"] = (pd or {}).get("seller_name") or next((p for p in pubs if p), None)


def print_sections(items: list) -> None:
    secs = build_rows(items)
    wall = to_iso(datetime.now(timezone.utc))      # wall clock: a replay must not overwrite the fetch run's file
    doc = json.dumps({"generated_at": wall, "as_of": now_iso(), "sections": secs}, indent=1, ensure_ascii=False)
    (DATA / "sections.json").write_text(doc)
    hist = DATA / "history"                     # one file per run, for tests/check_stability.py
    hist.mkdir(exist_ok=True)
    (hist / f"sections-{wall[:16].replace(':', '')}.json").write_text(doc)
    for key in ("publishing", "studios_to_watch", "ma", "social", "relationships"):
        sec = secs[key]
        thr = f", score ≥ {sec['min_score']}" if key != "relationships" else ""
        print(f"\n■ {sec['title']}: {len(sec['items'])} (max {sec['max']}{thr})")
        if key == "publishing":
            for it in items:
                if (it.get("section") or {}).get("capped"):
                    print(f"   (capped, not shown: {it['name'][:40]} [{it['section']['score']}] — {it['section']['capped']})")
        by_id = {i["id"]: i for i in items}
        for k, r in enumerate(sec["items"], 1):
            ts = (r.get("traction_scope") or {})
            head = (f"  {k}. [{r['section_score']}] {r['name'][:38]} — owner: {r['owner']} · source {r['data_source']}"
                    + (f" · {ts['tag']} {ts.get('shares_pct') or ''}" if ts else "")
                    + (f" · {r['ticket']}" if key in ("ma", "relationships") else ""))
            print(head)
            bits = [f"{r['age_days']} days old" if r["age_days"] is not None else None,
                    f"{r['recent_ratings_per_day'] or r['ratings_per_day']}/day US+GB+FR" if r["ratings_per_day"] is not None else None,
                    (f"{r['local_velocity']['ratings_per_day']}/day in {r['local_velocity']['country']}"
                     if key in ("publishing", "studios_to_watch") and r.get("local_velocity") else None),
                    (f"Google Play: {r['play_velocity']['real_installs']:,} installs ({r['play_velocity']['installs_per_day']:,}/day), "
                     f"{r['play_velocity']['ratings_worldwide']} ratings worldwide"
                     + (f", size {r['play_publisher']['scale']} ({r['play_publisher']['why']})" if r.get("play_publisher") else "")
                     if r.get("play_velocity") else None),
                    (f"Google Play {r['play']['real_installs']:,} installs" if r.get("play") and r["play"].get("real_installs")
                     else f"Google Play {r['play']['installs']}" if r.get("play") else None),
                    (f"rank +{r['rank_trend']['best_gain']} over {r['rank_trend']['interval_days']} d, up in "
                     f"{len(r['rank_trend']['countries_up'])}" if r.get("rank_trend") and r["rank_trend"].get("best_gain")
                     else None),
                    (f"global-ready {r['global_ready']['level']}: {r['global_ready']['why']}"
                     if key == "publishing" and r.get("global_ready") else None),
                    f"top-grossing {r['top_grossing']}" if r["top_grossing"] else None,
                    f"${r['raised_usd']/1e6:.1f}M raised" if r["raised_usd"] else FUNDING_WORDS.get(
                        (by_id.get(r["id"], {}).get("funding") or {}).get("status"), "funding not searched"),
                    ", ".join(r["tags"]) or None]
            print("     " + " · ".join(b for b in bits if b))
            if key == "relationships":
                print(f"     → why not M&A: {r['reason']}")
            elif key == "studios_to_watch":
                print(f"     → {r['reason']}")
            print(f"     why: {r['why_voodoo']}" + ("  [reviewed rewrite]" if r.get("why_voodoo_original") else ""))
            if r.get("why_voodoo_original"):
                print(f"     (original: {r['why_voodoo_original']})")
            ar = r.get("auto_review")
            if ar:
                print(f"     ✎ auto review: {ar['verdict']} — {ar['justification']}")
                for c in ar.get("rewrite_chain") or []:
                    print(f"       ↳ rewrite re-reviewed: {c['verdict']} — {c['justification']}")


def print_top(items: list, n: int) -> None:
    eligible = [i for i in items if i.get("top_eligible")]
    top = select_top(items, n)
    gate = load_config("scoring.yaml")["ranking"]["top_gate"]
    print(f"\n{len(top)} targets this week (score >= {gate['min_score']}, owner resolved, max {n}; "
          f"{len(eligible)} items pass the other rules; diversity rules applied):")
    for k, i in enumerate(top, 1):
        s, pd, f, v = i["score"], i.get("publisher_data") or {}, i.get("funding") or {}, i.get("velocity") or {}
        fund = (f"${f['total_usd']/1e6:.2f}M raised — {', '.join(f['key_investors'])}" if f.get("total_usd") is not None
                else "funding: no round found (company found, no round)" if f.get("status") == "no_rounds"
                else "funding: verified round(s), amount not in USD" if f.get("status") == "verified"
                else "funding: unknown" + ("" if f.get("searched", True) else " (not searched)"))
        size = (f"{pd['apps_count']} apps, {pd['ratings_total']:,} ratings, {pd['scale']}" if pd else "no publisher (maker)")
        ticket = f.get("ticket") if f.get("ticket") not in (None, "unknown") else "ticket unknown"
        star = "★ " if any(t.startswith(("pre-funding", "bootstrapped")) for t in i.get("tags", [])) else "  "
        print(f" {star}{k:>2}. [{s['total']}] {i['name'][:40]}  —  {i.get('voodoo_lever')}"
              f"{' · ' + ticket if i.get('voodoo_lever') in ('M&A', 'Social') else ''}"
              f"{'  [' + ', '.join(i['tags']) + ']' if i.get('tags') else ''}")
        rt = i.get("rating") or {}
        disc = i["metrics"].get("discovered_in") or []
        print(f"      publisher: {i.get('publisher') or '—'} ({size}) · {i['category']}")
        o = i.get("owner")
        if o:
            print(f"      owner: {o['owner']}" + (f" ({o['type']}, {o.get('country')})" if o["status"] == "resolved" else "")
                  + (f" · entity country: {o['entity_country']}" if o.get("entity_country") else ""))
        g = i["metrics"].get("top_grossing")
        gp = [a for a in pd.get("grossing_apps") or [] if str(a["app_id"]) != str(i["_extra"].get("app_id"))]
        print("      top-grossing: " + (f"#{g['best_rank']} {g['country']} (Games)" if g else "not in a top-grossing chart")
              + (f" · publisher's other grossing apps: " + ", ".join(f"{a['name'][:25]} #{a['best_rank']} {a['country']}" for a in gp[:2]) if gp else ""))
        if i.get("source") == "appstore":
            print(f"      rating: {rt.get('weighted') if rt.get('weighted') is not None else 'n/a'} "
                  f"(weighted over {rt.get('ratings_count') or 0:,} ratings, US+GB+FR) · discovered in: {', '.join(disc)}")
        print(f"      {fund}")
        if v:
            dp = v.get("chart_rank_delta_prev")
            rc = v.get("recent")
            print(f"      age: {v['days_since_release']} days (released {v['release_date']})"
                  + (f" · recent velocity: {rc['ratings_per_day']:,}/day over {rc['interval_days']} days" if rc else
                     " · recent velocity: n/a (needs ratings snapshots ≥ 1 day apart)"))
            print(f"      velocity: {v['app_ratings']:,} ratings in {v['days_since_release']} days = "
                  f"{v['ratings_per_day']:,} /day ({v['country']}) · chart since previous run: "
                  f"{('+' if dp and dp > 0 else '') + str(dp) if dp is not None else ('new entry' if v.get('chart_new_entry_prev') else 'n/a')}")
        print(f"      → {i['why_voodoo']}")


def print_checks(items: list) -> None:
    bad = [i for i in items if (i.get("section") or {}).get("selected") and i.get("why_wording_ok") is False]
    print(f"\nSection whys with the old wording (no candidate label, what Voodoo would do, or a backstage sentence): {len(bad)}")
    for i in bad:
        print(f"  ! {i['name'][:40]}: {i.get('why_voodoo')}")
    port = [i for i in items if i.get("voodoo_portfolio")]
    print(f"\nVoodoo portfolio items (tagged, not scored): {len(port)}")
    for i in port:
        print(f"  - {i['name']}  ({i['publisher']} → {i['voodoo_portfolio']})  {i['source_url']}")
    new = [i for i in items if i["metrics"].get("discovery_charts") and not i["metrics"].get("charts")]
    print(f"\nFound only via discovery charts (TR/VN/KR, not scored on rank): {len(new)}")
    for i in sorted(new, key=lambda i: -((i.get("score") or {}).get("total") or 0)):
        rt, pd = (i.get("rating") or {}).get("weighted"), i.get("publisher_data") or {}
        sc = i.get("score") or {}
        print(f"  - {i['name'][:34]:34s} {', '.join(i['metrics']['discovered_in']):8s} "
              f"{'game' if any(k.endswith('-games') for k in i['metrics']['discovery_charts']) else 'app ':4s} "
              f"rel={'y' if i.get('relevant') else 'n'} score={sc.get('total')} cov={sc.get('coverage')} "
              f"lever={i.get('voodoo_lever')} rating={rt} pub={(pd.get('seller_name') or i.get('publisher') or '—')[:28]} "
              f"({pd.get('scale', 'no US/GB/FR data')})")
    st = [i for i in items if i.get("stale")]
    if st:
        print(f"Stale items (source down, kept from {st[0].get('stale_since')}): {len(st)} "
              f"from {sorted({i['source'] for i in st})}")
    rm = [i for i in items if "real-money gaming" in (i.get("tags") or [])]
    print(f"Real-money gaming (tagged, never a target): {len(rm)}: " + ", ".join(i["name"][:30] for i in rm))
    bad = [i for i in items if i.get("lever_rule_violation")]
    print(f"Lever-rule violations (flagged, kept out of the top): {len(bad)}")
    for i in bad:
        print(f"  ! {i['name']} ({i.get('publisher')}): {i['lever_rule_violation']}")


def print_sample(items: list, n: int) -> None:
    pool = [i for i in items if i.get("llm")]
    for i in random.sample(pool, min(n, len(pool))):
        print(f"\n── {i['name']}  [{i['source']}]  {i['source_url']}")
        print(f"   input tagline: {i['tagline']!r}{' (AI)' if i.get('tagline_is_ai') else ''}")
        for k in ("momentum", "category_fit", "monetization_headroom", "growth_leverage", "acquirability"):
            sub = i["score"][k]
            print(f"   {k:22s} {str(sub['value']):>4}  ({sub['basis']}) {sub['why']}")
        print(f"   why_voodoo: {i['why_voodoo']}")


def _merge_stats(acc: dict, st: dict) -> None:
    for k, v in st.items():
        if k == "usage":
            u = acc.setdefault("usage", {})
            for kk in ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens"):
                u[kk] = u.get(kk, 0) + v.get(kk, 0)
            u["cost_usd"] = round(u.get("cost_usd", 0) + (v.get("cost_usd") or 0), 4)
            u["models"] = sorted(set(u.get("models", [])) | set(v.get("models", [])))
        elif isinstance(v, (int, float)):
            acc[k] = acc.get(k, 0) + v
    acc.setdefault("failed", 0)
    acc.setdefault("skipped_offline", 0)


def _llm_status(status: dict, key: str, st: dict, t0: float) -> None:
    u = st.pop("usage", None)
    status[key] = {"ok": st["failed"] == 0 and st["skipped_offline"] == 0, **st, "seconds": round(time.time() - t0, 1)}
    print(f"  {key}: {st}", flush=True)
    if u:
        status[key]["usage"] = u
        print(f"  tokens: in {u['input_tokens']:,} / out {u['output_tokens']:,} → cost ${u.get('cost_usd', 0):.3f} "
              f"({', '.join(u['models'])})", flush=True)


# 9 Dec 2026: the printed summary follows the three funding statuses (it said "no funding found" for unknown too)
FUNDING_WORDS = {"no_rounds": "no funding round found", "unknown": "funding unknown", "verified": "funding verified"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--no-fetch", action="store_true")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--sample", type=int, default=0)
    ap.add_argument("--simulate-failure", action="append", default=[])
    args = ap.parse_args()

    merges = []
    if args.no_fetch:
        # 8 Dec 2026 fix: replay the ingested state of the last fetch run instead of stripping data/items.json
        # (leftovers such as `prefilter` kept 40 App Store games out of the publisher lookups: no velocity, fewer
        # Play calibration pairs). Same items, same source status, same run clock; every lookup reads its cache.
        if not INGESTED.exists():
            raise SystemExit("--no-fetch: data/ingested.json missing: run once with fetch first")
        ing = json.loads(INGESTED.read_text())
        items, status, merges = ing["items"], ing["status"], [tuple(m) for m in ing.get("merges", [])]
        all_items = items
        set_clock(datetime.fromisoformat(ing["as_of"]))
        print(f"  --no-fetch: {len(items)} items replayed from the fetch run of {ing['as_of']} (clock pinned to it)")
    else:
        cfg = load_config("sources.yaml")
        lookback = cfg.get("lookback_days", 30)
        all_items, status = [], {}
        prev_items, prev_status = [], {}
        if (DATA / "items.json").exists():
            prev_items = json.loads((DATA / "items.json").read_text())["items"]
            prev_status = json.loads((DATA / "status.json").read_text())["sources"]

        for name, mod in SOURCES:
            t0 = time.time()
            try:
                if name in args.simulate_failure:
                    raise RuntimeError("simulated outage (--simulate-failure)")
                got = mod.fetch(cfg[name], lookback)
                status[name] = {"ok": True, "count": len(got), "fetched_at": now_iso(),
                                "seconds": round(time.time() - t0, 1)}
                errs = next((i["_extra"].get("chart_errors") for i in got if i["_extra"].get("chart_errors")), None)
                if errs:
                    status[name]["partial_errors"] = errs
                all_items.extend(got)
                print(f"  ✓ {name:12s} {len(got):4d} items  ({status[name]['seconds']}s)")
            except Exception as exc:
                # A failing source is never filled with generated content. Its items from the last successful run
                # are kept as they were collected, flagged stale with their collection date; with no previous run
                # the source is simply unavailable.
                ps = prev_status.get(name) or {}
                last_ok = ps.get("fetched_at") if ps.get("ok") else ps.get("last_success_at")
                old = [i for i in prev_items if i["source"] == name]
                for it in old:
                    it["stale"] = True
                    it["stale_since"] = it.get("stale_since") or last_ok
                    for k in ("llm", "score", "top_eligible", "exclusion", "tags", "publisher_data", "funding"):
                        it.pop(k, None)
                    if it.pop("tagline_is_ai", False):
                        it["tagline"] = ""
                status[name] = {"ok": False, "stale": bool(old), "state": "stale" if old else "unavailable",
                                "count": len(old), "last_success_at": last_ok, "fetched_at": now_iso(),
                                "error": str(exc)[:300]}
                all_items.extend(old)
                print(f"  ✗ {name:12s} FAILED: {exc} → {status[name]['state']}"
                      f"{f': {len(old)} items from {last_ok} kept, flagged stale' if old else ''}")

        missing = [i["id"] for i in all_items if not i.get("source_url")]
        if missing:
            raise SystemExit(f"items without source_url (forbidden): {missing[:5]}")

        items, merges = dedupe(all_items)
        if "googleplay" in cfg:          # Play-only entries: release date (cached details), keep the young ones
            t0 = time.time()
            gst = googleplay.complete(items, cfg["googleplay"], offline=args.offline)
            status.setdefault("googleplay", {}).update(completion=gst, completion_seconds=round(time.time() - t0, 1))
            print(f"  google play charts: {gst}")
        # Ingested state + run clock, for --no-fetch replays. The clock is pinned here: everything below (ages,
        # snapshot gaps, cache freshness, cache stamps) reads this moment, in this run and in its replays.
        as_of = datetime.now(timezone.utc).replace(microsecond=0)
        set_clock(as_of)
        INGESTED.write_text(json.dumps({"as_of": as_of.isoformat(), "items": items, "status": status,
                                        "merges": merges}, ensure_ascii=False))

    items.sort(key=lambda i: i["seen_at"], reverse=True)
    import rank_trend                     # 8 Dec 2026: rank change vs the snapshot ~7 days ago, every chart read
    _mc = load_config("scoring.yaml")["momentum"]
    rts = rank_trend.annotate(items, _mc["rank_trend"], best_days=_mc.get("ma_best_rank_days"))
    status["rank_trend"] = {"ok": True, **rts}
    print(f"  rank trend: {rts}", flush=True)
    t0 = time.time()
    print(f"  [{time.strftime('%H:%M:%S')}] lookups start", flush=True)
    gcfg = load_config("scoring.yaml")["top_grossing"]
    if args.no_fetch or args.offline:
        gr = grossing.load()
        print(f"  top-grossing: reused cached charts of {(gr or {}).get('fetched_at')}")
    else:
        gr = grossing.fetch(gcfg["countries"], gcfg["limit"])
        print(f"  top-grossing: {len(gr['charts'])}/{len(gcfg['countries'])} charts"
              + (f", errors: {gr['errors']}" if gr["errors"] else ""))
    status["appstore_top_grossing"] = {"ok": bool(gr) and not gr.get("errors"), "fetched_at": (gr or {}).get("fetched_at"),
                                       "countries": list((gr or {}).get("charts", {}))}
    n_g = grossing.annotate(items, gr)
    print(f"  top-grossing: {n_g} radar items found in a chart")
    lookups_offline = args.offline or args.no_fetch     # --no-fetch: caches only
    pst = enrich_publishers(items, gr, offline=lookups_offline)
    status["appstore_publishers"] = {"ok": not pst["errors"], **pst, "seconds": round(time.time() - t0, 1)}
    print(f"  publishers (iTunes Lookup): {pst}")
    assign_publisher(items)
    ocfg = load_config("owners.yaml")
    _fcfg, _tcfg = load_config("funding.yaml"), load_config("scoring.yaml")["tickets"]
    import play_only                       # v1.1: Google Play-only items, owner from the Play developer (owners.yaml,
    for it in items:                       # a person's name → solo developer, else the developer account, inferred)
        if play_only.is_play_only(it):
            it["owner"] = play_only.resolve_owner(it, ocfg)
            # v1.2: verified funding of the owner (funding.yaml), as for App Store sellers (Agave Plus → Agave Games)
            if it["owner"].get("status") == "resolved":
                from publishers import funding_for
                f = funding_for(((it.get("_extra") or {}).get("play_details") or {}).get("developer"), _fcfg,
                                _tcfg, owner=it["owner"]["owner"])
                if f.get("status") == "verified":
                    it["funding"] = f
                    it["metrics"]["total_funding_usd"] = f["total_usd"]
    import prefilter
    from enrich import _load_cache
    pfs = prefilter.apply(items, load_config("scoring.yaml"), _load_cache())
    left = sum(1 for i in items if not i.get("prefilter") or i["prefilter"].get("keep_llm"))
    status["prefilter"] = {"ok": True, "by_rule": pfs, "kept_for_llm": left, "items": len(items)}
    print(f"  pre-filter: {pfs} → {left} of {len(items)} items go to the LLM", flush=True)
    # Owner evidence (App Store page, developer site, privacy policy) for App Store items with a target lever
    cand = [i for i in items if not i.get("prefilter") and i.get("publisher_data") and ((i["publisher_data"].get("lever_rule") or {}).get("lever")
                                                             not in (None, "Market signal", "No clear Voodoo lever"))]
    if not lookups_offline:
        t0 = time.time()
        ost = owners.collect_evidence(cand)
        status["owner_evidence"] = {"ok": ost["errors"] == 0, **ost, "seconds": round(time.time() - t0, 1)}
        print(f"  owner evidence: {ost} for {len(cand)} candidate apps")
    owners.apply_evidence(items)
    from publishers import refresh_lever_rule        # audit fix: lever rule follows the owner found after the lookup
    _sc = load_config("scoring.yaml")
    n_rl = sum(refresh_lever_rule(i, _sc) for i in items)
    if n_rl:
        print(f"  lever rule recomputed for {n_rl} item(s) whose seller publishes under a company")

    offline = args.offline or not has_credentials()
    if offline and not args.offline:
        print("\n  ! no Anthropic credentials found: running offline (cached enrichments only)")
    from enrich import classify
    t0 = time.time()
    cst = classify(items, offline=offline)
    _llm_status(status, "llm_classification", cst, t0)
    # v1.1: Play-only games on the Publishing path → daily Google Play installs / ratings (velocity, momentum)
    pcfg = load_config("scoring.yaml")["sections"]["publishing"]
    if pcfg.get("play_only", {}).get("enabled"):
        t0 = time.time()
        pog = [i for i in items if play_only.is_play_only(i) and (i.get("llm") or {}).get("voodoo_lever") == "Publishing"
               and (i.get("llm") or {}).get("category") in ("hybrid-casual game", "casual/puzzle game", "midcore game")]
        pst2 = play_only.refresh(pog, offline=lookups_offline, refresh_days=pcfg["play_only"]["stats_refresh_days"])
        status["play_only"] = {"ok": not pst2["errors"], **pst2, "seconds": round(time.time() - t0, 1)}
        print(f"  google play-only games: {status['play_only']}", flush=True)
        # v1.2: their installs/day → equivalent App Store ratings/day (ratio by genre, games on both stores)
        import play_calibration
        t0 = time.time()
        cal = play_calibration.calibrate(items, load_config("scoring.yaml")["momentum"]["play_calibration"],
                                         offline=lookups_offline)
        (DATA / "play_calibration.json").write_text(json.dumps(cal.pop("pair_list"), indent=1, ensure_ascii=False))
        status["play_calibration"] = {"ok": cal["pairs"] > 0, **cal, "seconds": round(time.time() - t0, 1)}
        print(f"  play calibration: {status['play_calibration']}", flush=True)
    score_all(items)
    # Google Play installs of the Publishing candidates (matched listings only), then the company behind a
    # person-named seller when the matched Play developer names one; re-score (owner type may change)
    import copy
    import play
    from sections import build, review_key
    scfg = copy.deepcopy(load_config("scoring.yaml"))
    scfg["sections"]["publishing"].pop("max_play_installs", None)     # find candidates before the Play rule
    build(items, scfg)
    floor = scfg["sections"]["publishing"]["min_score"]
    cands = [i for i in items if ((i.get("section") or {}).get("section") or (i.get("section") or {}).get("would_be")
                                  or (i.get("section") or {}).get("pending"))
             in ("publishing", "studios_to_watch") and ((i.get("section") or {}).get("score") or 0) >= floor]
    # v1.1: Play-only games waiting for their size: only the best `max_catalogue_reads` per run (each read = the
    # developer page + up to 40 listings; cached 7 days, so the next ones are read on the following runs)
    pend = sorted([i for i in cands if (i.get("section") or {}).get("pending")], key=lambda i: -i["section"]["score"])
    cap = pcfg.get("play_only", {}).get("max_catalogue_reads", 25)
    cands = [i for i in cands if not (i.get("section") or {}).get("pending")] + pend[:cap]
    status["play_only_pending"] = {"pending": len(pend), "read_this_run": min(len(pend), cap)}
    t0 = time.time()
    plst = play.annotate(cands, offline=lookups_offline)
    n_pc = owners.apply_play_company(items)
    n_rl = sum(refresh_lever_rule(i, scfg) for i in items)
    if n_rl:
        print(f"  lever rule recomputed for {n_rl} item(s) whose Play developer names a company")
    import studio                         # track record (Play catalogue) and review signals of the same candidates
    sst = studio.annotate(cands, scfg["sections"]["publishing"], offline=lookups_offline)
    status["studio_signals"] = {"ok": not sst["errors"], **sst}
    status["studio_signals"]["play_only_sized"] = play_only.apply_catalogue(items, pcfg["play_scale"])
    print(f"  studio signals: {sst}")
    status["google_play"] = {"ok": not plst["errors"], **plst, "owners_from_play": n_pc, "candidates": len(cands),
                             "seconds": round(time.time() - t0, 1)}
    print(f"  google play: {status['google_play']}")
    score_all(items)
    # Tier 2: the "why" sentences (Opus) only for the items that enter a section; its judgement replaces the
    # classification. Then the automatic analyst review (Opus) of the selected items: a KO takes the item out and the
    # next one enters, reviewed in turn (at most 3 rounds). Hand-placed items: why reviewed, never KO.
    import auto_review
    scfg_final = load_config("scoring.yaml")
    t0, est_all, rst_all = time.time(), {}, {}
    import specter                        # v1.3: funding of every entrant from the Specter API (cache 7 days)
    import press_funding
    spec_all = {"rounds": []}
    for rnd in range(6):
        build(items, scfg_final)
        entrants = [i for i in items if (i.get("section") or {}).get("selected")
                    or ((i.get("section") or {}).get("would_be") and (i.get("section") or {}).get("score") is not None)]
        if os.environ.get("SPECTER_API_KEY"):
            sp = specter.annotate(entrants, scfg_final["tickets"], offline=lookups_offline)
            # 8 Dec 2026: owners not in Specter → trade press + own site (verified / no_rounds / unknown)
            sp["press"] = press_funding.annotate(entrants, scfg_final["tickets"], offline=lookups_offline)
            spec_all["rounds"].append(sp)
            score_all(items)              # a funded studio can change section (Publishing < $5M, M&A realism)
            build(items, scfg_final)
            entrants = [i for i in items if (i.get("section") or {}).get("selected")
                        or ((i.get("section") or {}).get("would_be") and (i.get("section") or {}).get("score") is not None)]
            if any(r.get("stopped") for r in spec_all["rounds"]):
                pass                      # quota reached: the remaining entrants stay not_checked (reported)
            elif any((i.get("funding") or {}).get("status") in (None, "not_checked") for i in entrants
                     if specter.owner_name(i)):
                continue                  # new entrants after the funding change: check them first
        est = enrich(entrants, offline=offline)
        _merge_stats(est_all, est)
        score_all(items)
        build(items, scfg_final)
        sel = [i for i in items if (i.get("section") or {}).get("selected")     # hand-reviewed too: why check
               and (i.get("llm") or {}).get("tier") != "classification"]       # never review an empty why
        rst = auto_review.review(sel, offline=offline)
        _merge_stats(rst_all, rst)
        build(items, scfg_final)
        unreviewed = [i for i in items if (i.get("section") or {}).get("selected") and (
            not i.get("auto_review") or (i.get("llm") or {}).get("tier") == "classification"
            or (os.environ.get("SPECTER_API_KEY") and not any(r.get("stopped") for r in spec_all["rounds"])
                and (i.get("funding") or {}).get("status") in (None, "not_checked") and specter.owner_name(i)))]
        if not unreviewed:                    # every selected item has a full why (Opus) and a verdict: done
            break
    _llm_status(status, "llm_enrichment", est_all, t0)
    if spec_all["rounds"]:
        used = sum(r.get("credits_used") or 0 for r in spec_all["rounds"])
        stop = next((r["stopped"] for r in spec_all["rounds"] if r.get("stopped")), None)
        status["specter_funding"] = {"ok": not stop, "credits_used": used, "stopped": stop,
                                     "credits_before": next((r["credits_before"] for r in spec_all["rounds"]
                                                             if r.get("credits_before")), None),
                                     "credits_after": next((r["credits_after"] for r in reversed(spec_all["rounds"])
                                                            if r.get("credits_after")), None),
                                     "lookups": sum(r.get("checked") or 0 for r in spec_all["rounds"]),
                                     "differences_with_funding_yaml": sorted({d for r in spec_all["rounds"]
                                                                              for d in r["differences"]}),
                                     "press": {"owners_searched": sum(r["press"]["searched"] for r in spec_all["rounds"]),
                                               "web_searches": sum(r["press"]["searches"] for r in spec_all["rounds"]),
                                               "cost_usd": round(sum(r["press"]["cost_usd"] for r in spec_all["rounds"]), 4),
                                               "errors": [e for r in spec_all["rounds"] for e in r["press"]["errors"]]}}
        print(f"  specter funding: {status['specter_funding']}", flush=True)
    _llm_status(status, "auto_review", rst_all, t0)
    for it in items:                      # 8 Dec 2026: three final funding statuses (verified / no_rounds / unknown)
        if it.get("funding"):
            it["funding"] = press_funding.final_status(it["funding"])
    status["funding_status"] = dict(Counter((i.get("funding") or {}).get("status") for i in items if i.get("funding")))
    score_all(items)
    build(items, load_config("scoring.yaml"))     # sections and their tags (paid traction…) saved with the items

    DATA.mkdir(exist_ok=True)
    generated_at = to_iso(datetime.now(timezone.utc))
    (DATA / "items.json").write_text(json.dumps(
        {"generated_at": generated_at, "as_of": now_iso(), "count": len(items), "items": items}, indent=1, ensure_ascii=False))
    (DATA / "status.json").write_text(json.dumps(
        {"generated_at": generated_at, "as_of": now_iso(), "replay": bool(args.no_fetch), "sources": status}, indent=1))

    multi = [i for i in items if i["also_seen_in"]]
    print(f"\n{len(all_items)} raw → {len(items)} unique items written to data/items.json")
    print("by source:", dict(Counter(i["source"] for i in items)))
    print("by feed:  ", dict(Counter(i["feed"] for i in items)))
    print(f"multi-signal: {len(multi)}")
    for a, sa, b, sb in merges:
        print(f"  name-merge: {a!r} ({sa}) ⇐ {b!r} ({sb})")
    for i in multi:
        print(f"  ★ {i['name']}: {i['source']} + {', '.join(i['also_seen_in'])}")
    print("relevant:", sum(1 for i in items if i.get("relevant")), "/ enriched:", sum(1 for i in items if i.get("llm")))
    print_checks(items)
    if args.top:
        print_sections(items)
    if args.sample:
        print_sample(items, args.sample)
    return 0 if any(s["ok"] for s in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
