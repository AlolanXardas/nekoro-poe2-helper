"""Builds assets/mod_tiers.json: how many tiers every prefix and suffix has on each item class, from the RePoE fork's
export of the game data. Run after a game patch that changes mods: python tools/update_mod_tiers.py
Shape: {"Gloves": {"prefix Hale": 9, ...}}, item classes as in the copied item text."""
import json
import os
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = "https://repoe-fork.github.io/poe2/"
SKIPPED = ("Hidden Items", "Contracts", "Blueprints", "Heist", "Memories", "Misc Map Items")  # not in PoE2


def load(name):
    with urllib.request.urlopen(SOURCE + name, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def build(mods, by_base):
    table = {}
    for item_class, tag_sets in by_base.items():
        if not item_class or item_class.startswith(SKIPPED):
            continue
        names = {}
        for tags, entry in tag_sets.items():
            if "not_for_sale" in tags:
                continue
            for affix in ("prefix", "suffix"):
                for tiers in entry["mods"].get(affix, {}).values():
                    for mod_id in tiers:
                        if mod_id in mods:
                            key = f"{affix} {mods[mod_id]['name']}"
                            names[key] = max(names.get(key, 0), len(tiers))
        if names:
            table[item_class] = dict(sorted(names.items()))
    return table


if __name__ == "__main__":
    result = build(load("mods.min.json"), load("mods_by_base.min.json"))
    path = os.path.join(ROOT, "assets", "mod_tiers.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    print(len(result), "item classes,", sum(map(len, result.values())), "mods,", os.path.getsize(path), "bytes")
