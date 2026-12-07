"""Recall test: did the radar find what the trade press flagged? (8 Dec 2026)

    .venv/bin/python tests/check_recall.py [--strict-window]

Reference: tests/recall_reference.yaml, built independently of the radar's data (press articles, each with sources).
Each reference item is looked up in data/items.json by App Store id (from its app_store_url), else by name
(normalized, exact or one contained in the other with ≥ 2 words). For each: found or not, where it landed
(section / lever) and its scores. Reported:
  - recall (found)        = found in the radar's items / reference items
  - recall (placed)       = in the expected section (publishing / ma / social; ma also counts "relationships";
                            market_signal counts when the lever is "Market signal") / reference items
  - not found, by reason  = Android-only (no App Store URL), not in any chart we read, or outside the window
--strict-window drops the items the reference marks as launched before the window ("OUTSIDE WINDOW").
Writes data/recall.json. Exit code 0 always: it is a measure, not a pass/fail test.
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


def norm(s):
    return re.sub(r"[^\w]+", " ", (s or "").lower()).strip()


def find(ref, items, by_id):
    m = re.search(r"/id(\d+)", ref.get("app_store_url") or "")
    if m and m.group(1) in by_id:
        return by_id[m.group(1)], "app store id"
    n = norm(ref["name"])
    for it in items:
        k = norm(it["name"])
        if k == n or (len(n.split()) >= 2 and (n in k or k in n) and min(len(n), len(k)) >= 8):
            return it, "name"
    return None, None


def main():
    strict = "--strict-window" in sys.argv
    raw = (ROOT / "tests" / "recall_reference.yaml").read_text()
    ref = yaml.safe_load(raw)
    outside = set(re.findall(r'- name: "([^"]+)"[^\n]*OUTSIDE WINDOW', raw))
    refs = [r for r in ref["items"] if not (strict and r["name"] in outside)]
    data = json.loads((DATA / "items.json").read_text())
    items = data["items"]
    secs = build(items, load_config("scoring.yaml"))
    placed = {i["id"]: k for k, v in secs.items() for i in v}
    by_id = {str(i["_extra"].get("app_id")): i for i in items if i["_extra"].get("app_id")}
    rows, found, ok = [], 0, 0
    for r in refs:
        it, how = find(r, items, by_id)
        exp = r["expected_section"]
        row = {"name": r["name"], "expected": exp, "found": bool(it), "matched_by": how,
               "outside_window": r["name"] in outside}
        if it:
            found += 1
            sec = placed.get(it["id"])
            good = (sec == exp or (exp == "ma" and sec == "relationships")
                    or (exp == "publishing" and sec == "studios_to_watch")
                    or (exp == "market_signal" and it.get("voodoo_lever") == "Market signal"))
            ok += good
            s = it.get("section") or {}
            row.update(radar_name=it["name"], section=sec, placed_ok=good, lever=it.get("voodoo_lever"),
                       voodoo_fit=(it.get("score") or {}).get("total"), section_score=s.get("score"),
                       why_not=None if sec else s.get("reason"),
                       discovered_in=it["metrics"].get("discovered_in"))
        else:
            row["why_not_found"] = ("no App Store URL in the reference (Android-only or not verified)"
                                    if not r.get("app_store_url") else "not in any chart the radar reads this run")
        rows.append(row)
    n = len(refs)
    out = {"generated_at": data["generated_at"], "reference_built_at": str(ref["built_at"]), "strict_window": strict,
           "n": n, "found": found, "placed_ok": ok,
           "recall_found": round(found / n, 3), "recall_placed": round(ok / n, 3),
           # the radar reads the App Store only: recall on the reference items that have an App Store listing
           "n_app_store": sum(1 for r in refs if r.get("app_store_url")),
           "found_app_store": sum(1 for x, r in zip(rows, refs) if x["found"] and r.get("app_store_url")),
           "by_expected": {e: {"n": sum(1 for x in rows if x["expected"] == e),
                               "found": sum(1 for x in rows if x["expected"] == e and x["found"]),
                               "placed_ok": sum(1 for x in rows if x["expected"] == e and x.get("placed_ok"))}
                           for e in sorted({x["expected"] for x in rows})},
           "items": rows}
    (DATA / "recall.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(f"Recall vs press reference ({n} items{', strict window' if strict else ''}): "
          f"found {found}/{n} = {out['recall_found']:.0%} · in the expected section {ok}/{n} = {out['recall_placed']:.0%}")
    print(f"  on the {out['n_app_store']} reference items with an App Store listing (the radar reads the App Store "
          f"only): found {out['found_app_store']}/{out['n_app_store']} = {out['found_app_store'] / out['n_app_store']:.0%}")
    for e, v in out["by_expected"].items():
        print(f"  {e:14s} n={v['n']:2d}  found {v['found']:2d}  placed {v['placed_ok']:2d}")
    for x in rows:
        if x["found"]:
            print(f"  {'✓' if x.get('placed_ok') else '·'} {x['name'][:34]:34s} exp={x['expected']:13s} "
                  f"→ {x.get('section') or '-':16s} lever={x.get('lever')} fit={x.get('voodoo_fit')} "
                  + (f"({x['why_not'][:70]})" if x.get("why_not") else ""))
        else:
            print(f"  ✗ {x['name'][:34]:34s} exp={x['expected']:13s} not found: {x['why_not_found']}")


if __name__ == "__main__":
    main()
