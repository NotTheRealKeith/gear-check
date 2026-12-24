"""Talking to the PoE2 trade site (pathofexile.com/trade2) and poe.ninja. Only for the popup's MARKET box.

Rules (the user's, so Gear Check never gets anyone in trouble with GGG):
  - Only runs when you check an item (hotkey or Market "Copy item"), at most once per item (answers are
    cached for a few minutes), or when you click Try again / switch BUY-SELL. Nothing in the background,
    no polling, no sweeping.
  - No login, no POESESSID. If a call ever needs one, it fails with a message instead.
  - Says who it is (USER_AGENT), and obeys the trade site's rate limits: it reads the X-Rate-Limit-*
    headers on every answer, keeps under each limit, keeps MIN_SEARCH_GAP seconds between searches,
    and after a 429 ("slow down") waits as long as Retry-After says before sending anything else.
  - Never retries in a loop. Errors become TradeError with a plain-language message.

The trade site's lists (mod text -> stat id, currencies) are cached in cache/ next to config.ini and
refreshed once a day; currency values (in divines, from poe.ninja) are kept for 30 minutes.

Everything here blocks (waits for the network), so app/market.py calls it from a worker thread.

Used by: app/market.py, app/pricing.py. Uses: app/settings.py (paths, VERSION, log).
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from app.settings import CACHE_DIR, VERSION, log

USER_AGENT = f"GearCheck/{VERSION} (contact: https://github.com/NotTheRealKeith)"
SITE = "https://www.pathofexile.com"
TRADE_PAGE = SITE + "/trade2/search/poe2/{league}/{search_id}"
NINJA_RATES = "https://poe.ninja/poe2/api/economy/exchange/current/overview?league={league}&type=Currency"

MIN_SEARCH_GAP = 6.0       # seconds between searches, even when the limits would allow more
MAX_WAIT = 20.0            # wait for a limit up to this long; longer and we say "try again in N s"
DATA_MAX_AGE = 24 * 3600   # refresh the stat and league lists daily
RATES_MAX_AGE = 30 * 60    # currency values: 30 minutes
TIMEOUT = 20


class TradeError(Exception):
    """Something went wrong; str(e) is a plain-language message for the window."""


class RateLimited(TradeError):
    def __init__(self, seconds):
        self.seconds = int(seconds + 0.999)
        super().__init__(f"The trade site asked Gear Check to slow down. Try again in {self.seconds} seconds.")


def parse_rules(text):
    """'5:10:60,15:60:300' -> [(5, 10, 60), (15, 60, 300)]  (hits, per seconds, penalty seconds)."""
    rules = []
    for part in (text or "").split(","):
        bits = part.strip().split(":")
        if len(bits) == 3 and all(b.strip().isdigit() for b in bits):
            rules.append(tuple(int(b) for b in bits))
    return rules


class Limiter:
    """Keeps one kind of request (searches, or fetches) under the trade site's limits.

    The site tells us its rules (X-Rate-Limit-Ip) and how many requests it has counted (…-Ip-State) in
    every answer. We remember when we sent each request and wait before the next one would go over.
    """

    def __init__(self, min_gap=0.0, rules=None):
        self.min_gap = min_gap
        self.rules = rules or []
        self.sent = []            # times we sent requests (last hour or so)
        self.blocked_until = 0.0  # after a 429 or an active penalty

    def wait_needed(self, now):
        if self.blocked_until > now:
            return self.blocked_until - now, True
        wait = 0.0
        if self.sent and self.min_gap:
            wait = max(wait, self.sent[-1] + self.min_gap - now)
        for hits, period, _ in self.rules:
            allowed = hits - 1 if hits > 2 else hits   # keep one spare, in case other tools share your connection
            recent = [t for t in self.sent if t > now - period]
            if allowed > 0 and len(recent) >= allowed:
                wait = max(wait, recent[-allowed] + period - now)
        return max(wait, 0.0), False

    def note_sent(self, now):
        self.sent.append(now)
        self.sent = [t for t in self.sent if t > now - 3600]

    def note_answer(self, headers, now):
        rules = parse_rules(headers.get("X-Rate-Limit-Ip"))
        if rules:
            self.rules = rules
        # State "hits:period:penalty": a penalty > 0 means we're blocked for that long already.
        for hits, period, penalty in parse_rules(headers.get("X-Rate-Limit-Ip-State")):
            if penalty > 0:
                self.blocked_until = max(self.blocked_until, now + penalty)


class TradeClient:
    """One per app. Thread-safe enough for one worker at a time (market.py runs one search at a time)."""

    def __init__(self, league="", cache_dir=CACHE_DIR, opener=None):
        self.league = league
        self.cache_dir = cache_dir
        self.opener = opener or urllib.request.urlopen   # tests pass a fake
        # Defaults are what the site sent in Dec 2026; replaced by the headers of each answer.
        self.limits = {"search": Limiter(MIN_SEARCH_GAP, [(5, 10, 60), (15, 60, 300), (30, 300, 1800)]),
                       "fetch": Limiter(0.5, [(12, 4, 10), (16, 12, 300)]),
                       "exchange": Limiter(MIN_SEARCH_GAP, [(5, 15, 60), (10, 90, 300), (30, 300, 1800)]),
                       "data": Limiter(1.0, [])}
        self.lock = threading.Lock()
        self.rates = None
        self.rates_time = 0.0
        self._local = threading.local()   # status callback per worker thread (see the status property)

    @property
    def status(self):
        """Called with "Waiting 4 s…" etc. Each worker thread sets its own (market_flow.py), so two searches
        running one after the other never show each other's messages."""
        return getattr(self._local, "status", None) or (lambda text: None)

    @status.setter
    def status(self, fn):
        self._local.status = fn

    # ---------- the one place that sends requests ----------

    def _request(self, kind, url, body=None):
        limiter = self.limits.get(kind)
        with self.lock:
            if limiter:
                wait, blocked = limiter.wait_needed(time.time())
                if blocked or wait > MAX_WAIT:
                    raise RateLimited(wait)
                if wait > 0:
                    self.status(f"Waiting {wait:.0f} s for the trade site's limit…")
                    time.sleep(wait)
                limiter.note_sent(time.time())
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
            try:
                with self.opener(req, timeout=TIMEOUT) as resp:
                    if limiter:
                        limiter.note_answer(resp.headers, time.time())
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if limiter:
                    limiter.note_answer(e.headers, time.time())
                raise self._http_problem(e, limiter) from None
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                log(f"trade: network problem for {url}: {e}")
                raise TradeError("Can't reach the trade site. Check your internet connection and try again.") from None
            except ValueError:
                log(f"trade: answer from {url} wasn't JSON")
                raise TradeError("The trade site sent back something Gear Check couldn't read. "
                                 "It may be down for maintenance; try again later.") from None

    def _http_problem(self, e, limiter):
        ctype = (e.headers.get("Content-Type") or "") if e.headers else ""
        try:
            text = e.read().decode("utf-8", "replace")
        except Exception:
            text = ""
        log(f"trade: HTTP {e.code} for {e.url}: {text[:300]}")
        if e.code == 429:
            try:
                secs = float(e.headers.get("Retry-After") or 60)
            except ValueError:
                secs = 60.0
            if limiter:
                limiter.blocked_until = max(limiter.blocked_until, time.time() + secs)
            return RateLimited(secs)
        if "html" in ctype or e.code in (403, 503):
            return TradeError("The trade site's protection stopped the request (or the site is busy). "
                              "Wait a few minutes and try again.")
        if e.code == 401:
            return TradeError("The trade site wants a login for this, and Gear Check doesn't log in.")
        message = ""
        try:
            message = json.loads(text).get("error", {}).get("message", "")
        except (ValueError, AttributeError):
            pass
        return TradeError(f"The trade site said no: {message or ('error ' + str(e.code))}")

    # ---------- cached lists ----------

    def _cached(self, name, url, max_age=DATA_MAX_AGE):
        path = os.path.join(self.cache_dir, name)
        try:
            if time.time() - os.path.getmtime(path) < max_age:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
        except (OSError, ValueError):
            pass
        try:
            data = self._request("data", url)
        except TradeError:
            # Old copy beats nothing (e.g. the site is down for a moment).
            try:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                raise
        os.makedirs(self.cache_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        return data

    def stats(self):
        """The trade site's mod list: {"result": [{"id": "explicit", "entries": [{id, text}, …]}, …]}."""
        return self._cached("trade_stats.json", SITE + "/api/trade2/data/stats")

    def static(self):
        """The trade site's list of stackable things (currency, runes, omens, essences, uncut gems …):
        {"result": [{"id": "Runes", "entries": [{"id": "greater-iron-rune", "text": "Greater Iron Rune"}, …]}]}."""
        return self._cached("trade_static.json", SITE + "/api/trade2/data/static")

    def current_league(self):
        """The league to search: the one you set, else the newest softcore trade league."""
        if self.league:
            return self.league
        leagues = [lg["id"] for lg in self._cached("trade_leagues.json", SITE + "/api/trade2/data/leagues")
                   .get("result", []) if lg.get("realm", "poe2") == "poe2"]
        for lg in leagues:
            if lg not in ("Standard", "Hardcore") and not lg.startswith(("HC ", "Hardcore", "SSF")):
                return lg
        return leagues[0] if leagues else "Standard"

    # ---------- searching ----------

    def search(self, query):
        """Run a search. Returns (search id, list of listing ids cheapest first, total found)."""
        league = urllib.parse.quote(self.current_league())
        r = self._request("search", f"{SITE}/api/trade2/search/poe2/{league}", query)
        return r.get("id", ""), r.get("result", []), r.get("total", 0)

    def fetch(self, ids, search_id):
        """The listings for up to 10 ids from search()."""
        if not ids:
            return []
        url = f"{SITE}/api/trade2/fetch/{','.join(ids[:10])}?query={urllib.parse.quote(search_id)}"
        return [x for x in self._request("fetch", url).get("result", []) if x]

    def exchange(self, want, have=("exalted", "divine", "chaos")):
        """Bulk exchange offers for one stackable (its static id). Returns (exchange id, offers), offers like
        {"listing": {"indexed", "offers": [{"exchange": {currency, amount}, "item": {currency, amount, stock}}]}}."""
        league = urllib.parse.quote(self.current_league())
        body = {"query": {"status": {"option": "online"}, "have": list(have), "want": [want]},
                "sort": {"have": "asc"}, "engine": "new"}
        r = self._request("exchange", f"{SITE}/api/trade2/exchange/poe2/{league}", body)
        result = r.get("result") or {}
        return r.get("id", ""), list(result.values()) if isinstance(result, dict) else list(result)

    def exchange_url(self, exchange_id):
        return f"{SITE}/trade2/exchange/poe2/{urllib.parse.quote(self.current_league())}/{exchange_id}"

    def page_url(self, search_id):
        """The search on the trade site, for your browser."""
        return TRADE_PAGE.format(league=urllib.parse.quote(self.current_league()), search_id=search_id)

    # ---------- prices ----------

    def divine_rates(self):
        """{currency id: value in divines} from poe.ninja, e.g. {"divine": 1, "exalted": 0.0034, …}.
        Returns {} if poe.ninja can't be reached (prices are then shown but not compared)."""
        if self.rates is not None and time.time() - self.rates_time < RATES_MAX_AGE:
            return self.rates
        url = NINJA_RATES.format(league=urllib.parse.quote(self.current_league()))
        path = os.path.join(self.cache_dir, "currency_rates.json")
        try:
            data = self._request(None, url)
            os.makedirs(self.cache_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except TradeError:
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return {}
        rates = {"divine": 1.0}
        for line in data.get("lines", []):
            if line.get("id") and line.get("primaryValue"):
                rates[line["id"]] = float(line["primaryValue"])
        self.rates, self.rates_time = rates, time.time()
        return rates
