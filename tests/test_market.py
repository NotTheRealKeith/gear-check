"""Tests for the MARKET box in BUY mode (market.py, trade_search.py in BUY mode). Nothing here talks to the internet.

Run from the gear-check folder:   python -m unittest discover tests

  OfflineTests   reading copies, building searches, listings -> item text, prices, the rate limiter, and
                 every trade site failure (rate limited, network down, Cloudflare, no results, unknown mods),
                 with saved trade site answers in tests/fixtures.
  EngineTests    the real PoB2 maths on tests/fixtures/build.xml (a copy of the user's build, Eviscerate) and
                 the saved items. Skipped if Path of Building 2 isn't found (config.ini pob_dir, the
                 GEARCHECK_POB_DIR environment variable, or the usual install folder).
"""
import email.message
import io
import json
import os
import sys
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from app import market                                        # noqa: E402
from app.trade_api import TradeClient, TradeError, RateLimited, Limiter, parse_rules   # noqa: E402
from app.trade_listing import listing_text, listing_price, mod_lines          # noqa: E402
from app.trade_query import read_item, StatIndex, roll_min, stat_text     # noqa: E402
from app.trade_search import build_search                                 # noqa: E402


def build_query(item, index, weights=None, min_pct=80, max_mods=4):
    """The BUY search."""
    return build_search(item, index, "buy", min_pct, weights=weights, max_mods=max_mods)

FIX = os.path.join(HERE, "fixtures")

import app.trade_api   # noqa: E402
app.trade_api.log = lambda msg: None   # the fake failures below mustn't end up in your real gearcheck.log


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return json.load(f) if name.endswith(".json") else f.read()


INDEX = StatIndex(fixture("trade_stats_small.json"))
RATES = {"divine": 1.0, **{x["id"]: x["primaryValue"] for x in fixture("ninja_rates.json")["lines"]}}


# ---------- a fake internet for TradeClient ----------

class FakeResponse:
    def __init__(self, body, headers=None):
        self.body = json.dumps(body).encode()
        self.headers = headers or {}

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body="", headers=None, ctype="application/json"):
    msg = email.message.Message()
    msg["Content-Type"] = ctype
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError("https://www.pathofexile.com/api/trade2/x", code, "err", msg, io.BytesIO(body.encode()))


class FakeOpener:
    """Answers requests in order from `answers` (a response, or an exception to raise)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def client(opener, tmp):
    c = TradeClient(league="Conquerors of Wraeclast", cache_dir=tmp, opener=opener)
    for lim in c.limits.values():   # tests shouldn't sleep
        lim.min_gap, lim.rules = 0, []
    return c


class FakeTrade:
    """Stands in for TradeClient in market.run_search."""

    def __init__(self, listings, total=None):
        self.listings, self.total, self.queries = listings, total, []
        self.status = lambda text: None

    def stats(self):
        return fixture("trade_stats_small.json")

    def search(self, query):
        self.queries.append(query)
        return ("abc", [x["id"] for x in self.listings], self.total if self.total is not None else len(self.listings))

    def fetch(self, ids, search_id):
        return [x for x in self.listings if x["id"] in ids]

    def divine_rates(self):
        return RATES

    def page_url(self, search_id):
        return "https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast/" + search_id


class OfflineTests(unittest.TestCase):
    def test_read_plain_copy(self):
        item = read_item(fixture("gloves_copy.txt"))
        self.assertEqual((item["class"], item["rarity"], item["name"], item["base"]),
                         ("Gloves", "Rare", "Behemoth Hand", "Destroyer Mitts"))
        self.assertEqual(item["defences"], {"Armour": 248})
        kinds = {m["line"]: m["kind"] for m in item["mods"]}
        self.assertEqual(kinds["+2% to Maximum Fire Resistance"], "rune")
        self.assertEqual(kinds["+187 to Accuracy Rating"], "explicit")      # (fractured) counts as explicit
        self.assertNotIn("Fractured Item", kinds)

    def test_read_advanced_copy(self):
        text = ("Item Class: Boots\nRarity: Rare\nLoath Tread\nSilk Slippers\n--------\nEnergy Shield: 39 (augmented)\n"
                "--------\nItem Level: 29\n--------\n{ Prefix Modifier \"Sanguine\" (Tier: 7) — Life }\n"
                "+37(30-39) to maximum Life\n{ Suffix Modifier \"of the Salamander\" (Tier: 7) }\n+11(11-15)% to Fire Resistance\n")
        item = read_item(text)
        self.assertEqual([m["line"] for m in item["mods"]], ["+37 to maximum Life", "+11% to Fire Resistance"])

    def test_not_an_item(self):
        self.assertIsNone(read_item("hello"))

    def test_stat_text_and_rounding(self):
        self.assertEqual(stat_text("+22% to Cold Resistance"), "#% to Cold Resistance")
        self.assertEqual(stat_text("Adds 21 to 38 Physical Damage"), "Adds # to # Physical Damage")
        self.assertEqual(roll_min(2, 80), 2)      # +2 levels stays +2
        self.assertEqual(roll_min(170, 80), 136)
        self.assertEqual(roll_min(6.37, 80), 5.1)

    def test_gloves_query_uses_weights_pseudo_and_defences(self):
        item = read_item(fixture("gloves_copy.txt"))
        weights = {"+2 to Level of all Melee Skills": 15, "+133 to maximum Life": 2, "+37 to maximum Life": 0.6,
                   "35% increased Armour": 2, "+187 to Accuracy Rating": 0, "+39% to Cold Resistance": 0,
                   "+23 to Dexterity": 0}
        q, notes = build_query(item, INDEX, weights, 80, 4)
        query = q["query"]
        self.assertEqual(query["status"]["option"], "securable")
        self.assertEqual(q["sort"], {"price": "asc"})
        self.assertEqual(query["filters"]["type_filters"]["filters"]["category"]["option"], "armour.gloves")
        filters = {f["id"]: f["value"]["min"] for f in query["stats"][0]["filters"]}
        self.assertEqual(filters, {"explicit.stat_9187492": 2, "pseudo.pseudo_total_life": 136})
        self.assertEqual(query["filters"]["equipment_filters"]["filters"], {"ar": {"min": 198}})  # not "35% increased Armour"
        self.assertEqual(notes["unknown"], [])
        self.assertEqual([k["desc"] for k in notes["keys"]], ["2+ to Level of all Melee Skills", "total life 136+"])

    def test_weapon_query_uses_pdps_not_local_damage_mods(self):
        item = read_item(fixture("greatsword_copy.txt"))
        q, notes = build_query(item, INDEX, None, 80, 4)
        query = q["query"]
        self.assertEqual(query["filters"]["type_filters"]["filters"]["category"]["option"], "weapon.twosword")
        self.assertEqual(query["filters"]["equipment_filters"]["filters"]["pdps"], {"min": int((425 + 949) / 2 * 0.8)})
        ids = [f["id"] for f in query["stats"][0]["filters"]]
        self.assertNotIn("explicit.stat_1509134228", ids)   # % physical damage is in the pDPS
        self.assertIn("explicit.stat_691932474", ids)       # accuracy on a weapon: the (Local) stat

    def test_unknown_mod_is_reported(self):
        text = fixture("gloves_copy.txt") + "\n+5 to Something The Trade Site Never Heard Of"
        _, notes = build_query(read_item(text), INDEX, None, 80, 8)
        self.assertIn("+5 to Something The Trade Site Never Heard Of", notes["unknown"])

    def test_unique_searches_by_name(self):
        text = "Item Class: Rings\nRarity: Unique\nBlackflame\nAmethyst Ring\n--------\nItem Level: 80\n--------\n+10% to Chaos Resistance\n"
        q, _ = build_query(read_item(text), INDEX)
        self.assertEqual((q["query"]["name"], q["query"]["type"]), ("Blackflame", "Amethyst Ring"))
        self.assertEqual(q["query"]["stats"][0]["filters"], [])

    def test_listing_text_strings_objects_markup_runes(self):
        self.assertEqual(mod_lines(["plain +10 to Strength", {"description": "Adds 1 to 4 [Physical|Physical] Damage"}]),
                         ["plain +10 to Strength", "Adds 1 to 4 Physical Damage"])
        sword = fixture("listings_swords.json")["listings"][0]
        text = listing_text(sword)
        self.assertEqual(text.count("Rune: Greater Iron Rune"), 2)
        self.assertIn("Sockets: S S", text)
        self.assertIn("Quality: +2%", text)
        self.assertNotIn("[", text)
        self.assertNotIn("Martial Weapon", text)    # the rune's own lines are left to PoB2

    def test_prices_to_divines(self):
        listing = {"listing": {"price": {"amount": 3, "currency": "chaos"}}}
        amount, cur, div = listing_price(listing, RATES)
        self.assertEqual((amount, cur), (3, "chaos"))
        self.assertAlmostEqual(div, 3 * RATES["chaos"])
        self.assertIsNone(listing_price({"listing": {"price": {"amount": 1, "currency": "weird"}}}, RATES)[2])

    # --- rate limits and failures ---

    def test_parse_rules_and_limiter(self):
        self.assertEqual(parse_rules("5:10:60,15:60:300"), [(5, 10, 60), (15, 60, 300)])
        lim = Limiter(min_gap=6, rules=[(5, 10, 60)])
        lim.note_sent(100.0)
        self.assertAlmostEqual(lim.wait_needed(101.0)[0], 5.0)        # 6 s between searches
        lim.min_gap = 0
        for t in (130, 131, 132, 133):
            lim.note_sent(float(t))
        wait, blocked = lim.wait_needed(133.5)                          # 4 in the last 10 s: keep one spare
        self.assertFalse(blocked)
        self.assertAlmostEqual(wait, 6.5)                               # until the one sent at 130 is 10 s old
        lim.note_answer({"X-Rate-Limit-Ip-State": "5:10:60"}, 200.0)    # the site says we're penalised
        self.assertEqual(lim.wait_needed(201.0), (59.0, True))

    def test_429_honours_retry_after_and_sends_nothing_until_then(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            opener = FakeOpener(http_error(429, '{"error":{"message":"Rate limit exceeded"}}', {"Retry-After": "42"}))
            c = client(opener, tmp)
            with self.assertRaises(RateLimited) as cm:
                c.search({"query": {}})
            self.assertEqual(cm.exception.seconds, 42)
            with self.assertRaises(RateLimited):
                c.search({"query": {}})
            self.assertEqual(len(opener.requests), 1)                   # the second search never went out

    def test_network_down(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            c = client(FakeOpener(urllib.error.URLError("no route")), tmp)
            with self.assertRaises(TradeError) as cm:
                c.search({"query": {}})
            self.assertIn("internet", str(cm.exception))

    def test_cloudflare_page(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            c = client(FakeOpener(http_error(403, "<html>challenge</html>", ctype="text/html")), tmp)
            with self.assertRaises(TradeError) as cm:
                c.search({"query": {}})
            self.assertIn("protection", str(cm.exception))

    def test_user_agent_and_no_login(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            opener = FakeOpener(FakeResponse({"id": "x", "result": [], "total": 0}))
            c = client(opener, tmp)
            self.assertEqual(c.search({"query": {}}), ("x", [], 0))
            req = opener.requests[0]
            self.assertTrue(req.get_header("User-agent").startswith("GearCheck/"))
            self.assertIsNone(req.get_header("Cookie"))

    def test_stats_cached_on_disk(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            opener = FakeOpener(FakeResponse({"result": []}))
            c = client(opener, tmp)
            c.stats()
            c.stats()
            self.assertEqual(len(opener.requests), 1)
            self.assertTrue(os.path.exists(os.path.join(tmp, "trade_stats.json")))

    def test_no_results(self):
        fake = FakeTrade([])
        found = market.run_search(fake, read_item(fixture("gloves_copy.txt")), None)
        self.assertEqual((found["total"], found["listings"]), (0, []))
        self.assertEqual(market.score_listings(None, found), [])
        self.assertEqual(market.pick_best([]), (None, "none of these make your build stronger"))


def find_pob_dir():
    d = os.environ.get("GEARCHECK_POB_DIR")
    if d:
        return d
    try:
        from app.settings import Settings
        d = Settings().get("pob_dir")
        if d:
            return d
        from app.find_pob import find_pob2_dir
        return find_pob2_dir()
    except Exception:
        return None


POB_DIR = find_pob_dir()


@unittest.skipUnless(POB_DIR and os.path.isdir(POB_DIR), "Path of Building 2 not found")
class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from engine.pob_engine import PobEngine
        cls.engine = PobEngine(POB_DIR)
        cls.engine.start()
        assert cls.engine.load_build(os.path.join(FIX, "build.xml")).get("ok")
        skills = cls.engine.list_skills()
        options = skills.get("skills", skills) if isinstance(skills, dict) else skills
        evis = next(s for s in options if s.get("name") == "Eviscerate")
        cls.engine.set_set_skill(1, 0)
        cls.engine.set_main_skill(evis["index"])

    def test_own_gloves_change_nothing(self):
        r = self.engine.score(fixture("gloves_copy.txt"))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["best"]["slotName"], "Gloves")
        self.assertLess(abs(r["best"]["dpsPct"]), 1)

    def test_weights_find_what_matters(self):
        item, weights = market.prepare(self.engine, fixture("gloves_copy.txt"))
        self.assertEqual(item["slot"], "Gloves")
        top = max(weights, key=weights.get)
        self.assertEqual(top, "+2 to Level of all Melee Skills")

    def test_full_flow_gloves(self):
        item, weights = market.prepare(self.engine, fixture("gloves_copy.txt"))
        saved = fixture("listings_gloves.json")
        fake = FakeTrade(saved["listings"], saved["total"])
        found = market.run_search(fake, item, weights)
        self.assertEqual(len(fake.queries), 1)
        rows = market.score_listings(self.engine, found)
        self.assertEqual(len(rows), 10)
        for row in rows:
            self.assertTrue(row["ok"], row)
            self.assertEqual(row["slot"], "Gloves")
            self.assertIsNotNone(row["divines"])
        best, why = market.pick_best(rows)
        self.assertIsInstance(why, str)

    def test_swords_compared_with_main_weapon_and_requirements(self):
        item, weights = market.prepare(self.engine, fixture("greatsword_copy.txt"))
        self.assertEqual(item["slot"], "Weapon 1")
        found = {"listings": fixture("listings_swords.json")["listings"], "rates": RATES, "notes": {}, "slot": item["slot"]}
        rows = market.score_listings(self.engine, found)
        for row in rows:
            self.assertEqual(row["slotName"], "Weapon 1")         # your main weapon, not an empty set
            self.assertLess(row["dpsPct"], 0)                     # 1-exalt swords vs a top Greatsword
        self.assertTrue(any(r["reqShort"] for r in rows))         # losing its +33 Dex leaves you short
        short = next(r for r in rows if r["reqShort"])["reqShort"][0]
        self.assertLess(short["have"], short["need"])

    def test_unreadable_listing_does_not_stop_the_rest(self):
        found = {"listings": [{"item": {"typeLine": "Not A Real Base"}, "listing": {}}] +
                 fixture("listings_swords.json")["listings"][:1], "rates": RATES, "notes": {}}
        rows = market.score_listings(self.engine, found)
        self.assertFalse(rows[0]["ok"])
        self.assertTrue(rows[1]["ok"])


if __name__ == "__main__":
    unittest.main()
