"""The control panel, and the flow of checking an item. This is where everything is tied together.

The window (left: status, build, skill pickers, buttons, character sheet; right: the inventory screen) and what happens
when you press the hotkey:

    hotkey.py puts "check" in the queue -> pump() -> check_from_game()
      -> game_copy.copy_hovered_item()   (Ctrl+C in game)
      -> check_text()                    (engine.compare, the PoB2 maths)
      -> popup.show()  and  mark_inventory()

and when you copy an item yourself (the Market's "Copy item" button, Ctrl+C, the trade website), with
"Check items I copy" on:

    pump() -> clipboard_watch notices the new clipboard text -> check_text() -> popup.show()

and when you click "Find on trade" in the popup (market.py, market_view.py):

    find_on_trade() weighs the item's mods (PoB2) -> worker thread searches the trade site (trade_api.py)
      -> pump() -> market_answer() scores each listing (PoB2) -> the Market window

and "Price it" (pricing.py, price_view.py): a worker thread searches the trade site or the currency exchange
    -> pump() -> price_answer() -> the Price window (market value only: PoB2 isn't used, except for a
    unique's roll ranges when the copy doesn't show them)

Start-up: startup() finds PoB2 and your build (find_pob.py), starts the engine (engine/pob_engine.py),
loads the build, puts back the gear you marked as equipped (saved_equips.py) and turns on the hotkey.

Everything here runs on Tk's main thread; PoB2 must only be called from that thread.
"""
import os
import queue
import threading
import time
import tkinter as tk
import traceback
from tkinter import filedialog, messagebox

from engine.pob_engine import PobEngine
from app.colours import BG, BG2, FG, GREEN, RED, YELLOW, GREY, BUTTON_ACTIVE, FAINT, verdict_colour
from app.find_pob import is_pob2_dir, find_pob2_dir, find_builds_dir, newest_build
from app.game_copy import copy_hovered_item, read_clipboard
from app.hotkey import Hotkey, hotkey_problem, MISSING as KEYBOARD_MISSING
from app.character_sheet import CharacterSheet
from app.clipboard_watch import ClipboardWatcher, looks_like_item
from app.inventory_view import InventoryView
from app.market import prepare, run_search, score_listings, pick_best
from app.market_view import MarketWindow
from app.price_view import PriceWindow
from app.pricing import price_item
from app.trade_query import read_item
from app.popup import ResultPopup
from app.saved_equips import SavedEquips, marked_text
from app.settings import Settings, log, ICON_PATH
from app.trade_api import TradeClient, TradeError
from app.price_query import kind_of, ranges_from_templates
from app.wording import SET_NUMERALS, TAB_NAMES, slot_name


def setting_number(text, default, low, high):
    """A whole number from config.ini, kept between low and high; `default` if it isn't a number."""
    try:
        return min(max(int(float(text)), low), high)
    except (TypeError, ValueError):
        return default


def panel_button(parent, text, command, pady=3):
    """A normal button of the control panel."""
    return tk.Button(parent, text=text, command=command, bg=BG2, fg=FG, activebackground=BUTTON_ACTIVE,
                     activeforeground=FG, relief="flat", padx=8, pady=pady)


class GearCheckApp:
    def __init__(self):
        self.settings = Settings()        # config.ini
        self.equips = SavedEquips()       # equipped.json
        self.events = queue.Queue()       # messages from the hotkey thread, read by pump()
        self.hotkey = Hotkey(self.events)
        self.engine = None                # PobEngine, once PoB2 has started
        self.build_path = None            # the loaded build file
        self.build_mtime = None           # its save time when loaded (to notice re-saves in PoB2)
        self.build_info = {}              # skill, DPS, life ... shown in the panel
        self.equipped_note = None         # "Also wearing (marked in Gear Check): ..."
        self.clip = ClipboardWatcher()    # notices items you copy (Market "Copy item" button)
        self.next_clip_look = 0           # pump() counts down to the next clipboard look
        self.trade = TradeClient(self.settings.get("league"))   # the trade site, only for "Find on trade"
        self.market_job = 0               # number of the latest "Find on trade" (older answers are ignored)
        self.market_busy = False          # a search is running on the worker thread
        self.price_job = 0                # the same for "Price it"
        self.price_busy = False

        self.root = tk.Tk()
        self.root.title("Gear Check")
        try:
            self.root.iconbitmap(default=ICON_PATH)   # the logo, for this window and the popup
        except tk.TclError:
            pass
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", False)
        self.popup = ResultPopup(self)
        self.market = MarketWindow(self)
        self.prices = PriceWindow(self)
        self._build_panel()
        self.root.after(100, self.startup)
        self.root.after(50, self.pump)

    @property
    def hotkey_combo(self):
        """The hotkey as saved in config.ini, e.g. "f7"."""
        return self.settings.get("hotkey")

    # ---------- the control panel ----------

    def _build_panel(self):
        outer = tk.Frame(self.root, bg=BG)
        outer.pack()
        f = tk.Frame(outer, bg=BG, padx=14, pady=12)
        f.pack(side="left", anchor="n")
        self.inv = InventoryView(outer, on_equip=self.equipped_it)
        self.inv.pack(side="left", anchor="n", padx=(0, 14), pady=12)
        tk.Label(f, text="Gear Check", font=("Segoe UI", 16, "bold"), bg=BG, fg=FG).pack(anchor="w")
        self.status = tk.Label(f, text="Starting Path of Building...", font=("Segoe UI", 10), bg=BG, fg=GREY,
                               justify="left", wraplength=360)
        self.status.pack(anchor="w", pady=(4, 8))
        self.build_label = tk.Label(f, text="", font=("Segoe UI", 10), bg=BG, fg=FG, justify="left", wraplength=360)
        self.build_label.pack(anchor="w")
        # One "damage measured with" picker per weapon set, filled by refresh_skills().
        self.skill_rows = tk.Frame(f, bg=BG)
        self.skill_rows.pack(anchor="w", pady=(8, 0))
        row = tk.Frame(f, bg=BG)
        row.pack(anchor="w", pady=(10, 0))
        for text, cmd in (("Choose build...", self.choose_build), ("Reload build", self.reload_build),
                          ("Check clipboard item", self.check_clipboard), ("PoB2 folder...", self.choose_pob_dir)):
            panel_button(row, text, cmd).pack(side="left", padx=(0, 6))
        # Only shown while there are saved "I equipped it" marks.
        self.forget_btn = panel_button(f, "Forget gear I marked as equipped", self.forget_equips)
        hrow = tk.Frame(f, bg=BG)
        hrow.pack(anchor="w", pady=(10, 0))
        self.hotkey_label = tk.Label(hrow, text="", font=("Segoe UI", 9), bg=BG, fg=GREY)
        self.hotkey_label.pack(side="left")
        self.hotkey_btn = panel_button(hrow, "Change hotkey...", self.change_hotkey, pady=1)
        self.hotkey_btn.pack(side="left", padx=(8, 0))
        self.show_hotkey()
        # "Check items I copy": on by default; this is how the Market's "Copy item" button works.
        crow = tk.Frame(f, bg=BG)
        crow.pack(anchor="w", pady=(6, 0))
        self.auto_label = tk.Label(crow, text="", font=("Segoe UI", 9), bg=BG, fg=GREY)
        self.auto_label.pack(side="left")
        self.auto_btn = panel_button(crow, "", self.toggle_auto_check, pady=1)
        self.auto_btn.pack(side="left", padx=(8, 0))
        self.show_auto_check()
        # Your build's numbers, laid out like PoE2's Character panel; filled by show_build_info().
        self.sheet = CharacterSheet(f)
        self.sheet.pack(anchor="w", fill="x", pady=(12, 0))

    @property
    def auto_check(self):
        """Check items as soon as you copy them (config.ini auto_check, on unless turned off)."""
        return self.settings.get("auto_check", "on") != "off" and self.clip.available()

    def toggle_auto_check(self):
        self.settings.set("auto_check", "off" if self.auto_check else "on")
        self.settings.save()
        self.clip.ignore_current()   # don't check what was copied while it was off
        self.show_auto_check()

    def show_auto_check(self):
        if not self.clip.available():
            self.auto_label.config(text="Checking copied items only works on Windows")
            self.auto_btn.pack_forget()
            return
        on = self.auto_check
        self.auto_label.config(text="Market: click 'Copy item' on a listing to check it" if on
                               else "Copied items aren't checked automatically", fg=GREY)
        self.auto_btn.config(text="Turn off" if on else "Turn on")

    def set_status(self, text, colour=GREY):
        """The line under the title: what Gear Check is doing, or what went wrong."""
        self.status.config(text=text, fg=colour)

    def show_hotkey(self):
        self.hotkey_label.config(text=f"In game: hover an item and press {self.hotkey_combo.upper()}", fg=GREY)

    def show_build_info(self, info):
        """The build name, the character sheet and the inventory screen."""
        txt = f"Build: {os.path.basename(self.build_path)}"   # the numbers are in the character sheet
        if self.equipped_note:
            txt += "\n" + self.equipped_note
        self.build_label.config(text=txt)
        try:
            self.sheet.show(self.engine.summary())
        except Exception:
            log(traceback.format_exc())
            self.sheet.show(None)
        self.refresh_gear()

    def refresh_gear(self):
        """Redraw the inventory screen with the build's current gear."""
        try:
            self.inv.set_gear(self.engine.gear())
        except Exception:
            log(traceback.format_exc())

    # ---------- start-up: PoB2, build, hotkey ----------

    def startup(self):
        pob_dir = self.settings.get("pob_dir") or find_pob2_dir()
        if not pob_dir or not is_pob2_dir(pob_dir):
            messagebox.showinfo("Gear Check", "Couldn't find Path of Building 2. Please pick its install folder "
                                "(the one with 'Path of Building-PoE2.exe' in it).")
            pob_dir = filedialog.askdirectory(title="Pick your Path of Building 2 folder")
            if not pob_dir or not is_pob2_dir(pob_dir):
                self.set_status("Path of Building 2 not found. Install it, then restart Gear Check.", RED)
                return
        self.settings.set("pob_dir", pob_dir)
        self.settings.save()
        try:
            self.engine = PobEngine(pob_dir)
            self.root.update()
            self.engine.start()
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Path of Building failed to start:\n{e}", RED)
            return

        path = self.settings.get("build_file")
        if not path or not os.path.isfile(path):
            bdir = find_builds_dir()
            path = newest_build(bdir) if bdir else None
        if not path:
            self.set_status("Pick your build file (save it in Path of Building 2 first).", YELLOW)
            self.choose_build()
        else:
            self.load_build(path)
        self.start_hotkey()

    def choose_pob_dir(self):
        """"PoB2 folder..." button. Takes effect on the next start."""
        d = filedialog.askdirectory(title="Pick your Path of Building 2 folder (installed, or the dev copy from GitHub)")
        if not d:
            return
        if not is_pob2_dir(d):
            messagebox.showerror("Gear Check", "That doesn't look like a Path of Building 2 folder.")
            return
        self.settings.set("pob_dir", d)
        self.settings.set("build_file", "")
        self.settings.save()
        messagebox.showinfo("Gear Check", "Saved. Close Gear Check and start it again to use this PoB2.")

    # ---------- the hotkey ----------

    def start_hotkey(self):
        if not self.hotkey.available():
            self.set_status(KEYBOARD_MISSING, RED)
            return
        if self.hotkey.capturing:
            return  # finish_hotkey_change will register a key when the change is done
        try:
            self.hotkey.register(self.hotkey_combo)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't register hotkey {self.hotkey_combo}: {e}", RED)

    def change_hotkey(self):
        """"Change hotkey..." button: wait for the next key combo (it arrives in pump())."""
        if not self.hotkey.available():
            self.set_status(KEYBOARD_MISSING, RED)
            return
        if self.hotkey.capturing:
            return
        self.hotkey.capture_new()
        self.hotkey_btn.config(state="disabled")
        self.hotkey_label.config(text="Press the new key or key combo... (Esc to cancel)", fg=YELLOW)

    def finish_hotkey_change(self, combo):
        """Use the combo you pressed if it can work (see hotkey_problem); otherwise keep the old one."""
        self.hotkey.capturing = False
        self.hotkey_btn.config(state="normal")
        combo = (combo or "").lower()
        problem = hotkey_problem(combo)
        if problem is None and combo != self.hotkey_combo:
            try:
                self.hotkey.register(combo)
            except Exception:
                log(traceback.format_exc())
                problem = f"{combo.upper()} can't be used as a hotkey."
            else:
                self.settings.set("hotkey", combo)
                self.settings.save()
                self.show_hotkey()
                self.set_status(f"Hotkey changed to {combo.upper()}.", GREEN)
                return
        # Cancelled, unchanged or not allowed: go back to the old key.
        try:
            self.hotkey.register(self.hotkey_combo)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't register hotkey {self.hotkey_combo}: {e}", RED)
            return
        self.show_hotkey()
        if problem and problem != "cancel":
            self.set_status(f"{problem} Still using {self.hotkey_combo.upper()}.", YELLOW)

    def pump(self):
        """Every 30 ms: handle messages from the hotkey thread (Tk and PoB2 only work on this thread)."""
        try:
            while True:
                ev = self.events.get_nowait()
                if isinstance(ev, tuple) and ev[0] == "hotkey":
                    self.finish_hotkey_change(ev[1])
                elif isinstance(ev, tuple) and ev[0].startswith("market_"):
                    self.market_answer(*ev)
                elif isinstance(ev, tuple) and ev[0].startswith("price_"):
                    self.price_answer(*ev)
                elif ev == "check":
                    self.popup.close()
                    self.check_from_game()
        except queue.Empty:
            pass
        # About 4 times a second: has an item been copied (Market "Copy item" button, Ctrl+C, trade site)?
        self.next_clip_look -= 1
        if self.next_clip_look <= 0:
            self.next_clip_look = 8
            self.check_copied_item()
        self.root.after(30, self.pump)

    def check_copied_item(self):
        """If you've just copied an item and "Check items I copy" is on, check it."""
        if not self.clip.changed() or not self.auto_check or not self.engine or not self.build_path:
            return
        text = read_clipboard(self.root)
        if looks_like_item(text):
            self.popup.close()
            self.check_text(text)

    # ---------- the build ----------

    def choose_build(self):
        """"Choose build..." button."""
        start = os.path.dirname(self.build_path) if self.build_path else (find_builds_dir() or os.path.expanduser("~"))
        path = filedialog.askopenfilename(title="Pick your Path of Building 2 build",
                                          initialdir=start, filetypes=[("PoB build", "*.xml")])
        if path:
            self.load_build(path)

    def reload_build(self):
        """"Reload build" button (also used after "Forget gear I marked as equipped")."""
        if self.build_path:
            self.load_build(self.build_path)

    def build_changed_on_disk(self):
        """True if you saved the build in PoB2 since Gear Check loaded it."""
        try:
            return self.build_path and os.path.getmtime(self.build_path) != self.build_mtime
        except OSError:
            return False

    def load_build(self, path):
        """Load a build into PoB2, put back marked gear and skill picks, and update the panel."""
        if not self.engine:
            return
        self.set_status("Loading build...")
        self.root.update()
        try:
            info = self.engine.load_build(path)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't load that build: {e}", RED)
            return
        if not info.get("ok"):
            self.set_status(info.get("error", "Couldn't load that build"), RED)
            return
        self.build_path = path
        self.build_mtime = os.path.getmtime(path)
        self.settings.set("build_file", path)
        self.settings.save()
        self.equipped_note = None
        self.build_info = info
        dropped = self.apply_saved_equips()
        self.refresh_skills()
        self.show_build_info(self.build_info)
        key = self.hotkey_combo.upper()
        if dropped:
            things = "an item" if dropped == 1 else f"{dropped} items"
            self.set_status(f"Your PoB2 build was saved after you marked {things} as equipped, so Gear Check "
                            f"now uses PoB2's gear for {'that slot' if dropped == 1 else 'those slots'}. "
                            f"Ready: press {key} in game.", GREEN)
        else:
            self.set_status("Ready. Hover an item in game and press " + key, GREEN)

    # ---------- skill pickers (whose damage is measured on each weapon set) ----------

    def skill_key(self, weapon_set, main):
        """Config key for the skill picked for a weapon set of this build (main set keeps the old key)."""
        name = os.path.basename(self.build_path or "")
        return f"skill_{name}" if main else f"skill{weapon_set}_{name}"

    def refresh_skills(self):
        """Rebuild the per-weapon-set skill pickers, re-applying what you picked last time for this build."""
        try:
            info = self.engine.skills_by_set()
        except Exception:
            log(traceback.format_exc())
            return
        # Re-apply saved picks first (main set first, since it can change which set is main).
        for s in sorted(info["sets"], key=lambda s: not s["main"]):
            wanted = self.settings.get(self.skill_key(s["set"], s["main"]), "")
            pick = next((o for o in s["options"] if o["name"] == wanted), None)
            if pick and pick["index"] != s["current"]:
                self.pick_skill(s["set"], s["main"], pick, save=False, refresh=False)
        try:
            info = self.engine.skills_by_set()
        except Exception:
            log(traceback.format_exc())
            return
        for w in self.skill_rows.winfo_children():
            w.destroy()
        for s in info["sets"]:
            row = tk.Frame(self.skill_rows, bg=BG)
            row.pack(anchor="w", pady=(0, 2))
            numeral = SET_NUMERALS.get(s["set"], s["set"])
            tk.Label(row, text=f"Weapon set {numeral} damage:", font=("Segoe UI", 9), bg=BG, fg=GREY, width=20,
                     anchor="w").pack(side="left")
            current = next((o["name"] for o in s["options"] if o["index"] == s["current"]), None)
            var = tk.StringVar(value=current or "(no damage skill)")
            menu = tk.OptionMenu(row, var, var.get())
            menu.config(bg=BG2, fg=FG, activebackground=BUTTON_ACTIVE, activeforeground=FG, relief="flat",
                        highlightthickness=0)
            menu["menu"].config(bg=BG2, fg=FG)
            menu["menu"].delete(0, "end")
            for o in s["options"]:
                menu["menu"].add_command(label=o["name"],
                                         command=lambda s=s, o=o: self.pick_skill(s["set"], s["main"], o))
            if not s["options"]:
                menu.config(state="disabled")
            menu.pack(side="left", padx=(6, 0))
            if s["main"]:
                tk.Label(row, text="main", font=("Segoe UI", 8), bg=BG, fg=FAINT).pack(side="left", padx=(6, 0))

    def pick_skill(self, weapon_set, main, option, save=True, refresh=True):
        """Choose whose damage is measured on a weapon set. On the main set this is PoB2's main skill."""
        try:
            if main:
                self.engine.set_set_skill(weapon_set, 0)
                res = self.engine.set_main_skill(option["index"])
                if res.get("ok"):
                    self.build_info.update({k: res[k] for k in ("skill", "dps", "life", "es", "ehp") if k in res})
            else:
                res = self.engine.set_set_skill(weapon_set, option["index"])
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't switch skill: {e}", RED)
            return
        if not res.get("ok"):
            return
        if save:
            self.settings.set(self.skill_key(weapon_set, main), option["name"])
            self.settings.save()
        if refresh:
            self.refresh_skills()
            self.show_build_info(self.build_info)
            self.set_status(f"Weapon set {SET_NUMERALS.get(weapon_set, weapon_set)}: comparing damage for "
                            f"{option['name']}.", GREEN)

    # ---------- "I equipped it" ----------

    def apply_saved_equips(self):
        """Put back gear you marked as equipped, except marks older than the build file.

        Once you save the build in PoB2 again, PoB2 knows your gear, so older marks would only
        overwrite it with stale items. Returns how many old marks were dropped."""
        stale = self.equips.drop_older_than(self.build_path, self.build_mtime or 0)
        names = []
        for slot, entry in list(self.equips.for_build(self.build_path).items()):
            try:
                res = self.engine.equip_text(slot, marked_text(entry))
                if res.get("ok"):
                    names.append(f"{res['item']} ({res['slot']})")
            except Exception:
                log(traceback.format_exc())
        if names:
            self.build_info.update(self.engine.summary())
            self.equipped_note = "Also wearing (marked in Gear Check): " + ", ".join(names)
            self.forget_btn.pack(anchor="w", pady=(6, 0))
        else:
            self.forget_btn.pack_forget()
        return len(stale)

    def forget_equips(self):
        """"Forget gear I marked as equipped" button: drop the marks and reload the build from PoB2's file."""
        self.equips.forget(self.build_path)
        self.reload_build()

    def equipped_it(self, slot=None):
        """You put the last checked item on: in `slot` (from the inventory screen), or the popup's best slot."""
        slot = slot or self.popup.last_slot
        self.popup.close()
        if not slot:
            return
        try:
            res = self.engine.equip_last(slot)
            if res.get("ok"):
                if res.get("text"):
                    self.equips.mark(self.build_path, slot, res["text"], time.time())
                saved = self.equips.for_build(self.build_path)
                self.build_info.update(self.engine.summary())
                self.equipped_note = ("Also wearing (marked in Gear Check): " +
                                      ", ".join(f"{s}" for s in saved)) if saved else None
                self.forget_btn.pack(anchor="w", pady=(6, 0))
                self.popup.last_slot = None
                self.inv.clear_marks()
                self.show_build_info(self.build_info)
                self.set_status(f"Got it: {res['item']} is now in your {res['slot']}.", GREEN)
            else:
                self.set_status("Check the item again first, then say where you equipped it.", YELLOW)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't update the build: {e}", RED)

    # ---------- checking an item ----------

    def check_from_game(self):
        """The hotkey was pressed: copy the hovered item from the game and check it."""
        if not self.engine or not self.build_path:
            return
        text = copy_hovered_item(self.root, self.hotkey_combo)
        self.clip.ignore_current()   # checked here already; the clipboard watcher mustn't check it again
        if not text.strip():
            self.popup.show({"ok": False, "error": "Nothing was copied. Keep the mouse on the item until the popup "
                                                   "appears. If it keeps happening: hover the item, press Ctrl+C "
                                                   "yourself, then click 'Check clipboard item'."})
            return
        self.check_text(text)

    def check_clipboard(self):
        """"Check clipboard item" button: check whatever item text is on the clipboard."""
        text = read_clipboard(self.root)
        if not text.strip():
            messagebox.showinfo("Gear Check", "Your clipboard is empty. Copy an item first (Ctrl+C on it in game, "
                                "or the Copy button on the trade site).")
            return
        self.check_text(text)

    def check_text(self, text):
        """Compare an item (its copied text) with your gear, and show the popup."""
        if self.build_changed_on_disk():
            self.load_build(self.build_path)
        try:
            result = self.engine.compare(text)
        except Exception as e:
            log(traceback.format_exc())
            result = {"ok": False, "error": f"Something went wrong: {e}"}
        if not result.get("ok"):
            item = read_item(text)
            if item and kind_of(item) in ("stackable", "gem"):
                result = {"ok": False, "error": "This isn't gear, so there's nothing to compare with your build. "
                                                "Click Price it to see what it sells for."}
        self.popup.show(result, text)
        self.mark_inventory(result)

    # ---------- "Find on trade" (the Market window) ----------

    def find_on_trade(self, text):
        """Search the trade site for instant-buyout items like this one and score them (see market.py).
        Only ever runs from a click; one search at a time."""
        if not self.engine or not self.build_path or not text.strip():
            return
        if self.market_busy or self.price_busy:
            self.market.show_error("Gear Check is still busy with the trade site (one search at a time). "
                                   "Try again in a moment.")
            return
        try:
            item, weights = prepare(self.engine, text)
        except TradeError as e:
            self.market.show_error(str(e))
            return
        except Exception:
            log(traceback.format_exc())
            self.market.show_error("Something went wrong reading that item.")
            return
        name = ", ".join(x for x in (item["name"], item["base"]) if x)
        self.market.start(name, text)
        min_pct = setting_number(self.settings.get("market_min_pct"), 80, 10, 100)
        max_mods = setting_number(self.settings.get("market_mods"), 4, 1, 8)
        self.market_job += 1
        job = self.market_job
        self.market_busy = True
        self.trade.status = lambda msg: self.events.put(("market_status", job, msg))

        def work():
            try:
                self.events.put(("market_found", job, run_search(self.trade, item, weights, min_pct, max_mods)))
            except TradeError as e:
                self.events.put(("market_error", job, str(e)))
            except Exception:
                log(traceback.format_exc())
                self.events.put(("market_error", job, "Something went wrong talking to the trade site "
                                                      "(details in gearcheck.log)."))

        threading.Thread(target=work, daemon=True).start()

    def market_answer(self, kind, job, data):
        """A message from the search thread (in pump(), so PoB2 runs on this thread)."""
        if job != self.market_job:
            return
        if kind == "market_status":
            self.market.set_status(data)
            return
        self.market_busy = False
        if kind == "market_error":
            self.market.show_error(data)
            return
        self.market.set_status(f"Scoring {len(data['listings'])} listings on your build…")
        self.root.update_idletasks()
        try:
            rows = score_listings(self.engine, data)
        except Exception:
            log(traceback.format_exc())
            self.market.show_error("Something went wrong scoring the listings (details in gearcheck.log).")
            return
        best, why = pick_best(rows)
        self.market.show_results(data, rows, best, why)

    # ---------- "Price it" (the Price window) ----------

    def price_it(self, text):
        """What the copied item would sell for (pricing.py). Market value only, not your build.
        Only ever runs from a click; one at a time."""
        item = read_item(text or "")
        if not item:
            return
        if self.market_busy or self.price_busy:
            self.prices.show_error("Gear Check is still busy with the trade site (one search at a time). "
                                   "Try again in a moment.")
            return
        unique_ranges = None
        if item["rarity"] == "Unique" and self.engine and not any(m["ranges"] for m in item["mods"]):
            unique_ranges = self.unique_ranges(item["name"])   # a plain copy has no roll ranges; PoB2's list does
        self.prices.start(", ".join(x for x in (item["name"], item["base"]) if x))
        self.price_job += 1
        job = self.price_job
        self.price_busy = True
        self.trade.status = lambda msg: self.events.put(("price_status", job, msg))

        def work():
            try:
                self.events.put(("price_done", job, price_item(self.trade, item, unique_ranges)))
            except TradeError as e:
                self.events.put(("price_error", job, str(e)))
            except Exception:
                log(traceback.format_exc())
                self.events.put(("price_error", job, "Something went wrong pricing it (details in gearcheck.log)."))

        threading.Thread(target=work, daemon=True).start()

    def unique_ranges(self, name):
        """{mod wording: [(low, high)]} for a unique, from PoB2's unique list."""
        try:
            got = self.engine.unique_ranges(name)
        except Exception:
            log(traceback.format_exc())
            return None
        return ranges_from_templates(got.get("lines") or [])

    def price_answer(self, kind, job, data):
        if job != self.price_job:
            return
        if kind == "price_status":
            self.prices.set_status(data)
            return
        self.price_busy = False
        if kind == "price_error":
            self.prices.show_error(data)
        else:
            self.prices.show_result(data)

    def mark_inventory(self, r, tab="listed"):
        """Light up the slots the checked item would go in, coloured by verdict."""
        if not r.get("ok"):
            return
        marks = {o["slotName"]: verdict_colour(o["verdict"]) for o in r["results"]}
        best = r["results"][0]
        how = "" if tab == "listed" else f" ({TAB_NAMES[tab].lower()})"
        summary = f"Last check: {r['item']}{how}: {best['verdict']} in {slot_name(best)}"
        self.inv.show_result(marks, best["slotName"], best.get("weaponSet"), summary)

    def run(self):
        self.root.mainloop()
