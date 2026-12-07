"""Recall test: did the radar find what independent sources flagged? (8 Dec 2026, two reference lists)

    .venv/bin/python tests/check_recall.py [--strict-window]

Reference lists (never read by the radar; the radar's DISCOVERY sources are only the App Store and Google Play
charts, Product Hunt, Show HN and BetaList — no press, no analytics blog):
  list 1  tests/recall_reference.yaml    trade press (PocketGamer.biz, mobilegamer.biz, Mobidictum, TechCrunch…)
  list 2  tests/recall_reference_2.yaml  market-intelligence blogs only (Sensor Tower, AppMagic, Deconstructor of Fun…)
A reference item is FOUND when an item of data/items.json has its App Store id, its Google Play package, or the
same name. Main measure (objective ≥ 60%): found / reference items present on the App Store or Google Play.
Each miss gets its reason from this run's chart snapshots:
  - "in <chart> but filtered (released <date>, older than the young-only rule)"
  - "not in any chart the radar reads" (with the store it is on)
  - "not on the App Store or Google Play" (Android-only APK, web, regional store…)
"Placed" = in the section the reference expects (publishing also counts studios_to_watch; ma also counts
relationships; market_signal counts when the lever is Market signal): agreement with the source's reading, not errors.
Writes data/recall.json.
"""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
from common import DATA, load_config  # noqa: E402
from sections import build  # noqa: E402

LISTS = {"list 1 (press)": ROOT / "tests" / "recall_reference.yaml",
         "list 2 (analytics blogs)": ROOT / "tests" / "recall_reference_2.yaml"}


def norm(s):
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def ids_of(ref):
    a = re.search(r"/id(\d+)", ref.get("app_store_url") or "")
    p = re.search(r"[?&]id=([\w.]+)", ref.get("play_url") or "")
    return (a.group(1) if a else None), (p.group(1) if p else None)


def latest(dirname):
    files = sorted((DATA / "snapshots" / dirname).glob("*.json"))
    return json.loads(files[-1].read_text()) if files else {}


def measure(path, items, placed, strict):
    raw = path.read_text()
    ref = yaml.safe_load(raw)
    outside = set(re.findall(r'- name: "([^"]+)"[^\n]*OUTSIDE WINDOW', raw))
    refs = [r for r in ref["items"] if not (strict and r["name"] in outside)]
    by_store = {str(i["_extra"].get("app_id")): i for i in items if i["_extra"].get("app_id")}
    by_play = {}
    for i in items:
        for v in (i["metrics"].get("play_charts") or {}).values():
            by_play.setdefault(v["app_id"], i)
        for k in ((i.get("_extra") or {}).get("play_app_id"), (i.get("play") or {}).get("app_id")):
            if k and (i.get("play") or {}).get("status", "matched") == "matched":
                by_play.setdefault(k, i)
    by_name = {}
    for i in items:
        by_name.setdefault(norm(i["name"]), i)
    snap_as, snap_gp = latest("appstore"), latest("googleplay")
    rows = []
    for r in refs:
        aid, pkg = ids_of(r)
        it, how = (by_store.get(aid), "App Store id") if aid in by_store else \
            (by_play.get(pkg), "Google Play package") if pkg in by_play else (None, None)
        if not it:
            n = norm(r["name"])
            it = by_name.get(n) or next((i for k, i in by_name.items() if len(n) >= 8 and len(k) >= 8
                                         and (n in k or k in n) and len(n.split()) >= 2), None)
            how = "name" if it else None
        exp = r["expected_section"]
        row = {"name": r["name"], "expected": exp, "kind": r.get("kind"), "found": bool(it), "matched_by": how,
               "on_store": bool(aid or pkg), "app_store": bool(aid), "google_play": bool(pkg),
               "outside_window": r["name"] in outside}
        if it:
            sec = placed.get(it["id"])
            row.update(radar_name=it["name"], radar_source=it["source"], section=sec, lever=it.get("voodoo_lever"),
                       voodoo_fit=(it.get("score") or {}).get("total"),
                       placed_ok=(sec == exp or (exp == "ma" and sec == "relationships")
                                  or (exp == "publishing" and sec == "studios_to_watch")
                                  or (exp == "market_signal" and it.get("voodoo_lever") == "Market signal")),
                       why_not_placed=None if sec else (it.get("section") or {}).get("reason"))
        else:
            in_as = [k for k, v in snap_as.items() if aid and aid in v]
            in_gp = [k for k, v in snap_gp.items() if pkg and pkg in v]
            if in_as or in_gp:
                ch = (in_as + in_gp)[0]
                row["why_missed"] = (f"in chart {ch} this run but filtered by the young-only rule "
                                     f"(launched {r.get('launched') or 'date not in the reference'})")
            elif aid or pkg:
                row["why_missed"] = ("not in any chart the radar reads this run (on "
                                     + " and ".join(s for s, x in (("App Store", aid), ("Google Play", pkg)) if x) + ")")
            else:
                row["why_missed"] = "not on the App Store or Google Play per the reference (no verified store URL)"
        rows.append(row)
    st = [x for x in rows if x["on_store"]]
    return {"path": str(path.relative_to(ROOT)), "built_at": str(ref.get("built_at")), "n": len(rows),
            "n_on_store": len(st), "found": sum(x["found"] for x in rows), "found_on_store": sum(x["found"] for x in st),
            "recall_on_store": round(sum(x["found"] for x in st) / len(st), 3) if st else None,
            "placed_ok": sum(bool(x.get("placed_ok")) for x in rows), "items": rows}


def main():
    strict = "--strict-window" in sys.argv
    data = json.loads((DATA / "items.json").read_text())
    items = data["items"]
    secs = build(items, load_config("scoring.yaml"))
    placed = {i["id"]: k for k, v in secs.items() for i in v}
    out = {"generated_at": data["generated_at"], "strict_window": strict, "lists": {}}
    for label, path in LISTS.items():
        if not path.exists():
            continue
        m = measure(path, items, placed, strict)
        out["lists"][label] = m
        print(f"\n{label}: found {m['found_on_store']}/{m['n_on_store']} on App Store or Google Play = "
              f"{m['recall_on_store']:.0%}  (all items: {m['found']}/{m['n']}; in the expected section: "
              f"{m['placed_ok']}/{m['n']})")
        for k in ("game", "social"):
            ks = [x for x in m["items"] if x["kind"] == k and x["on_store"]]
            if ks:
                print(f"  {k:6s} {sum(x['found'] for x in ks)}/{len(ks)}")
        for x in m["items"]:
            if x["found"]:
                print(f"  {'✓' if x.get('placed_ok') else '·'} {x['name'][:34]:34s} exp={x['expected']:13s} → "
                      f"{x.get('section') or '-':16s} via {x['matched_by']:19s} {x['radar_source']:10s} "
                      f"lever={x.get('lever')}" + (f" ({x['why_not_placed'][:60]})" if x.get("why_not_placed") else ""))
            else:
                print(f"  ✗ {x['name'][:34]:34s} exp={x['expected']:13s} {x['why_missed']}")
    allr = [x for m in out["lists"].values() for x in m["items"] if x["on_store"]]
    if allr:
        out["combined_recall_on_store"] = round(sum(x["found"] for x in allr) / len(allr), 3)
        print(f"\nBoth lists: {sum(x['found'] for x in allr)}/{len(allr)} = {out['combined_recall_on_store']:.0%} "
              f"of the reference items on the App Store or Google Play (objective ≥ 60%)")
    (DATA / "recall.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
