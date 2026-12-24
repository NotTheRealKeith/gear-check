"""Tests for the popup's MARKET box (market_flow.py, market_panel.py, the wiring in main_window.py).

Run from the gear-check folder:   python -m unittest discover tests

What the spec asked for:
  - an upgrade (STRONGER) opens the Market box in BUY mode
  - anything else opens it in SELL mode
  - the BUY/SELL toggle, remembered for that item only
  - a trade site error shows as "Market: ..." while Gear Check's verdict stays on screen

FlowTests use no PoB2 and no Tk. PopupTests open the real popup (Tk) on the test build with fake trade
answers; they need Path of Building 2 like test_market's EngineTests. Nothing talks to the internet, and
searches run straight away instead of on a thread.
"""
import os
import queue
import sys
import tkinter as tk
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from app import market_flow                                                  # noqa: E402
from app.market_flow import MarketFlow, BUY, SELL, auto_mode, item_key       # noqa: E402
from app.trade_api import RateLimited                                        # noqa: E402
from app.trade_listing import listing_text                                   # noqa: E402
from test_market import fixture, FIX, POB_DIR                                # noqa: E402
from test_pricing import FakeTrade                                           # noqa: E402

GLOVES = fixture("gloves_copy.txt")


def verdict(v, kind="gear"):
    return {"ok": True, "results": [{"verdict": v, "kind": kind, "slotName": "Gloves"}]}


def run_now(fn):
    fn()


def drain(events, handle):
    """Hand every queued worker message to `handle` (what main_window.pump does)."""
    while True:
        try:
            ev = events.get_nowait()
        except queue.Empty:
            return
        handle(*ev[1:])


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.events = queue.Queue()

    def flow(self, client):
        return MarketFlow(client, self.events, lambda: None, spawn=run_now)

    def test_upgrade_opens_in_buy(self):
        self.assertEqual(auto_mode(verdict("STRONGER")), BUY)
        self.assertEqual(auto_mode(verdict("STRONGER (on weapon set II)")), BUY)

    def test_anything_else_opens_in_sell(self):
        for v in ("WEAKER", "TRADE-OFF", "NO REAL CHANGE"):
            self.assertEqual(auto_mode(verdict(v)), SELL, v)
        self.assertEqual(auto_mode(verdict("STRONGER", kind="flask")), SELL)
        self.assertEqual(auto_mode({"ok": False, "error": "This isn't gear"}), SELL)
        self.assertEqual(auto_mode(None), SELL)

    def test_toggle_is_remembered_for_that_item_only(self):
        f = self.flow(FakeTrade())
        weaker = verdict("WEAKER")
        self.assertEqual(f.mode_for(GLOVES, weaker), SELL)
        self.assertFalse(f.is_manual(GLOVES))
        f.choose(GLOVES, BUY)
        self.assertEqual(f.mode_for(GLOVES, weaker), BUY)
        self.assertTrue(f.is_manual(GLOVES))
        # The same item copied again from the Market (with a price note) keeps the choice ...
        self.assertEqual(f.mode_for(GLOVES + "\nNote: ~b/o 3 exalted\n", weaker), BUY)
        # ... and another item still opens in its automatic mode.
        other = fixture("price_amulet_adv.txt")
        self.assertEqual(f.mode_for(other, weaker), SELL)
        self.assertFalse(f.is_manual(other))

    def test_sell_search_answers_and_is_cached(self):
        saved = fixture("listings_gloves.json")
        fake = FakeTrade(saved["listings"], totals=[2699])
        f = self.flow(fake)
        self.assertEqual(f.start(GLOVES, SELL)["state"], "loading")
        states = []
        drain(self.events, lambda *m: states.append(f.answer(*m)[2]))
        self.assertEqual(states[-1]["state"], "sell")
        self.assertTrue(states[-1]["result"]["price"])
        searches = len(fake.queries)
        # Checking the same item again shows the saved answer without asking the trade site again.
        self.assertEqual(f.start(GLOVES, SELL)["state"], "sell")
        self.assertEqual(len(fake.queries), searches)
        self.assertTrue(market_flow.source_line(states[-1]).startswith("Trade · 2699 found"))

    def test_buy_search_uses_the_verdicts_slot(self):
        seen = {}

        def fake_prepare(engine, text, slot=""):
            seen["slot"] = slot
            return {"slot": slot}, {}

        f = MarketFlow(FakeTrade(), self.events, lambda: object(), spawn=run_now)
        with mock.patch.object(market_flow, "prepare", fake_prepare), \
                mock.patch.object(market_flow, "run_search", lambda *a: {"listings": [], "url": "u"}), \
                mock.patch.object(market_flow, "score_listings", lambda engine, found: []):
            self.assertEqual(f.start(GLOVES, BUY, verdict("STRONGER"))["state"], "loading")
            states = []
            drain(self.events, lambda *m: states.append(f.answer(*m)[2]))
        self.assertEqual(seen["slot"], "Gloves")
        self.assertEqual(states[-1]["state"], "buy")
        self.assertEqual(states[-1]["rows"], [])

    def test_buy_without_pob_is_a_market_message(self):
        f = self.flow(FakeTrade())
        state = f.start(GLOVES, BUY, verdict("STRONGER"))
        self.assertEqual(state["state"], "error")
        self.assertIn("Path of Building", state["message"])

    def test_error_is_shown_and_not_cached(self):
        fake = FakeTrade(error=RateLimited(20))
        f = self.flow(fake)
        f.start(GLOVES, SELL)
        states = []
        drain(self.events, lambda *m: states.append(f.answer(*m)[2]))
        self.assertEqual(states[-1]["state"], "error")
        self.assertIn("20 seconds", states[-1]["message"])
        self.assertEqual(f.cache, {})
        self.assertEqual(f.running, {})
        # "Try again" (or checking it again) really searches again.
        fake.error = None
        fake.listings = fixture("listings_gloves.json")["listings"]
        self.assertEqual(f.start(GLOVES, SELL)["state"], "loading")
        drain(self.events, lambda *m: states.append(f.answer(*m)[2]))
        self.assertEqual(states[-1]["state"], "sell")

    def test_item_key_ignores_price_note_and_spacing(self):
        self.assertEqual(item_key("a\r\n\r\nb\nNote: ~price 1 divine\n"), "a\nb")


def texts(widget):
    """Every Label text inside `widget`, depth first."""
    out = []
    for w in widget.winfo_children():
        if isinstance(w, tk.Label):
            out.append(w.cget("text"))
        out += texts(w)
    return out


@unittest.skipUnless(POB_DIR and os.path.isdir(POB_DIR), "Path of Building 2 not found")
class PopupTests(unittest.TestCase):
    """The real popup and main_window's Market wiring, on the test build, with fake trade answers."""

    @classmethod
    def setUpClass(cls):
        from engine.pob_engine import PobEngine
        from app.main_window import GearCheckApp
        from app.popup import ResultPopup
        cls.engine = PobEngine(POB_DIR)
        cls.engine.start()
        assert cls.engine.load_build(os.path.join(FIX, "build.xml")).get("ok")
        skills = cls.engine.list_skills()
        options = skills.get("skills", skills) if isinstance(skills, dict) else skills
        evis = next(s for s in options if s.get("name") == "Eviscerate")
        cls.engine.set_set_skill(1, 0)
        cls.engine.set_main_skill(evis["index"])
        cls.root = tk.Tk()
        cls.root.withdraw()

        # Just the parts of GearCheckApp the check and the Market box use (no config.ini, hotkey or window).
        app = GearCheckApp.__new__(GearCheckApp)
        app.root, app.engine, app.events = cls.root, cls.engine, queue.Queue()
        app.settings = mock.Mock()
        app.settings.get = lambda key, default="": default
        app.build_changed_on_disk = lambda: False
        app.mark_inventory = lambda *a: None
        app.equipped_it = lambda *a: None
        app.market_text, app.market_result, app.market_mode = "", None, None
        app.popup = ResultPopup(app)
        # Don't let the popup close itself because the real mouse is elsewhere or time passes.
        app.popup._watch_mouse = lambda p: None
        app.popup._auto_close = lambda p: None
        cls.app = app

    @classmethod
    def tearDownClass(cls):
        cls.app.popup.close()
        cls.root.destroy()

    def check(self, text, fake):
        """F7 on `text` with the trade site answering from `fake`; returns the popup's texts."""
        app = self.app
        app.trade = fake
        app.market_flow = MarketFlow(fake, app.events, lambda: app.engine, spawn=run_now)
        app.check_text(text)
        drain(app.events, app.market_answer)
        self.root.update()
        return texts(app.popup.window)

    def tearDown(self):
        self.app.popup.close()

    def test_upgrade_opens_in_buy(self):
        swords = fixture("listings_swords.json")["listings"]
        shown = self.check(listing_text(swords[1]), FakeTrade(swords, totals=[3]))
        self.assertTrue(self.app.market_result["results"][0]["verdict"].startswith("STRONGER"))
        self.assertEqual(self.app.market_mode, BUY)
        self.assertIn(" BUY ", shown)
        self.assertIn("BUY: find it cheaper / better (auto)", shown)
        self.assertIn("FOR YOUR BUILD (PoB)", shown)
        self.assertTrue(any(t.startswith("Trade · 3 listings") for t in shown))

    def test_non_upgrade_opens_in_sell(self):
        gloves = fixture("listings_gloves.json")["listings"]
        shown = self.check(GLOVES, FakeTrade(gloves, totals=[2699]))
        self.assertFalse(self.app.market_result["results"][0]["verdict"].startswith("STRONGER"))
        self.assertEqual(self.app.market_mode, SELL)
        self.assertIn(" SELL ", shown)
        self.assertIn("START HERE", shown)

    def test_manual_toggle(self):
        gloves = fixture("listings_gloves.json")["listings"]
        fake = FakeTrade(gloves, totals=[2699, 2699, 2699])
        self.check(GLOVES, fake)
        self.assertEqual(self.app.market_mode, SELL)
        self.app.market_toggle(BUY)                    # what clicking the BUY chip does
        drain(self.app.events, self.app.market_answer)
        self.root.update()
        shown = texts(self.app.popup.window)
        self.assertEqual(self.app.market_mode, BUY)
        self.assertIn("BUY: find it cheaper / better (your pick)", shown)
        # Checking the same gloves again opens in BUY: the choice is remembered for this item.
        flow = self.app.market_flow
        self.app.check_text(GLOVES)
        self.assertEqual(self.app.market_mode, BUY)
        self.assertIs(self.app.market_flow, flow)

    def test_market_error_keeps_the_verdict(self):
        shown = self.check(fixture("price_amulet_adv.txt"), FakeTrade(error=RateLimited(20)))
        r = self.app.market_result
        self.assertTrue(r["ok"])
        self.assertIn(r["results"][0]["verdict"], shown)            # the verdict is still on the card
        self.assertIn("GEAR CHECK · your build", shown)
        errors = [t for t in shown if t.startswith("⚠ Market:")]
        self.assertEqual(len(errors), 1)
        self.assertIn("20 seconds", errors[0])
        self.assertIn("Try again", shown)
        self.assertFalse(self.app.popup.market_loading)


if __name__ == "__main__":
    unittest.main()
