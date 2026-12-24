"""The one trade search builder, for both Market modes (see app/market_flow.py):

  BUY   (the item is an upgrade for you: find it, or better, cheaper): the mods that matter for YOUR build
        (`weights` from market.weigh_mods, i.e. PoB2) at `pct`% (default 80) of your rolls, any rarity.
  SELL  (what would it sell for): the mods BUYERS search for (key_mods: T1-T3 of valuable stat types, from
        the Advanced copy) at 85% (90% for uniques), the same rarity and flags, relaxed with `drop`.

Shared by both: category, instant buyout only, cheapest first, pseudo totals for life / resistances /
attributes, weapons by pDPS/eDPS, armour by its defences, uniques by name, gems by name and level.

kind_of(item)            "stackable" (currency, runes, omens, essences, uncut gems … sold on the exchange),
                         "gem", "unique", or "rare" (rares, magic and normal items)
static_id(item, static)  the exchange id of a stackable ("greater-iron-rune"), or None
build_search(item, index, mode, …)   -> (query, notes); notes = {"keys": [{"id", "desc", "texts"}],
                         "other": [words], "unknown": [mod lines the trade site doesn't know]}

Used by: market.py (BUY), pricing.py (SELL). Uses: trade_query.py (reading items, stat ids).
"""
import re

from app.trade_query import (CATEGORIES, DEFENCE_LINE, WEAPON_DAMAGE_LINE, line_value, pseudo_key, roll_min,
                             stat_text, weapon_dps, with_min)

STACKABLE_WORDS = ("Currency", "Socketable", "Omen", "Essence", "Fragment", "Splinter", "Uncut", "Catalyst",
                   "Distilled", "Liquid", "Rune", "Soul Core", "Idol", "Talisman Charge", "Expedition", "Verisium")

# Stat types buyers search for, with how much they usually matter (higher = searched first).
VALUABLE = [
    (re.compile(r"# to Level of all .*(Skills|Gems)"), 10),
    (re.compile(r"#% increased Movement Speed"), 9),
    (re.compile(r"# to Spirit"), 8),
    (re.compile(r"#% increased (Attack|Cast) Speed"), 8),
    (re.compile(r"#% increased Physical Damage"), 8),
    (re.compile(r"Gain #% of Damage as Extra"), 7),
    (re.compile(r"Adds # to # \w+ Damage"), 7),
    (re.compile(r"Critical (Hit Chance|Damage Bonus)"), 7),
    (re.compile(r"# to maximum Life$|#% increased maximum Life"), 7),
    (re.compile(r"#% increased (Spell|Elemental|Fire|Cold|Lightning|Chaos) Damage"), 6),
    (re.compile(r"maximum Energy Shield|#% increased Energy Shield"), 6),
    (re.compile(r"to (Fire|Cold|Lightning|Chaos) Resistance|to all Elemental Resistances"), 5),
    (re.compile(r"Rarity of Items"), 5),
    (re.compile(r"# to (Strength|Dexterity|Intelligence|all Attributes)"), 4),   # jewellery only
    (re.compile(r"#% increased (Armour|Evasion Rating|Armour and|Evasion and|Armour, Evasion)"), 3),
]
KEY_TIER = 3        # T1-T3 count as key mods
MAX_KEYS = 5
UNIQUE_ROLLS = 3


def kind_of(item):
    if item["rarity"] in ("Currency", "Divination Card") or any(w in item["class"] for w in STACKABLE_WORDS):
        return "stackable"
    if item["rarity"] == "Gem" or item["class"].endswith("Gems"):
        return "gem"
    if item["rarity"] == "Unique":
        return "unique"
    return "rare"


def static_id(item, static):
    """The exchange id for a stackable, matching its name (and gem level / waystone tier) to the list."""
    names = {e["text"].lower(): e["id"] for g in static.get("result", []) for e in g.get("entries", [])
             if e.get("id") and e["id"] != "sep"}
    base = item["base"] or item["name"]
    tries = [base, item["name"]]
    if item["gem_level"]:
        tries.append(f"{base} (Level {item['gem_level']})")
    tier = re.search(r"Tier (\d+)", " ".join(m["line"] for m in item["mods"]))
    if tier:
        tries.append(f"{base} (Tier {tier.group(1)})")
    for t in tries:
        if t and t.lower() in names:
            return names[t.lower()]
    return None


def value_of(text):
    """(priority, …) if this stat type is one buyers search for, else None."""
    for pattern, prio in VALUABLE:
        if pattern.search(text):
            return prio
    return None


def weighted_mods(item, index, pct, weights=None, max_mods=4):
    """BUY: the mods that matter for your build (weights from PoB2; 0 = left out; no weights = all count the
    same), strongest first. Returns (filters, notes, unknown lines)."""
    category = CATEGORIES.get(item["class"], "")
    is_weapon, is_armour = category.startswith("weapon"), category.startswith("armour")
    groups, unknown = {}, []
    for m in item["mods"]:
        if m["kind"] != "explicit":
            continue   # implicits come with the base, runes can be swapped
        line, text = m["line"], stat_text(m["line"])
        value = line_value(line)
        weight = (weights or {}).get(line, 1.0)
        if value is None or weight <= 0:
            continue
        if (is_weapon and WEAPON_DAMAGE_LINE.match(text)) or (is_armour and DEFENCE_LINE.match(text)):
            continue   # in the pDPS / defence filters
        stat_id = pseudo_key(text) or index.find(line, "explicit", local=is_weapon or is_armour)
        if not stat_id:
            unknown.append(line)
            continue
        g = groups.setdefault(stat_id, {"value": 0, "weight": 0, "texts": set()})
        g["value"] += value
        g["weight"] += weight
        g["texts"].add(text)
    picked = sorted(groups.items(), key=lambda kv: -kv[1]["weight"])[:max_mods]
    filters, notes = [], []
    for stat_id, g in picked:
        low = roll_min(g["value"], pct)
        filters.append({"id": stat_id, "value": {"min": low}})
        notes.append({"id": stat_id, "texts": sorted(g["texts"]), "desc": describe_key(stat_id, sorted(g["texts"])[0], low)})
    return filters, notes, unknown


def key_mods(item, index, pct, drop=0):
    """SELL: the key mods buyers search for, as filters. Returns (filters, notes) where each note is {"id", "desc", "texts"} (texts: the
    mod wordings it covers, to find them in listings) and filters are ready for the search."""
    category = CATEGORIES.get(item["class"], "")
    is_weapon, is_armour = category.startswith("weapon"), category.startswith("armour")
    jewellery = category.startswith("accessory")
    groups = {}   # stat id -> {"value", "tier", "prio", "texts"}
    for m in item["mods"]:
        if m["kind"] != "explicit":
            continue
        text = stat_text(m["line"])
        prio = value_of(text)
        value = line_value(m["line"])
        if prio is None or value is None:
            continue
        if re.search(r"# to (Strength|Dexterity|Intelligence|all Attributes)", text) and not jewellery:
            continue
        if is_weapon and WEAPON_DAMAGE_LINE.match(text):
            continue   # in the pDPS / eDPS filter
        if is_armour and DEFENCE_LINE.match(text):
            continue   # in the defence filters
        stat_id = pseudo_key(text) or index.find(m["line"], "explicit", local=is_weapon or is_armour)
        if not stat_id:
            continue
        g = groups.setdefault(stat_id, {"value": 0, "tier": None, "prio": prio, "texts": set()})
        g["value"] += value
        g["texts"].add(text)
        if m["tier"] is not None:
            g["tier"] = m["tier"] if g["tier"] is None else min(g["tier"], m["tier"])
    tiers_known = any(g["tier"] is not None for g in groups.values())
    if tiers_known:
        keys = {k: g for k, g in groups.items() if g["tier"] is not None and g["tier"] <= KEY_TIER}
        if not keys:   # no high tiers: the two best valuable mods, so the search isn't empty
            keys = dict(sorted(groups.items(), key=lambda kv: (kv[1]["tier"] or 99, -kv[1]["prio"]))[:2])
    else:
        keys = groups
    ranked = sorted(keys.items(), key=lambda kv: (kv[1]["tier"] if kv[1]["tier"] is not None else 3.5, -kv[1]["prio"]))
    ranked = ranked[:MAX_KEYS]
    if drop:
        ranked = ranked[:max(len(ranked) - drop, 0)]
    filters, notes = [], []
    for stat_id, g in ranked:
        low = roll_min(g["value"], pct)
        filters.append({"id": stat_id, "value": {"min": low}})
        tier = f" (T{g['tier']})" if g["tier"] is not None else ""
        notes.append({"id": stat_id, "texts": sorted(g["texts"]),
                      "desc": describe_key(stat_id, sorted(g["texts"])[0], low) + tier})
    return filters, notes


def describe_key(stat_id, text, low):
    if stat_id.startswith("pseudo."):
        what = stat_id.split("pseudo_total_", 1)[1].replace("_", " ")
        return f"total {what} {low}{'%' if 'resistance' in what else ''}+"
    return with_min(text, low)


def unique_rolls(item, index, pct, drop=0, unique_ranges=None):
    """The 1-3 rolls with the widest range, as filters (and notes like key_mods)."""
    rolls = []
    for m in item["mods"]:
        if m["kind"] != "explicit":
            continue
        text = stat_text(m["line"])
        ranges = m["ranges"] or (unique_ranges or {}).get(text)
        value = line_value(m["line"])
        if not ranges or value is None:
            continue
        lo, hi = ranges[0]
        width = abs(hi - lo) / max(abs(hi), abs(lo), 1)
        local = CATEGORIES.get(item["class"], "").startswith(("weapon", "armour"))
        stat_id = index.find(m["line"], "explicit", local=local)
        if width > 0 and stat_id:
            rolls.append((width, stat_id, text, value, min(lo, hi)))
    rolls.sort(key=lambda r: -r[0])
    rolls = rolls[:UNIQUE_ROLLS]
    if drop:
        rolls = rolls[:max(len(rolls) - drop, 0)]
    filters, notes = [], []
    for width, stat_id, text, value, low_end in rolls:
        low = max(roll_min(value, pct), low_end) if value >= 0 else roll_min(value, pct)
        filters.append({"id": stat_id, "value": {"min": low}})
        notes.append({"id": stat_id, "texts": [text], "desc": with_min(text, low)})
    return filters, notes


def build_search(item, index, mode="sell", pct=None, drop=0, weights=None, max_mods=4, unique_ranges=None):
    """The search for items like `item` (see the top of this file for BUY vs SELL). Returns (query, notes)."""
    buy = mode == "buy"
    kind = kind_of(item)
    if pct is None:
        pct = 80 if buy else 90 if kind == "unique" else 85
    category = CATEGORIES.get(item["class"])
    query = {"status": {"option": "securable"}, "stats": [{"type": "and", "filters": []}], "filters": {}}
    type_f, equip_f, misc_f = {}, {}, {}
    notes = {"keys": [], "other": [], "unknown": []}
    if category:
        type_f["category"] = {"option": category}

    if kind in ("unique", "gem", "stackable"):
        if item["name"] and kind == "unique":
            query["name"] = item["name"]
        if item["base"] or item["name"]:
            query["type"] = item["base"] if kind == "unique" else (item["base"] or item["name"])
        notes["other"].append("same unique" if kind == "unique" else "same item")
    if kind == "unique":
        filters, keys = ([], []) if buy else unique_rolls(item, index, pct, drop, unique_ranges)
    elif kind == "rare":
        if buy:
            type_f["rarity"] = {"option": "nonunique"}
            filters, keys, notes["unknown"] = weighted_mods(item, index, pct, weights, max_mods)
        else:
            type_f["rarity"] = {"option": {"Rare": "rare", "Magic": "magic", "Normal": "normal"}.get(item["rarity"], "nonunique")}
            filters, keys = key_mods(item, index, pct, drop)
        crafting_base = not buy and item["rarity"] in ("Normal", "Magic") and \
            len([m for m in item["mods"] if m["kind"] == "explicit"]) <= 2
        if crafting_base:
            query["type"] = item["base"] or item["name"]
            if item["ilvl"]:
                type_f["ilvl"] = {"min": item["ilvl"]}
                notes["other"].append(f"item level {item['ilvl']}+")
            if item["quality"]:
                type_f["quality"] = {"min": int(item["quality"])}
            notes["other"].append(f"same base ({query['type']})")
        if category and category.startswith("weapon"):
            pdps, edps = weapon_dps(item)
            if pdps >= 1:
                equip_f["pdps"] = {"min": int(pdps * pct / 100)}
                notes["other"].append(f"physical DPS {int(pdps * pct / 100)}+")
            if edps >= 1:
                equip_f["edps"] = {"min": int(edps * pct / 100)}
                notes["other"].append(f"elemental DPS {int(edps * pct / 100)}+")
        if category and category.startswith("armour"):
            defence_key = any(DEFENCE_LINE.match(stat_text(m["line"])) and (m["tier"] or 99) <= KEY_TIER
                              for m in item["mods"] if m["kind"] == "explicit")
            if buy or defence_key or not any(m["tier"] for m in item["mods"]):
                for name, key in (("Armour", "ar"), ("Evasion Rating", "ev"), ("Energy Shield", "es")):
                    v = item["defences"].get(name)
                    if v:
                        equip_f[key] = {"min": int(v * pct / 100)}
                        notes["other"].append(f"{name.lower()} {int(v * pct / 100)}+")
    else:
        filters, keys = [], []
    if kind == "gem":
        if item["gem_level"]:
            misc_f["gem_level"] = {"min": item["gem_level"]}
            notes["other"].append(f"level {item['gem_level']}+")
        if item["quality"]:
            type_f["quality"] = {"min": int(item["quality"])}
            notes["other"].append(f"quality {int(item['quality'])}+")

    if item["sockets"] and kind in ("rare", "unique") and not buy:
        equip_f["rune_sockets"] = {"min": item["sockets"]}
        notes["other"].append(f"{item['sockets']}+ rune socket{'s' if item['sockets'] > 1 else ''}")
    if kind != "stackable" and not buy:   # flags change what an item sells for; a buyer can live with them
        misc_f["corrupted"] = {"option": "true" if "corrupted" in item["flags"] else "false"}
        notes["other"].append("corrupted" if "corrupted" in item["flags"] else "not corrupted")
        for flag, key in (("fractured", "fractured_item"), ("sanctified", "sanctified"), ("mirrored", "mirrored")):
            if flag in item["flags"]:
                misc_f[key] = {"option": "true"}
                notes["other"].append(flag)

    query["stats"][0]["filters"] = filters
    notes["keys"] = keys
    for name, f in (("type_filters", type_f), ("equipment_filters", equip_f), ("misc_filters", misc_f)):
        if f:
            query["filters"][name] = {"filters": f}
    return {"query": query, "sort": {"price": "asc"}}, notes


def ranges_from_templates(lines):
    """PoB2's unique lines like '+(60-100) to maximum Life' -> {'# to maximum Life': [(60, 100)]}."""
    out = {}
    for line in lines:
        parts = [(float(a), float(b)) for a, b in re.findall(r"\((-?[\d.]+)-(-?[\d.]+)\)", line)]
        if parts:
            text = stat_text(re.sub(r"\(-?[\d.]+-(-?[\d.]+)\)", "#", line))
            out.setdefault(text, parts)
    return out
