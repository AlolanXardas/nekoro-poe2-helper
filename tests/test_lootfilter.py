"""Offline checks of the loot filter maker. Run: python -I tests/test_lootfilter.py"""
import os, re, sys, tempfile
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
for name, *_ in lf.VERSIONS:
    source = lf._read(name + ".filter")
    assert lf.build(source, volume=100, hidden=["x"], keep=True) == source
    heads = {head: lf.group_of(kind, head, body) for kind, head, body in blocks_of(source)}
    for small in (False, True):
        plain = rules(lf.build(source, None, small))
        colored = rules(lf.build(source, {"normal": FULL, "magic": {"size": 20}}, small))
        for hidden in (["normal"], ["magic"], ["normal", "magic", "rares"]):
            words = [w for k, w in lf.HIDEABLE if k in hidden]
            out = rules(lf.build(source, None, small, hidden=hidden))
            kept = rules(lf.build(source, None, small, hidden=hidden, keep=True))
            for area in (1, 20, 60, 66, 80):
                for rarity in ("Normal", "Magic", "Rare", "Unique"):
                    for item in ITEMS + OTHER:
                        was, now = drop(plain, rarity, *item, area), drop(out, rarity, *item, area)
                        assert drop(colored, rarity, *item, area)[:2] == was[:2]
                        assert drop(kept, rarity, *item, area) == now
                        for more in ((5, 0), (15, 0), (0, 1), (15, 1)):  # quality, sockets
                            was_more = drop(plain, rarity, *item, area, *more)
                            assert drop(kept, rarity, *item, area, *more) == was_more
                            if item in ITEMS and rarity in words:
                                seen[name, was_more[0] == "Show" and not was_more[2]] += 1
                        if item in ITEMS and rarity in words:
                            special = heads[was[1]] in ("special", "top")
                            gone = now[0] == "Show" and now[2] if small else now[0] == "Hide"  # like other hidden items
                            assert gone or special and now == was, (name, small, hidden, rarity, item, area, now)
                        else:
                            assert now == was, (name, small, hidden, rarity, item, area, was, now)

print("with quality or sockets, shown in full:",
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
    own = lf.build(source, poe, own=lf.list_blocks([{"name": "Rings", "class": True, "show": True}], poe))
    assert "Color" not in own[:own.index("\n\n")]
assert lf.preset_looks("nekoro", {}) == nekoro == lf.clean_looks(nekoro)
for key, look in nekoro.items():  # everything in it can be read
    shown = lf.preview(key, look)
    print(f"{key:15}", *shown, round(lf.contrast(lf.rgb(shown[0]), lf.rgb(shown[1]) if shown[1] else lf.DARK), 1))
source = lf._read("1-regular.filter")

# the program's own blocks: the lists, then prices; only names the game knows
bases, classes = lf.known_names()
assert {"Divine Orb", "Sapphire Ring"} <= bases and "Boots" in classes and not classes & lf.NOT_OFFERED
lists = [{"name": "Rings", "class": True, "show": False, "rarity": "nmr"},
         {"name": "Sapphire Ring", "class": False, "show": True, "rarity": "any"},
         {"name": "Orb of Chance", "show": False}, {"name": 'a" b'}, 5]
text = lf.list_blocks(lists, {})
assert [(k, conditions(b)) for k, _, b in blocks_of(text)] == [
    ("Show", ['BaseType == "Sapphire Ring"']), ("Hide", ['BaseType == "Orb of Chance"']),
    ("Hide", ['Class == "Rings"', "Rarity Normal Magic Rare"])], text
values = {"Divine Orb": 1, "Exalted Orb": 0.005, "Chaos Orb": 0.06, "Orb of Chance": 0.3, "Not In Game": 9, "Regal Orb": 0,
          "Uncut Skill Gem (Level 20)": 2, "Uncut Skill Gem (Level 3)": 0.06}
text += lf.price_blocks(values, 1, 0.1, bases | set(values) - {"Not In Game"}, {"price_mid": {"sound": "none"}})
got = [(h.split()[-1], conditions(b)) for _, h, b in blocks_of(text)][3:]
assert got == [("price_high", ['BaseType "Uncut Skill Gem"', "GemLevel 20"]), ("price_high", ['BaseType == "Divine Orb"']),
               ("price_high", ['BaseType == "Orb of Chance"', "StackSize >= 4"]),
               ("price_high", ['BaseType == "Chaos Orb"', "StackSize >= 17"]),
               ("price_mid", ['BaseType "Uncut Skill Gem"', "GemLevel 20"]),
               ("price_mid", ['BaseType == "Divine Orb" "Orb of Chance"']),
               ("price_mid", ['BaseType == "Chaos Orb"', "StackSize >= 2"]),
               ("price_mid", ['BaseType == "Exalted Orb"', "StackSize >= 20"])], got
out = lf.build(source, {"price_mid": {"sound": "none"}, "always": {"volume": 100}}, True, 20, text)
first = blocks_of(out)[:11]
assert len(blocks_of(out)) == 11 + len(blocks_of(source)) and [k for k, _, _ in first[:3]] == ["Show", "Hide", "Hide"]
assert "PlayAlertSound 2 300" in first[0][2] and "PlayAlertSound 6 60" in first[3][2] and "Sound" not in first[7][2]
assert lf.clean_looks({"gold": {"sound": 17, "volume": 0}, "gems": {"sound": "x.exe"}, "rares": {"sound": True}}) == {}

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
