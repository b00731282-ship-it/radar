"""Rule tests for the Voodoo Fit scoring (phase 2 validation). Fabricated items only, no network, no LLM.

    .venv/bin/python -m unittest tests/test_scoring.py -v

Every threshold is read from config/*.yaml, so the tests check the rules, not hard-coded numbers.
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

from common import load_config  # noqa: E402
from publishers import chart_lever, classify, established_app_override, funding_for, ticket  # noqa: E402
from score import (acquirability, fast_riser, funding_tag, momentum, rank, score_all,  # noqa: E402
                   select_top)

CFG = load_config("scoring.yaml")
KNOWN = load_config("known_publishers.yaml")
PORTFOLIO = load_config("voodoo_portfolio.yaml")
TCFG = CFG["tickets"]
LEVERS = CFG["chart_levers"]
PS = CFG["publisher_scale"]


def llm(lever="M&A", category="casual/puzzle game", relevant=True, monet="medium", owner="small"):
    return {"relevant": relevant, "category": category, "category_why": "test", "one_liner": "test app",
            "monetization": {"level": monet, "why": "test"}, "owner_scale": {"level": owner, "why": "test"},
            "voodoo_lever": lever, "why_voodoo": "test"}


def item(name="Test", source="appstore", feed="studios", charts=None, discovery=None, genres=("Games",),
         publisher="Test Studio", pd=None, funding=None, velocity=None, rating=None, llm_=None, hn_points=None):
    charts = {"us-games": {"rank": 5}} if charts is None else charts
    return {
        "id": f"{source}:{name}", "name": name, "tagline": "", "source": source, "feed": feed,
        "also_seen_in": [], "source_url": "https://example.test", "publisher": publisher,
        "metrics": {"charts": charts, "discovery_charts": discovery or {}, "total_funding_usd":
                    (funding or {}).get("total_usd"), "headcount": None, "chart_rank_delta_7d": None,
                    "hn_points": hn_points},
        "_extra": {"genres": list(genres)}, "publisher_data": pd, "funding": funding,
        "velocity": velocity, "rating": rating, "llm": llm_ or llm(),
    }


def pdata(apps=4, total=10000, best=8000, scale=None, seller="Test Studio"):
    s = {"apps_count": apps, "ratings_total": total, "max_app_ratings": best, "top_app_name": "Hit",
         "seller_name": seller, "artist_name": seller, "country": "US+GB+FR"}
    s.update(classify(s, PS, KNOWN, PORTFOLIO))
    if scale:
        s["scale"] = scale
    return s


class TestLevers(unittest.TestCase):
    def lever(self, s, it=None, funding=None):
        it = it or item()
        it["funding"] = funding
        return chart_lever(it, s, LEVERS, TCFG)["lever"]

    def test_publishing_small_studio_no_hit(self):
        pub = LEVERS["publishing"]
        s = pdata(apps=pub["max_apps"], total=pub["max_ratings_total"], best=LEVERS["ma"]["min_hit_ratings"] - 1)
        self.assertIn(s["scale"], ("indie", "small"))
        self.assertEqual(self.lever(s), "Publishing")

    def test_ma_real_hit_small_catalogue(self):
        s = pdata(apps=LEVERS["ma"]["max_apps"], total=90000, best=LEVERS["ma"]["min_hit_ratings"])
        self.assertEqual(self.lever(s), "M&A")

    def test_no_clear_lever_hit_but_large_catalogue(self):
        s = pdata(apps=LEVERS["ma"]["max_apps"] + 1, total=90000, best=LEVERS["ma"]["min_hit_ratings"])
        self.assertEqual(self.lever(s), "No clear Voodoo lever")

    def test_market_signal_giant(self):
        s = pdata(apps=PS["mid"]["max_apps"] + 1, total=PS["mid"]["max_ratings_total"] + 1, best=10 ** 6)
        self.assertEqual(s["scale"], "giant")
        self.assertEqual(self.lever(s), "Market signal")

    def test_market_signal_known_group(self):
        s = pdata(apps=2, total=1000, best=900, seller="Tencent Mobile International Limited")
        self.assertEqual(s["scale"], "known_group")
        self.assertEqual(self.lever(s), "Market signal")

    def test_funded_studio_never_publishing(self):
        pub = LEVERS["publishing"]
        s = pdata(apps=2, total=1000, best=900)
        f = {"total_usd": TCFG["publishing_max_funding_usd"], "ticket": "mid ticket"}
        self.assertEqual(self.lever(s, funding=f), "M&A")
        f_small = {"total_usd": TCFG["publishing_max_funding_usd"] - 1, "ticket": "small ticket"}
        self.assertEqual(self.lever(s, funding=f_small), "Publishing")
        self.assertLessEqual(s["ratings_total"], pub["max_ratings_total"])

    def test_non_game_app_is_ma(self):
        s = pdata(apps=1, total=11000, best=11000)
        it = item(charts={"us-overall": {"rank": 3}}, genres=("Social Networking",))
        self.assertEqual(self.lever(s, it), "M&A")

    def test_social_app_takes_social(self):
        it = item(charts={"us-overall": {"rank": 3}}, genres=("Social Networking",),
                  llm_=llm(lever="M&A", category="social app"))
        it["publisher_data"] = pdata(apps=1, total=11000, best=11000)
        it["publisher_data"]["lever_rule"] = {"lever": "M&A", "why": "non-game"}
        score_all([it])
        self.assertIsNotNone(it["lever_rule_violation"])     # generic M&A on a social app is refused
        it2 = copy.deepcopy(it)
        it2["llm"]["voodoo_lever"] = "Social"
        score_all([it2])
        self.assertIsNone(it2["lever_rule_violation"])

    def test_established_non_game_app_market_signal(self):
        ea = LEVERS["established_app"]
        it = item(charts={"us-overall": {"rank": 3}}, genres=("Social Networking",))
        rule = {"lever": "M&A", "why": "x"}
        out = established_app_override(it, rule, ea["min_age_days"] + 1, ea["min_ratings"] + 1, ea)
        self.assertEqual(out["lever"], "Market signal")
        self.assertEqual(established_app_override(it, rule, ea["min_age_days"], ea["min_ratings"] + 1, ea), rule)
        self.assertEqual(established_app_override(it, rule, ea["min_age_days"] + 1, ea["min_ratings"], ea), rule)
        game = item(charts={"us-games": {"rank": 3}})
        self.assertEqual(established_app_override(game, rule, 5000, 10 ** 7, ea), rule)   # games are exempt


class TestTickets(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(ticket(None, TCFG), "unknown")
        self.assertEqual(ticket(TCFG["small_below_usd"] - 1, TCFG), "small ticket")
        self.assertEqual(ticket(TCFG["small_below_usd"], TCFG), "mid ticket")
        self.assertEqual(ticket(TCFG["large_above_usd"], TCFG), "mid ticket")
        self.assertEqual(ticket(TCFG["large_above_usd"] + 1, TCFG), "large ticket (BeReal-scale)")

    def test_funding_yaml_lookup(self):
        f = funding_for("Circle Games Teknoloji Anonim Sirketi", load_config("funding.yaml"), TCFG)
        self.assertEqual((f["status"], f["ticket"]), ("verified", "mid ticket"))
        f = funding_for("Unknown Studio Ltd", load_config("funding.yaml"), TCFG)
        self.assertEqual(f["status"], "not_checked")


class TestTags(unittest.TestCase):
    def scored(self, **kw):
        it = item(**kw)
        score_all([it])
        return it

    def test_pre_funding_and_bootstrapped(self):
        c = CFG["funding_tags"]
        searched = {"status": "searched_none", "total_usd": None, "ticket": "unknown"}
        self.assertEqual(funding_tag({"publisher_data": {"scale": "small"}, "funding": searched}, c), c["pre_funding"])
        self.assertEqual(funding_tag({"publisher_data": {"scale": "mid"}, "funding": searched}, c), c["bootstrapped"])
        self.assertIsNone(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": "not_checked"}}, c))
        self.assertIsNone(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": "verified"}}, c))

    def test_funding_tag_changes_neither_score_nor_eligibility(self):
        base = dict(pd=pdata(apps=3, total=5000, best=4000), llm_=llm(lever="Publishing", owner="small"))
        a = self.scored(funding={"status": "not_checked", "total_usd": None, "ticket": "unknown"}, **copy.deepcopy(base))
        b = self.scored(funding={"status": "searched_none", "total_usd": None, "ticket": "unknown"}, **copy.deepcopy(base))
        self.assertIn(CFG["funding_tags"]["pre_funding"], b["tags"])
        self.assertEqual((a["score"]["total"], a["top_eligible"]), (b["score"]["total"], b["top_eligible"]))

    def test_fast_riser(self):
        m = CFG["momentum"]
        young = {"days_since_release": m["velocity_recent_days"], "ratings_per_day": m["velocity_strong_ratings_per_day"]}
        self.assertTrue(fast_riser(item(velocity=young), m))
        self.assertTrue(fast_riser(item(velocity={"days_since_release": 10, "ratings_per_day": 1,
                                                  "chart_rank_delta_prev": m["velocity_strong_climb_since_prev_run"]}), m))
        self.assertFalse(fast_riser(item(velocity={**young, "days_since_release": m["velocity_recent_days"] + 1}), m))
        self.assertFalse(fast_riser(item(velocity={**young, "ratings_per_day": m["velocity_strong_ratings_per_day"] - 1}), m))
        app = item(charts={"us-overall": {"rank": 2}}, genres=("Social Networking",), velocity=young)
        self.assertFalse(fast_riser(app, m))                                  # games only
        it = self.scored(velocity=young)
        self.assertIn("fast riser", it["tags"])

    def test_low_rating_is_alert_only(self):
        t = CFG["ratings"]["low_rating_alert"]
        low = self.scored(rating={"weighted": t - 0.01})
        ok = self.scored(rating={"weighted": t})
        self.assertIn("low rating", low["tags"])
        self.assertNotIn("low rating", ok["tags"])
        self.assertEqual(low["score"]["total"], ok["score"]["total"])

    def test_early_prototype_cap_70(self):
        cap = CFG["ranking"]["early_prototype_cap"]
        it = self.scored(source="hackernews", charts={}, hn_points=5000, publisher=None,
                         llm_=llm(lever="Publishing", category="hybrid-casual game", monet="high", owner="indie"))
        self.assertIn("early prototype", it["tags"])
        self.assertEqual(it["score"]["total"], cap)
        self.assertGreater(it["score"]["uncapped_total"], cap)


class TestExclusions(unittest.TestCase):
    def test_voodoo_portfolio_not_scored(self):
        it = item(publisher="Voodoo")
        score_all([it])
        self.assertEqual(it["voodoo_portfolio"], "Voodoo")
        self.assertIsNone(it["score"])
        self.assertFalse(it["top_eligible"])
        lookalike = item(publisher="Voodoo Doll Games")   # exact match only
        score_all([lookalike])
        self.assertIsNone(lookalike["voodoo_portfolio"])

    def test_real_money_gaming(self):
        it = item(name="Mahjong Rumble: Win Real Cash")
        score_all([it])
        self.assertIn("real-money gaming", it["tags"])
        self.assertFalse(it["top_eligible"])
        by_pub = item(name="Solitaire", pd=pdata(seller="AviaGames Inc."))
        score_all([by_pub])
        self.assertIn("real-money gaming", by_pub["tags"])

    def test_market_signal_and_other_ma_ineligible(self):
        it = item(llm_=llm(lever="Market signal"))
        score_all([it])
        self.assertFalse(it["top_eligible"])
        other = item(llm_=llm(lever="M&A", category="other"))
        score_all([other])
        self.assertIn("category 'other'", other["exclusion"])

    def test_min_coverage(self):
        rk = CFG["ranking"]
        it = item(charts={}, source="producthunt", publisher=None, llm_=llm(lever="New Apps", owner="unknown"))
        score_all([it])               # only category fit + monetization: 0.25 + 0.20 = 0.45
        self.assertLess(it["score"]["coverage"], rk["min_coverage_for_top"])
        self.assertIn("coverage", it["exclusion"])


class TestCaps(unittest.TestCase):
    def test_ai_estimate_cap_85(self):
        c = CFG["acquirability"]
        it = item(pd=None, llm_=llm(owner="indie"))
        out = acquirability(it, {"value": 100}, c)
        self.assertEqual(out["basis"], "ai_estimate")
        self.assertEqual(out["value"], c["ai_estimate_cap"])

    def test_strong_traction_floor_on_real_funding_only(self):
        c = CFG["acquirability"]
        it = item(pd=None, funding={"total_usd": 10 ** 10})
        self.assertEqual(acquirability(it, {"value": 90}, c)["value"], c["strong_traction_floor"])

    def test_old_discovery_app_capped_at_70(self):
        m = CFG["momentum"]
        old = item(charts={}, discovery={"kr-games": {"rank": 1}},
                   velocity={"days_since_release": m["discovery_lifetime_velocity_max_days"] + 1, "ratings_per_day": 5000})
        self.assertEqual(momentum(old, m)["value"], m["discovery_old_app_momentum_cap"])
        young = item(charts={}, discovery={"kr-games": {"rank": 1}},
                     velocity={"days_since_release": 30, "ratings_per_day": 5000})
        self.assertGreater(momentum(young, m)["value"], m["discovery_old_app_momentum_cap"])
        recent = item(charts={}, discovery={"kr-games": {"rank": 1}},
                      velocity={"days_since_release": 999, "ratings_per_day": 5000,
                                "recent": {"ratings_per_day": 5000, "interval_days": 2}})
        self.assertGreater(momentum(recent, m)["value"], m["discovery_old_app_momentum_cap"])   # recent: no cap


class TestDiversity(unittest.TestCase):
    def eligible(self, n, score, **kw):
        out = []
        for k in range(n):
            it = {"name": f"{kw.get('source', 'appstore')}-{kw.get('category', 'c')}-{k}-{score}",
                  "score": {"total": score - k}, "top_eligible": True, "tags": kw.get("tags", []),
                  "category": kw.get("category", f"cat{k}"), "source": kw.get("source", "appstore"),
                  "feed": kw.get("feed", "studios"), "voodoo_lever": kw.get("lever", "Publishing"),
                  "metrics": {"charts": kw.get("charts", {})}, "publisher": kw.get("publisher", f"pub{k}{score}"),
                  "publisher_data": kw.get("pd", {"x": 1})}
            out.append(it)
        return out

    def test_max_3_show_hn(self):
        hn = self.eligible(6, 99, source="hackernews", tags=["early prototype"], publisher=None, pd=None)
        top = select_top(hn + self.eligible(10, 50), 10, CFG)
        self.assertEqual(sum(1 for i in top if i["source"] == "hackernews"), 3)

    def test_max_5_per_category(self):
        same = self.eligible(8, 99, category="casual/puzzle game")
        top = select_top(same + self.eligible(10, 50), 10, CFG)
        self.assertEqual(sum(1 for i in top if i["category"] == "casual/puzzle game"),
                         CFG["ranking"]["diversity"]["max_per_category"])

    def test_one_item_per_publisher(self):
        same_pub = self.eligible(3, 99, publisher="Combo")
        top = select_top(same_pub + self.eligible(10, 50), 10, CFG)
        self.assertEqual(sum(1 for i in top if i["publisher"] == "Combo"), 1)

    def test_prototype_never_ahead_of_chart_ma(self):
        proto = self.eligible(1, 70, source="hackernews", tags=["early prototype"], publisher=None, pd=None)
        ma = self.eligible(1, 60, lever="M&A", charts={"us-games": {"rank": 9}})
        order = rank(proto + ma)
        self.assertEqual(order[0]["voodoo_lever"], "M&A")


if __name__ == "__main__":
    unittest.main(verbosity=2)
