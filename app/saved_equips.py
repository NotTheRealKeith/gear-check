"""equipped.json: items you told Gear Check you put on, so they stay on after a restart.

When you click "I equipped it", the item goes into the loaded build in memory (PoB2's file on disk is
never changed) and is saved here as a "mark". Next time the build loads, the marks are put back on.

Layout: {build file path: {slot name: {"text": item text, "time": when you marked it}}}.
Older saves stored just the item text, with no time.

A mark older than the build file is dropped: once you save the build in PoB2 again, PoB2 already has
your real gear, and an old mark would only overwrite it (e.g. a trap weapon marked in weapon set I
after you moved to daggers).

Used by: main_window.py.
"""
import json
import traceback

from app.settings import EQUIPS_PATH, log


def marked_text(entry):
    """Item text of a saved mark (older saves stored just the text)."""
    return entry["text"] if isinstance(entry, dict) else entry


def marked_time(entry):
    """When the mark was made; 0 for older saves that didn't record it."""
    return entry.get("time", 0) if isinstance(entry, dict) else 0


class SavedEquips:
    def __init__(self, path=EQUIPS_PATH):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except Exception:
            self.data = {}

    def for_build(self, build_path):
        """{slot: mark} for one build (empty if none). Changing it changes the saved data."""
        return self.data.get(build_path, {})

    def mark(self, build_path, slot, item_text, when):
        """Remember that you put this item in `slot`, and save."""
        self.data.setdefault(build_path, {})[slot] = {"text": item_text, "time": when}
        self.save()

    def forget(self, build_path):
        """Drop every mark for this build, and save."""
        if build_path in self.data:
            del self.data[build_path]
            self.save()

    def drop_older_than(self, build_path, build_time):
        """Drop this build's marks made before `build_time` (the build file's save time). Returns their slots."""
        saved = self.data.get(build_path, {})
        stale = [slot for slot, entry in saved.items() if marked_time(entry) < build_time]
        for slot in stale:
            del saved[slot]
        if stale:
            log(f"dropped marks older than the build file: {stale}")
            if not saved:
                self.data.pop(build_path, None)
            self.save()
        return stale

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1)
        except Exception:
            log(traceback.format_exc())
