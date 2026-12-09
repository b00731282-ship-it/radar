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
        s = pdata(apps=6, total=40000, best=LEVERS["ma"]["min_hit_ratings"])     # exactly 100k is not "more than"
        self.assertIn(s["scale"], ("indie", "small"))
        self.assertEqual(self.lever(s), "Publishing")

    def test_publishing_lever_text_follows_funding_status(self):
        # 9 Dec 2026: "no funding round found" only for no_rounds; any other missing amount is "funding unknown"
        s = pdata(apps=6, total=40000, best=LEVERS["ma"]["min_hit_ratings"])
        why = lambda f: (lambda it: (it.update(funding=f), chart_lever(it, s, LEVERS, TCFG))[1])(item())["why"]
        for f in (None, {"status": "not_checked", "total_usd": None}, {"status": "unknown", "total_usd": None}):
            self.assertIn("funding unknown", why(f))
            self.assertNotIn("no funding", why(f))
        self.assertIn("no funding round found", why({"status": "no_rounds", "total_usd": None}))
        self.assertIn("$1.00M raised", why({"status": "verified", "total_usd": 1e6}))

    def test_ma_real_hit_small_catalogue(self):
        s = pdata(apps=LEVERS["ma"]["max_apps"], total=200000, best=LEVERS["ma"]["min_hit_ratings"] + 1)
        self.assertEqual(self.lever(s), "M&A")

    def test_no_clear_lever_hit_but_large_catalogue(self):
        s = pdata(apps=LEVERS["ma"]["max_apps"] + 1, total=200000, best=LEVERS["ma"]["min_hit_ratings"] + 1)
        self.assertEqual(self.lever(s), "No clear Voodoo lever")

    def test_market_signal_giant(self):
        s = pdata(apps=PS["mid"]["max_apps"] + 1, total=PS["mid"]["max_ratings_total"] + 1, best=10 ** 6)
        self.assertEqual(s["scale"], "giant")
        self.assertEqual(self.lever(s), "Market signal")

    def test_market_signal_known_group(self):
        s = pdata(apps=2, total=1000, best=900, seller="Tencent Mobile International Limited")
        self.assertEqual(s["scale"], "known_group")
        self.assertEqual(self.lever(s), "Market signal")

    def test_publishing_needs_less_than_5m_raised(self):
        cap = LEVERS["publishing"]["max_funding_usd"]
        s = pdata(apps=2, total=1000, best=900)
        self.assertEqual(self.lever(s, funding={"total_usd": cap - 1, "ticket": "small ticket"}), "Publishing")
        self.assertEqual(self.lever(s, funding={"total_usd": cap, "ticket": "small ticket"}), "No clear Voodoo lever")
        self.assertEqual(self.lever(s, funding=None), "Publishing")                 # none / unknown qualifies
        mid = pdata(apps=30, total=500000, best=90000)
        self.assertEqual(mid["scale"], "mid")
        self.assertEqual(self.lever(mid), "No clear Voodoo lever")                 # no hit, not small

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
        searched = {"status": "no_rounds", "total_usd": None, "ticket": "unknown"}
        self.assertEqual(funding_tag({"publisher_data": {"scale": "small"}, "funding": searched}, c), c["pre_funding"])
        self.assertEqual(funding_tag({"publisher_data": {"scale": "mid"}, "funding": searched}, c), c["bootstrapped"])
        self.assertIsNone(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": "not_checked"}}, c))
        self.assertIsNone(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": "not_in_specter"}}, c))
        self.assertIsNone(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": "verified"}}, c))

    def test_funding_tag_changes_neither_score_nor_eligibility(self):
        base = dict(pd=pdata(apps=3, total=5000, best=4000), llm_=llm(lever="Publishing", owner="small"))
        a = self.scored(funding={"status": "not_checked", "total_usd": None, "ticket": "unknown"}, **copy.deepcopy(base))
        b = self.scored(funding={"status": "no_rounds", "total_usd": None, "ticket": "unknown"}, **copy.deepcopy(base))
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
        self.assertFalse(other["top_eligible"])            # out-of-scope category → no clear lever
        self.assertEqual(other["voodoo_lever"], "No clear Voodoo lever")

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
                  "publisher_data": kw.get("pd", {"x": 1}), "owner": {"status": "resolved"}}
            out.append(it)
        return out

    def test_max_3_show_hn(self):
        hn = self.eligible(6, 99, source="hackernews", tags=["early prototype"], publisher=None, pd=None)
        top = select_top(hn + self.eligible(10, 90), 10, CFG)
        self.assertEqual(sum(1 for i in top if i["source"] == "hackernews"), 3)

    def test_max_5_per_category(self):
        same = self.eligible(8, 99, category="casual/puzzle game")
        top = select_top(same + self.eligible(10, 90), 10, CFG)
        self.assertEqual(sum(1 for i in top if i["category"] == "casual/puzzle game"),
                         CFG["ranking"]["diversity"]["max_per_category"])

    def test_one_item_per_publisher(self):
        same_pub = self.eligible(3, 99, publisher="Combo")
        top = select_top(same_pub + self.eligible(10, 90), 10, CFG)
        self.assertEqual(sum(1 for i in top if i["publisher"] == "Combo"), 1)

    def test_prototype_never_ahead_of_chart_ma(self):
        proto = self.eligible(1, 70, source="hackernews", tags=["early prototype"], publisher=None, pd=None)
        ma = self.eligible(1, 60, lever="M&A", charts={"us-games": {"rank": 9}})
        order = rank(proto + ma)
        self.assertEqual(order[0]["voodoo_lever"], "M&A")


class TestOwnerRules(unittest.TestCase):
    """Analyst-review rules (7 Dec 2026): owner gate, Singapore/HK, strategic round, foreign contact domain,
    top-grossing signal, owner-first funding."""

    def scored(self, owner, lever="M&A", rounds=None, grossing=None, why="test"):
        pd = pdata(apps=4, total=60000, best=30000)
        pd["lever_rule"] = {"lever": lever, "why": "test"}
        f = {"status": "verified", "total_usd": 5e6, "ticket": "small ticket", "key_investors": [],
             "rounds": rounds or []} if rounds is not None else None
        it = item(pd=pd, funding=f, llm_=llm(lever=lever))
        it["llm"]["why_voodoo"] = why
        it["owner"] = owner
        it["metrics"]["top_grossing"] = grossing
        score_all([it])
        return it

    RES = {"status": "resolved", "owner": "Test Group", "type": "independent", "country": "Türkiye"}

    def test_unresolved_owner_kept_out_and_tagged(self):
        it = self.scored({"status": "unresolved", "owner": "unresolved", "researched": True})
        self.assertFalse(it["top_eligible"])
        self.assertIn("owner unresolved", it["tags"])
        self.assertTrue(self.scored(dict(self.RES))["top_eligible"])

    def test_singapore_hk_named(self):
        it = self.scored({"status": "unresolved", "owner": "unresolved", "entity_country": "Singapore"})
        self.assertEqual(it["exclusion"], "Singapore entity without an identified owner")
        it = self.scored({"status": "unresolved", "owner": "unresolved",
                          "entity_country": "Hong Kong (mentioned on the seller's own pages)"})
        self.assertEqual(it["exclusion"], "Hong Kong entity without an identified owner")

    def test_strategic_round_blocks_ma_within_window(self):
        from datetime import date, timedelta
        recent = str(date.today() - timedelta(days=60))
        old = str(date.today() - timedelta(days=CFG["owner_rules"]["strategic_round"]["window_days"] + 30))
        it = self.scored(dict(self.RES), rounds=[{"date": recent, "lead": ["Tencent"], "amount_usd": 25e6}])
        self.assertIn("recently funded by strategic", it["tags"])
        self.assertIn("strategic Tencent", it["ma_block"])
        it = self.scored(dict(self.RES), rounds=[{"date": old, "lead": ["Tencent"], "amount_usd": 25e6}])
        self.assertIsNone(it["ma_block"])
        self.assertIn("strategic shareholder: Tencent", it["tags"])
        it = self.scored(dict(self.RES), rounds=[{"date": recent, "lead": ["Balderton Capital"], "amount_usd": 25e6}])
        self.assertIsNone(it["ma_block"])                   # a VC round ≤ 50M$ is no block
        it = self.scored(dict(self.RES), rounds=[{"date": recent, "lead": ["Balderton Capital"], "amount_usd": 70e6}])
        self.assertIn("$70M round", it["ma_block"])        # > 50M$ in 12 months, whatever the investor
        it = self.scored(dict(self.RES), rounds=[{"date": old, "lead": ["Balderton Capital"], "amount_usd": 70e6}])
        self.assertIsNone(it["ma_block"])

    def test_foreign_contact_domain_flag(self):
        from owners import foreign_contact_domains
        import copy
        # Fictitious addresses only (reserved domains: example.com, *.example). example.com is a listed third party;
        # webmail.example stands in for a mail provider in this test's own copy of the config.
        ocfg = copy.deepcopy(load_config("owners.yaml"))
        ocfg["evidence"]["generic_mail_domains"] = ocfg["evidence"]["generic_mail_domains"] + ["webmail.example"]
        ev = {"developer_site": "https://combo-studio.example/", "privacy_policy": "https://combo-studio.example/pp.html",
              "pages": {"privacy_policy": {"emails": ["contact@parent-studio.example", "x@webmail.example",
                                                      "dpo@example.com"]}}}
        self.assertEqual(foreign_contact_domains("Combo Yazilim Anonim Sirketi", ev, ocfg), ["parent-studio.example"])
        ev["pages"]["privacy_policy"]["emails"] = ["hi@combo-studio.example"]
        self.assertEqual(foreign_contact_domains("Combo Yazilim Anonim Sirketi", ev, ocfg), [])
        it = self.scored(dict(self.RES, foreign_contact_domains=["spykegames.com"]))
        self.assertIn("Contact email on another company's domain (spykegames.com)", it["tags"])
        from score import contact_domain_tag
        self.assertEqual(contact_domain_tag("spykegames.com", {"owner": "Spyke Games", "type": "label"}),
                         "Contact email on parent company domain (spykegames.com)")

    def test_top_grossing_is_a_hit_and_monetization_data(self):
        s = pdata(apps=1, total=900, best=900)
        self.assertEqual(chart_lever(item(), s, LEVERS, TCFG)["lever"], "Publishing")
        s["grossing_apps"] = [{"app_id": "1", "name": "Hit", "best_rank": 12, "country": "KR"}]
        r = chart_lever(item(), s, LEVERS, TCFG)
        self.assertEqual(r["lever"], "M&A")
        self.assertIn("top-grossing", r["why"])
        it = self.scored(dict(self.RES), grossing={"best_rank": 12, "country": "KR", "ranks": {"KR": 12}})
        self.assertEqual(it["score"]["monetization_headroom"]["basis"], "data")
        it = self.scored(dict(self.RES), grossing={"best_rank": 12, "country": "KR", "ranks": {"KR": 12}},
                         why="Publishing: small studio with no real hit yet.")
        self.assertFalse(it["top_eligible"])                # "no hit" wording on a grossing game is refused

    def test_solo_developer_never_ma(self):
        from publishers import individual_override
        s = pdata(apps=4, total=200000, best=150000)
        rule = chart_lever(item(), s, LEVERS, TCFG)
        self.assertEqual(rule["lever"], "M&A")
        solo = {"status": "resolved", "type": "individual", "owner": "Jane Doe"}
        self.assertEqual(individual_override(item(), rule, solo, s)["lever"], "Publishing")
        app = item(charts={"us-overall": {"rank": 3}}, genres=("Utilities",))
        self.assertEqual(individual_override(app, rule, solo, s)["lever"], "No clear Voodoo lever")
        self.assertEqual(individual_override(item(), rule, dict(solo, type="independent"), s)["lever"], "M&A")

    def test_dating_social_and_utility_out_of_scope(self):
        it = self.scored(dict(self.RES))
        it = item(pd=None, llm_=llm(lever="M&A", category="dating/friendship"), charts={})
        it["owner"] = dict(self.RES)
        score_all([it])
        self.assertEqual(it["voodoo_lever"], "Social")
        it = item(pd=None, llm_=llm(lever="M&A", category="consumer AI – utility"), charts={})
        score_all([it])
        self.assertEqual(it["voodoo_lever"], "No clear Voodoo lever")

    def test_monetization_na_without_grossing(self):
        it = self.scored(dict(self.RES))
        self.assertIsNone(it["score"]["monetization_headroom"]["value"])
        self.assertEqual(it["score"]["monetization_headroom"]["basis"], "n/a")

    def test_strategic_shareholder_tag_without_block(self):
        it = self.scored(dict(self.RES), rounds=[{"date": "2024-05-02", "lead": ["Moon Active"], "amount_usd": 50e6}])
        self.assertIn("strategic shareholder: Moon Active", it["tags"])
        self.assertNotIn("recently funded by strategic", it["tags"])
        self.assertTrue(it["top_eligible"])

    def test_variable_length_top(self):
        hi = self.scored(dict(self.RES))
        hi["score"]["total"] = 80
        lo = self.scored(dict(self.RES))
        lo["score"]["total"], lo["publisher"] = 65, "Other"
        no_owner = self.scored(dict(self.RES))
        no_owner["owner"], no_owner["publisher"], no_owner["score"]["total"] = {"status": "unresolved"}, "X", 90
        top = select_top([hi, lo, no_owner], 10, CFG)
        self.assertEqual(top, [hi])

    def test_sections_disjoint_and_never_padded(self):
        from sections import build
        from datetime import date, timedelta
        recent = str(date.today() - timedelta(days=30))

        def mk(name, lever, cat, total, owner="Studio", age=30, rounds=None, typ="independent"):
            pd = pdata(apps=3, total=5000, best=4000, seller=name)
            pd["lever_rule"] = {"lever": lever, "why": "t"}
            f = {"status": "verified", "total_usd": 1e6, "ticket": "small ticket", "key_investors": [],
                 "rounds": rounds} if rounds else None
            it = item(name=name, publisher=name, pd=pd, funding=f, llm_=llm(lever=lever, category=cat),
                      velocity={"days_since_release": age, "ratings_per_day": 300, "app_ratings": 9000})
            it["owner"] = {"status": "resolved", "owner": owner + name, "type": typ}
            score_all([it])
            it["score"]["total"] = it["score"]["total_ma"] = total
            return it
        items = [mk("A", "M&A", "casual/puzzle game", 80), mk("B", "M&A", "casual/puzzle game", 65),
                 mk("C", "M&A", "casual/puzzle game", 90, rounds=[{"date": recent, "lead": ["Tencent"], "amount_usd": 9e6}]),
                 mk("D", "Publishing", "hybrid-casual game", 60), mk("E", "Publishing", "hybrid-casual game", 60, age=200),
                 mk("F", "Social", "dating/friendship", 60)]
        secs = build(items, CFG, analyst={})
        self.assertEqual([i["name"] for i in secs["ma"]], ["A"])          # B below 70: not padded
        self.assertEqual([i["name"] for i in secs["relationships"]], ["C"])
        self.assertEqual([i["name"] for i in secs["publishing"]], ["D"])  # E is 200 days old
        self.assertEqual([i["name"] for i in secs["social"]], ["F"])
        names = [i["name"] for v in secs.values() for i in v]
        self.assertEqual(len(names), len(set(names)))

    def test_analyst_ko_and_web_only_social_excluded(self):
        from sections import build, has_mobile_app
        it = item(name="Web", publisher=None, pd=None, llm_=llm(lever="Social", category="social app"))
        it["source"], it["_extra"] = "hackernews", {"product_url": "https://www.example.com/"}
        self.assertFalse(has_mobile_app(it))
        it["_extra"]["product_url"] = "https://apps.apple.com/app/id1"
        self.assertTrue(has_mobile_app(it))
        pd = pdata(apps=3, total=5000, best=4000, seller="S")
        pd["lever_rule"] = {"lever": "Publishing", "why": "t"}
        g = item(name="G", publisher="S", pd=pd, llm_=llm(lever="Publishing", category="hybrid-casual game"),
                 velocity={"days_since_release": 10, "ratings_per_day": 300, "app_ratings": 3000})
        g["owner"] = {"status": "resolved", "owner": "S", "type": "independent"}
        score_all([g])
        self.assertEqual(len(build([g], CFG, analyst={})["publishing"]), 1)
        secs = build([g], CFG, analyst={g["id"]: "analyst verdict KO: local sim"})
        self.assertEqual(secs["publishing"], [])
        self.assertIn("analyst verdict KO", g["section"]["reason"])

    def test_local_velocity_only_in_publishing(self):
        from sections import publishing_score, social_score
        it = item(name="L", velocity={"days_since_release": 20, "ratings_per_day": 1.0, "app_ratings": 20,
                                      "local_best": {"country": "TR", "ratings_per_day": 400.0, "basis": "since release"}})
        it["score"] = {"category_fit": {"value": 100, "why": "t"}}
        pub = publishing_score(it, CFG["sections"]["publishing"], CFG)["parts"]["velocity"]
        soc = social_score(it, CFG["sections"]["social"], CFG)["parts"]["velocity"]
        self.assertIn("in TR", pub["why"])
        self.assertGreater(pub["value"], soc["value"])            # Social keeps the US+GB+FR base
        it["velocity"]["ratings_per_day"] = 900.0                 # base higher than local: base wins
        pub2 = publishing_score(it, CFG["sections"]["publishing"], CFG)["parts"]["velocity"]
        self.assertIn("is lower", pub2["why"])

    def test_funding_looked_up_on_owner_first(self):
        fc = load_config("funding.yaml")
        f = funding_for("Combo Yazilim Anonim Sirketi", fc, TCFG, owner="Spyke Games")
        self.assertEqual((f["funded_entity"], f["matched_via"]), ("Spyke Games", "owner"))
        f = funding_for("Fire Apps Ltd", fc, TCFG, owner="Lapse (Science Fiction)")
        self.assertEqual(f["funded_entity"], "Lapse")

    def _pub(self, name, gr=None, play=None):
        pd = pdata(apps=2, total=3000, best=2500, seller=name)
        pd["lever_rule"] = {"lever": "Publishing", "why": "t"}
        lm = llm(lever="Publishing", category="casual/puzzle game")
        if gr:
            lm["global_ready"] = {"level": gr, "why": "t"}
        it = item(name=name, publisher=name, pd=pd, llm_=lm,
                  velocity={"days_since_release": 30, "ratings_per_day": 300, "app_ratings": 9000})
        it["owner"] = {"status": "resolved", "owner": name, "type": "independent"}
        it["play"] = play
        score_all([it])
        return it

    def test_not_global_ready_goes_to_studios_to_watch(self):
        from sections import build
        items = [self._pub("G", "yes"), self._pub("L", "no"), self._pub("U")]
        secs = build(items, CFG, analyst={})
        self.assertEqual(sorted(i["name"] for i in secs["publishing"]), ["G", "U"])   # not judged: stays
        self.assertEqual([i["name"] for i in secs["studios_to_watch"]], ["L"])
        self.assertIn("not global-ready", items[1]["section"]["why"])
        items = [self._pub("G", "yes")]
        secs = build(items, CFG, analyst={}, moves={items[0]["_extra"].get("app_id") or items[0]["id"]:
                                                    {"section": "studios_to_watch", "why": "analyst: TR-only"}})
        self.assertEqual([i["name"] for i in secs["studios_to_watch"]], ["G"])     # analyst verdict moves it

    def test_play_installs_rule_only_on_matched_listing(self):
        from sections import build
        big = {"status": "matched", "installs": "10,000,000+", "min_installs": 10_000_000}
        items = [self._pub("Big", "yes", big), self._pub("Near", "yes", {**big, "status": "title_match_only"})]
        secs = build(items, CFG, analyst={})
        self.assertEqual([i["name"] for i in secs["publishing"]], ["Near"])     # an unmatched listing is never used
        self.assertIn("Google Play", items[0]["section"]["reason"])

    def test_company_in_copyright_line(self):
        from owners import company_in_copyright
        self.assertEqual(company_in_copyright("© 2026 RyuAtelier", "Batn Yuksel"), "RyuAtelier")
        self.assertEqual(company_in_copyright("© 2025 Foster Lab. All rights reserved.", "Thien Nguyen"), "Foster Lab")
        self.assertIsNone(company_in_copyright("© Emrecan Yardımcı", "Emrecan Yardımcı"))    # the person himself
        self.assertIsNone(company_in_copyright("© Yuksel", "Batn Yuksel"))
        self.assertIsNone(company_in_copyright("© 2026 John Smith", "Batn Yuksel"))          # another person
        self.assertEqual(company_in_copyright("© 2026 Kapı Stüdyo", "Ahmet Ozturk"), "Kapı Stüdyo")
        self.assertIsNone(company_in_copyright("© Wealth Roll", "Albert Pelzberger", "Wealth Roll"))   # the app

    def test_play_match_needs_developer_link(self):
        from play import match
        it = item(name="Coin Bounce!", pd=pdata(seller="Mobsmile Games AS"),
                  velocity={"release_date": "2026-11-01", "days_since_release": 30})
        it["owner"] = {"evidence": {"developer_site": "https://mobsmile.com", "emails": []}}
        ok = {"title": "Coin Bounce", "developer": "Mobsmile Games AS", "released": "Nov 2, 2026"}
        self.assertEqual(match(it, ok)["status"], "matched")
        same_title_other_dev = {"title": "Coin Bounce", "developer": "Someone Else", "released": "Nov 2, 2026"}
        self.assertEqual(match(it, same_title_other_dev)["status"], "title_match_only")
        companion = {"title": "Skins Coin Bounce Pro Pack", "developer": "Mobsmile Games AS", "released": "Jan 2, 2025"}
        self.assertEqual(match(it, companion)["status"], "developer_match_title_differs")

    def test_why_cannot_cite_unmeasured_ratings(self):
        from score import unverified_rating_numbers
        it = self._pub("W", "yes")
        it["llm"]["traction_sent"] = {"ratings_us_gb_fr": 9000, "local": {"KR": {"ratings": 2227}}}
        it["why_voodoo"] = "Local hit: 2,227 KR ratings in 46 days; Voodoo would sign it."
        self.assertEqual(unverified_rating_numbers(it), [])
        it["why_voodoo"] = "Only 10 ratings so far, Publishing could scale it."
        self.assertEqual(len(unverified_rating_numbers(it)), 1)

    def test_review_signals_paid_traction_and_cash_out(self):
        from studio import review_signals
        c = CFG["sections"]["publishing"]
        t = lambda x: {"cc": "us", "text": x}
        rr = [t("Saw an ad and tried it — fun"), t("Best game I've downloaded from an ad")] + [t("Great racer")] * 30
        self.assertTrue(review_signals(rr, c)["paid_traction"])
        ingame = [t("Too many ads, basically unplayable because of the ads")] * 5 + [t("ok")] * 20
        self.assertFalse(review_signals(ingame, c)["paid_traction"])      # in-game ads are not ad discovery
        scam = [t("SCAM, I never got paid, cash out impossible")] * 10 + [t("fun")] * 10
        self.assertTrue(review_signals(scam, c)["cash_out_complaints"])

    def test_experienced_self_publisher_routes_out_of_publishing(self):
        from sections import build
        it = self._pub("Coin", "yes")
        it["owner"] = {"status": "resolved", "owner": "Studio Co", "type": "independent"}
        key = it["_extra"].get("app_id") or it["id"]
        entry = {"track_record": {"hit": "Trap", "hit_installs_min": 10_000_000, "self_publishing_since": "2023-07-27"}}
        import sections
        orig = sections.analyst_entries
        sections.analyst_entries = lambda: {str(key): entry}
        try:
            secs = build([it], CFG)
        finally:
            sections.analyst_entries = orig
        self.assertEqual(secs["publishing"], [])
        self.assertIn(it["section"]["section"], ("ma", "studios_to_watch"))
        self.assertIn("experienced self-publisher", it["tags"])
        it2 = self._pub("Rider", "yes")
        it2["studio"] = {"reviews": {"paid_traction": True, "ad_discovery": 3, "reviews": 52}}
        secs = build([it2], CFG, analyst={})
        self.assertEqual(secs["publishing"], [])
        self.assertIn("paid traction", it2["tags"])

    def test_prefilter_rules(self):
        from prefilter import publisher_rule, store_scope
        it = {"source": "appstore", "_extra": {}, "metrics": {"charts": {"us-games": {"rank": 3}}}}
        self.assertEqual(store_scope(it, "6015", "Finance", 100, CFG)["rule"], "store genre")
        self.assertIsNone(store_scope(it, "6014", "Games", 5000, CFG))          # games: any age here
        self.assertIsNone(store_scope(it, "7012", "Puzzle", 10, CFG))
        self.assertEqual(store_scope(it, "6005", "Social Networking", 2000, CFG)["rule"], "age")
        self.assertIsNone(store_scope(it, "6005", "Social Networking", 200, CFG))
        self.assertIsNone(store_scope(it, None, None, None, CFG))                # unknown genre: goes on
        it["publisher_data"] = {"scale": "known_group", "seller_name": "X", "lever_rule": {"lever": "Market signal"}}
        self.assertEqual(publisher_rule(it, CFG)["lever"], "Market signal")
        it["publisher_data"] = {"scale": "small", "lever_rule": {"lever": "Publishing"}}
        it["velocity"] = {"days_since_release": 400}
        self.assertEqual(publisher_rule(it, CFG)["rule"], "age")                 # old game, not M&A
        it["publisher_data"]["lever_rule"]["lever"] = "M&A"
        self.assertIsNone(publisher_rule(it, CFG))                               # M&A has no age limit

    def test_classification_key_ignores_daily_counts(self):
        from enrich import _class_key
        a = {"id": "x", "name": "G", "publisher_measured": {"scale": "small", "ratings_total": 100, "lever": "M&A"},
             "traction_measured": {"ratings_us_gb_fr": 10}}
        b = {"id": "x", "name": "G", "publisher_measured": {"scale": "small", "ratings_total": 180, "lever": "M&A"},
             "traction_measured": {"ratings_us_gb_fr": 40}}
        self.assertEqual(_class_key(a), _class_key(b))
        b["publisher_measured"]["lever"] = "Publishing"
        self.assertNotEqual(_class_key(a), _class_key(b))

    def test_rank_trend_and_bonus(self):
        from datetime import datetime, timedelta, timezone
        from rank_trend import trend
        from score import rank_trend_bonus
        now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        c = CFG["momentum"]["rank_trend"]
        snaps = {"appstore": [(now - timedelta(days=7), {"us-games": ["a", "b", "x"], "fr-games": ["x", "z"]}),
                              (now - timedelta(days=1), {"us-games": ["x", "a"]})],     # too recent: not used
                 "googleplay": []}
        t = trend({"us-games": ("appstore", "x", 1), "fr-games": ("appstore", "x", 2),
                   "gb-games": ("appstore", "x", 4)}, snaps, now, c)
        self.assertEqual((t["best_gain"], t["best_chart"], t["interval_days"]), (2, "us-games", 7.0))
        self.assertEqual((t["countries_up"], t["countries_down"], t["charts_compared"]), (["US"], ["FR"], 2))
        b = rank_trend_bonus({"rank_trend": t}, c)
        self.assertEqual(b["value"], 4)                                  # 2 places × 2, one country
        self.assertIsNone(rank_trend_bonus({"rank_trend": {"best_gain": 0, "countries_up": []}}, c))
        self.assertIsNone(trend({"us-games": ("appstore", "x", 1)}, {"appstore": snaps["appstore"][1:],
                                                                     "googleplay": []}, now, c))  # no 3-day reference

    def test_genre_normalization(self):
        from genre_norm import adjusted, annotate
        mk = lambda g, r: {"velocity": {"ratings_per_day": r, "days_since_release": 30, "genre_key": [g, g]}}
        items = [mk("7019", 2.0) for _ in range(8)] + [mk("7003", 20.0) for _ in range(8)] + [mk("7012", 5.0)]
        annotate(items, CFG["momentum"]["genre_norm"])
        w = items[0]["velocity"]["genre_norm"]
        self.assertEqual(w["factor"], 2.5)                               # all median 5 / word median 2
        self.assertEqual(adjusted(items[0]["velocity"], 2.0)[0], 5.0)
        self.assertEqual(items[-1]["velocity"]["genre_norm"]["factor"], 1.0)   # 1 app: sample too small

    def test_auto_review_ko_takes_item_out(self):
        from sections import build
        it = self._pub("Racer", "yes")
        secs = build([it], CFG, analyst={})
        self.assertEqual(len(secs["publishing"]), 1)
        it["auto_review"] = {"verdict": "KO", "justification": "known group behind it", "model": "m",
                             "section_reviewed": "publishing"}
        secs = build([it], CFG, analyst={})
        self.assertEqual(secs["publishing"], [])
        self.assertIn("auto review KO", it["section"]["reason"])
        it["auto_review"]["verdict"] = "rewrite"
        self.assertEqual(len(build([it], CFG, analyst={})["publishing"]), 1)   # kept, rewrite shown

    def test_reviewed_rewrite_replaces_displayed_why(self):
        from sections import build
        it = self._pub("Racer", "yes")
        build([it], CFG, analyst={})
        orig = it["llm"]["why_voodoo"]
        it["auto_review"] = {"verdict": "rewrite", "rewrite": "draft", "section_reviewed": "publishing",
                             "rewrite_chain": [{"why": "draft", "verdict": "rewrite"}]}
        score_all([it])
        self.assertEqual(it["why_voodoo"], orig)          # rewrite not validated: never displayed
        it["auto_review"]["why_final"] = "Reviewed rewrite."
        score_all([it])
        self.assertEqual(it["why_voodoo"], "Reviewed rewrite.")
        self.assertEqual(it["why_voodoo_original"], orig)  # original kept for traceability
        self.assertEqual(it["llm"]["why_voodoo"], orig)
        it["section"]["section"] = "ma"                     # reviewed for another section: not applied
        score_all([it])
        self.assertEqual(it["why_voodoo"], orig)


class TestV11(unittest.TestCase):
    """v1.1: Play-only games, local velocity from every chart country, traction scope."""

    def _play_only(self, catalogue=None, ratings=600, installs=180000, dev="Adept Studio"):
        it = item(name="Wall", source="googleplay", charts={}, pd=None,
                  llm_=llm(lever="Publishing", category="hybrid-casual game", owner="unknown"))
        it["metrics"]["play_charts"] = {"gp:ca:topselling_free:GAME_CASUAL": {"rank": 9}}
        it["_extra"].update(play_app_id="com.x.wall", release_date="2026-11-19", developer=dev,
                            play_details={"developer": dev})
        from datetime import datetime, timezone
        from play_only import resolve_owner, velocity
        it["owner"] = resolve_owner(it, {"owners": [], "unresolved": []})
        it["play_velocity"] = velocity(it, {"real_installs": installs, "ratings": ratings},
                                       [], datetime(2026, 12, 8, tzinfo=timezone.utc))
        from play_calibration import build_table, equivalent
        it["play_velocity"]["equivalent"] = equivalent(it["play_velocity"], build_table(
            [{"genre": "Casual", "ratio": 0.003}] * 5, 5), "Casual")
        it["play"] = {"status": "matched", "real_installs": installs, "min_installs": 100000}
        it["studio"] = {"catalogue": catalogue} if catalogue else None
        from play_only import apply_catalogue
        apply_catalogue([it], CFG["sections"]["publishing"]["play_scale"])
        score_all([it])
        return it

    def test_play_only_owner_and_scores(self):
        it = self._play_only(catalogue={"apps": 2, "best_other_app": {"min_installs": 50000}})
        self.assertEqual(it["owner"]["status"], "resolved")
        self.assertEqual(it["owner"]["basis"], "Google Play developer account")
        self.assertEqual(it["score"]["momentum"]["basis"], "data (Google Play)")
        self.assertIn("equivalent ratings/day (estimate)", it["score"]["momentum"]["why"])
        self.assertEqual(it["play_publisher"]["scale"], "indie")
        self.assertEqual(it["score"]["acquirability"]["basis"], "data (Google Play)")
        self.assertGreaterEqual(it["score"]["coverage"], 0.6)
        self.assertIn("source: Google Play", it["tags"])
        self.assertIn("unknown (Google Play", it["traction_scope"]["tag"])
        from sections import build
        secs = build([it], CFG, analyst={})
        self.assertEqual(len(secs["publishing"]), 1)
        self.assertIn("Google Play", it["section"]["parts"]["velocity"]["why"])

    def test_play_only_size_gate(self):
        from sections import build
        it = self._play_only()                                   # catalogue not read: pending, not in a section
        build([it], CFG, analyst={})
        self.assertEqual(it["section"]["pending"], "publishing")
        it = self._play_only(catalogue={"apps": 30, "best_other_app": {"min_installs": 50000000}})
        build([it], CFG, analyst={})
        self.assertIsNone(it["section"]["section"])
        self.assertIn("Google Play developer size larger", it["section"]["reason"])

    def test_play_owner_sg_gate_and_person(self):
        from play_only import resolve_owner
        it = item(source="googleplay")
        it["_extra"]["play_details"] = {"developer": "Lucky Box Pte", "developer_address": "1 Raffles Pl, Singapore"}
        self.assertEqual(resolve_owner(it, {"owners": [], "unresolved": []})["status"], "unresolved")
        it["_extra"]["play_details"] = {"developer": "Dai Nguyen"}
        o = resolve_owner(it, {"owners": [], "unresolved": []})
        self.assertEqual(o["type"], "individual")

    def test_chart_countries_include_play(self):
        from publishers import chart_countries
        it = item(charts={"us-games": {"rank": 3}})
        it["metrics"]["play_charts"] = {"gp:tr:topselling_free:GAME": {"rank": 4}}
        self.assertEqual(chart_countries(it), ["tr", "us"])

    def test_traction_scope(self):
        from score import traction_scope
        c = CFG["traction_scope"]
        mk = lambda by, loc, charts: {"source": "appstore", "metrics": {"charts": charts},
                                      "velocity": {"ratings_by_storefront": by,
                                                   "local": {k: {"ratings": n} for k, n in loc.items()}}}
        tr = {"tr-pub-games": {"rank": 1}}
        self.assertEqual(traction_scope(mk({"us": 5, "gb": 1, "fr": 0}, {"tr": 900}, tr), c)["tag"], "local hit (TR)")
        self.assertEqual(traction_scope(mk({"us": 600, "gb": 100, "fr": 0}, {"tr": 300}, tr), c)["tag"], "international")
        self.assertEqual(traction_scope(mk({"us": 300, "gb": 0, "fr": 0}, {"tr": 700}, tr), c)["tag"],
                         "spreading abroad")
        us = {"us-games": {"rank": 1}}
        self.assertEqual(traction_scope(mk({"us": 900, "gb": 50, "fr": 50}, {}, us), c)["tag"], "international")
        fr = {"fr-pub-games": {"rank": 1}}
        self.assertEqual(traction_scope(mk({"us": 0, "gb": 0, "fr": 2000}, {}, fr), c)["tag"], "local hit (FR)")
        self.assertIsNone(traction_scope(mk({}, {}, tr), c))

    def test_local_velocity_beats_base_in_publishing(self):
        from sections import _velocity_points
        it = {"velocity": {"ratings_per_day": 1.0, "local_best": {"country": "PH", "ratings_per_day": 300.0,
                                                                    "basis": "since release"}}}
        p = _velocity_points(it, CFG["momentum"], local=True)
        self.assertIn("PH", p["why"])
        self.assertGreater(p["value"], _velocity_points(it, CFG["momentum"])["value"])


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestV12(unittest.TestCase):
    """v1.2: Play installs/day → equivalent App Store ratings/day, cap of Play-only games in Publishing."""

    def test_ratio_and_table(self):
        from play_calibration import build_table, ratio_for, ratio_of
        self.assertAlmostEqual(ratio_of(10, 10000, 10), 0.01)       # 10 ratings/day ÷ 1,000 installs/day
        self.assertIsNone(ratio_of(10, 0, 10))
        pairs = [{"genre": "Puzzle", "ratio": r} for r in (0.01, 0.02, 0.03, 0.04, 0.05)] + \
                [{"genre": "Word", "ratio": 0.1}]
        t = build_table(pairs, 5)
        self.assertAlmostEqual(ratio_for(t, "Puzzle")["ratio"], 0.03)
        self.assertEqual(ratio_for(t, "Word")["genre"], "all games")   # 1 pair < 5: all-games median
        self.assertAlmostEqual(ratio_for(t, "Word")["ratio"], 0.035)
        self.assertEqual(t["small_genres"], {"Word": 1})

    def test_equivalent_prefers_recent(self):
        from play_calibration import build_table, equivalent
        t = build_table([{"genre": "Casual", "ratio": 0.002}] * 5, 5)
        eq = equivalent({"installs_per_day": 1000, "installs_basis": "realInstalls"}, t, "Casual")
        self.assertEqual(eq["ratings_per_day"], 2.0)
        self.assertFalse(eq["recent"])
        eq = equivalent({"installs_per_day": 1000, "installs_basis": "realInstalls",
                         "recent": {"installs_per_day": 5000, "interval_days": 2.0}}, t, "Casual")
        self.assertEqual(eq["ratings_per_day"], 10.0)
        self.assertIn("estimate", eq["why"])

    def test_play_only_without_calibration_has_no_velocity(self):
        from sections import _velocity_points
        it = item(name="P", source="googleplay", charts={})
        it["play_velocity"] = {"installs_per_day": 50000}
        self.assertIsNone(_velocity_points(it, CFG["momentum"], local=True))

    def test_cap_play_only_in_publishing(self):
        from sections import build
        tv = TestV11()
        games = []
        for k in range(4):
            g = tv._play_only(catalogue={"apps": 2, "best_other_app": {"min_installs": 50000}}, dev=f"Dev {k}")
            g["id"], g["name"] = f"gp{k}", f"Game {k}"
            games.append(g)
        secs = build(games, CFG, analyst={})
        self.assertEqual(len(secs["publishing"]), 2)
        self.assertTrue(any("cap" in (g["section"].get("capped") or "") for g in games))


class TestV13(unittest.TestCase):
    """v1.3: candidate wording, pre-funding tag only in Publishing, M&A score without the rank trend."""

    def test_why_wording(self):
        from enrich import why_wording_ok
        self.assertTrue(why_wording_ok("Publishing candidate: 19-day-old game, 95 TR ratings (5.0/day), indie studio."))
        self.assertTrue(why_wording_ok("M&A candidate: #12 top-grossing US, 4 apps, no outside funding found."))
        self.assertFalse(why_wording_ok("Publishing: a local hit Voodoo would sign."))
        self.assertFalse(why_wording_ok("Publishing candidate: a local hit Voodoo could scale."))
        self.assertFalse(why_wording_ok("Publishing candidate: a game worth signing."))
        self.assertTrue(why_wording_ok("Publishing candidate: the theme can be re-skinned, 40 ratings/day."))

    def test_funding_tag_by_section(self):
        from sections import _funding_tag_for_section
        ft = CFG["funding_tags"]
        it = {"tags": [ft["pre_funding"], "fast riser"]}
        _funding_tag_for_section(it, "ma", ft)
        self.assertEqual(it["tags"], ["no outside funding found", "fast riser"])
        _funding_tag_for_section(it, "publishing", ft)
        self.assertEqual(it["tags"], [ft["pre_funding"], "fast riser"])

    def test_ma_score_best_rank_7d_no_trend(self):
        it = item(name="M", charts={"us-games": {"rank": 20}})
        it["rank_trend"] = {"best_gain": 3, "best_chart": "gb-games", "countries_up": ["GB"], "interval_days": 5}
        it["best_rank_7d"] = {"rank": 18, "chart": "us-games", "at": "2026-12-05"}
        score_all([it])
        sc = it["score"]
        self.assertIn("#18", sc["momentum_ma"]["why"])                                 # M&A: best rank of 7 days
        self.assertIn("best rank of the last 7 days", sc["momentum_ma"]["why"])
        it["best_rank_7d"] = None
        it["rank_trend"] = None
        score_all([it])
        base = it["score"]["momentum"]["value"]
        it["rank_trend"] = {"best_gain": 3, "best_chart": "gb-games", "countries_up": ["GB"], "interval_days": 5}
        score_all([it])
        self.assertGreater(it["score"]["momentum"]["value"], base)                 # trend counts in total
        self.assertEqual(it["score"]["momentum_ma"]["value"], base)                # but never in the M&A score
        from sections import ma_score
        self.assertEqual(ma_score(it["score"]), it["score"]["total_ma"])

    def test_best_rank_7d(self):
        from datetime import datetime, timedelta, timezone
        from rank_trend import best_rank
        now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
        snaps = [(now - timedelta(days=9), {"us-games": ["x", "a"]}),               # too old
                 (now - timedelta(days=3), {"us-games": ["b"] * 17 + ["a"]}),       # #18 three days ago
                 (now - timedelta(days=1), {"us-overall": ["a"]})]                  # not a scored chart
        b = best_rank("a", {"us-games": 20}, {"us-games"}, snaps, now, 7)
        self.assertEqual((b["rank"], b["chart"]), (18, "us-games"))
        self.assertEqual(best_rank("a", {"us-games": 5}, {"us-games"}, snaps, now, 7)["at"], "today")


class TestSpecter(unittest.TestCase):
    """v1.3: Specter funding (pure parts only; no API call in tests)."""

    def test_names_and_domains(self):
        from specter import norm_name, own_domain
        self.assertEqual(norm_name("Thrive Games, LLC"), "thrive games")
        self.assertEqual(norm_name("Grand Games Oyun ve Yazilim Anonim Sirketi"), "grand games oyun ve yazilim")
        self.assertEqual(own_domain("Circle Games https://circle.gs"), "circle.gs")
        self.assertEqual(own_domain("https://www.beekgamestudio.com"), "beekgamestudio.com")
        self.assertIsNone(own_domain("https://partygamestu.netlify.app/"))            # hosting
        self.assertIsNone(own_domain("http://ocean-joy.yalegame.com/"))               # sub-domain: not proof
        self.assertIsNone(own_domain("https://apps.apple.com/us/app/id1"))           # store
        self.assertEqual(own_domain("https://studio.co.uk"), "studio.co.uk")

    def test_to_funding(self):
        from specter import to_funding
        t = CFG["tickets"]
        none = to_funding(None, [], t, "2026-12-08T12:00:00+00:00", ["Party Games (x.com.br, 1)"])
        self.assertEqual(none["status"], "not_in_specter")
        self.assertIn("homonym", none["note"])
        comp = {"id": "c1", "name": "Studio", "matched_on": "domain studio.com"}
        self.assertEqual(to_funding(comp, [], t, "d")["status"], "no_rounds")
        rds = [{"announced_on": "2026-09-24", "investment_type": "Series A", "raised_amount_usd": 25e6,
                "investors": [{"investor_name": "Tencent", "is_lead_investor": True},
                              {"investor_name": "BITKRAFT", "is_lead_investor": False}]},
               {"announced_on": "2025-07-09", "investment_type": "Seed", "raised_amount_usd": None, "investors": []}]
        f = to_funding(comp, rds, t, "d")
        self.assertEqual((f["status"], f["total_usd"], f["last_round_date"]), ("verified", 25e6, "2026-09-24"))
        self.assertEqual(f["rounds"][0]["lead"], ["Tencent"])
        self.assertIn("without a disclosed amount", f["note"])
        self.assertIn("Specter API", f["source"])



class TestPressFunding(unittest.TestCase):
    """8 Dec 2026: owners not in Specter → trade press + own site; three final statuses (pure parts, no network)."""
    PAGE = ('<html><head><title>Beek Game Studio raises $1.5M seed round | Mobilegamer.biz</title>'
            '<meta property="article:published_time" content="2026-10-02T09:00:00+00:00"></head><body>'
            '<p>Turkish developer Beek Game Studio has raised “$1.5 million” in a seed round led by Example VC.</p>'
            '<script>var x = "$99 million";</script></body></html>')
    ALLOWED = ["pocketgamer.biz", "mobilegamer.biz", "gamesindustry.biz", "beekgamestudio.com"]

    def test_parse_amount(self):
        from press_funding import parse_amount
        v = lambda s: [(a["value"], a["currency"]) for a in parse_amount(s)]
        self.assertEqual(v("raised $5.2M in seed"), [(5.2e6, "USD")])
        self.assertEqual(v("a €3 million round"), [(3e6, "EUR")])
        self.assertEqual(v("USD 1.5m"), [(1.5e6, "USD")])
        self.assertEqual(v("2 million dollars"), [(2e6, "USD")])
        self.assertEqual(v("£750k"), [(750e3, "GBP")])
        self.assertEqual(v("$1,500,000"), [(1.5e6, "USD")])
        self.assertEqual(v("costs $5"), [])                          # not a round
        self.assertEqual(v("raised 3 million"), [])                  # no currency: not taken

    def test_verify_round(self):
        from press_funding import verify_round
        q = "Turkish developer Beek Game Studio has raised \"$1.5 million\" in a seed round led by Example VC."
        r, why = verify_round({"url": "https://mobilegamer.biz/a", "quote": q, "round_type": "seed"},
                              "Beek Game Studio", self.ALLOWED, self.PAGE)
        self.assertEqual(why, "ok")
        self.assertEqual((r["amount_usd"], r["date"], r["date_basis"], r["type"]),
                         (1.5e6, "2026-10-02", "article publication date", "seed"))
        bad = lambda c, name="Beek Game Studio", page=self.PAGE: verify_round(c, name, self.ALLOWED, page)[1]
        self.assertEqual(bad({"url": "https://techcrunch.com/a", "quote": q}), "domain not allowed")
        self.assertEqual(bad({"url": "https://mobilegamer.biz/a", "quote": "Beek Game Studio raised $9 million."}),
                         "sentence not on the page")                 # the model's sentence must be on the page
        self.assertEqual(bad({"url": "https://mobilegamer.biz/a", "quote": q}, name="Other Studio"),
                         "studio not named in the sentence or the title")
        self.assertEqual(bad({"url": "https://mobilegamer.biz/a", "quote": q}, page=None), "page not readable")

    def test_named_and_gamesindustry_archive(self):
        from press_funding import named, gi_candidates
        self.assertTrue(named("amo", "French startup amo raised $20M"))
        self.assertFalse(named("amo", "the amount raised was $20M"))
        entries = [{"url": "https://www.gamesindustry.biz/beek-raises", "title": "Beek Game Studio raises seed",
                    "strap": "", "date": "2026-10-02"},
                   {"url": "https://www.gamesindustry.biz/other", "title": "Other news", "strap": "", "date": None}]
        got = []
        c, pages = gi_candidates("Beek Game Studio", entries, get=lambda u: got.append(u) or self.PAGE)
        self.assertEqual(got, ["https://www.gamesindustry.biz/beek-raises"])   # only the article naming the studio
        self.assertEqual(pages, ["https://www.gamesindustry.biz/beek-raises"])
        self.assertEqual(len(c), 1)
        self.assertIn("$1.5 million", c[0]["quote"])

    def test_classification_kept_when_the_entry_is_replaced(self):
        # 9 Dec 2026: classified on input A (seller as owner), then written up by Opus on input B (owner from its
        # Google Play listing): the classification of A must survive, so a replay classifies A from the cache
        from enrich import kept_classes, class_for, MAX_KEPT_CLASSES
        a = {"relevant": True, "voodoo_lever": "Publishing", "tier": "classification"}
        entry_a = {"class_key": "ckA", "class": a, "data": a, "key": None}
        replaced = {"key": "kB", "data": {"relevant": True, "why_voodoo": "x"}, "class_key": "ckB",
                    "classes": kept_classes(entry_a)}
        self.assertEqual(class_for(replaced, "ckA"), a)
        self.assertIsNone(class_for(replaced, "ckC"))                   # another input: never reused
        self.assertIsNone(class_for(None, "ckA"))
        again = kept_classes({**replaced, "class": {"relevant": False}, "class_key": "ckB"})
        self.assertEqual(set(again), {"ckA", "ckB"})                    # earlier ones kept across replacements
        many = {"classes": {f"k{i}": {"i": i} for i in range(5)}}
        self.assertEqual(len(kept_classes(many)), MAX_KEPT_CLASSES)    # bounded

    def test_finalize_and_final_status(self):
        from press_funding import finalize, final_status
        t = CFG["tickets"]
        sp = {"status": "not_in_specter", "source": "Specter API", "checked_at": "d", "note": "no match"}
        press = {"checked_at": "d", "name": "Beek Game Studio", "domains": ["beekgamestudio.com"], "rounds": [],
                 "found": [], "search_errors": []}
        self.assertEqual(finalize(sp, None, t)["status"], "unknown")                       # press not searched
        self.assertEqual(finalize(sp, press, t)["status"], "unknown")                      # nothing found anywhere
        site = {**press, "found": [{"where": "own site", "url": "https://beekgamestudio.com/"}]}
        f = finalize(sp, site, t)
        self.assertEqual(f["status"], "no_rounds")
        self.assertIn("own site", f["note"])
        self.assertEqual(finalize(sp, {**site, "search_errors": ["max_uses_exceeded"]}, t)["status"], "unknown")
        rd = {"date": "2026-10-02", "date_basis": "article publication date", "amount_usd": 1.5e6, "amount": 1.5e6,
              "currency": "USD", "amount_text": "$1.5 million", "source_url": "https://mobilegamer.biz/a"}
        v = finalize(sp, {**site, "rounds": [rd, dict(rd)]}, t)                             # same round twice
        self.assertEqual((v["status"], v["total_usd"], len(v["rounds"]), v["matched_via"]),
                         ("verified", 1.5e6, 1, "press"))
        self.assertEqual(v["rounds"][0]["date"], "2026-10-02")
        self.assertIn("mobilegamer.biz", v["source"])
        eur = finalize(sp, {**site, "rounds": [{**rd, "amount_usd": None, "currency": "EUR"}]}, t)
        self.assertEqual((eur["status"], eur["total_usd"]), ("verified", None))
        # every item ends in one of the three statuses
        self.assertEqual(final_status({"status": "not_in_specter", "note": "x"})["status"], "unknown")
        ns = final_status({"status": "not_checked", "note": "quota"})
        self.assertEqual((ns["status"], ns["searched"]), ("unknown", False))
        self.assertEqual(final_status({"status": "no_rounds"})["status"], "no_rounds")

    def test_tags_only_for_no_rounds(self):
        from score import funding_tag
        c = CFG["funding_tags"]
        for st in ("unknown", "verified", "not_in_specter"):
            self.assertIsNone(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": st}}, c))
        self.assertEqual(funding_tag({"publisher_data": {"scale": "small"}, "funding": {"status": "no_rounds"}}, c),
                         c["pre_funding"])
        self.assertEqual(funding_tag({"publisher_data": {"scale": "mid"}, "funding": {"status": "no_rounds"}}, c),
                         c["bootstrapped"])


class TestAuditFixes(unittest.TestCase):
    """AUDIT.md, 9 Dec 2026: hand funding wins, hand KO on linked versions, lever rule after the owner, no backstage."""

    def test_hand_funding_without_amount_is_verified(self):
        f = funding_for("New Chat Inc.", load_config("funding.yaml"), TCFG, owner="New Chat Inc. (Devin Doty)")
        self.assertEqual(f["status"], "verified")
        self.assertIsNone(f["total_usd"])
        self.assertEqual(f["rounds"][0]["date"], "2026-10-28")
        self.assertIn("Z Venture Capital", f["key_investors"])

    def test_ko_applies_to_linked_versions(self):
        from sections import analyst_ko_key, linked_keys
        ko = {"111": "analyst verdict KO: x", "com.linked.game": "analyst verdict KO: x"}
        play_only = {"id": "googleplay:com.linked.game", "_extra": {}, "metrics": {}}
        self.assertEqual(analyst_ko_key(play_only, ko), "com.linked.game")
        app = {"id": "appstore:222", "_extra": {"app_id": "222"}, "metrics": {},
               "play": {"status": "matched", "app_id": "com.linked.game"}}
        self.assertIn("com.linked.game", linked_keys(app))
        self.assertEqual(analyst_ko_key(app, ko), "com.linked.game")
        app["play"]["status"] = "developer_match_title_differs"      # an unmatched listing is not the same game
        self.assertIsNone(analyst_ko_key(app, ko))

    def test_lever_rule_follows_owner_company(self):
        from publishers import individual_override, refresh_lever_rule
        s = pdata(apps=3, total=20, best=15, seller="JANE DOE")
        s["grossing_apps"] = [{"app_id": "1", "name": "G", "best_rank": 69, "country": "TR"}]
        it = item(name="G", publisher="JANE DOE", pd=s)
        it["funding"] = None
        it["owner"] = {"status": "resolved", "owner": "JANE DOE (self-publishing developer)", "type": "individual"}
        s["lever_rule"] = individual_override(it, chart_lever(it, s, LEVERS, TCFG), it["owner"], s)
        self.assertEqual(s["lever_rule"]["lever"], "Publishing")          # solo developer: never M&A
        self.assertFalse(refresh_lever_rule(it, CFG))                     # still a person: unchanged
        it["owner"] = {"status": "resolved", "owner": "Doe Games (seller account: JANE DOE)", "type": "studio"}
        self.assertTrue(refresh_lever_rule(it, CFG))
        self.assertEqual(s["lever_rule"]["lever"], "M&A")                 # top-grossing app = real hit

    def test_no_backstage_sentence(self):
        from enrich import why_wording_ok
        self.assertFalse(why_wording_ok("Social candidate: friends-camera app in the charts; input is thin beyond a tagline."))
        self.assertFalse(why_wording_ok("Publishing candidate: no traction data provided for this puzzle game."))
        self.assertTrue(why_wording_ok("Publishing candidate: small studio, traction is thin (2 ratings US+GB+FR)."))
        self.assertTrue(why_wording_ok("Social candidate: dating app with prompt-based icebreakers, 5,000+ installs."))


class TestThresholdNotACount(unittest.TestCase):
    """9 Dec 2026: ">100,000 ratings" in a why is the real-hit threshold, not a count: never flagged."""

    def test_threshold_not_flagged(self):
        from score import unverified_rating_numbers
        it = item(name="S", llm_=llm())
        it["llm"]["input_sent"] = {"publisher_measured": {"best_app_ratings": 707177}}
        it["why_voodoo"] = "Relationships candidate: a measured real hit (>100,000 ratings US+GB+FR)."
        self.assertEqual(unverified_rating_numbers(it), [])
        it["why_voodoo"] = "Relationships candidate: a hit with 100,000 ratings US+GB+FR."   # cited as a count
        self.assertEqual(unverified_rating_numbers(it), ["100,000 ratings"])
