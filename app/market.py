"""BUY mode of the MARKET box: similar listings for the item you just checked, scored on your build.

  1. weigh_mods()      (main thread, PoB2) how much each mod of your item matters for your build:
                       PoB2 scores the item with that one mod line taken out. Mods worth nothing for your
                       build (e.g. stun threshold) don't go in the search.
  2. run_search()      (worker thread, network) the trade search from trade_search.build_search (BUY): same
                       category, instant buyout only, cheapest first; then the first PAGE listings and the
                       currency values.
  3. score_listings()  (main thread, PoB2) each listing as item text (trade_listing.listing_text), scored
                       with GC.score: the same maths as the popup, in the slot your own item does best in
                       (so a sword is compared with your main weapon, not an empty weapon set).
  4. pick_best()       the best value: most damage % per divine among items you can wear that don't cost
                       you 3%+ toughness (or, if none add damage, most toughness % per divine).

Run by market_flow.py when the MARKET box opens in BUY mode. See trade_api.py for the rate limit rules.

Used by: market_flow.py, market_view.py. Uses: trade_api.py, trade_query.py, trade_listing.py, the engine.
"""
from app.trade_api import TradeError
from app.trade_listing import listing_name, listing_price, listing_text
from app.trade_query import StatIndex, read_item
from app.trade_search import build_search

PAGE = 10           # listings to fetch and score (one fetch call)
TOUGH_LOSS = -3     # % toughness (EHP) loss that rules a listing out of "best value"
REQUIREMENT_WEIGHT = 5   # a mod you need for Str/Dex/Int requirements counts like +5% damage


def score_of(result):
    """The popup's score for an engine result (+1 per 1% damage, +0.5 per 1% toughness)."""
    best = (result or {}).get("best") or {}
    return best.get("dpsPct", 0) + best.get("ehpPct", 0) * 0.5


def without_line(text, raw_line):
    """The item text with one mod line taken out (the first time it appears)."""
    lines = text.replace("\r\n", "\n").split("\n")
    for i, ln in enumerate(lines):
        if ln.strip() == raw_line:
            return "\n".join(lines[:i] + lines[i + 1:])
    return text


def weigh_mods(engine, text, item, slot=""):
    """{mod line: how much it adds to your build's score}. Lines that add nothing get 0. If PoB2 can't
    score the item at all, returns None (then every mod counts the same). Sets item["slot"]: `slot` if given
    (the slot the popup's verdict is for), else the item's home slot (GC.score); listings are compared there."""
    whole = engine.score(text, slot)
    if not whole.get("ok"):
        return None
    item["slot"] = whole["best"]["slotName"]
    base = score_of(whole)
    short = len(whole["best"].get("reqShort") or [])
    weights = {}
    for m in item["mods"]:
        if m["kind"] != "explicit" or m["line"] in weights:
            continue
        r = engine.score(without_line(text, m["raw"]), item["slot"])
        if not r.get("ok"):
            weights[m["line"]] = 0
            continue
        weights[m["line"]] = round(base - score_of(r), 3)
        if len(r["best"].get("reqShort") or []) > short:
            weights[m["line"]] += REQUIREMENT_WEIGHT   # without it you couldn't wear your gear
    if weights and max(weights.values()) <= 0.05:
        return None   # nothing on it matters for your build: search on all its mods instead
    return {k: (v if v > 0.05 else 0) for k, v in weights.items()}


def prepare(engine, text, slot=""):
    """Main thread: read the item and weigh its mods. Returns (item, weights) or raises TradeError."""
    item = read_item(text)
    if not item:
        raise TradeError("That doesn't look like an item. Copy one in game (or with the Market's Copy item button).")
    return item, weigh_mods(engine, text, item, slot)


def run_search(client, item, weights, min_pct=80, max_mods=4):
    """Worker thread: search and fetch. Returns a dict for score_listings(); raises TradeError."""
    index = StatIndex(client.stats())
    query, notes = build_search(item, index, "buy", min_pct, weights=weights, max_mods=max_mods)
    client.status("Searching the trade site…")
    search_id, ids, total = client.search(query)
    listings = []
    if ids:
        client.status(f"Found {total}. Getting the cheapest {min(PAGE, len(ids))}…")
        listings = client.fetch(ids[:PAGE], search_id)
    rates = client.divine_rates()
    return {"search_id": search_id, "total": total, "listings": listings, "rates": rates, "notes": notes,
            "url": client.page_url(search_id) if search_id else "", "min_pct": min_pct,
            "slot": item.get("slot", "")}


def resist_flags(best):
    """(below: [(name, after, cap)] for resistances the swap leaves under the cap that were capped or
    higher before, spare: {name: % over the cap after the swap})."""
    below, spare = [], {}
    for r in best.get("resists") or []:
        if r["name"] == "Chaos":
            continue
        if r["after"] < r["cap"] and r["after"] < r["now"] - 0.5:
            below.append((r["name"], r["after"], r["cap"]))
        spare[r["name"]] = r.get("afterTotal", r["after"]) - r["cap"]
    return below, spare


def score_listings(engine, found):
    """Main thread: one row per listing, in the trade site's order (cheapest first)."""
    rows = []
    for pos, listing in enumerate(found["listings"], 1):
        amount, currency, divines = listing_price(listing, found["rates"])
        row = {"pos": pos, "name": listing_name(listing), "amount": amount, "currency": currency,
               "divines": divines, "text": listing_text(listing), "ok": False,
               "seller": ((listing.get("listing") or {}).get("account") or {}).get("name", "")}
        try:
            r = engine.score(row["text"], found.get("slot", ""))
        except Exception as e:   # one odd listing mustn't stop the rest
            r = {"ok": False, "error": str(e)}
        if r.get("ok"):
            best = r["best"]
            below, spare = resist_flags(best)
            row.update(ok=True, verdict=best["verdict"], score=score_of(r), dpsPct=best["dpsPct"],
                       ehpPct=best["ehpPct"], lifeDiff=best.get("lifeDiff", 0), slot=best.get("slot", ""),
                       slotName=best.get("slotName", ""),
                       reqShort=best.get("reqShort") or [], levelShort=best.get("levelShort"),
                       resBelow=below, resSpare=spare)
            row["dpsPerDiv"] = (best["dpsPct"] / max(divines, 0.01)) if divines is not None else None
        else:
            row["error"] = r.get("error", "PoB2 couldn't read this listing")
        rows.append(row)
    return rows


def can_wear(row):
    return row["ok"] and not row["reqShort"] and not row["levelShort"]


def pick_best(rows):
    """The best-value row (or None), and why, in words."""
    usable = [r for r in rows if can_wear(r) and r["divines"] is not None and r["ehpPct"] > TOUGH_LOSS]
    damage = [r for r in usable if r["dpsPct"] >= 1]
    if damage:
        best = max(damage, key=lambda r: r["dpsPct"] / max(r["divines"], 0.01))
        return best, "most damage per divine"
    tough = [r for r in usable if r["ehpPct"] >= 3 and r["dpsPct"] > -1]
    if tough:
        best = max(tough, key=lambda r: r["ehpPct"] / max(r["divines"], 0.01))
        return best, "none add damage; most toughness per divine"
    return None, "none of these make your build stronger"
