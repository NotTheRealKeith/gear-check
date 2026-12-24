"""The colour scheme of the control panel and the popup, in one place.

Used by: main_window.py, popup.py, inventory_view.py, wording.py.
"""

# Text colours that carry meaning.
GREEN = "#4cd964"   # better / ready
RED = "#ff5c5c"     # worse / error
YELLOW = "#ffcc33"  # warning / trade-off
GREY = "#9aa0a6"    # secondary text

# Backgrounds and normal text.
BG = "#15171c"      # window background
BG2 = "#1f232b"     # buttons
FG = "#e8e8e8"      # normal text
BUTTON_ACTIVE = "#2b313b"  # button while pressed
DIVIDER = "#3a404b"        # thin lines between popup sections
FAINT = "#5f6672"          # small hints ("Closes when you move the mouse away")

# Each resistance's own colour, for its name (like the game's fire / cold / lightning / chaos icons).
RES_COLOURS = {"Fire": "#ff8a4c", "Cold": "#7fd0ff", "Lightning": "#ffe066", "Chaos": "#d27fff"}
BAR_TRACK = "#2c313a"   # the empty part of a resistance bar
BAR_KEPT = "#6b7280"    # the part of a resistance bar you have both before and after

# Background of the popup's Damage / Toughness tiles when that number clearly went up or down.
GOOD_BG = "#16301f"
BAD_BG = "#3a1b1e"

# The big verdict word in the popup. Verdicts like "STRONGER (but check warnings)" use their first word.
VERDICT_COLOURS = {"STRONGER": GREEN, "WEAKER": RED, "TRADE-OFF": YELLOW, "NO REAL CHANGE": GREY,
                   "DIFFERENT CHARM": YELLOW}

# Each popup tab has its own colour, used for the selected tab, the popup border and the tab's banner,
# so you can tell As listed (grey), Finished (blue) and Best case (gold) apart at a glance.
TAB_LOOK = {
    "listed": {"tab": "#4a515e", "text": GREY, "banner": BG2},
    "finished": {"tab": "#2f6fb0", "text": "#8cc4ff", "banner": "#14283d"},
    "best": {"tab": "#a8801c", "text": "#ffd27a", "banner": "#352a10"},
}


# The two halves of the popup: GEAR CHECK (your build, PoB2) keeps the grey look; MARKET (the trade site) has
# its own teal accent, header bar and border, so numbers from the two never look alike.
GEAR_HEAD = "#262b34"      # GEAR CHECK header bar
MARKET_ACCENT = "#2bb3a6"  # MARKET border, header text and selected mode
MARKET_HEAD = "#10302f"    # MARKET header bar
BUY_BADGE = "#2f80ed"      # the BUY badge (blue)
SELL_BADGE = "#c9a227"     # the SELL badge (gold)


def verdict_colour(verdict):
    """Colour for a verdict such as "WEAKER" or "STRONGER (but check warnings)"."""
    return VERDICT_COLOURS.get(verdict.split(" (")[0], FG)
