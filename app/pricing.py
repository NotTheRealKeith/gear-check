"""Price It, part 2: searching, and turning comparable listings into a price you can list at.

price_item(client, item, unique_ranges)   worker thread (network). Stackables: the bulk exchange. Everything
                                         else: trade_search's SELL search, relaxed step by step (RELAX_STEPS) while
                                         fewer than ENOUGH are found, then the cheapest FETCH listings.
suggest(points, found, relaxed)          the price maths (no network, tested on its own):
    - the single cheapest can be a typo or bait: dropped if it's under BAIT_RATIO of the next one
    - recently listed counts more: listings that have sat for days are probably overpriced, so their price
      counts a bit lower (AGE_FACTORS)
    - "start here" = around the 2nd-4th cheapest; "quick sale" = a bit under the cheapest believable one
    - confidence from how many were found, how close the cheapest are, and whether the search was relaxed
fmt_price(divines, rates)                rounded to trade numbers: 1.5 div, 12 div, or 45 ex for cheap items

Nothing here uses Path of Building: this is what the market pays, not what the item does for your build.

Used by: market_flow.py, price_view.py. Uses: trade_api.py, trade_query.py, trade_search.py, trade_listing.py.
"""
import time
from datetime import datetime

from app.trade_search import build_search, kind_of, static_id
from app.trade_listing import listing_name, listing_price, mod_lines
from app.trade_query import StatIndex, stat_text

ENOUGH = 5            # fewer comparable listings than this: relax the search
FETCH = 20            # listings to look at (two fetch calls)
RELAX_STEPS = [       # (weakest key mods dropped, % of your rolls), tried in order
    (0, None),        # None: the normal % (85 for rares, 90 for uniques)
    (1, None),
    (1, 75),
]
BAIT_RATIO = 0.4      # cheapest under 40% of the next one: probably a typo or bait
AGE_FACTORS = ((24, 1.0), (72, 0.95), (None, 0.85))   # listed within 24 h: full price; 3 days; older
QUICK = 0.9           # quick sale: 90% of the cheapest believable listing


def age_hours(indexed, now=None):
    """Hours since a listing went up ("2026-12-23T13:51:27Z"), or None."""
    try:
        t = datetime.fromisoformat(indexed.replace("Z", "+00:00")).timestamp()
    except (AttributeError, ValueError):
        return None
    return max(((now or time.time()) - t) / 3600, 0)


def age_factor(hours):
    for limit, factor in AGE_FACTORS:
        if limit is None or (hours is not None and hours <= limit):
            return factor
    return 1.0


def suggest(points, found, relaxed):
    """points: [{"divines", "age"} …] for comparable listings. found: how many the search found in total.
    relaxed: how many relax steps were needed. Returns None if there's nothing to go on, else
    {"start", "quick", "confidence", "why", "used" (the believable points, cheapest first)}."""
    pts = sorted([p for p in points if p.get("divines")], key=lambda p: p["divines"])
    if not pts:
        return None
    dropped = 0
    while len(pts) >= 3 and pts[0]["divines"] < BAIT_RATIO * pts[1]["divines"] and dropped < 2:
        pts.pop(0)
        dropped += 1
    for p in pts:
        p["effective"] = p["divines"] * age_factor(p.get("age"))
    eff = sorted(p["effective"] for p in pts)
    window = eff[1:4] if len(eff) >= 4 else eff[len(eff) // 2:len(eff) // 2 + 1]
    start = sorted(window)[len(window) // 2]
    quick = min(eff[0] * QUICK, start)
    spread = eff[min(3, len(eff) - 1)] / eff[0] if eff[0] else 99
    if found >= 10 and spread <= 1.5 and relaxed == 0:
        confidence = "High"
    elif found >= ENOUGH and spread <= 2.5 and relaxed <= 1:
        confidence = "Medium"
    else:
        confidence = "Low"
    why = [f"{found} comparable listing{'s' if found != 1 else ''}"]
    if len(eff) > 1:
        why.append("the cheapest few are close" if spread <= 1.5 else
                   "prices are spread out" if spread > 2.5 else "prices vary a bit")
    if relaxed:
        why.append("search had to be loosened")
    if dropped:
        why.append(f"ignored {dropped} suspiciously cheap listing{'s' if dropped > 1 else ''}")
    return {"start": start, "quick": quick, "confidence": confidence, "why": ", ".join(why), "used": pts}


def round_trade(x):
    """A sensible trade number: 1, 1.5, 2 … 10, 12, 15, 20, 25, 50, 100 …"""
    if x <= 0:
        return 0
    if x < 1:
        return round(x * 20) / 20 or 0.05
    if x < 5:
        return round(x * 2) / 2
    if x < 20:
        return float(round(x))
    if x < 100:
        return float(round(x / 5) * 5)
    return float(round(x / 10) * 10)


def round_exalts(ex):
    """Exalts come whole: at least 1; 12, 15, 20 … 45, 50; then tens."""
    if ex < 20:
        return float(max(round(ex), 1))
    if ex < 100:
        return float(round(ex / 5) * 5)
    return float(round(ex / 10) * 10)


def fmt_price(divines, rates):
    """'1.5 div', or for less than a divine the exalted amount ('45 ex (0.15 div)') when the rate is known."""
    if divines is None:
        return "?"
    ex_rate = (rates or {}).get("exalted")
    if divines < 1 and ex_rate:
        ex = round_exalts(divines / ex_rate)
        return f"{ex:g} ex (≈{divines:.2f} div)" if divines >= 0.01 else f"{ex:g} ex"
    return f"{round_trade(divines):g} div"


def fmt_age(hours):
    if hours is None:
        return ""
    if hours < 1:
        return f"{max(int(hours * 60), 1)} min ago"
    if hours < 48:
        return f"{int(hours)} h ago"
    return f"{int(hours / 24)} days ago"


def key_lines(listing, keys):
    """The listing's mods that match the searched key mods, to show next to its price."""
    item = listing.get("item", {})
    lines = mod_lines(item.get("explicitMods")) + mod_lines(item.get("fracturedMods")) + \
        mod_lines(item.get("desecratedMods")) + mod_lines(item.get("craftedMods"))
    wanted = {t for k in keys for t in k["texts"]}
    return [ln for ln in lines if stat_text(ln) in wanted]


# ---------- the search (worker thread) ----------

def price_item(client, item, unique_ranges=None):
    """Returns a result dict for price_view (see the keys at the end), or raises TradeError."""
    kind = kind_of(item)
    if kind == "stackable":
        sid = static_id(item, client.static())
        if sid:
            return price_stackable(client, item, sid)
    index = StatIndex(client.stats())
    base_pct = 90 if kind == "unique" else 85
    tried, query, notes, search_id, ids, total, relaxed = [], None, None, "", [], 0, 0
    for step, (drop, pct) in enumerate(RELAX_STEPS):
        q, n = build_search(item, index, "sell", pct or base_pct, drop, unique_ranges=unique_ranges)
        if tried and q == tried[-1]:
            continue   # nothing left to drop
        tried.append(q)
        client.status("Searching the trade site…" if step == 0 else "Too few found; loosening the search…")
        search_id, ids, total = client.search(q)
        query, notes, relaxed = q, n, step
        if total >= ENOUGH:
            break
    listings = []
    if ids:
        client.status(f"Found {total}. Looking at the cheapest {min(FETCH, len(ids))}…")
        listings = client.fetch(ids[:10], search_id)
        if len(ids) > 10:
            listings += client.fetch(ids[10:FETCH], search_id)
    rates = client.divine_rates()
    points = []
    for listing in listings:
        amount, currency, divines = listing_price(listing, rates)
        points.append({"divines": divines, "amount": amount, "currency": currency,
                       "age": age_hours((listing.get("listing") or {}).get("indexed")),
                       "name": listing_name(listing), "keys": key_lines(listing, notes["keys"])})
    return {"kind": kind, "query": query, "notes": notes, "total": total, "relaxed": relaxed,
            "relaxed_how": relax_words(relaxed, base_pct), "points": points, "rates": rates,
            "price": suggest([dict(p) for p in points], total, relaxed),
            "url": client.page_url(search_id) if search_id else ""}


def relax_words(step, base_pct):
    drop, pct = RELAX_STEPS[step]
    out = []
    if drop:
        out.append("dropped the weakest key mod")
    if pct:
        out.append(f"lowered the minimums from {base_pct}% to {pct}% of your rolls")
    return " and ".join(out)


def price_stackable(client, item, sid):
    """Stackables: the going rate on the bulk exchange, per unit.

    Asked in exalts first: the exchange sorts by the raw number, so asking for exalts, divines and chaos at
    once puts "1 divine" next to "1 exalted" (seen in testing: a 2.5 ex rune came out at 12 ex). Divines are
    only asked for too when the item is expensive (1 div or more) or hardly anyone sells it for exalts."""
    client.status("Checking the currency exchange…")
    exchange_id, offers = client.exchange(sid, ("exalted",))
    rates = client.divine_rates()
    points = exchange_points(offers, rates)
    if len(points) < ENOUGH or min(p["divines"] for p in points) >= 1:
        client.status("Checking the currency exchange in divines too…")
        div_id, div_offers = client.exchange(sid, ("divine",))
        points += exchange_points(div_offers, rates)
        exchange_id = exchange_id or div_id
    points.sort(key=lambda p: p["divines"])
    return {"kind": "stackable", "query": {"want": sid}, "notes": {"keys": [], "other": [f"exchange: {sid}"]},
            "total": len(points), "relaxed": 0, "relaxed_how": "", "points": points[:FETCH], "rates": rates,
            "price": suggest([dict(p) for p in points[:FETCH]], len(points), 0), "stack": item["stack"],
            "url": client.exchange_url(exchange_id) if exchange_id else ""}


def exchange_points(offers, rates):
    """Each exchange offer as {"divines" per item, "age", "stock", …}."""
    points = []
    for o in offers:
        listing = o.get("listing") or {}
        for off in listing.get("offers") or []:
            pay, get = off.get("exchange") or {}, off.get("item") or {}
            rate = rates.get(pay.get("currency"))
            if not rate or not get.get("amount"):
                continue
            per_unit = pay["amount"] * rate / get["amount"]
            points.append({"divines": per_unit, "amount": pay["amount"] / get["amount"], "currency": pay["currency"],
                           "age": age_hours(listing.get("indexed")), "stock": get.get("stock"),
                           "name": f"stock {get.get('stock', '?')}", "keys": []})
    return points
