"""Tests for the MARKET box in SELL mode (pricing.py, trade_search.py in SELL mode). Nothing here talks to the internet or uses PoB2.

Run from the gear-check folder:   python -m unittest discover tests

The four saved items the feature was specified with: a rare weapon (tests/fixtures/price_greatsword_adv.txt),
a rare amulet with +levels (price_amulet_adv.txt), a unique (price_unique_adv.txt) and a stackable rune
(price_rune.txt). For each, the search it builds is checked; then the price maths, relaxing the search,
and every failure (no comparables, rate limited, network down).
"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from app import pricing                                                            # noqa: E402
from app.trade_search import build_search, kind_of, static_id, ranges_from_templates  # noqa: E402
from app.trade_api import TradeError, RateLimited                                   # noqa: E402
from app.trade_query import read_item, StatIndex                                    # noqa: E402
from test_market import fixture, RATES                                              # noqa: E402

INDEX = StatIndex(fixture("trade_stats_small.json"))


def price_query(item, index, pct=85, drop=0, unique_ranges=None):
    """The SELL search."""
    return build_search(item, index, "sell", pct, drop, unique_ranges=unique_ranges)


def item(name):
    return read_item(fixture(name))


def filters_of(q):
    return {f["id"]: f["value"]["min"] for f in q["query"]["stats"][0]["filters"]}


def iso(hours_ago):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - hours_ago * 3600))


def listing(amount, currency="divine", hours=2, mods=()):
    return {"id": f"l{amount}{currency}{hours}", "listing": {"price": {"amount": amount, "currency": currency},
                                                              "indexed": iso(hours)},
            "item": {"typeLine": "Lapis Amulet", "name": "Test", "explicitMods": list(mods)}}


class FakeTrade:
    """Searches answer from `totals` in order (how many were found each time)."""

    def __init__(self, listings=(), totals=None, error=None, offers=None):
        self.listings, self.totals, self.error, self.offers = list(listings), list(totals or []), error, offers
        self.queries = []
        self.status = lambda text: None

    def stats(self):
        return fixture("trade_stats_small.json")

    def static(self):
        return fixture("trade_static_small.json")

    def search(self, query):
        if self.error:
            raise self.error
        self.queries.append(query)
        total = self.totals.pop(0) if self.totals else len(self.listings)
        return "s1", [x["id"] for x in self.listings[:total]], total

    def fetch(self, ids, search_id):
        return [x for x in self.listings if x["id"] in ids]

    def exchange(self, want, have=None):
        if self.error:
            raise self.error
        self.queries.append({"want": want, "have": list(have or [])})
        pool = self.offers.get(tuple(have or ()), self.offers["result"])   # per currency asked, or the default
        return "ex123", list(pool.values())

    def exchange_url(self, exchange_id):
        return "https://www.pathofexile.com/trade2/exchange/poe2/Conquerors%20of%20Wraeclast/" + exchange_id

    def divine_rates(self):
        return RATES

    def page_url(self, search_id):
        return "https://www.pathofexile.com/trade2/search/poe2/Conquerors%20of%20Wraeclast/" + search_id


class SearchTests(unittest.TestCase):
    """The search built for each of the four saved items."""

    def test_rare_weapon(self):
        it = item("price_greatsword_adv.txt")
        self.assertEqual(kind_of(it), "rare")
        q, notes = price_query(it, INDEX, 85)
        query = q["query"]
        self.assertEqual(query["status"]["option"], "securable")
        self.assertEqual(q["sort"], {"price": "asc"})
        self.assertEqual(query["filters"]["type_filters"]["filters"],
                         {"category": {"option": "weapon.twosword"}, "rarity": {"option": "rare"}})
        # +4 melee (T1) stays exactly +4; crit (T3) at 85%; Dexterity isn't key on a weapon; % physical and
        # flat physical are in the pDPS filter instead.
        self.assertEqual(filters_of(q), {"explicit.stat_9187492": 4, "explicit.stat_587431675": 26})
        self.assertEqual(query["filters"]["equipment_filters"]["filters"],
                         {"pdps": {"min": int((425 + 949) / 2 * 0.85)}, "rune_sockets": {"min": 2}})
        self.assertEqual(query["filters"]["misc_filters"]["filters"], {"corrupted": {"option": "false"}})
        self.assertEqual([k["desc"] for k in notes["keys"]],
                         ["4+ to Level of all Melee Skills (T1)", "26%+ increased Critical Hit Chance (T3)"])

    def test_rare_amulet_with_levels(self):
        it = item("price_amulet_adv.txt")
        q, notes = price_query(it, INDEX, 85)
        # Key: +2 melee (T2), cold res (T2, as a total), life (T3, as a total). Not accuracy (T7), Dex (T6),
        # rarity (T5), or the implicit.
        self.assertEqual(filters_of(q), {"explicit.stat_9187492": 2, "pseudo.pseudo_total_cold_resistance": 31,
                                         "pseudo.pseudo_total_life": 109})
        self.assertEqual(q["query"]["filters"]["type_filters"]["filters"]["category"]["option"], "accessory.amulet")
        # Relaxing drops the weakest key mod first (life, T3), then lowers the minimums.
        q1, _ = price_query(it, INDEX, 85, drop=1)
        self.assertNotIn("pseudo.pseudo_total_life", filters_of(q1))
        q2, _ = price_query(it, INDEX, 75, drop=1)
        self.assertEqual(filters_of(q2)["pseudo.pseudo_total_cold_resistance"], 28)

    def test_unique_widest_rolls(self):
        it = item("price_unique_adv.txt")
        self.assertEqual(kind_of(it), "unique")
        q, notes = price_query(it, INDEX, 90)
        query = q["query"]
        self.assertEqual((query["name"], query["type"]), ("Carnage Heart", "Amber Amulet"))
        # Widest ranges: attributes (10-20), resistances (10-20), life leeched (100-200); not damage (25-50).
        self.assertEqual(filters_of(q), {"explicit.stat_1379411836": 15, "explicit.stat_2901986750": 13,
                                         "explicit.stat_2112395885": 148})

    def test_unique_plain_copy_uses_pob_ranges(self):
        plain = "\n".join(ln for ln in fixture("price_unique_adv.txt").split("\n") if not ln.startswith("{"))
        plain = plain.replace("+17(10-20)", "+17").replace("+14(10-20)", "+14").replace("164(100-200)", "164") \
                     .replace("42(25-50)", "42").replace("+12(10-15)", "+12")
        it = read_item(plain)
        self.assertFalse(any(m["ranges"] for m in it["mods"]))
        ranges = ranges_from_templates(["+(10-20) to all Attributes", "+(10-20)% to all Elemental Resistances",
                                        "(100-200)% increased amount of Life Leeched",
                                        "(25-50)% increased Damage while Leeching"])
        q, _ = price_query(it, INDEX, 90, unique_ranges=ranges)
        self.assertEqual(len(filters_of(q)), 3)

    def test_stackable_rune(self):
        it = item("price_rune.txt")
        self.assertEqual(kind_of(it), "stackable")
        self.assertEqual(it["stack"], 3)
        self.assertEqual(static_id(it, fixture("trade_static_small.json")), "greater-iron-rune")

    def test_flags(self):
        text = fixture("price_amulet_adv.txt") + "\n--------\nCorrupted\n"
        q, notes = price_query(read_item(text), INDEX, 85)
        self.assertEqual(q["query"]["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "true"})
        frac = fixture("price_amulet_adv.txt").replace("+37(36-40)% to Cold Resistance", "+37(36-40)% to Cold Resistance (fractured)")
        q, _ = price_query(read_item(frac), INDEX, 85)
        self.assertEqual(q["query"]["filters"]["misc_filters"]["filters"]["fractured_item"], {"option": "true"})

    def test_crafting_base(self):
        text = ("Item Class: Amulets\nRarity: Normal\nLapis Amulet\n--------\nQuality: +20%\n--------\n"
                "Item Level: 82\n--------\n+18 to Intelligence (implicit)\n")
        q, notes = price_query(read_item(text), INDEX, 85)
        self.assertEqual(q["query"]["type"], "Lapis Amulet")
        self.assertEqual(q["query"]["filters"]["type_filters"]["filters"]["ilvl"], {"min": 82})
        self.assertEqual(q["query"]["filters"]["type_filters"]["filters"]["quality"], {"min": 20})


class PriceMathsTests(unittest.TestCase):
    def test_bait_dropped_and_start_from_2nd_to_4th(self):
        pts = [{"divines": d, "age": 1} for d in (0.2, 2, 2.2, 2.5, 3, 4, 6)]
        p = pricing.suggest(pts, 12, 0)
        self.assertEqual(p["used"][0]["divines"], 2)                 # 0.2 div is under 40% of 2: bait
        self.assertAlmostEqual(p["start"], 2.5)                      # 2nd-4th of 2, 2.2, 2.5, 3 -> middle
        self.assertAlmostEqual(p["quick"], 1.8)                      # 90% of 2
        self.assertEqual(p["confidence"], "High")
        self.assertIn("suspiciously cheap", p["why"])

    def test_old_listings_count_lower(self):
        fresh = pricing.suggest([{"divines": d, "age": 1} for d in (1, 2, 2, 2, 2)], 10, 0)
        stale = pricing.suggest([{"divines": d, "age": 24 * 7} for d in (1, 2, 2, 2, 2)], 10, 0)
        self.assertLess(stale["start"], fresh["start"])

    def test_confidence(self):
        self.assertEqual(pricing.suggest([{"divines": d, "age": 1} for d in (1, 1.1, 1.2, 1.3)], 30, 0)["confidence"], "High")
        self.assertEqual(pricing.suggest([{"divines": d, "age": 1} for d in (1, 1.5, 2, 2.4)], 6, 0)["confidence"], "Medium")
        self.assertEqual(pricing.suggest([{"divines": d, "age": 1} for d in (1, 1.1)], 2, 2)["confidence"], "Low")
        self.assertIsNone(pricing.suggest([], 0, 2))

    def test_trade_numbers(self):
        self.assertEqual(pricing.round_trade(1.37), 1.5)
        self.assertEqual(pricing.round_trade(12.6), 13)
        self.assertEqual(pricing.round_trade(47), 45)
        self.assertEqual(pricing.fmt_price(2.3, RATES), "2.5 div")
        self.assertTrue(pricing.fmt_price(0.9 * RATES["exalted"], RATES).startswith("1 ex"))   # never 0.9 ex
        ex = pricing.fmt_price(0.15, RATES)                          # cheap: in exalts
        self.assertTrue(ex.endswith("div)") and " ex " in ex, ex)

    def test_age(self):
        self.assertAlmostEqual(pricing.age_hours(iso(5)), 5, delta=0.1)
        self.assertEqual(pricing.fmt_age(30), "30 h ago")
        self.assertEqual(pricing.fmt_age(80), "3 days ago")


class FlowTests(unittest.TestCase):
    def test_amulet_enough_found_first_time(self):
        fake = FakeTrade([listing(d, hours=h, mods=["+2 to Level of all Melee Skills", "+120 to maximum Life"])
                          for d, h in ((1, 1), (1.2, 3), (1.3, 2), (1.5, 1), (2, 30), (3, 100))], totals=[14])
        r = pricing.price_item(fake, item("price_amulet_adv.txt"))
        self.assertEqual((len(fake.queries), r["relaxed"], r["relaxed_how"]), (1, 0, ""))
        self.assertEqual(r["price"]["confidence"], "High")
        self.assertIn("+2 to Level of all Melee Skills", r["points"][0]["keys"])

    def test_relaxes_step_by_step_and_says_so(self):
        fake = FakeTrade([listing(d) for d in (1, 1.5, 2, 2.5, 3, 4)], totals=[1, 2, 6])
        r = pricing.price_item(fake, item("price_amulet_adv.txt"))
        self.assertEqual(len(fake.queries), 3)
        self.assertEqual(r["relaxed"], 2)
        self.assertIn("dropped the weakest key mod", r["relaxed_how"])
        self.assertIn("75%", r["relaxed_how"])
        self.assertEqual(r["price"]["confidence"], "Low")

    def test_no_comparables(self):
        fake = FakeTrade([], totals=[0, 0, 0])
        r = pricing.price_item(fake, item("price_amulet_adv.txt"))
        self.assertIsNone(r["price"])         # the window then says "no comparable listings", no guess

    def test_stackable_uses_exchange(self):
        fake = FakeTrade(offers=fixture("exchange_rune.json"))
        r = pricing.price_item(fake, item("price_rune.txt"))
        self.assertEqual(fake.queries, [{"want": "greater-iron-rune", "have": ["exalted"]}])   # cheap: exalts only
        self.assertEqual(r["kind"], "stackable")
        self.assertEqual(r["stack"], 3)
        self.assertAlmostEqual(r["points"][0]["divines"], RATES["exalted"])   # 1 exalted each
        self.assertIn("exchange", r["url"])

    def test_expensive_stackable_also_asks_in_divines(self):
        def offers(pay, amount, n):
            return {f"{pay}{i}": {"listing": {"indexed": iso(1), "offers": [{"exchange": {"currency": pay, "amount": amount},
                    "item": {"currency": "perfect-iron-rune", "amount": 1, "stock": 1}}]}} for i in range(n)}
        fake = FakeTrade(offers={"result": {}, ("exalted",): offers("exalted", 400, 3), ("divine",): offers("divine", 1, 6)})
        r = pricing.price_item(fake, read_item(fixture("price_rune.txt").replace("Greater Iron Rune", "Lesser Iron Rune")))
        self.assertEqual([q["have"] for q in fake.queries], [["exalted"], ["divine"]])
        self.assertEqual(r["total"], 9)

    def test_rate_limited_and_network_down(self):
        for err, words in ((RateLimited(42), "42 seconds"), (TradeError("Can't reach the trade site."), "reach")):
            with self.assertRaises(TradeError) as cm:
                pricing.price_item(FakeTrade(error=err), item("price_amulet_adv.txt"))
            self.assertIn(words, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
