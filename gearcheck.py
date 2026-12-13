"""Gear Check for Path of Exile 2.

Hover an item in game, press the hotkey (default F7), and a small
popup tells you if equipping it makes your build STRONGER or WEAKER, using
Path of Building 2's own maths on your saved build.
"""
import configparser
import glob
import json
import os
import queue
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.ini")
LOG_PATH = os.path.join(HERE, "gearcheck.log")
EQUIPS_PATH = os.path.join(HERE, "equipped.json")
sys.path.insert(0, HERE)

from pob_engine import PobEngine  # noqa: E402
from inventory_view import InventoryView  # noqa: E402

try:
    import keyboard  # pip install keyboard
except ImportError:
    keyboard = None

GREEN, RED, YELLOW, GREY = "#4cd964", "#ff5c5c", "#ffcc33", "#9aa0a6"
BG, BG2, FG = "#15171c", "#1f232b", "#e8e8e8"
VERDICT_COLOURS = {"STRONGER": GREEN, "WEAKER": RED, "TRADE-OFF": YELLOW, "NO REAL CHANGE": GREY,
                   "DIFFERENT CHARM": YELLOW}
MODIFIER_KEYS = {"ctrl", "shift", "alt", "alt gr", "windows", "left ctrl", "right ctrl", "left shift",
                 "right shift", "left alt", "right alt", "left windows", "right windows"}
TYPING_KEYS = {"space", "enter", "tab", "backspace", "delete", "up", "down", "left", "right"}


def log(msg):
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


# ---------- finding PoB2 and your build ----------

def documents_dirs():
    home = os.path.expanduser("~")
    dirs = []
    if sys.platform == "win32":
        try:
            import ctypes.wintypes
            buf = ctypes.create_unicode_buffer(260)
            ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)  # CSIDL_PERSONAL
            dirs.append(buf.value)
        except Exception:
            pass
    dirs += [os.path.join(home, "Documents"), os.path.join(home, "OneDrive", "Documents")]
    seen, out = set(), []
    for d in dirs:
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            out.append(d)
    return out


def is_pob2_dir(d):
    if not d:
        return False
    installed = (os.path.isfile(os.path.join(d, "lua51.dll")) and os.path.isfile(os.path.join(d, "Launch.lua"))
                 and os.path.isdir(os.path.join(d, "Modules")))
    dev_copy = (os.path.isfile(os.path.join(d, "runtime", "lua51.dll"))
                and os.path.isfile(os.path.join(d, "src", "Launch.lua")))
    return installed or dev_copy


def find_pob2_dir():
    env = os.environ
    roots = [env.get("APPDATA"), env.get("LOCALAPPDATA"), os.path.join(env.get("LOCALAPPDATA", ""), "Programs"),
             env.get("PROGRAMFILES"), env.get("PROGRAMFILES(X86)")]
    candidates = []
    for r in roots:
        if r and os.path.isdir(r):
            candidates += glob.glob(os.path.join(r, "Path of Building*"))
    # Prefer the PoE2 install over the PoE1 one.
    candidates.sort(key=lambda p: ("poe2" not in p.lower().replace(" ", ""), p))
    for c in candidates:
        if is_pob2_dir(c) and glob.glob(os.path.join(c, "*PoE2*.exe")):
            return c
    for c in candidates:
        if is_pob2_dir(c) and "poe2" in c.lower().replace(" ", ""):
            return c
    return None


def find_builds_dir():
    for docs in documents_dirs():
        user = os.path.join(docs, "Path of Building (PoE2)")
        settings = os.path.join(user, "Settings.xml")
        if os.path.isfile(settings):
            try:
                import xml.etree.ElementTree as ET
                for node in ET.parse(settings).getroot().iter("Misc"):
                    p = node.attrib.get("buildPath")
                    if p and os.path.isdir(p):
                        return p
            except Exception:
                pass
        b = os.path.join(user, "Builds")
        if os.path.isdir(b):
            return b
    return None


def newest_build(builds_dir):
    files = glob.glob(os.path.join(builds_dir, "**", "*.xml"), recursive=True)
    return max(files, key=os.path.getmtime) if files else None


# ---------- the app ----------

class GearCheckApp:
    def __init__(self):
        self.cfg = configparser.ConfigParser()
        self.cfg.read(CONFIG_PATH)
        if "gearcheck" not in self.cfg:
            self.cfg["gearcheck"] = {}
        self.c = self.cfg["gearcheck"]
        self.hotkey = self.c.get("hotkey", "f7")
        self.hotkey_handle = None
        self.capturing_hotkey = False
        self.events = queue.Queue()
        self.engine = None
        self.build_path = None
        self.build_mtime = None
        self.popup = None
        self.last_slot = None
        self.equipped_note = None
        self.build_info = {}
        try:
            with open(EQUIPS_PATH, encoding="utf-8") as f:
                self.equips = json.load(f)
        except Exception:
            self.equips = {}

        self.root = tk.Tk()
        self.root.title("Gear Check")
        self.root.configure(bg=BG)
        self.root.resizable(False, False)
        self.root.attributes("-topmost", False)
        self._build_panel()
        self.root.after(100, self.startup)
        self.root.after(50, self.pump)

    # --- control panel ---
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
            tk.Button(row, text=text, command=cmd, bg=BG2, fg=FG, activebackground="#2b313b", activeforeground=FG,
                      relief="flat", padx=8, pady=3).pack(side="left", padx=(0, 6))
        self.forget_btn = tk.Button(f, text="Forget gear I marked as equipped", command=self.forget_equips, bg=BG2,
                                    fg=FG, activebackground="#2b313b", activeforeground=FG, relief="flat", padx=8, pady=3)
        hrow = tk.Frame(f, bg=BG)
        hrow.pack(anchor="w", pady=(10, 0))
        self.hotkey_label = tk.Label(hrow, text="", font=("Segoe UI", 9), bg=BG, fg=GREY)
        self.hotkey_label.pack(side="left")
        self.hotkey_btn = tk.Button(hrow, text="Change hotkey...", command=self.change_hotkey, bg=BG2, fg=FG,
                                    activebackground="#2b313b", activeforeground=FG, relief="flat", padx=8, pady=1)
        self.hotkey_btn.pack(side="left", padx=(8, 0))
        self.show_hotkey()

    def show_hotkey(self):
        self.hotkey_label.config(text=f"In game: hover an item and press {self.hotkey.upper()}", fg=GREY)

    def choose_pob_dir(self):
        d = filedialog.askdirectory(title="Pick your Path of Building 2 folder (installed, or the dev copy from GitHub)")
        if not d:
            return
        if not is_pob2_dir(d):
            messagebox.showerror("Gear Check", "That doesn't look like a Path of Building 2 folder.")
            return
        self.c["pob_dir"] = d
        self.c["build_file"] = ""
        self.save_cfg()
        messagebox.showinfo("Gear Check", "Saved. Close Gear Check and start it again to use this PoB2.")

    def set_status(self, text, colour=GREY):
        self.status.config(text=text, fg=colour)

    # --- startup ---
    def startup(self):
        pob_dir = self.c.get("pob_dir") or find_pob2_dir()
        if not pob_dir or not is_pob2_dir(pob_dir):
            messagebox.showinfo("Gear Check", "Couldn't find Path of Building 2. Please pick its install folder "
                                "(the one with 'Path of Building-PoE2.exe' in it).")
            pob_dir = filedialog.askdirectory(title="Pick your Path of Building 2 folder")
            if not pob_dir or not is_pob2_dir(pob_dir):
                self.set_status("Path of Building 2 not found. Install it, then restart Gear Check.", RED)
                return
        self.c["pob_dir"] = pob_dir
        self.save_cfg()
        try:
            self.engine = PobEngine(pob_dir)
            self.root.update()
            self.engine.start()
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Path of Building failed to start:\n{e}", RED)
            return

        path = self.c.get("build_file")
        if not path or not os.path.isfile(path):
            bdir = find_builds_dir()
            path = newest_build(bdir) if bdir else None
        if not path:
            self.set_status("Pick your build file (save it in Path of Building 2 first).", YELLOW)
            self.choose_build()
        else:
            self.load_build(path)
        self.start_hotkey()

    def start_hotkey(self):
        if keyboard is None:
            self.set_status("The 'keyboard' package is missing. Run: pip install keyboard", RED)
            return
        if self.capturing_hotkey:
            return  # finish_hotkey_change will register a key when the change is done
        try:
            self.register_hotkey(self.hotkey)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't register hotkey {self.hotkey}: {e}", RED)

    def register_hotkey(self, combo):
        self.unregister_hotkey()
        self.hotkey_handle = keyboard.add_hotkey(combo, lambda: self.events.put("check"), suppress=False)

    def unregister_hotkey(self):
        if self.hotkey_handle is not None:
            try:
                keyboard.remove_hotkey(self.hotkey_handle)
            except Exception:
                log(traceback.format_exc())
            self.hotkey_handle = None

    def change_hotkey(self):
        if keyboard is None:
            self.set_status("The 'keyboard' package is missing. Run: pip install keyboard", RED)
            return
        if self.capturing_hotkey:
            return
        self.capturing_hotkey = True
        self.unregister_hotkey()  # so pressing the old key now doesn't start a check
        self.hotkey_btn.config(state="disabled")
        self.hotkey_label.config(text="Press the new key or key combo... (Esc to cancel)", fg=YELLOW)

        def wait_for_keys():
            try:
                combo = keyboard.read_hotkey(suppress=False)
            except Exception:
                log(traceback.format_exc())
                combo = None
            self.events.put(("hotkey", combo))

        threading.Thread(target=wait_for_keys, daemon=True).start()

    def finish_hotkey_change(self, combo):
        self.capturing_hotkey = False
        self.hotkey_btn.config(state="normal")
        combo = (combo or "").lower()
        problem = hotkey_problem(combo)
        if problem is None and combo != self.hotkey:
            try:
                self.register_hotkey(combo)
            except Exception:
                log(traceback.format_exc())
                problem = f"{combo.upper()} can't be used as a hotkey."
            else:
                self.hotkey = combo
                self.save_cfg()
                self.show_hotkey()
                self.set_status(f"Hotkey changed to {combo.upper()}.", GREEN)
                return
        # Cancelled, unchanged or not allowed: go back to the old key.
        try:
            self.register_hotkey(self.hotkey)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't register hotkey {self.hotkey}: {e}", RED)
            return
        self.show_hotkey()
        if problem and problem != "cancel":
            self.set_status(f"{problem} Still using {self.hotkey.upper()}.", YELLOW)

    def save_cfg(self):
        self.c["hotkey"] = self.hotkey
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            self.cfg.write(f)

    # --- build handling ---
    def choose_build(self):
        start = os.path.dirname(self.build_path) if self.build_path else (find_builds_dir() or os.path.expanduser("~"))
        path = filedialog.askopenfilename(title="Pick your Path of Building 2 build",
                                          initialdir=start, filetypes=[("PoB build", "*.xml")])
        if path:
            self.load_build(path)

    def reload_build(self):
        if self.build_path:
            self.load_build(self.build_path)

    def load_build(self, path):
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
        self.c["build_file"] = path
        self.save_cfg()
        self.equipped_note = None
        self.build_info = info
        dropped = self.apply_saved_equips()
        self.refresh_skills()
        self.show_build_info(self.build_info)
        if dropped:
            things = "an item" if dropped == 1 else f"{dropped} items"
            self.set_status(f"Your PoB2 build was saved after you marked {things} as equipped, so Gear Check "
                            f"now uses PoB2's gear for {'that slot' if dropped == 1 else 'those slots'}. "
                            f"Ready: press {self.hotkey.upper()} in game.", GREEN)
        else:
            self.set_status("Ready. Hover an item in game and press " + self.hotkey.upper(), GREEN)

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
            wanted = self.c.get(self.skill_key(s["set"], s["main"]), "")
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
            menu.config(bg=BG2, fg=FG, activebackground="#2b313b", activeforeground=FG, relief="flat",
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
                tk.Label(row, text="main", font=("Segoe UI", 8), bg=BG, fg="#5f6672").pack(side="left", padx=(6, 0))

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
            self.c[self.skill_key(weapon_set, main)] = option["name"]
            self.save_cfg()
        if refresh:
            self.refresh_skills()
            self.show_build_info(self.build_info)
            self.set_status(f"Weapon set {SET_NUMERALS.get(weapon_set, weapon_set)}: comparing damage for "
                            f"{option['name']}.", GREEN)

    def apply_saved_equips(self):
        """Put back gear you marked as equipped, except marks older than the build file.

        Once you save the build in PoB2 again, PoB2 knows your gear, so older marks would only
        overwrite it with stale items. Returns how many old marks were dropped."""
        saved = self.equips.get(self.build_path, {})
        build_time = self.build_mtime or 0
        stale = [slot for slot, entry in saved.items() if marked_time(entry) < build_time]
        for slot in stale:
            del saved[slot]
        if stale:
            log(f"dropped marks older than the build file: {stale}")
            if not saved:
                self.equips.pop(self.build_path, None)
            self.save_equips()
        names = []
        for slot, entry in list(saved.items()):
            try:
                res = self.engine.equip_text(slot, marked_text(entry))
                if res.get("ok"):
                    names.append(f"{res['item']} ({res['slot']})")
            except Exception:
                log(traceback.format_exc())
        if names:
            s = self.engine.summary()
            self.build_info.update(s)
            self.equipped_note = "Also wearing (marked in Gear Check): " + ", ".join(names)
            self.forget_btn.pack(anchor="w", pady=(6, 0))
        else:
            self.forget_btn.pack_forget()
        return len(stale)

    def save_equips(self):
        try:
            with open(EQUIPS_PATH, "w", encoding="utf-8") as f:
                json.dump(self.equips, f, indent=1)
        except Exception:
            log(traceback.format_exc())

    def forget_equips(self):
        if self.build_path in self.equips:
            del self.equips[self.build_path]
            self.save_equips()
        self.reload_build()

    def show_build_info(self, info):
        txt = (f"Build: {os.path.basename(self.build_path)}\n"
               f"Main skill: {info.get('skill', '?')}\n"
               f"DPS {fmt_num(info.get('dps'))}   Life {fmt_num(info.get('life'))}   "
               f"ES {fmt_num(info.get('es'))}   EHP {fmt_num(info.get('ehp'))}")
        if self.equipped_note:
            txt += "\n" + self.equipped_note
        self.build_label.config(text=txt)
        self.refresh_gear()

    def refresh_gear(self):
        try:
            self.inv.set_gear(self.engine.gear())
        except Exception:
            log(traceback.format_exc())

    def build_changed_on_disk(self):
        try:
            return self.build_path and os.path.getmtime(self.build_path) != self.build_mtime
        except OSError:
            return False

    # --- checking items ---
    def pump(self):
        try:
            while True:
                ev = self.events.get_nowait()
                if isinstance(ev, tuple) and ev[0] == "hotkey":
                    self.finish_hotkey_change(ev[1])
                elif ev == "check":
                    if self.popup is not None:
                        self.close_popup()
                    self.check_from_game()
        except queue.Empty:
            pass
        self.root.after(30, self.pump)

    def read_clipboard(self):
        try:
            return self.root.clipboard_get()
        except tk.TclError:
            return ""

    def hotkey_keys(self):
        return [k.strip() for k in self.hotkey.replace("+", " ").split() if k.strip()]

    def send_copy(self, advanced=False):
        """Press Ctrl(+Alt)+C slowly, like a person would, so the game reliably notices it."""
        keys = ["ctrl", "alt", "c"] if advanced else ["ctrl", "c"]
        for k in keys:
            keyboard.press(k)
            time.sleep(0.04)
        for k in reversed(keys):
            keyboard.release(k)
            time.sleep(0.02)

    def wait_for_clipboard(self, seconds):
        t0 = time.time()
        while time.time() - t0 < seconds:
            self.root.update()
            text = self.read_clipboard()
            if text.strip():
                return text
            time.sleep(0.03)
        return ""

    def check_from_game(self):
        if not self.engine or not self.build_path:
            return
        # Wait until you've let go of every key in the hotkey, so the game sees a clean Ctrl+C.
        t0 = time.time()
        while time.time() - t0 < 1.5:
            try:
                if not any(keyboard.is_pressed(k) for k in self.hotkey_keys()):
                    break
            except Exception:
                break
            time.sleep(0.02)
        time.sleep(0.05)
        text = ""
        for attempt in range(3):
            self.root.clipboard_clear()
            self.root.update()
            self.send_copy(advanced=(attempt == 2))
            text = self.wait_for_clipboard(0.6)
            if text.strip():
                break
        if not text.strip():
            self.show_popup({"ok": False, "error": "Nothing was copied. Keep the mouse on the item until the popup "
                                                    "appears. If it keeps happening: hover the item, press Ctrl+C "
                                                    "yourself, then click 'Check clipboard item'."})
            log("copy failed after 3 attempts")
            return
        self.check_text(text)

    def check_clipboard(self):
        text = self.read_clipboard()
        if not text.strip():
            messagebox.showinfo("Gear Check", "Your clipboard is empty. Copy an item first (Ctrl+C on it in game, "
                                "or the Copy button on the trade site).")
            return
        self.check_text(text)

    def check_text(self, text):
        if self.build_changed_on_disk():
            self.load_build(self.build_path)
        try:
            result = self.engine.compare(text)
        except Exception as e:
            log(traceback.format_exc())
            result = {"ok": False, "error": f"Something went wrong: {e}"}
        self.checked_text = text
        self.tab_results = {"listed": result}
        self.show_popup(result)
        self.mark_inventory(result)

    def mark_inventory(self, r, tab="listed"):
        """Light up the slots the checked item would go in, coloured by verdict."""
        if not r.get("ok"):
            return
        marks = {o["slotName"]: VERDICT_COLOURS.get(o["verdict"].split(" (")[0], FG) for o in r["results"]}
        best = r["results"][0]
        how = "" if tab == "listed" else f" ({TAB_NAMES[tab].lower()})"
        summary = f"Last check: {r['item']}{how}: {best['verdict']} in {slot_name(best)}"
        self.inv.show_result(marks, best["slotName"], best.get("weaponSet"), summary)

    # --- popup ---
    def close_popup(self, *_):
        if self.popup is not None:
            try:
                self.popup.destroy()
            except tk.TclError:
                pass
            self.popup = None

    def show_popup(self, r):
        """The result popup. Gear gets tabs: As listed / Finished / Best case."""
        self.close_popup()
        game_window = foreground_window()
        p = tk.Toplevel(self.root)
        self.popup = p
        self.popup_game_window = game_window
        p.overrideredirect(True)
        p.attributes("-topmost", True)
        try:
            p.attributes("-alpha", 0.95)
        except tk.TclError:
            pass
        p.configure(bg=BG, highlightthickness=2, highlightbackground="#3a404b")
        f = tk.Frame(p, bg=BG, padx=14, pady=10)
        f.pack()

        self.tab_buttons = {}
        if r.get("ok"):
            tk.Label(f, text=r["item"], font=("Segoe UI", 10), bg=BG, fg=GREY).pack(anchor="w")
            if r["results"][0].get("kind") not in ("flask", "charm"):
                bar = tk.Frame(f, bg=BG)
                bar.pack(anchor="w", pady=(4, 2))
                for key, name in TAB_NAMES.items():
                    b = popup_button(bar, name, lambda k=key: self.select_tab(k), padx=10, pady=1)
                    b.pack(side="left", padx=(0, 4))
                    self.tab_buttons[key] = b
        self.popup_body = tk.Frame(f, bg=BG)
        self.popup_body.pack(anchor="w", fill="x")

        if r.get("ok"):
            row = tk.Frame(f, bg=BG)
            row.pack(anchor="w", pady=(8, 0))
            best = r["results"][0]
            self.last_slot = best["slotName"]
            # Always the item as listed: that's the one you actually picked up.
            popup_button(row, f"I equipped it ({slot_name(best)})", self.equipped_it).pack(side="left", padx=(0, 6))
            popup_button(row, "Close", self.close_popup).pack(side="left")
        tk.Label(f, text="Closes when you move the mouse away", font=("Segoe UI", 8), bg=BG,
                 fg="#5f6672").pack(anchor="w", pady=(6, 0))

        self.current_tab = "listed"
        self.render_tab(r, "listed")
        p.update_idletasks()
        x, y = p.winfo_pointerx() + 24, p.winfo_pointery() - 40
        self.popup_pos = (x, y)
        self.place_popup(p)
        make_no_activate(p)
        restore_foreground(game_window)
        p.after(50, lambda: restore_foreground(game_window))
        self.popup_opened = time.time()
        p.after(1000, lambda: self._auto_close(p))
        p.after(300, lambda: self._watch_mouse(p))

    def place_popup(self, p):
        """Keep the popup's top-left where it first opened, but on screen whatever its new size."""
        p.update_idletasks()
        x, y = self.popup_pos
        sw, sh = p.winfo_screenwidth(), p.winfo_screenheight()
        x = min(max(0, x), sw - p.winfo_reqwidth() - 8)
        y = min(max(0, y), sh - p.winfo_reqheight() - 8)
        p.geometry(f"+{x}+{y}")

    def _auto_close(self, p):
        """Close 20 s after the popup opened or a tab was last clicked."""
        if self.popup is not p:
            return
        if time.time() - self.popup_opened >= 20:
            self.close_popup()
        else:
            p.after(1000, lambda: self._auto_close(p))

    def select_tab(self, tab):
        p = self.popup
        if p is None:
            return
        self.popup_opened = time.time()
        if tab == self.current_tab:
            return
        self.current_tab = tab
        if tab in self.tab_results:
            self.show_tab(p, tab)
            return
        # Finished / Best case take about a second, so say so before working it out.
        self.render_tab(None, tab)
        self.place_popup(p)
        p.update()
        p.after(20, lambda: self.work_out_tab(p, tab))

    def work_out_tab(self, p, tab):
        if self.popup is not p:
            return
        try:
            tier = self.c.get("rune_tier", "best")
            if tab == "finished":
                r = self.engine.finish(self.checked_text, tier)
            else:
                r = self.engine.best_case(self.checked_text, tier)
        except Exception as e:
            log(traceback.format_exc())
            r = {"ok": False, "error": f"Something went wrong: {e}"}
        self.tab_results[tab] = r
        if self.popup is p and self.current_tab == tab:
            self.show_tab(p, tab)

    def show_tab(self, p, tab):
        r = self.tab_results[tab]
        self.render_tab(r, tab)
        self.place_popup(p)
        restore_foreground(self.popup_game_window)
        self.mark_inventory(r, tab)

    def set_rune_tier(self, tier):
        """You clicked the rune you have: remember it, and work Finished / Best case out again with it."""
        if self.popup is None or tier == self.c.get("rune_tier"):
            return
        self.c["rune_tier"] = tier
        self.save_cfg()
        for t in ("finished", "best"):
            self.tab_results.pop(t, None)
        tab, self.current_tab = self.current_tab, None
        self.select_tab(tab)

    def render_tab(self, r, tab):
        """Fill the popup body for one tab. r=None means it's still being worked out."""
        look = TAB_LOOK[tab]
        for key, b in self.tab_buttons.items():
            on = key == tab
            b.configure(bg=TAB_LOOK[key]["tab"] if on else BG2, fg="#ffffff" if on else TAB_LOOK[key]["text"],
                        font=("Segoe UI", 9, "bold" if on else "normal"))
        if self.popup is not None and self.tab_buttons:
            self.popup.configure(highlightbackground=look["tab"])
        body = self.popup_body
        for w in body.winfo_children():
            w.destroy()

        def label(text, size=10, colour=FG, bold=False, pady=0, parent=None, bg=BG):
            tk.Label(parent or body, text=text, font=("Segoe UI", size, "bold" if bold else "normal"), bg=bg,
                     fg=colour, justify="left", wraplength=380).pack(anchor="w", pady=pady)

        if tab != "listed":
            self.render_banner(body, r, tab, label)
        if r is None:
            label("Working it out…", 11, GREY, pady=(10, 10))
            return
        if not r.get("ok"):
            if tab == "listed":
                label(r.get("item") or "Gear Check", 11, FG, True)
            label(r.get("error", "Couldn't check that item."), 10, YELLOW, pady=(4, 0))
            return

        best = r["results"][0]
        v = best["verdict"]
        label(v, 22, VERDICT_COLOURS.get(v.split(" (")[0], FG), True)
        label(f"in {slot_name(best)}  (replacing {best['replacing']})", 9, GREY, pady=(0, 6))
        if best.get("kind") not in ("flask", "charm"):
            label("Your damage:", 10, GREY)
            for o in [best] + best.get("otherSets", []):
                label("   " + damage_line(o), 11, pct_colour(o["dpsPct"], 1))
            label(f"Your toughness: {tough_text(best)}   (effective hit pool)", 11, pct_colour(best["ehpPct"], 3))
            if tab != "listed":
                for earlier in ("listed", "finished") if tab == "best" else ("listed",):
                    o = same_slot(self.tab_results.get(earlier), best["slotName"])
                    if o:
                        label(f"{TAB_NAMES[earlier]} it was: damage {pct_or_none(o['dpsPct'])}, "
                              f"toughness {tough_text(o)}", 9, GREY)
        extras = []
        if abs(best["lifeDiff"]) >= 1:
            extras.append(f"Life {best['lifeDiff']:+.0f}")
        if abs(best["esDiff"]) >= 1:
            extras.append(f"Energy Shield {best['esDiff']:+.0f}")
        if abs(best.get("moveDiff", 0)) >= 0.1:
            extras.append(f"Movement speed {best['moveDiff']:+.0f}%")
        if abs(best.get("rarityDiff", 0)) >= 1:
            extras.append(f"Item rarity {best['rarityDiff']:+.0f}%")
        if extras:
            label("   ".join(extras), 10, FG)
        for prob in best["problems"]:
            label("⚠ " + prob, 10, YELLOW)
        if best.get("note"):
            label("ⓘ " + best["note"], 9, GREY)
        if tab == "finished":
            label("Compared with your gear as it is now (which may not be finished either).", 8, GREY, pady=(2, 0))
        elif tab == "best":
            self.render_best_notes(r, label)

        details = best["changes"][:8 if tab == "listed" else 5]
        if details:
            tk.Frame(body, bg="#3a404b", height=1).pack(fill="x", pady=6)
            for c in details:
                if c.get("neutral"):
                    label("• " + c["text"], 9, GREY)
                else:
                    label(("▲ " if c.get("good") else "▼ ") + c["text"], 9, GREEN if c.get("good") else RED)
        if len(r["results"]) > 1:
            tk.Frame(body, bg="#3a404b", height=1).pack(fill="x", pady=6)
            for o in r["results"][1:3]:
                dmg = "" if o.get("kind") in ("flask", "charm") else f", damage {signed_pct(o['dpsPct'])}"
                label(f"In {slot_name(o)} instead (replacing {o['replacing']}): {o['verdict']}{dmg}", 9, GREY)

    def render_banner(self, body, r, tab, label):
        """Coloured box at the top of Finished / Best case: what this view assumes, readable at a glance."""
        look = TAB_LOOK[tab]
        box = tk.Frame(body, bg=look["banner"], padx=8, pady=5)
        box.pack(fill="x", pady=(2, 6))

        def line(text, size=9, bold=False, colour=look["text"]):
            label(text, size, colour, bold, parent=box, bg=look["banner"])

        def rune_row():
            """One chip per rune tier with what it gives; click the one you have."""
            tiers = r.get("runeTiers") or []
            if len(tiers) < 2:
                return
            dmg = any(abs(t["dpsPct"]) >= 0.05 for t in tiers)
            line("Which rune do you have? Click it (" + ("damage" if dmg else "toughness") + " with each):",
                 colour=look["text"])
            row = tk.Frame(box, bg=look["banner"])
            row.pack(anchor="w", pady=(2, 0))
            for t in tiers:
                name = RUNE_TIER_NAMES.get(t["tier"]) or ("Soul core" if "Soul Core" in t["name"] else "Special")
                chip = popup_button(row, f"{name} {pct_or_none(t['dpsPct'] if dmg else t['ehpPct'])}",
                                    lambda k=t["tier"]: self.set_rune_tier(k), padx=6, pady=1)
                if t["chosen"]:
                    chip.configure(bg=look["tab"], fg="#ffffff", font=("Segoe UI", 9, "bold"))
                chip.pack(side="left", padx=(0, 4))

        if tab == "finished":
            line("FINISHED: the item after cheap, certain upgrades", 10, True)
            if r is None or not r.get("ok"):
                return
            if r.get("nothingToDo"):
                line(r["nothingToDo"], colour=FG)
            for c in r.get("changes", []):
                line("+ " + c, colour=FG)
            rune_row()
        else:
            line("BEST CASE: Finished, plus the best mods it could still roll", 10, True)
            if r is None or not r.get("ok"):
                return
            if r.get("added"):
                for a in r["added"]:
                    line(f"+ {a['text']}   (new {a['type'].lower()})", 10, colour=FG)
            else:
                line("Same as Finished. " + (r.get("nothingToDo") or ""), colour=FG)
            rune = next((c for c in r.get("changes", []) if " socket" in c and ":" in c), None)
            if rune:
                line("Rune: " + rune.split(" in ")[0] + "  (pick yours on the Finished tab)", colour=GREY)

    @staticmethod
    def render_best_notes(r, label):
        """How many possible mods would help, and that Best case is a ceiling, not a promise."""
        open_ = r.get("open")
        if not open_:
            return
        sides = [f"{n} {side.lower()}{'' if n == 1 else 'es'}" for side, n in
                 (("Prefix", open_["Prefix"]), ("Suffix", open_["Suffix"]))]
        how = " (worked out from the mod text)" if r.get("estimated") else ""
        label(f"Open mod slots: {sides[0]}, {sides[1]}{how}", 9, GREY, pady=(4, 0))
        for side in ("Prefix", "Suffix"):
            if open_[side] > 0 and r["possible"][side] > 0:
                label(f"{r['useful'][side]} of {r['possible'][side]} {side.lower()}es it can still roll "
                      f"would help you", 9, GREY)
        label("The ceiling: every new mod at its best roll. Real Exalts are random, and high tiers are rare.",
              8, GREY, pady=(2, 0))

    def _watch_mouse(self, p):
        """Close the popup once the mouse moves well away from it (it never takes focus from the game)."""
        if self.popup is not p:
            return
        try:
            mx, my = p.winfo_pointerx(), p.winfo_pointery()
            x, y, w, h = p.winfo_rootx(), p.winfo_rooty(), p.winfo_width(), p.winfo_height()
        except tk.TclError:
            return
        dx = max(x - mx, 0, mx - (x + w))
        dy = max(y - my, 0, my - (y + h))
        if (dx * dx + dy * dy) ** 0.5 > 260 and time.time() - self.popup_opened > 0.8:
            self.close_popup()
            return
        p.after(120, lambda: self._watch_mouse(p))

    def equipped_it(self, slot=None):
        """You put the last checked item on: in `slot`, or the popup's best slot."""
        slot = slot or self.last_slot
        self.close_popup()
        if not slot:
            return
        try:
            res = self.engine.equip_last(slot)
            if res.get("ok"):
                if res.get("text"):
                    self.equips.setdefault(self.build_path, {})[slot] = {"text": res["text"], "time": time.time()}
                    self.save_equips()
                saved = self.equips.get(self.build_path, {})
                self.build_info.update(self.engine.summary())
                self.equipped_note = ("Also wearing (marked in Gear Check): " +
                                      ", ".join(f"{s}" for s in saved)) if saved else None
                self.forget_btn.pack(anchor="w", pady=(6, 0))
                self.last_slot = None
                self.inv.clear_marks()
                self.show_build_info(self.build_info)
                self.set_status(f"Got it: {res['item']} is now in your {res['slot']}.", GREEN)
            else:
                self.set_status("Check the item again first, then say where you equipped it.", YELLOW)
        except Exception as e:
            log(traceback.format_exc())
            self.set_status(f"Couldn't update the build: {e}", RED)

    def run(self):
        self.root.mainloop()


def foreground_window():
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return None


def restore_foreground(hwnd):
    """Give keyboard focus back to the game after the popup appears."""
    if not hwnd or sys.platform != "win32":
        return
    try:
        import ctypes
        if ctypes.windll.user32.GetForegroundWindow() != hwnd:
            ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def popup_button(parent, text, command, padx=8, pady=2):
    """A clickable label for the popup. Not a tk.Button: on Windows those are native controls, and when two
    popups are created before the first is drawn (F7 pressed twice quickly) the new popup's buttons can fire
    by themselves, which once meant a phantom "I equipped it". A label only reacts to a real mouse click."""
    b = tk.Label(parent, text=text, bg=BG2, fg=FG, padx=padx, pady=pady, cursor="hand2", font=("Segoe UI", 9))
    b.bind("<Button-1>", lambda e: command())
    return b


def make_no_activate(win):
    """Stop the popup from stealing keyboard focus from the game (Windows)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        GWL_EXSTYLE, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW = -20, 0x08000000, 0x00000080
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception:
        pass


SET_NUMERALS = {1: "I", 2: "II", 3: "III"}
TAB_NAMES = {"listed": "As listed", "finished": "Finished", "best": "Best case"}
RUNE_TIER_NAMES = {"lesser": "Lesser", "normal": "Normal", "greater": "Greater", "perfect": "Perfect"}
# Each tab's own colour (selected tab, popup border, banner), so you can tell the views apart at a glance.
TAB_LOOK = {
    "listed": {"tab": "#4a515e", "text": GREY, "banner": BG2},
    "finished": {"tab": "#2f6fb0", "text": "#8cc4ff", "banner": "#14283d"},
    "best": {"tab": "#a8801c", "text": "#ffd27a", "banner": "#352a10"},
}


def slot_name(result):
    """Plain-language slot name, e.g. 'main hand (weapon set II)' or 'Ring 1'."""
    ws = result.get("weaponSet")
    if not ws:
        return result["slot"]
    hand = "off hand" if result["slotName"].startswith("Weapon 2") else "main hand"
    return f"{hand} (weapon set {SET_NUMERALS.get(ws, ws)})"


def marked_text(entry):
    """Item text of a saved 'I equipped it' mark (older saves stored just the text)."""
    return entry["text"] if isinstance(entry, dict) else entry


def marked_time(entry):
    """When the mark was made; 0 for older saves that didn't record it."""
    return entry.get("time", 0) if isinstance(entry, dict) else 0


def damage_line(r):
    """'Dagger Stab (set II): +9.0%  (301 → 328 DPS)', or 'no change' if it doesn't move."""
    who = r.get("skill") or "Main skill"
    ws = r.get("weaponSet") or r.get("skillSet")
    if ws:
        who += f" (set {SET_NUMERALS.get(ws, ws)})"
    if abs(r["dpsPct"]) < 0.05:
        return f"{who}: no change  ({fmt_num(r['dpsBefore'])} DPS)"
    return f"{who}: {signed_pct(r['dpsPct'])}  ({fmt_num(r['dpsBefore'])} → {fmt_num(r['dps'])} DPS)"


def tough_text(r):
    return "no change" if abs(r["ehpPct"]) < 0.05 else signed_pct(r["ehpPct"])


def pct_or_none(v):
    return "no change" if abs(v) < 0.05 else signed_pct(v)


def same_slot(result, slot):
    """The result for `slot` from another tab's check, if that tab has been worked out."""
    if not result or not result.get("ok"):
        return None
    return next((o for o in result["results"] if o["slotName"] == slot), None)


def hotkey_problem(combo):
    """Why a hotkey from keyboard.read_hotkey() can't be used, "cancel" for Esc, or None if it's fine."""
    parts = [p.strip() for p in combo.split("+") if p.strip()]
    if not parts:
        return "No key was pressed."
    if "esc" in parts:
        return "cancel"
    mods = [p for p in parts if p in MODIFIER_KEYS]
    keys = [p for p in parts if p not in MODIFIER_KEYS]
    if not keys:
        return "Ctrl, Shift or Alt on its own can't be the hotkey. Hold it and press another key too."
    if any("windows" in m for m in mods) or (any("alt" in m for m in mods) and ({"tab", "f4"} & set(keys))):
        return f"{combo.upper()} is used by Windows, so it can't be the hotkey."
    if any("ctrl" in m for m in mods) and "c" in keys:
        return "Gear Check presses Ctrl+C itself, so that can't be the hotkey."
    if not mods and len(keys) == 1 and (len(keys[0]) == 1 or keys[0] in TYPING_KEYS):
        return (f"{keys[0].upper()} on its own would go off while you type in chat. "
                "Use an F-key, or hold Ctrl, Shift or Alt with it.")
    return None


def fmt_num(v):
    if v is None:
        return "-"
    v = float(v)
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:,.1f}" if v % 1 else f"{v:,.0f}"


def signed_pct(v):
    return f"{v:+.1f}%"


def pct_colour(v, threshold):
    if v >= threshold:
        return GREEN
    if v <= -threshold:
        return RED
    return FG


def main():
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    try:
        GearCheckApp().run()
    except Exception:
        log(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
