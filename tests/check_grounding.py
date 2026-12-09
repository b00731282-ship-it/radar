"""Phase 2 validation (c): zero invention. For 10 random "why it matters" sentences and the Trend of the week,
list every number and proper name cited with the input field it comes from; flag anything without a source.

    .venv/bin/python tests/check_grounding.py [seed]

The LLM input is rebuilt with enrich._llm_input and checked against the cache key, which proves it is exactly what
was sent. Numbers match when equal within ±6% (the model rounds, e.g. 8,778 → "~8.8k"). Names match when they
appear in the input, or in the fixed Voodoo context of the system prompt.
"""
import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
from common import DATA  # noqa: E402
from enrich import MODEL, SYSTEM, _key, _llm_input  # noqa: E402
import enrich  # noqa: E402

DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
NUM = re.compile(r"(?<![\w.])\$?(\d[\d,]*(?:\.\d+)?)\s*([kKmMbB](?![A-Za-z]))?")   # "#61 KR" is not 61k
NAME = re.compile(r"\b[A-Z][\w'’&.-]*(?:\s+[A-Z0-9][\w'’&.-]*)*")
STOP = {"A", "An", "The", "This", "That", "Its", "It", "Their", "Both", "Two", "One", "No", "Strong", "Thin", "Input",
        "Indie", "Small", "Tiny", "Studio", "Publisher", "Note", "While", "With", "As", "But", "Based", "All", "Despite"}


def nums(text):
    out = [(d, d) for d in DATE.findall(text)]          # ISO dates are checked as whole strings
    text = DATE.sub(" ", text)
    for m in NUM.finditer(text):
        raw, suf = m.group(1).replace(",", ""), (m.group(2) or "").lower()
        try:
            v = float(raw) * {"k": 1e3, "m": 1e6, "b": 1e9, "": 1}[suf]
        except ValueError:
            continue
        out.append((m.group(0).strip(), v))
    return out


def flat(d, prefix=""):
    if isinstance(d, dict):
        for k, v in d.items():
            yield (f"{prefix}.{k}" if prefix else k) + " (key)", k
            yield from flat(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(d, list):
        for k, v in enumerate(d):
            yield from flat(v, f"{prefix}[{k}]")
    else:
        yield prefix, d


def num_source(v, fields):
    if isinstance(v, str):                                # ISO date
        return next((p for p, val in fields if isinstance(val, str) and v in val), None)
    for path, val in fields:
        cands = [val] if isinstance(val, (int, float)) and not isinstance(val, bool) else \
            [x for _, x in nums(str(val))] if isinstance(val, str) else []
        for c in cands:
            if isinstance(c, str):
                continue
            if c == v or (c and abs(c - v) / abs(c) <= 0.06) or (c >= 1e5 and abs(c / 1e6 - v) / max(v, 1e-9) <= 0.06) \
                    or (v >= 1e5 and c and abs(v / 1e6 - c) / abs(c) <= 0.06):     # "$7M" vs a value in millions
                return path
    return None


def name_source(n, fields, context):
    low = n.lower().rstrip("'’s").rstrip("’'")
    for path, val in fields:
        if isinstance(val, str) and low in val.lower():
            return path
    return "prompt (Voodoo context)" if low in context.lower() else None


COUNTRY_NAMES = {"Vietnam": "VN", "Turkey": "TR", "Türkiye": "TR", "Korea": "KR", "South Korea": "KR",
                 "France": "FR", "United States": "US", "US": "US", "UK": "GB", "Britain": "GB",
                 "Korean": "KR", "Turkish": "TR", "Vietnamese": "VN", "French": "FR", "British": "GB", "American": "US"}


def check(text, fields, context, label):
    print(f"\n── {label}\n   « {text} »")
    bad = 0
    for raw, v in nums(text):
        src = num_source(v, fields)
        bad += src is None
        print(f"   number {raw:>12}  ←  {src or '!! NO SOURCE'}")
    for sent in re.split(r"(?<=[.!?:;])\s+", text):
        for k, m in enumerate(NAME.finditer(sent)):
            n = re.split(r"[’']s?\s", m.group(0).strip(" ."))[0].strip(" ’'")   # "Agave Games' Seed" → "Agave Games"
            if (m.start() == 0 and n.split()[0] in STOP) or n in STOP or len(n) < 2 or n[0].isdigit():
                continue
            src = name_source(n, fields, context)
            if src is None and n in COUNTRY_NAMES:     # "Vietnam" restates the code "vn" given in the input
                code = name_source(COUNTRY_NAMES[n], fields, context)
                src = f"{code} (country code {COUNTRY_NAMES[n]})" if code else None
            bad += src is None
            print(f"   name   {n[:40]:>12}  ←  {src or '!! NO SOURCE (review)'}")
    return bad


seed = int(sys.argv[1]) if len(sys.argv) > 1 else 7
items = json.loads((DATA / "items.json").read_text())["items"]
cache = json.loads((DATA / "cache" / "enrich.json").read_text())
pool = [i for i in items if i.get("relevant") and i.get("why_voodoo")]
sample = random.Random(seed).sample(pool, min(10, len(pool)))
unsourced, proven = 0, 0
for i in sample:
    it = dict(i)
    if it.get("tagline_is_ai"):          # the AI one-liner is written after the call: not part of the input
        it["tagline"] = ""
    p = _llm_input(it)
    hit = cache.get(i["id"])
    keys = [_key(p)] + [_key(p, v) for v in enrich.CARRY_OVER_ANY_FROM]
    sent_t = (i.get("llm") or {}).get("traction_sent")
    # traction reused "as of" its date: the input sent = today's payload with the traction block sent that day
    is_sent = bool(hit) and (hit.get("key") in keys or (sent_t is not None and
                                                         hit.get("traction_key") in {_key(enrich._without_traction(p), v) for v in (enrich.PROMPT_VERSION, "v13")}))
    sent_p = (i.get("llm") or {}).get("input_sent")      # 8 Dec 2026: the exact payload is stored with the why
    if sent_p is not None:
        # proven with the prompt version that produced the cached result (v16 bump, 9 Dec 2026: v15 carried over)
        p, is_sent = sent_p, bool(hit) and hit.get("key") in {_key(sent_p, v) for v in
                                                              (enrich.PROMPT_VERSION, (hit.get("data") or {}).get("prompt_version")) if v}
    proven += is_sent
    if sent_t is not None and sent_p is None:
        p = {**p, "traction_measured": sent_t}
    fields = list(flat(p))
    unsourced += check(i["why_voodoo"], fields, SYSTEM, f"{i['name'][:40]} [{i['source']}] "
                       f"(input = cached payload: {'yes' if is_sent else 'NO'})")

week = sorted((DATA / "digest").glob("trend-*.json"))[-1]
d = json.loads(week.read_text())
unsourced += check(d["text"], list(flat(d["facts"])), "", f"Trend of the week {d['week']} (input = facts)")
print(f"\nInputs proven identical to what was sent: {proven}/10 · items without a source: {unsourced}")
sys.exit(1 if unsourced else 0)
