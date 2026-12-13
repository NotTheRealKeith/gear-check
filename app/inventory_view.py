"""The inventory screen on the right of the control panel.

Laid out like Path of Exile 2's inventory (same slot positions and sizes), drawn with plain boxes and
rarity-coloured item names: never game artwork.

    I / II tabs      switch weapon sets: the selected set fills the big weapon boxes, the other set
                     the small side boxes. A two-handed weapon shows a "(both hands)" placeholder.
    after a check    the slots the item fits are coloured by verdict (show_result)
    click a slot     shows that item's mods underneath, and, for a slot lit up by the last check,
                     an "I equipped the checked item in this slot" button (calls on_equip(slot))

Data comes from the engine's gear() (GC.gear in engine/lua/gear.lua). Used by: main_window.py.
"""
import re
import tkinter as tk

from app.colours import BG, FG
from app.wording import SET_NUMERALS

# Colours only used here.
SLOT_BG = "#1b1e24"
LOCKED_BG = "#101216"
SLOT_EDGE = "#3a3f49"
SELECTED_EDGE = "#c8a860"
LABEL = "#6b717c"
DIM = "#4a4f58"
RARITY = {"NORMAL": "#c8c8c8", "MAGIC": "#8888ff", "RARE": "#ffff77", "UNIQUE": "#af6025", "RELIC": "#60c060"}

# Slot boxes as x, y, width, height, measured on a 885 x 780 screenshot of the game's inventory.
LAYOUT = {
    "side main": (18, 165, 70, 140),
    "main": (95, 165, 145, 280),
    "Helmet": (370, 145, 145, 115),
    "Body Armour": (370, 300, 145, 215),
    "Ring 1": (268, 370, 75, 75),
    "Amulet": (543, 283, 75, 75),
    "Ring 2": (543, 370, 75, 75),
    "off": (648, 165, 145, 280),
    "side off": (797, 165, 70, 140),
    "Gloves": (197, 458, 145, 147),
    "Belt": (370, 528, 145, 77),
    "Boots": (543, 458, 145, 147),
    "Flask 1": (232, 615, 73, 140),
    "Charm 1": (343, 655, 68, 68),
    "Charm 2": (414, 655, 68, 68),
    "Charm 3": (485, 655, 68, 68),
    "Flask 2": (580, 615, 73, 140),
}
TAB_Y = 141
TAB_X = {"main": 128, "off": 681}
# Slots most builds don't have; drawn in an extra row only when the build unlocks them.
EXTRA_SLOTS = ["Ring 3", "Prospero's Coin 1", "Prospero's Coin 2", "Arm 1", "Arm 2", "Leg 1", "Leg 2"]
EXTRA_Y = 775
SHORT_LABELS = {"Body Armour": "Body", "Flask 1": "Life flask", "Flask 2": "Mana flask",
                "Prospero's Coin 1": "Coin", "Prospero's Coin 2": "Coin"}

SCALE = 0.78
OX, OY = 12, 136

# Lines of PoB2's item text that are bookkeeping, not something you'd read on the item.
SKIP_LINE = re.compile(r"^(Rarity|Unique ID|Item Level|LevelReq|Implicits|Prefix|Suffix|Selected Variant|"
                       r"League|Sockets|Rune|Variant|Has Alt Variant|Catalyst|Radius|Quality: 0$)")


def _xy(x, y):
    return (x - OX) * SCALE, (y - OY) * SCALE


def _box(key_or_rect):
    x, y, w, h = LAYOUT[key_or_rect] if isinstance(key_or_rect, str) else key_or_rect
    x0, y0 = _xy(x, y)
    return x0, y0, x0 + w * SCALE, y0 + h * SCALE


def split_name(item):
    """'Oblivion Razor, Simple Dagger' -> ('Oblivion Razor', 'Simple Dagger')."""
    name = item.get("name") or "?"
    if ", " in name:
        title, base = name.split(", ", 1)
        return title, base
    return name, None


def item_lines(item):
    """The item's mod lines, cleaned of PoB2's bookkeeping."""
    title, base = split_name(item)
    out = []
    for line in (item.get("text") or "").splitlines():
        line = re.sub(r"^(\{[^}]*\})+", "", line).strip()
        if not line or SKIP_LINE.match(line) or line in (title, base, item.get("name"), item.get("base")):
            continue
        out.append(line)
    return out


class InventoryView(tk.Frame):
    def __init__(self, parent, on_equip=None):
        """on_equip(slotName) is called when you say you put the last checked item in that slot."""
        super().__init__(parent, bg=BG)
        self.on_equip = on_equip
        self.caption = tk.Label(self, text="", font=("Segoe UI", 9), bg=BG, fg=LABEL, anchor="w")
        self.caption.pack(fill="x")
        self.width = int((880 - OX) * SCALE)
        self.canvas = tk.Canvas(self, width=self.width, height=self._height(False), bg=BG, highlightthickness=0)
        self.canvas.pack()
        self.details = tk.Text(self, height=9, width=1, bg=BG, fg=FG, relief="flat", wrap="word",
                               font=("Segoe UI", 9), highlightthickness=0, cursor="arrow")
        self.details.pack(fill="x", pady=(6, 0))
        self.equip_btn = tk.Button(self, text="", command=self._equip_here, bg="#1f232b", fg=FG,
                                   activebackground="#2b313b", activeforeground=FG, relief="flat", padx=8, pady=2)
        for rarity, colour in RARITY.items():
            self.details.tag_configure(rarity, foreground=colour, font=("Segoe UI", 10, "bold"))
        self.details.tag_configure("grey", foreground=LABEL)
        self.details.tag_configure("warn", foreground="#ffcc33")
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Motion>", self._hover)

        self.gear = None
        self.shown_set = 1
        self.marks = {}       # slotName -> colour, from the last check
        self.last_check = None
        self.selected = None
        self.hit = []         # (x0, y0, x1, y1, action)
        self._set_details([("Load a build to see your gear.", "grey")])

    @staticmethod
    def _height(extra_row):
        return int((((EXTRA_Y + 80) if extra_row else 760) - OY) * SCALE)

    # --- data in ---
    def set_gear(self, gear):
        """New gear data from the engine (after loading a build, equipping, etc)."""
        if not gear or not gear.get("ok"):
            return
        first_time = self.gear is None
        self.gear = gear
        if first_time or self.shown_set > len(gear["weaponSets"]):
            self.shown_set = gear.get("activeSet") or 1
        self.draw()
        if self.selected:
            self._show_slot(self.selected)
        else:
            self._set_details([("Click a slot to see the item in it. After you check an item in game, the slots "
                                "it fits light up: green = stronger, red = weaker, yellow = trade-off.", "grey")])

    def show_result(self, marks, focus_slot, focus_set, summary):
        """Highlight where a checked item would go. marks: slotName -> colour."""
        self.marks = marks
        self.last_check = summary
        if focus_set:
            self.shown_set = focus_set
        self.selected = focus_slot
        self.draw()
        self._show_slot(focus_slot)

    # --- drawing ---
    def _sets(self):
        return self.gear["weaponSets"] if self.gear else []

    def _other_set(self):
        n = len(self._sets())
        return next((s for s in range(1, n + 1) if s != self.shown_set), None)

    def draw(self):
        c = self.canvas
        c.delete("all")
        self.hit = []
        if not self.gear:
            return
        slots = self.gear["slots"]
        extras = [s for s in EXTRA_SLOTS if slots.get(s, {}).get("shown")]
        c.configure(height=self._height(bool(extras)))

        sets = self._sets()
        cur = sets[self.shown_set - 1]
        skill = cur.get("skill")
        self.caption.config(text=f"Weapon set {SET_NUMERALS.get(self.shown_set)}"
                                 + (f": damage measured with {skill}" if skill else ": no damage skill uses this set"))

        # Weapon set tabs above both weapons, like the game.
        for hand in ("main", "off"):
            for i in range(len(sets)):
                s = i + 1
                x0, y0 = _xy(TAB_X[hand] + i * 25, TAB_Y)
                x1, y1 = x0 + 22 * SCALE, y0 + 20 * SCALE
                on = s == self.shown_set
                c.create_rectangle(x0, y0, x1, y1, fill=SELECTED_EDGE if on else SLOT_BG, outline=SLOT_EDGE)
                c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=SET_NUMERALS.get(s), fill=BG if on else LABEL,
                              font=("Segoe UI", 7, "bold"))
                self.hit.append((x0, y0, x1, y1, ("set", s)))

        # Selected set in the big boxes, the other set in the small side boxes.
        self._weapon_pair(cur, "main", "off")
        other = self._other_set()
        if other:
            self._weapon_pair(sets[other - 1], "side main", "side off", small=True)

        for key in LAYOUT:
            if key in ("main", "off", "side main", "side off"):
                continue
            info = slots.get(key, {})
            self._slot(_box(key), key, info.get("item"), locked=info.get("locked") and not info.get("item"))

        for i, key in enumerate(extras):
            rect = (232 + i * 75, EXTRA_Y, 68, 68)
            self._slot(_box(rect), key, slots[key].get("item"))

    def _weapon_pair(self, ws, main_key, off_key, small=False):
        main, off = ws["main"], ws["off"]
        main_item = main.get("item")
        self._slot(_box(main_key), main["slotName"], main_item, label="Main hand", small=small)
        ghost = None
        if not off.get("item") and main_item and main_item.get("twoHanded"):
            ghost = split_name(main_item)[0] + " (both hands)"
        self._slot(_box(off_key), off["slotName"], off.get("item"), label="Off hand", ghost=ghost, small=small)

    def _slot(self, rect, slot_name, item, label=None, ghost=None, locked=False, small=False):
        c = self.canvas
        x0, y0, x1, y1 = rect
        w, h = x1 - x0, y1 - y0
        mark = self.marks.get(slot_name)
        edge, width = SLOT_EDGE, 1
        if mark:
            edge, width = mark, 3
        elif slot_name == self.selected:
            edge, width = SELECTED_EDGE, 2
        c.create_rectangle(x0, y0, x1, y1, fill=LOCKED_BG if locked else SLOT_BG, outline=edge, width=width)
        label = label or SHORT_LABELS.get(slot_name, slot_name)
        font_size = 7 if (small or w < 70) else 8
        if locked:
            for k in range(0, int(w + h), 10):
                c.create_line(x0 + max(0, k - h), y0 + min(k, h), x0 + min(k, w), y0 + max(0, k - w), fill="#1d2027")
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="locked", fill=DIM, font=("Segoe UI", 7))
        elif item:
            title, base = split_name(item)
            colour = RARITY.get(item.get("rarity"), FG)
            limit = 70 if h > 100 else 34
            text = title if len(title) <= limit else title[:limit - 2] + "…"
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2 - (6 if base and h > 80 else 0), text=text, fill=colour,
                          width=w - 6, justify="center", font=("Segoe UI", font_size, "bold"))
            if base and h > 80:
                c.create_text((x0 + x1) / 2, y1 - 12, text=base, fill=LABEL, width=w - 6, justify="center",
                              font=("Segoe UI", 7))
        elif ghost:
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=ghost, fill=DIM, width=w - 6, justify="center",
                          font=("Segoe UI", font_size, "italic"))
        else:
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=label, fill=DIM, width=w - 6, justify="center",
                          font=("Segoe UI", font_size))
        if mark:
            c.create_oval(x1 - 13, y0 + 3, x1 - 3, y0 + 13, fill=mark, outline="")
        self.hit.append((x0, y0, x1, y1, ("slot", slot_name)))

    # --- clicking ---
    def _hit_at(self, x, y):
        for x0, y0, x1, y1, action in reversed(self.hit):
            if x0 <= x <= x1 and y0 <= y <= y1:
                return action
        return None

    def _hover(self, e):
        self.canvas.configure(cursor="hand2" if self._hit_at(e.x, e.y) else "")

    def _click(self, e):
        action = self._hit_at(e.x, e.y)
        if not action:
            return
        kind, value = action
        if kind == "set":
            self.shown_set = value
            self.draw()
        else:
            self.selected = value
            self.draw()
            self._show_slot(value)

    def _slot_label(self, slot_name):
        for s, ws in enumerate(self._sets(), 1):
            for hand, word in (("main", "main hand"), ("off", "off hand")):
                if ws[hand]["slotName"] == slot_name:
                    return f"{word}, set {SET_NUMERALS.get(s, s)}"
        return SHORT_LABELS.get(slot_name, slot_name)

    def _find_item(self, slot_name):
        if not self.gear:
            return None
        if slot_name in self.gear["slots"]:
            return self.gear["slots"][slot_name].get("item")
        for ws in self.gear["weaponSets"]:
            for hand in ("main", "off"):
                if ws[hand]["slotName"] == slot_name:
                    return ws[hand].get("item")
        return None

    def clear_marks(self):
        """Forget the last check's highlights (e.g. once you've equipped the item)."""
        self.marks = {}
        self.last_check = None
        self.draw()
        if self.selected:
            self._show_slot(self.selected)

    def _equip_here(self):
        if self.on_equip and self.selected:
            self.on_equip(self.selected)

    def _show_slot(self, slot_name):
        if self.on_equip and self.last_check and slot_name in self.marks:
            self.equip_btn.config(text=f"I equipped the checked item in this slot ({self._slot_label(slot_name)})")
            self.equip_btn.pack(anchor="w", pady=(4, 0))
        else:
            self.equip_btn.pack_forget()
        parts = []
        if self.last_check and slot_name in self.marks:
            parts.append((self.last_check + "\n", "warn"))
        item = self._find_item(slot_name)
        if not item:
            parts.append((f"{self._slot_label(slot_name)}: empty", "grey"))
        else:
            title, base = split_name(item)
            parts.append((title + "\n", item.get("rarity") if item.get("rarity") in RARITY else "grey"))
            if base:
                parts.append((base + "\n", "grey"))
            if item.get("levelReq"):
                lvl = self.gear.get("level") or 0
                parts.append((f"Requires level {item['levelReq']}\n", "warn" if item["levelReq"] > lvl else "grey"))
            for line in item_lines(item):
                parts.append((line + "\n", None))
        self._set_details(parts)

    def _set_details(self, parts):
        d = self.details
        d.configure(state="normal")
        d.delete("1.0", "end")
        for text, tag in parts:
            d.insert("end", text, tag or ())
        d.configure(state="disabled")
