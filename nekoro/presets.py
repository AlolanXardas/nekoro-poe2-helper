"""Saved presets: market searches and stash regexes, kept in presets.json next to config.json (not in the cache,
so deleting the cache keeps them)."""
import json
import logging
import os

log = logging.getLogger("nekoro")


class Presets:
    """{"mods": [{"name", "query" (trade site query, see market.py), "watch": bool}],
    "regex": [{"name", "text", "chosen": {label: min}, "all": bool}]}, each list sorted by name."""

    KINDS = ("mods", "regex")

    def __init__(self, path):
        self.path = path
        self.data = {kind: [] for kind in self.KINDS}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    saved = json.load(f)
                for kind in self.KINDS:
                    items = saved.get(kind) if isinstance(saved, dict) else None
                    if isinstance(items, list):
                        self.data[kind] = [p for p in items if isinstance(p, dict) and p.get("name")]
            except (OSError, ValueError):
                log.exception("Could not read presets.json")

    def names(self, kind):
        return [p["name"] for p in self.data[kind]]

    def get(self, kind, name):
        return next((dict(p) for p in self.data[kind] if p["name"] == name), None)

    def put(self, kind, preset):
        """Adds the preset, or replaces the one with the same name."""
        items = [p for p in self.data[kind] if p["name"] != preset["name"]]
        items.append(dict(preset))
        items.sort(key=lambda p: p["name"].lower())
        self.data[kind] = items
        self._save()

    def remove(self, kind, name):
        self.data[kind] = [p for p in self.data[kind] if p["name"] != name]
        self._save()

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2)
        except OSError:
            log.exception("Saving presets.json failed")
