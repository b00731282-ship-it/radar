"""A --no-fetch run must give exactly the result of the fetch run it replays (bug of 8 Dec 2026: 40 App Store games
lost their velocity and the Google Play calibration fell from 143 to 104 pairs).

    .venv/bin/python -m unittest tests/test_no_fetch.py -v

1. ClockTest (no data, no network): the run clock pinned by run.py drives utcnow / now_iso / today.
2. ReplayTest (needs data/ingested.json and data/items.json written by the LAST FETCH run): copies the fetch run's
   outputs, runs `run.py --no-fetch --offline --top 0` (no network, no LLM call: a replay must be served entirely by
   the caches), compares every item field the sections and scores depend on, and the calibration pairs; the fetch
   run's files are put back whatever the outcome.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pipeline"))
DATA = ROOT / "data"
OUTPUTS = ("items.json", "status.json", "play_calibration.json", "sections.json")
FIELDS = ("velocity", "play_velocity", "publisher_data", "prefilter", "owner", "funding", "score", "section",
          "tags", "voodoo_lever", "traction_scope", "rank_trend", "best_rank_7d", "why_voodoo", "exclusion",
          "top_eligible", "play", "play_publisher", "studio")


class ClockTest(unittest.TestCase):
    def test_pinned_clock(self):
        import common
        t = datetime(2026, 12, 8, 17, 23, 30, tzinfo=timezone.utc)
        common.set_clock(t)
        try:
            self.assertEqual(common.utcnow(), t)
            self.assertEqual(common.now_iso(), "2026-12-08T17:23:30+00:00")
            self.assertEqual(common.today(), t.astimezone().date())
        finally:
            common.set_clock(None)
        self.assertGreater(common.utcnow(), t)


def _in_section(p):
    """9 Dec 2026 (user's choice): funding is searched for the section entrants of each round of the section loop.
    The fetch run first sees Sonnet's classification, then Opus's; a replay finds Opus's result in the cache for the
    same input and uses it from the start. An app that Sonnet put in a section and Opus took out was searched in the
    fetch run only, so outside the sections its funding metadata ("searched") may differ; sections and every other
    field must still be identical, and the funding of every app in a section too."""
    return bool((p.get("section") or {}).get("section"))


def _project(items):
    return {i["id"]: {k: i.get(k) for k in FIELDS} for i in items}


class ReplayTest(unittest.TestCase):
    def test_no_fetch_equals_fetch_run(self):
        if not (DATA / "ingested.json").exists():
            self.skipTest("data/ingested.json missing: run pipeline/run.py with fetch first")
        status = json.loads((DATA / "status.json").read_text())
        if status.get("replay"):
            self.skipTest("data/items.json comes from a replay: run pipeline/run.py with fetch first")
        ing_as_of = json.loads((DATA / "ingested.json").read_text())["as_of"]
        ref = json.loads((DATA / "items.json").read_text())
        self.assertEqual(ref.get("as_of"), ing_as_of, "items.json and ingested.json are not from the same run")
        ref_cal = json.loads((DATA / "play_calibration.json").read_text())
        keep = Path(tempfile.mkdtemp())
        for f in OUTPUTS:
            if (DATA / f).exists():
                shutil.copy2(DATA / f, keep / f)
        try:
            r = subprocess.run([sys.executable, str(ROOT / "pipeline" / "run.py"), "--no-fetch", "--offline",
                                "--top", "0"], cwd=ROOT, capture_output=True, text=True, timeout=1200)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
            new = json.loads((DATA / "items.json").read_text())
            new_cal = json.loads((DATA / "play_calibration.json").read_text())
        finally:
            for f in OUTPUTS:
                if (keep / f).exists():
                    shutil.copy2(keep / f, DATA / f)
            shutil.rmtree(keep, ignore_errors=True)
        self.assertEqual(new["as_of"], ref["as_of"])
        a, b = _project(ref["items"]), _project(new["items"])
        self.assertEqual(sorted(a), sorted(b), "not the same items")
        diffs = {}
        for iid in a:
            for k in FIELDS:
                if k == "funding" and not (_in_section(a[iid]) or _in_section(b[iid])):
                    continue              # funding is compared on section entrants only (see _in_section)
                if a[iid][k] != b[iid][k]:
                    diffs.setdefault(k, []).append(iid)
        self.assertEqual({k: (len(v), v[:3]) for k, v in diffs.items()}, {}, "fields that differ (count, examples)")
        self.assertEqual(len(new_cal), len(ref_cal), "Google Play calibration pairs")
        self.assertEqual(new_cal, ref_cal)
        app_vel = lambda items: sum(1 for i in items if i["source"] == "appstore" and i.get("velocity"))
        self.assertEqual(app_vel(new["items"]), app_vel(ref["items"]), "App Store items with a velocity")


if __name__ == "__main__":
    unittest.main()
