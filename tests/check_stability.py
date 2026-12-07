"""Stability report between runs (8 Dec 2026).

    .venv/bin/python tests/check_stability.py [N]       # compare the last N runs (default: all in data/history)

Input: data/history/sections-*.json, one per run (written by pipeline/run.py). For each pair of consecutive runs and
each section: items kept / entered / left, Jaccard overlap of the item sets, and the largest score moves of the items
present in both. A change is EXPLAINED when the item's section or score parts changed for a recorded reason; this
script only measures — read PROGRESS.md for the rule changes between runs. Writes data/stability.json.

Reading it: a section that changes completely between two runs with no rule change and little new data is a sign of
noise (e.g. a threshold sitting on a jittery measure); changes right after a rule change are expected.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HIST = ROOT / "data" / "history"
SECTIONS = ("publishing", "studios_to_watch", "ma", "social", "relationships")


def load(p):
    d = json.loads(p.read_text())
    return d["generated_at"], {k: {i["id"]: i for i in (d["sections"].get(k) or {}).get("items", [])} for k in SECTIONS}


def main():
    files = sorted(HIST.glob("sections-*.json"))
    if len(sys.argv) > 1:
        files = files[-int(sys.argv[1]):]
    if len(files) < 2:
        print("Need at least 2 runs in data/history.")
        return
    runs = [load(f) for f in files]
    report = []
    for (t0, a), (t1, b) in zip(runs, runs[1:]):
        pair = {"from": t0, "to": t1, "sections": {}}
        print(f"\n{t0[:16]} → {t1[:16]}")
        for k in SECTIONS:
            A, B = set(a[k]), set(b[k])
            if not A and not B:
                continue
            j = len(A & B) / len(A | B)
            moves = sorted(((b[k][i]["section_score"] - a[k][i]["section_score"], b[k][i]["name"]) for i in A & B
                            if a[k][i].get("section_score") is not None and b[k][i].get("section_score") is not None),
                           key=lambda x: -abs(x[0]))
            # where did the leavers go?
            gone = []
            for i in A - B:
                where = next((s for s in SECTIONS if i in b[s]), None)
                gone.append(f"{a[k][i]['name'][:28]} → {where or 'no section'}")
            pair["sections"][k] = {"before": len(A), "after": len(B), "kept": len(A & B), "jaccard": round(j, 2),
                                   "entered": [b[k][i]["name"] for i in B - A], "left": gone,
                                   "max_score_moves": [{"name": n, "delta": d} for d, n in moves[:3]]}
            print(f"  {k:17s} {len(A)}→{len(B)} kept {len(A & B)} · overlap {j:.0%}"
                  + (f" · in: {', '.join(n[:24] for n in pair['sections'][k]['entered'])}" if B - A else "")
                  + (f" · out: {'; '.join(gone)}" if gone else "")
                  + (f" · biggest move {moves[0][1][:24]} {moves[0][0]:+d}" if moves and moves[0][0] else ""))
        report.append(pair)
    allj = [s["jaccard"] for p in report for s in p["sections"].values()]
    summary = {"runs": len(runs), "pairs": len(report), "mean_overlap": round(sum(allj) / len(allj), 2) if allj else None}
    print(f"\n{summary['runs']} runs, mean overlap per section between consecutive runs: {summary['mean_overlap']:.0%}")
    (ROOT / "data" / "stability.json").write_text(json.dumps({"summary": summary, "pairs": report}, indent=1,
                                                              ensure_ascii=False))


if __name__ == "__main__":
    main()
