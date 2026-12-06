"""Watched market searches: saved searches the user ticked "Watch" on are searched again now and then, and a note
pops up when listings appear that were not there before. Kept rare on purpose (a few searches, every few minutes,
only while the trade limit has room), so it never takes room from the user's own price checks.

The first check of a search only notes what is listed (no note for listings that were there already); a changed
search starts over. Seen listing ids are kept in cache/watch_seen.json, so a restart does not report them again."""
import json
import logging
import time

log = logging.getLogger("nekoro")

WATCH_MAX = 3  # watched searches at most
DEFAULT_MINUTES = 10  # each watched search is checked this often (config watch_minutes, at least MIN_MINUTES)
MIN_MINUTES = 5
KEEP_IDS = 3000  # seen listing ids kept per search


class Watcher:
    def __init__(self, path):
        self.path = path
        self.seen = {}  # name -> {"key": the search, "ids": [listing ids], "checked": time}
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                self.seen = {k: v for k, v in saved.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass

    def due(self, names, now, interval_s):
        """The watched search to check next: one never checked first, else the one checked longest ago, if that
        was at least interval_s ago; None when none is due."""
        best, best_time = None, None
        for name in names:
            checked = self.seen.get(name, {}).get("checked", 0)
            if now - checked >= interval_s and (best is None or checked < best_time):
                best, best_time = name, checked
        return best

    def checked(self, name, now=None):
        """Marks a check (also a failed one, so a failing search is not tried again at once)."""
        self.seen.setdefault(name, {})["checked"] = now or time.time()
        self._save()

    def update(self, name, key, ids, now=None):
        """Listing ids found now -> the ones not seen before (cheapest first). The first check of a search, or of
        a changed one, only notes them and returns []."""
        entry = self.seen.get(name) or {}
        first = entry.get("key") != key
        old = set() if first else set(entry.get("ids", []))
        new = [] if first else [i for i in ids if i not in old]
        kept = ([] if first else entry.get("ids", [])) + [i for i in ids if i not in old]
        self.seen[name] = {"key": key, "ids": kept[-KEEP_IDS:], "checked": now or time.time()}
        self._save()
        if first:
            log.info("Watch '%s': first check, %d listings noted", name, len(ids))
        return new

    def forget(self, name):
        if self.seen.pop(name, None) is not None:
            self._save()

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.seen, f)
        except OSError:
            log.exception("Saving watch_seen.json failed")
