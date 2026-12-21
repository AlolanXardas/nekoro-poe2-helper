"""Offline checks of the loot filter maker. Run: python -I tests/test_lootfilter.py"""
import os, re, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from collections import Counter
from nekoro import lootfilter as lf

ACTION = re.compile(r"Set(Text|Border|Background)Color|SetFontSize|Play|MinimapIcon|DisableDropSound|Custom")
conditions = lambda body: [l.strip() for l in body.splitlines() if l.split() and not ACTION.match(l.strip())]
blocks_of = lambda text: [m.groups() for m in lf.BLOCK.finditer(text)]
dark_or = lambda body: lf._solid(lf._get(body, "SetBackgroundColor")) or lf.DARK
KEYS = [key for key, _, _ in lf.GROUPS]
FULL = {"text": "#102030", "back": "#2060ff", "border": "#ff8800", "size": 33}
found = Counter()


def split(blocks):
    """Blocks for normal and magic equipment as one block for each, the way build() writes them once they have a look."""
    out = []
    for kind, head, body in blocks:
        both = lf.group_of(kind, head, body) == "normal" and lf.rarities(body) == ["Normal", "Magic"]
        out += [(kind, head, lf.with_rarity(body, r)) for r in ("Normal", "Magic")] if both else [(kind, head, body)]
    return out


for name, *_ in lf.VERSIONS:
    source = lf._read(name + ".filter")
    blocks = blocks_of(source)
    groups = [lf.group_of(*b) for b in blocks]
    found.update(groups)
    assert len(blocks) == len(re.findall(r"^(?:Show|Hide)\b", source, re.M)) > 250, name
    used = sum(len([l for l in b.splitlines() if l.strip()]) for _, _, b in blocks)
    assert used == len(re.findall(r"^[ \t]+[^\s#]", source, re.M)), name  # no rule line is outside a block
    assert lf.build(source) == source, name  # nothing chosen: NeverSink's filter as it is

    whole, blocks = blocks, split(blocks)
    groups = [lf.group_of(*b) for b in blocks]
    out = blocks_of(lf.build(source, {key: FULL for key in KEYS}, True))
    assert len(out) == len(blocks) and {k for k, _, _ in out} == {"Show"}
    for (kind, head, body), (_, new_head, new), group in zip(blocks, out, groups):
        assert head == new_head and conditions(body) == conditions(new), head  # what it matches never changes
        for action in (*lf.PARTS.values(), "SetFontSize"):
            assert len(re.findall(rf"^\s+{action}\b", new, re.M)) <= 1, (head, action)
        if group is None:
            assert body == new, head
        else:
            assert lf._get(new, "SetTextColor") == (16, 32, 48, 255) and lf._get(new, "SetFontSize") == (33,), head
            assert lf._get(new, "SetBackgroundColor") == (32, 96, 255, 255), head
            assert lf._get(new, "SetBorderColor") == (255, 136, 0, 255), head
        if group == "small":
            assert not re.search("PlayEffect|MinimapIcon|PlayAlert", new), head

    for (kind, head, body), (_, _, new) in zip(whole, blocks_of(lf.build(source, None, True))):
        group = lf.group_of(kind, head, body)
        assert (body != new) == (group == "small"), head  # shown instead of hidden: readable, also where it was black
        if group == "small":
            text = lf._get(new, "SetTextColor")
            assert lf._get(new, "SetFontSize") == (lf.SMALL_SIZE,) and dark_or(new) == (20, 20, 0), head
            assert not text or lf.contrast(text[:3], lf.DARK) >= 4.4, (head, text)

    for key in KEYS:  # a look changes its own group only; text stays readable on a new background
        for back in ("#ffd851", "#101060", "none"):
            out = blocks_of(lf.build(source, {key: {"back": back}}))
            before = blocks if key in ("normal", "magic") else whole
            assert len(out) == len(before)
            for b, (kind, _, new) in zip(before, out):
                group = lf.group_of(*b)
                assert (b[2] == new) or group == key, (name, key, b[1])
                text = lf._get(new, "SetTextColor")
                if group == key and text and kind == "Show":
                    assert lf.contrast(text[:3], lf.DARK if back == "none" else lf.rgb(back)) >= 4.4, (b[1], back, text)

print(found)
assert not set(KEYS) - set(found), set(KEYS) - set(found)  # every group has items
assert len({label for _, label, _ in lf.GROUPS}) == len(lf.GROUPS)
assert lf.preview("currency", {}) == ("#000000", "#f5695a", "#000000", 42)
assert lf.preview("currency", {"back": "#000080"}) == ("#ffffff", "#000080", "#ffffff", 42)
assert lf.preview("gold", {"back": "none", "border": "none", "size": 20}) == ("#ffffff", None, None, 20)
assert lf.clean_looks({"gold": {"text": "none", "back": "none", "border": "red", "size": 99}, "x": {}, "gems": 1}) == {
    "gold": {"back": "none"}}
assert lf.clean_looks(None) == {} == lf.clean_looks({"gold": {"size": True}})

# sounds: the volume of all of them, a group's own sound, its own volume, none, an own file with the built-in as a reserve
source = lf._read("1-regular.filter")
quiet = lf.build(source, volume=20)
assert set(re.findall(r"^\s+PlayAlertSound \d+ (\d+)", quiet, re.M)) <= {"60", "20"} and len(blocks_of(quiet)) == len(blocks_of(source))
assert re.sub(r"(PlayAlertSound \d+) \d+", r"\1", quiet) == re.sub(r"(PlayAlertSound \d+) \d+", r"\1", source)
looks = {"gold": {"sound": 12, "volume": 50}, "uniques": {"sound": "none"}, "gems": {"volume": 100}, "small": {"sound": 3},
         "waystones": {"sound": "C:/x/Zażółć drop!.MP3"}}
sounds = {key: set() for key in KEYS}
for old, new in zip(blocks_of(source), blocks_of(lf.build(source, looks, True, 20)), strict=True):
    sounds.setdefault(lf.group_of(*old), set()).update(re.findall(r"\w+Sound\w* .*\d", new[2]) or [""])
    assert len(lf.SOUND.findall(new[2])) <= 2 and conditions(old[2]) == conditions(new[2])
assert sounds["gold"] == {"PlayAlertSound 12 150"} and sounds["uniques"] == {""}, sounds
assert sounds["small"] == {"PlayAlertSound 3 60"} and "PlayAlertSound 3 300" in sounds["gems"], sounds
assert 'CustomAlertSoundOptional "Nekoro Za_ drop_.mp3" 60' in " ".join(sounds["waystones"])

# hidden rarities: what the game would do with plain items (a condition the test does not know counts as not met)
KNOWN = {"Rarity", "Class", "BaseType", "AreaLevel", "Quality", "Sockets"}
SIGNS = {">=": int.__ge__, "<=": int.__le__, ">": int.__gt__, "<": int.__lt__, "==": int.__eq__}


def rules(text):
    """The blocks as [(Show or Hide, head, is it small, [(condition, value or (sign, number) or (exact, names))])]."""
    out = []
    for kind, head, body in blocks_of(text):
        lines = [l.partition(" ")[::2] for l in conditions(body) if not l.startswith("#")]
        if lf.is_decorator(body) or not {name for name, _ in lines} <= KNOWN:
            continue
        parsed = []
        for name, rest in lines:
            if name == "Rarity":
                assert re.fullmatch(r"(Normal|Magic|Rare|Unique| )+", rest), rest
                parsed.append((name, rest.split()))
            elif name in ("Class", "BaseType"):
                parsed.append((name, (rest.startswith("=="), set(re.findall(r'"([^"]+)"', rest)))))
            else:
                sign, number = rest.split() if " " in rest else ("==", rest)
                parsed.append((name, (SIGNS[sign], int(number))))
        out.append((kind, head, lf._get(body, "SetFontSize") == (lf.SMALL_SIZE,), parsed))
    return out


def drop(blocks, rarity, item_class, base, area, quality=0, sockets=0):
    """(Show or Hide, head, is it small) of the first block that fits."""
    item = {"Rarity": rarity, "Class": item_class, "BaseType": base, "AreaLevel": area, "Quality": quality,
            "Sockets": sockets}
    for kind, head, is_small, lines in blocks:
        for name, wanted in lines:
            value = item[name]
            if name == "Rarity":
                fits = value in wanted
            elif name in ("Class", "BaseType"):
                fits = value in wanted[1] if wanted[0] else any(n in value for n in wanted[1])
            else:
                fits = wanted[0](value, wanted[1])
            if not fits:
                break
        else:
            return kind, head, is_small
    return None

ITEMS = [("Boots", "Rawhide Boots"), ("Rings", "Sapphire Ring"), ("Bows", "Crude Bow"), ("Body Armours", "Rusted Cuirass"),
         ("Wands", "Withered Wand"), ("Belts", "Rawhide Belt")]
OTHER = [("Charms", "Ruby Charm"), ("Life Flasks", "Lesser Life Flask"), ("Waystones", "Waystone (Tier 15)"),
         ("Jewels", "Ruby")]
seen = Counter()
EQUIPMENT = ("weapons", "armour", "jewellery")
hiding = lambda words, keep=(): lf.regions({key: {"state": "hide", "rarity": words, "keep": list(keep)}
                                            for key in EQUIPMENT})
KEPT = {"Boots", "Bows", "Body Armours", "Wands"}  # classes whose Hide can keep quality and sockets (not jewellery)
for name, *_ in lf.VERSIONS:
    source = lf._read(name + ".filter")
    assert lf.build(source, volume=100, rules=()) == source
    heads = {head: lf.group_of(kind, head, body) for kind, head, body in blocks_of(source)}
    for small in (False, True):
        plain = rules(lf.build(source, None, small))
        colored = rules(lf.build(source, {"normal": FULL, "magic": {"size": 20}}, small))
        for words in (["Normal"], ["Magic"], ["Normal", "Magic", "Rare"]):
            hidden = hiding(words)
            out = rules(lf.build(source, None, small, rules=hidden))
            kept = rules(lf.build(source, None, small, rules=hiding(words, lf.KEEPS)))
            for area in (1, 20, 60, 66, 80):
                for rarity in ("Normal", "Magic", "Rare", "Unique"):
                    for item in ITEMS + OTHER:
                        was, now = drop(plain, rarity, *item, area), drop(out, rarity, *item, area)
                        assert drop(colored, rarity, *item, area)[:2] == was[:2]
                        assert drop(kept, rarity, *item, area) == now
                        for more in ((5, 0), (15, 0), (0, 1), (15, 1)):  # quality, sockets
                            was_more = drop(plain, rarity, *item, area, *more)
                            got = drop(kept, rarity, *item, area, *more)
                            if item[0] in KEPT and rarity in words:  # shown: as NeverSink does, or where it hides
                                hidden_by_neversink = heads.get(was_more[1]) == "small"
                                assert got == (("Show", " # Nekoro show", False) if hidden_by_neversink else was_more), (
                                    name, small, words, rarity, item, area, more, was_more, got)
                                seen[name, not hidden_by_neversink] += 1
                            else:
                                assert got == drop(out, rarity, *item, area, *more), (name, item, rarity, more)
                        if item in ITEMS and rarity in words:
                            special = heads[was[1]] in ("special", "top")
                            gone = now[0] == "Show" and now[2] if small else now[0] == "Hide"  # like other hidden items
                            assert gone or special and now == was, (name, small, words, rarity, item, area, now)
                        else:
                            assert now == was, (name, small, words, rarity, item, area, was, now)

print("with quality or sockets, shown as NeverSink shows them (the rest in the look of their group):",
      {n: f"{seen[n, True] / (seen[n, True] + seen[n, False]):.0%}" for n, *_ in lf.VERSIONS})

# names a patch took out of the game leave the filter: one of them would keep the game from loading it
bases, _ = lf.known_names()
assert lf.gone_names(bases) == set() and lf.gone_names(bases - {"Sapphire Ring", "Gold"}) == {"Sapphire Ring"}
for name, *_ in lf.VERSIONS:
    source = lf._read(name + ".filter")
    out = lf.without(source, {"Sapphire Ring", "Divine Orb"})
    assert lf.without(source, ()) == source == lf.without(source, {"Not There"})
    active = "\n".join(body for _, _, body in blocks_of(out))
    assert '"Sapphire Ring"' not in active and '"Divine Orb"' not in active and not re.search(r"BaseType ==\s*$", active, re.M)
    assert len(blocks_of(source)) - 12 < len(blocks_of(out)) <= len(blocks_of(source))
files = lf.make(gone={"Sapphire Ring"})
assert not any('"Sapphire Ring"' in body for text in files.values() for _, _, body in blocks_of(text))

# presets: the user's changes on top of a ready look, kept apart from it
nekoro = lf.built_in("nekoro")
assert nekoro and lf.built_in("neversink") == {} and set(nekoro) <= set(lf.LOOKS)
assert [key for key, _ in lf.PRESETS] == ["nekoro", "neversink", "poe"]
assert not any(isinstance(l.get("sound"), str) and l["sound"] != "none" for l in nekoro.values()), "own sound in a preset"
text = nekoro["uniques"]["text"]
assert lf.changes("nekoro", {"uniques": {"text": text}}) == {} == lf.changes("poe", None)
assert lf.preset_looks("nekoro", {"uniques": {"size": 30}})["uniques"] == {**nekoro["uniques"], "size": 30}
assert lf.preset_looks("neversink", {"uniques": {"size": 30}}) == {"uniques": {"size": 30}}
poe = lf.built_in("poe")  # no colours or sizes in the filter at all, except of small items and items it does not know
assert poe == lf.clean_looks(poe) and set(poe) == set(lf.LOOKS) - {"small"}
assert lf.preview("rares", poe["rares"]) == ("#ffff77", None, None, 32)
assert lf.preview("rares", {**poe["rares"], "back": "#ffffff"}) == ("#000000", "#ffffff", None, 32)
for name, *_ in lf.VERSIONS:
    source = lf._read(name + ".filter")
    for old, (kind, head, body) in zip(split(blocks_of(source)), blocks_of(lf.build(source, poe)), strict=True):
        assert kind == old[0] and head == old[1] and conditions(body) == conditions(old[2])
        colored = re.search("Set(Text|Border|Background)Color|SetFontSize", body)
        assert not colored or not lf.is_decorator(body) and lf.group_of(*old) in (None, "small"), head
        assert re.findall("Play.*|Minimap.*", body) == re.findall("Play.*|Minimap.*", old[2])
    own = lf.build(source, poe, rules=lf.regions({"Rings": {"state": "highlight"}}))
    assert own.startswith("Show # Nekoro always") and "Color" not in own[:own.index("\n\n")]
assert lf.preset_looks("nekoro", {}) == nekoro == lf.clean_looks(nekoro)
for key, look in nekoro.items():  # everything in it can be read
    shown = lf.preview(key, look)
    print(f"{key:15}", *shown, round(lf.contrast(lf.rgb(shown[0]), lf.rgb(shown[1]) if shown[1] else lf.DARK), 1))
source = lf._read("1-regular.filter")

# the program's own blocks: prices; only names the game knows
bases, classes = lf.known_names()
assert {"Divine Orb", "Sapphire Ring"} <= bases and "Boots" in classes and not classes & lf.NOT_OFFERED
values = {"Divine Orb": 1, "Exalted Orb": 0.005, "Chaos Orb": 0.06, "Orb of Chance": 0.3, "Not In Game": 9, "Regal Orb": 0,
          "Uncut Skill Gem (Level 20)": 2, "Uncut Skill Gem (Level 3)": 0.06}
text = lf.price_blocks(values, 1, 0.1, bases | set(values) - {"Not In Game"}, {"price_mid": {"sound": "none"}})
got = [(h.split()[-1], conditions(b)) for _, h, b in blocks_of(text)]
assert got == [("price_high", ['BaseType "Uncut Skill Gem"', "GemLevel 20"]), ("price_high", ['BaseType == "Divine Orb"']),
               ("price_high", ['BaseType == "Orb of Chance"', "StackSize >= 4"]),
               ("price_high", ['BaseType == "Chaos Orb"', "StackSize >= 17"]),
               ("price_mid", ['BaseType "Uncut Skill Gem"', "GemLevel 20"]),
               ("price_mid", ['BaseType == "Divine Orb" "Orb of Chance"']),
               ("price_mid", ['BaseType == "Chaos Orb"', "StackSize >= 2"]),
               ("price_mid", ['BaseType == "Exalted Orb"', "StackSize >= 20"])], got
out = lf.build(source, {"price_mid": {"sound": "none"}}, True, 20, text)
first = blocks_of(out)[:8]
assert len(blocks_of(out)) == 8 + len(blocks_of(source))
assert "PlayAlertSound 6 60" in first[0][2] and "Sound" not in first[4][2]
assert lf.clean_looks({"gold": {"sound": 17, "volume": 0}, "gems": {"sound": "x.exe"}, "rares": {"sound": True}}) == {}

# the categories: every item in one category at most, names the filter can use
data = lf.item_data()
seen_in = Counter(name for node in lf.TREE for leaf in node.leaves() for name in lf.names_in(leaf))
assert not [n for n, c in seen_in.items() if c > 1], [n for n, c in seen_in.items() if c > 1]
assert lf.leaf_of("Ruby Charm").key == "Charms" and lf.leaf_of("Divine Orb").key == "orbs" and lf.leaf_of("Nope") is None
assert lf.NODES["Charms"].rarities == ("Normal", "Magic") and lf.NODES["Rings"].equipment and not lf.NODES["Charms"].equipment
for node in lf.NODES.values():
    assert node.children or lf.names_in(node) or node.holds[0] in ("unique", "pattern"), node.key
    assert node.children or node.look or node.equipment, node.key  # a Show needs a look
assert len({n.label for n in lf.NODES.values()}) == len(lf.NODES)
other = lf.regions({"other": {"state": "hide"}})  # flasks by their rarities (never uniques), gold and materials by none
assert {(r.rarities, r.look) for r in other} == {(("Normal", "Magic"), "flasks"), (None, "materials"), (None, "gold")}

# rules from config.json, and those of 1.3
assert lf.clean_rules({"Charms": {"state": "hide", "rarity": ["Magic", "Normal"]}, "item:Ruby Charm": {"state": "show"},
                       "x": {"state": "hide"}, "gold": {"state": "x"}, "item:a\"b": {"state": "hide"}, "Rings": 1,
                       "weapons": {"state": "hide", "rarity": ["Rare", "Unique"]}}) == {
    "Charms": {"state": "hide"}, "item:Ruby Charm": {"state": "show"}, "weapons": {"state": "hide"}}
assert lf.rules_from_old(["normal", "rares"], [{"name": "Rings", "class": True, "show": True, "rarity": "rare"},
                                              {"name": "Ruby Charm", "class": False, "show": True, "rarity": None},
                                              {"name": "Orb of Chance", "show": False}, 5]) == {
    "weapons": {"state": "hide", "rarity": ["Normal", "Rare"]}, "armour": {"state": "hide", "rarity": ["Normal", "Rare"]},
    "jewellery": {"state": "hide", "rarity": ["Normal", "Rare"]}, "Rings": {"state": "highlight", "rarity": ["Rare"]},
    "item:Ruby Charm": {"state": "highlight"}, "item:Orb of Chance": {"state": "hide"}}
assert lf.describe({"state": "hide", "rarity": ["Normal", "Magic"]}) == "Hide normal, magic"

# regions: the most specific first; a Highlight nothing more specific overlaps goes to the top once
r = lf.regions({"Charms": {"state": "hide"}, "item:Ruby Charm": {"state": "highlight"}})
assert [(x.state, x.bases or x.classes, x.rarities, x.top) for x in r] == [
    ("highlight", ("Ruby Charm",), ("Normal", "Magic"), True), ("hide", ("Charms",), ("Normal", "Magic"), False)]
r = lf.regions({"Charms": {"state": "highlight"}, "item:Ruby Charm": {"state": "hide"}})
assert [(x.state, x.top) for x in r] == [("hide", False), ("highlight", False)]
assert lf.regions({"Charms": {"state": "neversink"}}) == [] and lf.regions({"x": 1}) == []
show = lf.regions({"weapons": {"state": "show", "rarity": ["Normal", "Rare"]}})
assert {(x.rarities, x.look) for x in show} == {(("Normal",), "normal"), (("Rare",), "rares")}
axes = lf.regions({"One Hand Axes": {"state": "hide"}})[0]
assert axes.bases and not axes.classes and "Boarding Hatchet" in axes.bases  # a class the filter does not name
assert lf.regions({"item:Ruby Charm": {"state": "hide"}}, known={"Divine Orb"}) == []
assert lf.intersect('\tClass == "Bows" "Charms"\n\tRarity Normal Rare\n\tAreaLevel >= 65\n', r[1]) == [
    'Class == "Charms"', "Rarity Normal", "AreaLevel >= 65"]
assert lf.intersect('\tClass == "Bows"\n', r[1]) is None and lf.intersect("\tRarity Rare\n", r[1]) is None
assert lf.intersect('\tBaseType == "Gold"\n', r[1]) is None  # not a charm: no copy at all
assert lf.intersect('\tClass "Hand"\n', axes) == ['Class "Hand"', "BaseType == " + lf._quoted(axes.bases),
                                                "Rarity Normal Magic Rare"]
assert lf.intersect('\tClass == "Wands"\n', axes) is None
gems = lf.regions({"uncut_skill": {"state": "hide"}})[0]
assert lf.intersect('\tBaseType "Uncut Skill Gem"\n\tGemLevel >= 19\n', gems) == ['BaseType "Uncut Skill Gem"', "GemLevel >= 19"]
assert lf.intersect('\tBaseType "Uncut Spirit Gem"\n', gems) is None
assert lf.intersect('\tBaseType == "Uncut Skill Gem" "Divine Orb"\n', gems) == ['BaseType == "Uncut Skill Gem"']
uniques = lf.regions({"uniques": {"state": "hide"}})[0]
assert lf.intersect('\tRarity Unique\n\tClass == "Rings"\n', uniques) == ['Class == "Rings"', "Rarity Unique"]
assert lf.intersect('\tClass == "Rings"\n', uniques) is None
keep = lf.regions({"Boots": {"state": "hide", "keep": ["quality", "sockets"]}})
assert [(r.state, r.extra, r.keep, r.look) for r in keep] == [("show", ("Quality >= 1",), (), "quality"),
                                                             ("show", ("Sockets >= 1",), (), "quality"),
                                                             ("hide", (), ("Quality", "Sockets"), None)]
assert lf.intersect('\tClass == "Boots"\n\tQuality >= 10\n', keep[2], keep[2].keep) is None
assert lf.intersect('\tClass == "Boots"\n\tSockets <= 1\n', keep[2], keep[2].keep)[-2:] == ["Quality 0", "Sockets 0"]
assert lf.intersect('\tClass == "Boots"\n', keep[0])[-1] == "Quality >= 1"
assert lf.clean_rules({"Rings": {"state": "hide", "keep": ["quality"]}, "Charms": {"state": "hide", "keep": ["sockets",
                       "quality"]}, "Bows": {"state": "show", "keep": ["quality"]}}) == {
    "Rings": {"state": "hide"}, "Charms": {"state": "hide", "keep": ["quality"]}, "Bows": {"state": "show"}}

# the rules in the filters, played with items
CHARMS = [("Charms", "Ruby Charm"), ("Charms", "Topaz Charm"), ("Life Flasks", "Lesser Life Flask")]
CASES = [  # rules, what they do to an item: (rarity, class, base) -> "hide", "show", "highlight" or None (as NeverSink)
    ({"Charms": {"state": "hide"}, "item:Ruby Charm": {"state": "highlight"}},
     lambda r, c, b: None if r not in ("Normal", "Magic") else "highlight" if b == "Ruby Charm" else "hide" if c == "Charms"
     else None),
    ({"other": {"state": "hide"}, "Charms": {"state": "neversink"}},
     lambda r, c, b: "hide" if c == "Life Flasks" and r in ("Normal", "Magic") else None),
    ({"Rings": {"state": "hide"}, "item:Sapphire Ring": {"state": "show", "rarity": ["Rare"]}},
     lambda r, c, b: None if r == "Unique" else "show" if b == "Sapphire Ring" and r == "Rare" else "hide" if c == "Rings" else None),
    ({"uniques": {"state": "hide"}}, lambda r, c, b: "hide" if r == "Unique" and c != "Stackable Currency" else None),
    ({"uniques": {"state": "show"}, "currency": {"state": "show"}},
     lambda r, c, b: "show" if r == "Unique" or c == "Stackable Currency" else None),  # currency has no rarity
    ({"armour": {"state": "highlight", "rarity": ["Magic"]}, "Boots": {"state": "hide"}},
     lambda r, c, b: "hide" if c == "Boots" and r != "Unique" else "highlight" if c == "Body Armours" and r == "Magic" else None),
]
tags = lambda head: head if "Nekoro" in head else " ".join(w for w in head.split() if w.startswith(("$type->", "$tier->", "!")))
PLAYED = ITEMS + CHARMS + [("Stackable Currency", "Orb of Transmutation"), ("Stackable Currency", "Divine Orb")]
for name, *_ in lf.VERSIONS:
    source = lf._read(name + ".filter")
    plain = rules(lf.build(source))
    group_by_tags = {tags(head): lf.group_of(kind, head, body) for kind, head, body in blocks_of(source)}
    for wanted, effect in CASES:
        text = lf.build(source, rules=lf.regions(wanted))
        assert len(text) < 1.5 * len(source), (name, wanted, len(text))
        out = rules(text)
        for area in (1, 20, 66, 80):
            for rarity in ("Normal", "Magic", "Rare", "Unique"):
                for item in PLAYED:
                    was, now = drop(plain, rarity, *item, area), drop(out, rarity, *item, area)
                    was, now = (was[0], tags(was[1]), was[2]), (now[0], tags(now[1]), now[2])
                    does = effect(rarity, *item)
                    if does == "highlight":
                        assert now[0] == "Show" and "Nekoro always" in now[1], (name, wanted, rarity, item, area, now)
                    elif does == "show":
                        assert now[0] == "Show" and not now[2], (name, wanted, rarity, item, area, now)
                    elif does == "hide":
                        assert now[0] == "Hide" or group_by_tags.get(was[1]) in ("top", "special", None) and now == was or (
                            was[0] == "Hide"), (name, wanted, rarity, item, area, was, now)
                    else:
                        assert now == was, (name, wanted, rarity, item, area, was, now)
print("rules played through all 7 filters")

# a rule on every category at once: only names the game knows, a filter not too big, made quickly
STATE_KEYS = [state for state, _ in lf.STATES]
every = {key: {"state": STATE_KEYS[i % 4], "keep": list(lf.KEEPS)} for i, key in enumerate(lf.NODES)}
every.update({"item:Ruby Charm": {"state": "hide"}, "item:Divine Orb": {"state": "show"}})
allowed_bases = lf.known_names()[0] | {n for names in lf.item_data()["classes"].values() for n in names}
for name, *_ in lf.VERSIONS[::3]:
    source = lf._read(name + ".filter")
    start = time.time()
    text = lf.build(source, None, True, 20, "", lf.regions(every))
    took = time.time() - start
    for what, exact, names in re.findall(r'^[ \t]+(Class|BaseType) (== )?([^\n]*)', text, re.M):
        names = set(re.findall(r'"([^"]+)"', names))
        if exact and what == "Class":
            assert names <= lf.known_names()[1] | lf.NOT_OFFERED, names - lf.known_names()[1]
        elif exact:
            assert names <= allowed_bases, names - allowed_bases
    print(f"every category ruled, {name}: {len(text) // 1000} kB (NeverSink {len(source) // 1000} kB), {took:.2f} s")
    assert len(text) < 5 * len(source) and took < 3, (len(text), took)  # far more rules than anyone sets

with tempfile.TemporaryDirectory() as folder:
    sound = os.path.join(folder, "my drop.mp3")
    open(sound, "wb").write(b"abc")
    os.mkdir(os.path.join(folder, "game"))
    lf.save({"a.filter": lf.MARK}, os.path.join(folder, "game"), [sound])
    os.remove(sound)
    lf.save({"a.filter": lf.MARK}, os.path.join(folder, "game"), [sound])  # copied before: still there
    assert open(os.path.join(folder, "game", "Nekoro my drop.mp3"), "rb").read() == b"abc"
    try:
        lf.save({"b.filter": lf.MARK}, os.path.join(folder, "game"), ["C:/gone.wav"])
        raise SystemExit("saved without the sound file")
    except lf.FilterError as e:
        print("refused:", e)
    assert not os.path.exists(os.path.join(folder, "game", "b.filter"))

with tempfile.TemporaryDirectory() as folder:
    other = os.path.join(folder, "Mine.filter")
    open(other, "w").write("Show\n")
    files = lf.make({"gold": {"text": "#ff8800"}}, True)
    lf.save(files, folder)
    lf.save(files, folder)  # again: its own files are replaced
    assert sorted(os.listdir(folder)) == ["Mine.filter", *sorted(files)] and open(other).read() == "Show\n"
    assert list(files) == sorted(files) and len(files) == 7, "the game lists them by name"
    path = os.path.join(folder, "Nekoro 7 Uber plus.filter")
    data = open(path, "rb").read()
    assert data.startswith(lf.MARK.encode()) and b"Copyright (c) 2026 NeverSink" in data
    assert data.count(b"\n") == data.count(b"\r\n")
    assert data.decode("utf-8").replace("\r\n", "\n") == files["Nekoro 7 Uber plus.filter"]
    open(path, "w").write("Show\n")
    first = os.path.join(folder, "Nekoro 1 Soft.filter")
    os.remove(first)
    for bad in (folder, os.path.join(folder, "missing")):
        try:
            lf.save(files, bad)
            raise SystemExit("saved over a foreign file or without a folder")
        except lf.FilterError as e:
            print("refused:", str(e).replace(folder, "..."))
    assert open(path).read() == "Show\n" and not os.path.exists(first)  # nothing half saved
print("filter folder exists:", os.path.isdir(lf.game_folder()), "| version", lf.version())
print("OK")
