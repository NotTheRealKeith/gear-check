"""The Market panel's brain: which mode, cached answers, and running searches. No Tk here (tested on its own).

After each check, the popup's Market block opens in one of two modes (auto_mode):
  BUY   the verdict is STRONGER: similar or better instant-buyout listings, scored on your build
        (market.py: weigh_mods -> run_search -> score_listings -> pick_best, ranked by damage % per divine)
  SELL  anything else (weaker, trade-off, flasks, charms, currency …): what it would sell for
        (pricing.price_item: start-here and quick-sale prices, confidence, comparable listings)
The toggle switches mode for that item only, remembered for this session (choose()).

start(text, mode) gives back what to show straight away: a cached answer (same item and mode, under
CACHE_FOR old), or "loading" while a worker thread searches. The worker puts ("mkt", job, key, mode, kind,
data) on the events queue; main_window's pump() hands it to answer(), which (on the main thread, so PoB2
can score BUY listings) turns it into a state and caches it. Errors aren't cached, so the next check tries
again. Nothing searches unless a check (F7 or a copied item) or a click asks for it; trade_api.py keeps to
the trade site's rate limits.

States (dicts, rendered by market_panel.py):
  {"state": "loading", "status": text}
  {"state": "error", "message": text}
  {"state": "buy", "found", "rows", "best", "why", "time"}
  {"state": "sell", "result" (pricing.price_item's), "time"}

Used by: main_window.py. Uses: market.py, pricing.py, trade_search.py, trade_query.py, trade_api.py.
"""
import re
import threading
import time
import traceback

from app.market import prepare, run_search, score_listings, pick_best
from app.pricing import price_item
from app.settings import log
from app.trade_api import TradeError
from app.trade_query import read_item
from app.trade_search import ranges_from_templates

BUY, SELL = "buy", "sell"
CACHE_FOR = 5 * 60     # seconds a Market answer is reused for the same item


def auto_mode(result):
    """BUY if Gear Check says the item is an upgrade for your build, else SELL."""
    if not result or not result.get("ok"):
        return SELL
    best = result["results"][0]
    if best.get("kind") in ("flask", "charm"):
        return SELL
    return BUY if best.get("verdict", "").startswith("STRONGER") else SELL


def item_key(text):
    """The same item copied twice gives the same key (the Market's price note and spacing don't count)."""
    lines = [ln.strip() for ln in (text or "").replace("\r\n", "\n").split("\n")]
    return "\n".join(ln for ln in lines if ln and not ln.startswith("Note:"))


def setting_number(text, default, low, high):
    """A whole number from config.ini, kept between low and high; `default` if it isn't a number."""
    try:
        return min(max(int(float(text)), low), high)
    except (TypeError, ValueError):
        return default


def ago(t, now=None):
    secs = (now or time.time()) - t
    if secs < 60:
        return "just now"
    if secs < 3600:
        return f"{int(secs // 60)} min ago"
    return f"{int(secs // 3600)} h ago"


class MarketFlow:
    def __init__(self, client, events, get_engine, get_setting=lambda key, default="": default, spawn=None):
        self.client = client              # TradeClient
        self.events = events              # main_window's queue; pump() calls answer()
        self.get_engine = get_engine      # () -> PobEngine (None until PoB2 has started)
        self.get_setting = get_setting
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.choices = {}                 # item key -> mode you picked with the toggle
        self.cache = {}                   # (item key, mode) -> finished state
        self.running = {}                 # (item key, mode) -> job number of the search in progress
        self.job = 0

    # ---------- which mode ----------

    def mode_for(self, text, result):
        """Your toggle choice for this item if you made one, else auto_mode."""
        return self.choices.get(item_key(text)) or auto_mode(result)

    def is_manual(self, text):
        return item_key(text) in self.choices

    def choose(self, text, mode):
        self.choices[item_key(text)] = mode

    # ---------- searching ----------

    def start(self, text, mode, result=None):
        """What to show now for this item and mode; starts a search if there's no fresh answer."""
        key = item_key(text)
        cached = self.cache.get((key, mode))
        if cached and time.time() - cached["time"] < CACHE_FOR:
            return cached
        if (key, mode) in self.running:
            return {"state": "loading", "status": "Searching the trade site…"}
        item = read_item(text)
        if not item:
            return {"state": "error", "message": "That doesn't look like an item."}
        try:
            work = self._buy_work(text, result) if mode == BUY else self._sell_work(item)
        except TradeError as e:
            return {"state": "error", "message": str(e)}
        except Exception:
            log(traceback.format_exc())
            return {"state": "error", "message": "Something went wrong reading that item (details in gearcheck.log)."}
        self.job += 1
        job = self.job
        self.running[(key, mode)] = job

        def run():
            self.client.status = lambda msg: self.events.put(("mkt", job, key, mode, "status", msg))
            try:
                self.events.put(("mkt", job, key, mode, "done", work()))
            except TradeError as e:
                self.events.put(("mkt", job, key, mode, "error", str(e)))
            except Exception:
                log(traceback.format_exc())
                self.events.put(("mkt", job, key, mode, "error",
                                 "Something went wrong talking to the trade site (details in gearcheck.log)."))

        self.spawn(run)
        return {"state": "loading", "status": "Getting the trade site's lists…"}

    def _buy_work(self, text, result):
        """BUY: weigh the mods with PoB2 now (main thread), then search on the worker thread. Listings are
        compared in the slot the popup's verdict is for, so the list agrees with the verdict."""
        engine = self.get_engine()
        if not engine:
            raise TradeError("Path of Building isn't running yet.")
        slot = result["results"][0]["slotName"] if result and result.get("ok") else ""
        item, weights = prepare(engine, text, slot)
        min_pct = setting_number(self.get_setting("market_min_pct"), 80, 10, 100)
        max_mods = setting_number(self.get_setting("market_mods"), 4, 1, 8)
        return lambda: run_search(self.client, item, weights, min_pct, max_mods)

    def _sell_work(self, item):
        """SELL: a unique's roll ranges from PoB2's list if the copy doesn't show them, then price it."""
        ranges = None
        engine = self.get_engine()
        if item["rarity"] == "Unique" and engine and not any(m["ranges"] for m in item["mods"]):
            try:
                ranges = ranges_from_templates(engine.unique_ranges(item["name"]).get("lines") or [])
            except Exception:
                log(traceback.format_exc())
        return lambda: price_item(self.client, item, ranges)

    def answer(self, job, key, mode, kind, data):
        """A message from a worker (main thread). Returns (key, mode, state) for the popup."""
        if kind == "status":
            return key, mode, {"state": "loading", "status": data}
        if self.running.get((key, mode)) == job:
            del self.running[(key, mode)]
        if kind == "error":
            return key, mode, {"state": "error", "message": data}
        if mode == BUY:
            try:
                rows = score_listings(self.get_engine(), data)
            except Exception:
                log(traceback.format_exc())
                return key, mode, {"state": "error", "message": "Something went wrong scoring the listings."}
            best, why = pick_best(rows)
            state = {"state": "buy", "found": data, "rows": rows, "best": best, "why": why, "time": time.time()}
        else:
            state = {"state": "sell", "result": data, "time": time.time()}
        self.cache[(key, mode)] = state
        return key, mode, state


def source_line(state):
    """Where the Market numbers come from, for the panel header: 'Trade · 10 listings · just now'."""
    if state.get("state") == "buy":
        return f"Trade · {len(state['rows'])} listings · {ago(state['time'])}"
    if state.get("state") == "sell":
        r = state["result"]
        if r["kind"] == "stackable":
            return f"Exchange · {r['total']} offers · {ago(state['time'])}"
        return f"Trade · {r['total']} found · {ago(state['time'])}"
    return "Trade"


def short(text, n):
    text = re.sub(r"\s+", " ", text or "")
    return text if len(text) <= n else text[:n - 1] + "…"
