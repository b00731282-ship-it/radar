"""Phase 2 validation (b): re-check 10 random App Store items (3 from the top 10) live on the iTunes Lookup API.

    .venv/bin/python tests/check_accuracy.py [seed]

Compares, per item: ratings summed over US+GB+FR, weighted rating, sellerName. Ratings grow between the run and
this check, so a small positive drift is expected; the report shows it in % and flags anything else.
"""
import json
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from common import DATA, http_json, load_config  # noqa: E402
from sections import build  # noqa: E402

seed = int(sys.argv[1]) if len(sys.argv) > 1 else 7
items = json.loads((DATA / "items.json").read_text())["items"]
ccs = load_config("scoring.yaml")["publisher_scale"]["storefronts"]
top = [i for v in build(items).values() for i in v if i.get("rating")]   # every section item
pool = [i for i in items if i.get("rating") and i not in top]
rnd = random.Random(seed)
sample = rnd.sample(top, 3) + rnd.sample(pool, 7)

live = {}
ids = ",".join(str(i["_extra"]["app_id"]) for i in sample)
for cc in ccs:
    for r in http_json("https://itunes.apple.com/lookup", params={"id": ids, "country": cc}).get("results", []):
        e = live.setdefault(str(r["trackId"]), {"n": {}, "avg": {}, "seller": r.get("sellerName")})
        e["n"][cc] = int(r.get("userRatingCount") or 0)
        if r.get("averageUserRating") is not None:
            e["avg"][cc] = float(r["averageUserRating"])
    time.sleep(3.2)

rows, ko = [], 0
for i in sample:
    aid = str(i["_extra"]["app_id"])
    st, lv = i["rating"], live.get(aid)
    if not lv:
        rows.append((i["name"], "NOT FOUND LIVE", "", "", "KO")); ko += 1
        continue
    n_live = sum(lv["n"].values())
    w = {c: lv["n"][c] for c in lv["avg"] if lv["n"].get(c)}
    r_live = round(sum(lv["avg"][c] * n for c, n in w.items()) / sum(w.values()), 2) if w else None
    seller_ok = lv["seller"] == (i.get("publisher_data") or {}).get("seller_name", lv["seller"])
    drift = (n_live - st["ratings_count"]) / max(st["ratings_count"], 1) * 100
    r_diff = None if (r_live is None or st["weighted"] is None) else round(r_live - st["weighted"], 2)
    ok = seller_ok and -0.5 <= drift <= 5 and (r_diff is None or abs(r_diff) <= 0.05)
    ko += not ok
    rows.append((i["name"][:30], f"{st['ratings_count']:,} → {n_live:,} ({drift:+.2f}%)",
                 f"{st['weighted']} → {r_live} ({r_diff:+.2f})" if r_diff is not None else f"{st['weighted']} → {r_live}",
                 "same" if seller_ok else f"DIFF: {lv['seller']}", "OK" if ok else "KO", "top10" if i in top else ""))
for r in rows:
    print(" | ".join(str(x) for x in r))
print(f"\n{len(sample) - ko}/{len(sample)} OK (tolerance: ratings drift -0.5%..+5%, rating ±0.05, same sellerName)")
sys.exit(1 if ko else 0)
