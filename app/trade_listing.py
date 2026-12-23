"""Turning a trade site listing (from TradeClient.fetch) into item text PoB2 can read, plus its price.

listing_text(result)   item text in the same shape as an in-game copy:
                         - mods may be plain strings or objects with a "description"; both work
                         - [Tag|Text] markup is stripped
                         - quality comes from item.properties
                         - runes and soul cores (item.socketedItems) become "Rune: <name>" lines, and PoB2
                           adds their effects itself. The rune stat lines (runeMods) are left out on
                           purpose, or they'd count twice.
listing_price(result, rates)   (amount, currency, value in divines or None)

Used by: app/market.py. Uses: app/trade_query.py (strip_markup).
"""
from app.trade_query import strip_markup

RARITIES = {0: "Normal", 1: "Magic", 2: "Rare", 3: "Unique"}


def mod_lines(mods):
    """Mods as text lines, whether the site sent strings or {"description": …} objects."""
    out = []
    for m in mods or []:
        text = m.get("description", "") if isinstance(m, dict) else str(m)
        for line in strip_markup(text).split("\n"):
            if line.strip():
                out.append(line.strip())
    return out


def listing_text(result):
    item = result.get("item", {})
    rarity = item.get("rarity") or RARITIES.get(item.get("frameType"), "Rare")
    lines = [f"Rarity: {rarity}"]
    name, base = strip_markup(item.get("name", "")), strip_markup(item.get("typeLine", ""))
    if name:
        lines.append(name)
    lines.append(base)
    lines.append("--------")
    for prop in item.get("properties", []):
        if prop.get("name") == "[Quality]" or strip_markup(prop.get("name", "")) == "Quality":
            if prop.get("values"):
                lines.append(f"Quality: {prop['values'][0][0]}")
    sockets = item.get("sockets") or []
    if sockets:
        lines.append("Sockets: " + " ".join("S" for _ in sockets))
    for rune in item.get("socketedItems") or []:
        rune_name = strip_markup(rune.get("typeLine") or rune.get("baseType") or "")
        if rune_name:
            lines.append(f"Rune: {rune_name}")
    level = next((r["values"][0][0] for r in item.get("requirements", [])
                  if strip_markup(r.get("name", "")) == "Level" and r.get("values")), None)
    if level:
        lines.append(f"Requires: Level {level}")
    lines.append("--------")
    lines.append(f"Item Level: {item.get('ilvl', 1)}")
    for line in mod_lines(item.get("enchantMods")):
        lines += ["--------", f"{line} (enchant)"]
    implicits = mod_lines(item.get("implicitMods"))
    if implicits:
        lines.append("--------")
        lines += [f"{line} (implicit)" for line in implicits]
    explicits = (mod_lines(item.get("fracturedMods")) + mod_lines(item.get("explicitMods"))
                 + mod_lines(item.get("desecratedMods")) + mod_lines(item.get("craftedMods")))
    if explicits:
        lines.append("--------")
        lines += explicits
    if item.get("corrupted"):
        lines += ["--------", "Corrupted"]
    return "\n".join(lines)


def listing_price(result, rates):
    """(amount, currency id, divines or None). divines is None when the currency's value isn't known."""
    price = (result.get("listing") or {}).get("price") or {}
    amount, currency = price.get("amount"), price.get("currency", "")
    if amount is None:
        return None, currency, None
    rate = (rates or {}).get(currency)
    return amount, currency, (amount * rate if rate else None)


def listing_name(result):
    item = result.get("item", {})
    name, base = strip_markup(item.get("name", "")), strip_markup(item.get("typeLine", ""))
    return f"{name}, {base}" if name else base
