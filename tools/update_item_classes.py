"""Builds assets/item_classes.json: every base type the game knows, by its item class, and the groups the loot filter's
categories use (essences, runes, lineage gems...). From the RePoE fork's export of the game data, kept to the names in
NeverSink's filter and on the trade site (a name the game does not know would keep it from loading a filter).
Run after a game patch or a new NeverSink filter: python tools/update_item_classes.py, then tests/test_lootfilter.py.
Shape: {"classes": {class: [base types]}, "groups": {group: [base types]}}."""
import json
import os
import re
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro import data as trade, lootfilter  # noqa: E402

SOURCE = "https://repoe-fork.github.io/poe2/"
SKIPPED = {"", "Quest Items", "Instance Local Items", "Hidden Items", "Microtransactions"}
BONES = {"Collarbone", "Jawbone", "Rib", "Cranium", "Vertebrae"}  # Abyss
SANCTUM_KEYS = {"Bronze Key", "Silver Key", "Gold Key"}


def load(name):
    with urllib.request.urlopen(SOURCE + name, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def neversink_types(*types):
    """Base types NeverSink names in its blocks of these $types (all strictness versions)."""
    names = set()
    for source, _, _ in lootfilter.VERSIONS:
        for head, body in re.findall(r"^(?:Show|Hide)\b([^\n]*)\n((?:[ \t]+[^\n]*\n)*)", lootfilter._read(source + ".filter"),
                                     re.M):
            if any(re.search(rf"\$type->{re.escape(t)}\b", head) for t in types):
                for line in re.findall(r"^[ \t]+BaseType ==([^\n]*)", body, re.M):
                    names.update(re.findall(r'"([^"]+)"', line))
    return names


def currency_group(name, materials):
    words = name.split()
    if name == "Gold":
        return "gold"
    if name in materials or "Verisium" in name:
        return "materials"
    if "Essence of" in name:
        return "essences"
    if name.endswith("Catalyst"):
        return "catalysts"
    if "Liquid " in name:
        return "emotions"
    if words[-1] in BONES:
        return "abyss"
    if name.endswith("Splinter"):
        return "fragments"
    if name.endswith("Artifact") or name == "Exotic Coinage":
        return "expedition"
    if name in SANCTUM_KEYS:
        return "trials"
    return "orbs"


def main():
    items, item_classes = load("base_items.min.json"), load("item_classes.min.json")
    bases, filter_classes = lootfilter.known_names()
    with tempfile.TemporaryDirectory() as folder:
        known = bases | trade.current_bases(folder)
    found = {}  # name: {class}
    for entry in items.values():
        if entry.get("release_state") == "unreleased" or entry["name"] not in known or entry["name"].startswith("["):
            continue
        found.setdefault(entry["name"], set()).add(item_classes.get(entry["item_class"], {}).get("name", ""))
    classes = {}
    for name, names in found.items():
        names -= SKIPPED
        if not names:
            continue
        # one class each: the filter's own if it uses one of them
        chosen = min(names, key=lambda c: (c not in filter_classes, c))
        classes.setdefault(chosen, []).append(name)
    classes = {c: sorted(n) for c, n in sorted(classes.items())}

    materials = neversink_types("xenotiering", "verisium")
    lineage = neversink_types("gems->lineage")
    groups = {}
    for name in classes.get("Stackable Currency", []):
        groups.setdefault(currency_group(name, materials), []).append(name)
    for name in classes.get("Augment", []):
        group = "runes" if "Rune" in name.split() else "soul_cores" if "Soul Core" in name else "socketables"
        groups.setdefault(group, []).append(name)
    for gem_class, group in (("Skill Gems", "skill_gems"), ("Support Gems", "support_gems")):
        groups[group] = [n for n in classes.get(gem_class, []) if n not in lineage]
    groups["lineage_gems"] = sorted(lineage & set(classes.get("Skill Gems", []) + classes.get("Support Gems", [])))
    groups["tablets"] = classes.get("Tablet", [])
    groups["fragments"] += classes.get("Map Fragments", []) + classes.get("Breachstones", [])
    groups["expedition"] += classes.get("Expedition Logbook", [])
    groups["trials"] += classes.get("Trial Coins", []) + classes.get("Relics", []) + classes.get("Misc Map Items", [])
    groups = {g: sorted(set(n)) for g, n in sorted(groups.items())}
    path = os.path.join(ROOT, "assets", "item_classes.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"classes": classes, "groups": groups}, f, ensure_ascii=False, indent=0, sort_keys=True)
        f.write("\n")
    print({c: len(n) for c, n in classes.items()})
    print({g: len(n) for g, n in groups.items()})
    print("not in any class:", sorted(known - {n for names in classes.values() for n in names})[:60])


if __name__ == "__main__":
    main()
