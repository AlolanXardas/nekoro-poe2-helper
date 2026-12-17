"""Loot filter: NeverSink's filter (assets/filters, MIT licence) with the user's own look for each group of items, saved
in all its strictness versions into the game's filter folder. Only text files: the game loads a filter in its options."""
import ctypes
import json
import math
import os
import re
import shutil
import uuid

FILES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "filters")
NEKORO_LOOK = os.path.join(os.path.dirname(FILES), "nekoro_look.json")  # made by tools/save_nekoro_look.py
MARK = "# Made with Nekoro PoE2 Helper"  # first line of every file saved here
# NeverSink's file, its name there, the name in the game's list (which cuts off names longer than about 18 letters)
VERSIONS = [("0-soft", "Soft", "Nekoro 1 Soft"), ("1-regular", "Regular", "Nekoro 2 Regular"),
            ("2-semi-strict", "Semi-strict", "Nekoro 3 Semi-strict"), ("3-strict", "Strict", "Nekoro 4 Strict"),
            ("4-very-strict", "Very strict", "Nekoro 5 Very strict"),
            ("5-uber-strict", "Uber strict", "Nekoro 6 Uber strict"),
            ("6-uber-plus-strict", "Uber plus strict", "Nekoro 7 Uber plus")]
# each preset is a set of looks the user can change
PRESETS = [("nekoro", "Nekoro"), ("neversink", "NeverSink"), ("poe", "PoE")]
GAME = "game"  # a colour or size in the preset "poe": left to the game, which draws items as it does without a filter
GAME_SIZE = 32
# the game's own text colour of a group (for the example labels; a mixed group has several)
GAME_TEXT = {"rares": "#ffff77", "magic": "#8888ff", "flasks": "#8888ff", "jewels": "#8888ff", "uniques": "#af6025",
             "uniques_low": "#af6025", "gems": "#1ba29b"} | dict.fromkeys(
    ("top", "currency", "currency_low", "sockets", "materials", "price_high", "price_mid"), "#aa9e82")
DARK = (20, 20, 20)  # about what the game puts behind a label without a colour of its own
SMALL_SIZE, SMALL_ALPHA = 28, 180  # hidden items shown instead: smaller than the rest (32-45), still readable
SIZES = (18, 22, 25, 28, 32, 35, 38, 40, 42, 45)  # offered; the game takes 1 to 45
# key, label, NeverSink's usual look in this group (text, background, border; None: no background or border; size)
GROUPS = [
    ("top", "Most valuable drops", ("#ff0000", "#ffffff", "#ff0000", 45)),
    ("currency", "Currency", ("#000000", "#f5695a", "#000000", 42)),
    ("currency_low", "Cheap currency and runes", ("#dcaf84", None, "#dcaf84", 38)),
    ("sockets", "Runes and soul cores", ("#000000", "#f5695a", "#000000", 42)),
    ("uniques", "Uniques", ("#000000", "#bc6025", "#000000", 42)),
    ("uniques_low", "Cheap uniques", ("#bc6025", "#350d0d", "#bc6025", 42)),
    ("waystones", "Waystones", ("#000000", "#c8c8c8", "#c8c8c8", 40)),
    ("waystones_low", "Low tier waystones", ("#ffffff", "#141400", "#c8c8c8", 40)),
    ("fragments", "Tablets, fragments, keys", ("#000000", "#dc00ff", "#000000", 42)),
    ("gems", "Gems", ("#14f0f0", None, "#14f0f0", 42)),
    ("jewels", "Jewels", ("#dcdc00", "#4b4b00", "#dcdc00", 42)),
    ("special", "Special equipment", ("#00f0be", "#004b1e", "#00f0be", 42)),
    ("quality", "Equipment with quality or sockets", ("#c8c8c8", None, "#b4b4b4", 38)),
    ("rares", "Rare equipment", ("#ffff77", "#141400", None, 40)),
    ("magic", "Magic equipment", ("#8888ff", None, None, 38)),
    ("normal", "Normal equipment", ("#c8c8c8", None, None, 38)),
    ("flasks", "Flasks and charms", ("#8888ff", "#0a3c28", "#646464", 40)),
    ("materials", "Verisium, metals, hides", ("#000000", "#4682e1", "#000000", 42)),
    ("gold", "Gold", ("#ffffff", None, "#ffffff", 40)),
    ("small", "Hidden items", ("#c8c8c8", "#141400", None, SMALL_SIZE)),
]
# labels of the blocks the program adds itself: their look and their actions (a sound, a beam, a map icon)
OWN_GROUPS = [
    ("price_high", ("#ff0000", "#ffffff", "#ff0000", 45),
     "\tPlayAlertSound 6 300\n\tPlayEffect Red\n\tMinimapIcon 0 Red Star\n"),
    ("price_mid", ("#ffffff", "#c81e1e", "#ffffff", 45),
     "\tPlayAlertSound 1 300\n\tPlayEffect Orange\n\tMinimapIcon 1 Orange Star\n"),
    ("always", ("#ffffff", "#006e78", "#00f0ff", 42),
     "\tPlayAlertSound 2 300\n\tPlayEffect Cyan\n\tMinimapIcon 1 Cyan Star\n"),
]
LOOKS = {key: look for key, _, look in GROUPS} | {key: look for key, look, _ in OWN_GROUPS}
SOUNDS = range(1, 17)  # the game's built-in alert sounds
DEFAULT_VOLUME = 20  # percent; 100 is NeverSink's 300, the loudest the game allows
MAX_VOLUME = 300
MAX_STACK = 20  # cheaper items are also highlighted in stacks up to this size that are worth enough together
RARITIES = [("any", "Any rarity", ""), ("nmr", "Normal, magic, rare", "Normal Magic Rare"),
            ("nm", "Normal, magic", "Normal Magic"), ("normal", "Normal", "Normal"), ("magic", "Magic", "Magic"),
            ("rare", "Rare", "Rare"), ("unique", "Unique", "Unique")]
NO_RARITY = {"Augment", "Expedition Logbook", "Incubators", "Omen", "Pinnacle Keys", "Skill Gems",
             "Stackable Currency", "Support Gems", "Vault Keys", "Wombgifts"}  # item classes without rarities
HIDEABLE = [("normal", "Normal"), ("magic", "Magic"), ("rares", "Rare")]  # group of equipment, its rarity in the filter
EQUIPMENT = ("normal", "magic", "rares", "quality")  # groups whose items of a rarity can be hidden
NOT_OFFERED = {"Quest Items", "Instance Local Items"}
UNCUT_RE = re.compile(r"(Uncut \w+ Gem) \(Level (\d+)\)")  # poe.ninja's name; the filter asks for GemLevel
# the filter's own $type names (the longest match counts) -> group
TYPES = {"currency": "currency", "specialcurrency": "currency", "sockets": "sockets", "uniques": "uniques",
         "waystones": "waystones", "fragments": "fragments", "maplike": "fragments", "miscmapitemsextra": "fragments",
         "currency->splinter": "fragments", "gems": "gems", "jewels": "jewels", "rr": "rares",
         "leveling->rare": "rares", "ut->rare": "rares", "rare->salvagable": "quality",
         "endgame->salvagable": "quality", "leveling->salvagable": "quality", "ut->magic": "magic",
         "endgame": "normal", "leveling": "normal", "endgame->flasks": "flasks", "endgame->charms": "flasks",
         "leveling->flasks": "flasks", "leveling->charms": "flasks", "exoticbases": "special", "exotic": "special",
         "exoticmods": "special", "chancing": "special", "endgame->normalcraft->economy": "special",
         "xenotiering": "materials", "verisium": "materials", "gold": "gold"}
# in these groups the blocks without a bright background are the cheap ones
CHEAP = {"currency": "currency_low", "sockets": "currency_low", "uniques": "uniques_low", "waystones": "waystones_low"}
PARTS = {"text": "SetTextColor", "back": "SetBackgroundColor", "border": "SetBorderColor"}
BLOCK = re.compile(r"^(Show|Hide)\b([^\n]*)\n((?:[ \t]+[^\n]*(?:\n|$))*)", re.M)
SOUND = re.compile(r"^([ \t]+(?:PlayAlertSound(?:Positional)?|CustomAlertSound(?:Optional)?)[ \t]+(?:\d+|\"[^\"\n]*\"))"
                   r"[ \t]+(\d+)[^\n]*\n", re.M)
ACTIONS = ("SetFontSize", "SetBorderColor", "SetBackgroundColor", "PlayEffect", "MinimapIcon", "PlayAlertSound",
           "PlayAlertSoundPositional", "CustomAlertSound", "CustomAlertSoundOptional", "DisableDropSound")


class FilterError(Exception):
    """The filter could not be saved; the text is for the user."""


def rgb(color):
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def luminance(color):
    parts = [c / 255 / 12.92 if c <= 10 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in color[:3]]
    return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def readable(color, background, least=4.5):
    """`color` mixed with white or black just enough to be read on `background`."""
    goal = (255, 255, 255) if luminance(background) < 0.18 else (0, 0, 0)
    for step in range(21):
        mixed = tuple(round(c + (g - c) * step / 20) for c, g in zip(color, goal))
        if contrast(mixed, background) >= least:
            return mixed
    return goal


def text_on(fill):
    """Black or white, whichever is easier to read on this background."""
    return max((0, 0, 0), (255, 255, 255), key=lambda c: contrast(c, fill))


def _get(body, name):
    m = re.search(rf"^[ \t]+{name}((?:[ \t]+\d+)+)", body, re.M)
    return tuple(int(n) for n in m.group(1).split()) if m else None


def _set(body, name, *numbers):
    """Replaces an action's numbers, or adds the action at the end of the block."""
    line = f"\t{name} " + " ".join(str(n) for n in numbers)
    if _get(body, name):
        return re.sub(rf"^[ \t]+{name}[ \t][^\n]*", line, body, count=1, flags=re.M)
    return (body if body.endswith("\n") else body + "\n") + line + "\n"


def _solid(color):
    """The colour without its transparency, or None when it is (nearly) see-through or missing."""
    return color[:3] if color and (color[3:] or (255,))[0] >= 128 else None


def is_decorator(body):
    """Blocks with Continue only add a colour or size that a later block may replace."""
    return re.search(r"^[ \t]+Continue\b", body, re.M) is not None


def group_of(kind, head, body):
    """Key of the group a block belongs to, or None: the block keeps its look."""
    m = re.search(r"\$type->(\S+)", head)
    if not m or "$tier->restex" in head or is_decorator(body):  # restex: items the filter does not know (pink)
        return None
    if kind == "Hide" or m.group(1).startswith("lowstrictnessshowlayer") or (
            (_get(body, "SetFontSize") or (45,))[0] <= 18 and not _solid(_get(body, "SetBackgroundColor"))):
        return "small"  # hidden, or shown tiny by the softer versions
    style = (re.search(r"!(\S+)", head) or ("", ""))[1]
    if style.startswith("apex"):
        return "top"
    if style.startswith("exotics_"):
        return "special"
    names = [t for t in TYPES if m.group(1) == t or m.group(1).startswith(t + "->")]
    if not names:
        return None
    key = TYPES[max(names, key=len)]
    if key == "normal" and rarities(body) == ["Magic"]:  # blocks for both rarities count as normal, see build
        return "magic"
    back = _solid(_get(body, "SetBackgroundColor"))
    return key if key not in CHEAP or back and max(back) >= 150 else CHEAP[key]


def rarities(body):
    """The rarities a block asks for; empty when it does not ask."""
    m = re.search(r"^[ \t]+Rarity ((?:\w+ ?)+)$", body, re.M)
    return m.group(1).split() if m else []


def with_rarity(body, rarity):
    """The block for these rarities only."""
    if rarities(body):
        return re.sub(r"^[ \t]+Rarity [^\n]*", f"\tRarity {rarity}", body, count=1, flags=re.M)
    return f"\tRarity {rarity}\n{body}"


def restyle(body, look, usual_text=(200, 200, 200)):
    """A block in the user's look: {"text", "back", "border": "#rrggbb" ("none" for no background or border),
    "size": 1-45}, each optional, or GAME: the game's own. What is not chosen stays, except a text that cannot be read on the
    new background, and a border in the colour of the text, which goes with it. What the block matches never changes."""
    for part, name in (*PARTS.items(), ("size", "SetFontSize")):
        if look.get(part) == GAME:
            body = re.sub(rf"^[ \t]+{name}[ \t][^\n]*\n", "", body, flags=re.M)
    look = {part: value for part, value in look.items() if value != GAME}
    text, border = _get(body, "SetTextColor"), _get(body, "SetBorderColor")
    back, new_text = look.get("back"), None
    if back:
        body = _set(body, "SetBackgroundColor", *((*DARK, 0) if back == "none" else (*rgb(back), 255)))
    if look.get("text"):
        new_text = rgb(look["text"])
    elif back:
        fill = DARK if back == "none" else rgb(back)
        if contrast(text[:3] if text else usual_text, fill) < 4.5:
            new_text = text_on(fill)
    if new_text:
        body = _set(body, "SetTextColor", *new_text, 255)
    if look.get("border"):
        body = _set(body, "SetBorderColor", *((0, 0, 0, 0) if look["border"] == "none" else (*rgb(look["border"]), 255)))
    elif new_text and border and text and border[:3] == text[:3]:
        body = _set(body, "SetBorderColor", *new_text, *(border[3:] or (255,)))
    if look.get("size"):
        body = _set(body, "SetFontSize", look["size"])
    return body


def sound_file(path):
    """The name an own sound file gets in the game's folder: always with "Nekoro" in front, plain letters only."""
    stem, ext = os.path.splitext(os.path.basename(path))
    return f"Nekoro {re.sub(r'[^A-Za-z0-9 _-]+', '_', stem)}{ext.lower()}"


def set_sound(body, look, volume):
    """The block with the sound of the look ("none", a number from SOUNDS or an own file) and every sound at `volume`
    percent of its usual loudness (or the look's own "volume"). With an own file the block keeps its built-in sound:
    the game plays that when the file is missing."""
    sound, volume = look.get("sound"), look.get("volume", volume)
    if sound == "none" or isinstance(sound, int):
        body = SOUND.sub("", body)
    if isinstance(sound, int):
        body += f"\tPlayAlertSound {sound} {MAX_VOLUME}\n"
    elif sound and sound != "none":
        body += f'\tCustomAlertSoundOptional "{sound_file(sound)}" {MAX_VOLUME}\n'
    return SOUND.sub(lambda m: f"{m.group(1)} {round(int(m.group(2)) * volume / 100)}\n", body)


def small(body, look=None):
    """The look of a hidden item shown instead: small text on a dark see-through label, no sound, icon or beam. The
    text keeps its colour if it can be read there; a black one takes the colour of the label it was written on."""
    text, back = _get(body, "SetTextColor"), _solid(_get(body, "SetBackgroundColor"))
    lines = [l for l in body.splitlines() if l.split() and l.split()[0] not in ACTIONS]
    body = "\n".join(lines + [f"\tSetFontSize {SMALL_SIZE}", "\tSetBorderColor 0 0 0 0",
                              f"\tSetBackgroundColor 20 20 0 {SMALL_ALPHA}", "\tDisableDropSound True"]) + "\n"
    if text and contrast(text[:3], DARK) < 4.5:
        body = _set(body, "SetTextColor", *readable(back if back and max(back) >= 150 else text[:3], DARK), 255)
    return restyle(body, look or {})


def equipment(source):
    """The item classes NeverSink hides as rare equipment: no flasks, charms, jewels or waystones."""
    m = re.search(r"^Hide [^\n]*\$type->hidelayer \$tier->raresendgame\b[^\n]*\n(?:[ \t]+[^\n]*\n)*?[ \t]+Class == ([^\n]*)",
                  source, re.M)
    return re.findall(r'"([^"]+)"', m.group(1)) if m else []


def only(body, rarity, classes):
    """(the block for its items of this rarity and these item classes, or "" for none; does it match other classes too)."""
    m = re.search(r"^[ \t]+Class (==)?([^\n]*)\n", body, re.M)
    named = re.findall(r'"([^"]+)"', m.group(2)) if m else []
    kept = [c for c in classes if not m or (c in named if m.group(1) else any(n in c for n in named))]
    if not kept or rarities(body) and rarity not in rarities(body):
        return "", True
    if m:
        body = body[:m.start()] + body[m.end():]
    line = "\tClass == " + " ".join(f'"{c}"' for c in kept) + "\n"
    return line + with_rarity(body, rarity), not (m and m.group(1) and set(named) <= set(classes))


def hide(head, body):
    """A Hide block with the conditions of this one."""
    lines = [l for l in body.splitlines() if l.split() and l.split()[0] not in (*ACTIONS, "SetTextColor")]
    return f"Hide{head}\n" + "\n".join(lines) + "\n"


def clean_looks(looks):
    """The looks from config.json with everything that is not a known group, part, colour or size left out."""
    out = {}
    for key, look in (looks.items() if isinstance(looks, dict) else ()):
        if key not in LOOKS or not isinstance(look, dict):
            continue
        kept = {part: look[part] for part in PARTS if isinstance(look.get(part), str)
                and (re.fullmatch("#[0-9a-f]{6}", look[part]) or look[part] == GAME
                     or look[part] == "none" and part != "text")}
        if look.get("size") == GAME:
            kept["size"] = GAME
        for part, high in (("size", 45), ("volume", 100)):
            if type(look.get(part)) is int and 1 <= look[part] <= high:
                kept[part] = look[part]
        sound = look.get("sound")
        if sound == "none" or type(sound) is int and sound in SOUNDS or (
                isinstance(sound, str) and sound.lower().endswith((".mp3", ".wav"))):
            kept["sound"] = sound
        if kept:
            out[key] = kept
    return out


def built_in(preset):
    """The looks a preset has before the user changes anything."""
    if preset == "poe":  # items shown small instead of hidden stay small
        return {key: dict.fromkeys((*PARTS, "size"), GAME) for key in LOOKS if key != "small"}
    if preset != "nekoro":
        return {}
    with open(NEKORO_LOOK, encoding="utf-8") as f:
        return clean_looks(json.load(f))


def changes(preset, looks):
    """What the user changed in a preset (`looks` from config.json), without what equals the preset itself."""
    base = built_in(preset)
    out = {key: {part: v for part, v in look.items() if base.get(key, {}).get(part) != v}
           for key, look in clean_looks(looks).items()}
    return {key: look for key, look in out.items() if look}


def preset_looks(preset, looks):
    """The preset with the user's changes."""
    out = built_in(preset)
    for key, look in changes(preset, looks).items():
        out[key] = {**out.get(key, {}), **look}
    return out


def preview(key, look):
    """How the group's usual label looks with this look: (text, background, border, size); None: see-through."""
    text, back, border, size = LOOKS[key]
    body = f"\tSetFontSize {size}\n\tSetTextColor {' '.join(map(str, rgb(text)))}\n"
    for name, color in (("SetBackgroundColor", back), ("SetBorderColor", border)):
        if color:
            body += f"\t{name} {' '.join(map(str, rgb(color)))}\n"
    body = restyle(body, look, usual_text(key, look))
    colors = ["#%02x%02x%02x" % c if c else None for c in (_solid(_get(body, name)) for name in PARTS.values())]
    return (colors[0] or GAME_TEXT.get(key, "#c8c8c8"), *colors[1:], (_get(body, "SetFontSize") or (GAME_SIZE,))[0])


def usual_text(key, look):
    """The text colour of a block of this group that does not set one."""
    return rgb(GAME_TEXT.get(key, "#c8c8c8") if look.get("text") == GAME else LOOKS[key][0])


def clean_lists(lists):
    """The always show / always hide entries from config.json: {"name", "class": is it an item class, "show", "rarity":
    a key of RARITIES or None for items without one}."""
    out = []
    for entry in lists if isinstance(lists, list) else ():
        if isinstance(entry, dict) and isinstance(entry.get("name"), str) and re.fullmatch(r'[^"\n]+', entry["name"]):
            rarity = entry.get("rarity") if entry.get("rarity") in [r for r, _, _ in RARITIES] else None
            out.append({"name": entry["name"], "class": bool(entry.get("class")), "show": bool(entry.get("show")),
                        "rarity": rarity})
    return out


def known_names():
    """(base types, item classes) NeverSink's filter names: the game surely knows them."""
    bases, classes = set(), set()
    for source, _, _ in VERSIONS:
        for what, names in re.findall(r"^[ \t]+(BaseType|Class) == ([^\n]*)", _read(source + ".filter"), re.M):
            (bases if what == "BaseType" else classes).update(re.findall(r'"([^"]+)"', names))
    return bases, classes - NOT_OFFERED


def gone_names(current):
    """Names in NeverSink's filter that a patch renamed or removed: the game would refuse the whole filter. `current`: the
    base types the trade site lists now. Names it never lists are in not_on_trade.txt (tools/update_filters.py)."""
    return known_names()[0] - set(current) - set(_read("not_on_trade.txt").splitlines())


def without(source, gone):
    """The filter without these base types; a block for nothing else goes too."""
    def change(m):
        empty = False

        def cut(line):
            nonlocal empty
            names = re.findall(r'"([^"]+)"', line.group(2))
            kept = [n for n in names if n not in gone]
            empty = empty or not kept
            return line.group() if kept == names else line.group(1) + "".join(f' "{n}"' for n in kept)

        body = re.sub(r"^([ \t]+BaseType ==)([^\n]*)", cut, m.group(3), flags=re.M)
        return "" if empty else f"{m.group(1)}{m.group(2)}\n{body}"

    return BLOCK.sub(change, source) if gone else source


def own_block(key, conditions, looks):
    """A Show block of the program's own, in the look of its group."""
    text, back, border, size = LOOKS[key]
    actions = next(a for k, _, a in OWN_GROUPS if k == key)
    body = "".join(f"\t{c}\n" for c in conditions) + f"\tSetFontSize {size}\n"
    for name, color in (("SetTextColor", text), ("SetBorderColor", border), ("SetBackgroundColor", back)):
        body += f"\t{name} {' '.join(map(str, rgb(color)))} 255\n"
    look = looks.get(key, {})
    return f"Show # Nekoro {key}\n{restyle(body + actions, look, usual_text(key, look))}\n"


def list_blocks(lists, looks):
    """Always show / always hide. Single items stand before item classes, and Show before Hide, so "show this ring"
    works together with "hide all rings"."""
    out = []
    for entry in sorted(clean_lists(lists), key=lambda e: (e["class"], not e["show"])):
        conditions = [f'{"Class" if entry["class"] else "BaseType"} == "{entry["name"]}"']
        rarity = next((words for key, _, words in RARITIES if key == entry["rarity"]), "")
        if rarity:
            conditions.append(f"Rarity {rarity}")
        out.append(own_block("always", conditions, looks) if entry["show"] else
                   "Hide # Nekoro always\n" + "".join(f"\t{c}\n" for c in conditions) + "\n")
    return "".join(out)


def price_blocks(values, high, mid, names, looks):
    """Items by their price: `values` {name: price}, `high` and `mid` the lowest price for each look (all in the same
    currency), `names` the base types the game knows (another name could keep it from loading the filter)."""
    out = []
    for key, least in (("price_high", high), ("price_mid", mid)):
        stacks = {}  # how many are worth enough together: [names]
        for name, value in sorted(values.items()):
            if value <= 0:
                continue
            count = max(1, math.ceil(least / value - 1e-9))
            gem = UNCUT_RE.fullmatch(name)
            if gem:  # these do not stack
                if count == 1:
                    out.append(own_block(key, [f'BaseType "{gem.group(1)}"', f"GemLevel {gem.group(2)}"], looks))
            elif name in names and count <= MAX_STACK:
                stacks.setdefault(count, []).append(name)
        for count, found in sorted(stacks.items()):
            conditions = ["BaseType == " + " ".join(f'"{n}"' for n in found)]
            out.append(own_block(key, conditions + ([f"StackSize >= {count}"] if count > 1 else []), looks))
    return "".join(out)


def build(source, looks=None, show_hidden=False, volume=100, own="", hidden=(), keep=False):
    """The filter text with the groups' looks ({group key: look}, see restyle), hidden items shown small, every sound at
    `volume` percent, and the program's own blocks (`own`) first: the game takes the first block that fits an item.
    `hidden`: keys of HIDEABLE, equipment of these rarities is hidden like what NeverSink hides; with `keep` not what has
    quality or sockets: that stays as without `hidden`, in the look of its own group."""
    looks = clean_looks(looks)
    hidden = [rarity for key, rarity in HIDEABLE if key in hidden]
    classes = equipment(source)
    plain = any(GAME in look.values() for look in looks.values())

    def shrunk(head, body):
        look = looks.get("small", {})
        return f"Show{head}\n{set_sound(small(body, look), look, volume)}"

    def styled(key, head, body):
        look = looks.get(key, {})
        if look:
            body = restyle(body, look, usual_text(key, look))
        return f"Show{head}\n{set_sound(body, look, volume)}"

    def change(m):
        kind, head, body = m.groups()
        key = group_of(kind, head, body)
        if key is None:
            if plain and is_decorator(body):  # or its colours would stay on the items the game is to draw
                body = restyle(body, dict.fromkeys((*PARTS, "size"), GAME))
            return f"{kind}{head}\n{set_sound(body, {}, volume)}"
        if key == "small" and show_hidden:
            return shrunk(head, body)
        out, left = [], rarities(body)
        if key in (*EQUIPMENT, "small"):
            for rarity in hidden:
                part, others = only(body, rarity, classes)
                if part and keep and key == "quality":
                    continue
                if part:
                    if keep:  # asked for like NeverSink does; what 0 means for items that cannot have any is not known
                        for line in ("\tQuality >= 1\n", "\tSockets > 0\n"):
                            out.append(f"{kind}{head}\n{set_sound(line + part, {}, volume)}" if key == "small" else
                                       styled("quality", head, line + part))
                    out.append(shrunk(head, part) if show_hidden else hide(head, part))
                if not others and rarity in left:
                    left.remove(rarity)
        if key == "small":
            return "\n".join([*out, m.group()])
        if not left and rarities(body):  # all of it is hidden
            return "\n".join(out)
        if key == "normal" and left == ["Normal", "Magic"] and (looks.get("normal") or looks.get("magic")):
            out += [styled(k, head, with_rarity(body, r)) for k, r in HIDEABLE[:2]]
        else:
            if left != rarities(body):
                body = with_rarity(body, " ".join(left))
                key = "magic" if key == "normal" and left == ["Magic"] else key
            out.append(styled(key, head, body))
        return "\n".join(out)

    if own:
        own = BLOCK.sub(lambda m: f"{m.group(1)}{m.group(2)}\n" + set_sound(
            m.group(3), looks.get(m.group(2).split()[-1], {}), volume), own) + "\n"
    return own + BLOCK.sub(change, source)


def _read(name):
    with open(os.path.join(FILES, name), encoding="utf-8-sig") as f:
        return f.read()


def version():
    return _read("version.txt").strip()


def make(looks=None, show_hidden=False, volume=100, own="", hidden=(), keep=False, gone=()):
    """Every strictness version: {file name: text}, each with a note on where it comes from and NeverSink's licence."""
    licence = "\n".join(("# " + line).rstrip() for line in _read("LICENSE").strip().splitlines())
    return {name + ".filter": f"{MARK}: saving there again replaces this file.\n"
                              f"# Based on NeverSink's filter for Path of Exile 2, version {version()}, {label}, changed "
                              f"by the program.\n#\n{licence}\n\n"
                              + build(without(_read(source + ".filter"), gone), looks, show_hidden, volume, own, hidden, keep)
            for source, label, name in VERSIONS}


def game_folder():
    """The game's filter folder: My Games\\Path of Exile 2 in Documents, wherever Windows keeps that (OneDrive)."""
    path = ctypes.c_wchar_p()
    documents = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7").bytes_le)
    shell, ole = ctypes.windll.shell32, ctypes.windll.ole32
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    try:
        failed = shell.SHGetKnownFolderPath(ctypes.byref(documents), 0, None, ctypes.byref(path))
        home = path.value if not failed and path.value else os.path.join(os.path.expanduser("~"), "Documents")
    finally:
        ole.CoTaskMemFree(path)
    return os.path.join(home, "My Games", "Path of Exile 2")


def save(files, folder=None, sounds=()):
    """Writes the files ({name: text}) and copies the own sound files (`sounds`, paths) next to them; only ever replaces
    filters this program made, and checks everything before writing any. Returns the folder."""
    folder = folder or game_folder()
    if not os.path.isdir(folder):
        raise FilterError(f"The game's folder is missing: {folder}")
    try:
        for name in files:
            path = os.path.join(folder, name)
            if os.path.exists(path):
                with open(path, encoding="utf-8-sig", errors="replace") as f:
                    if not f.readline().startswith(MARK):
                        raise FilterError(f'"{name}" in the game\'s folder was not made by this program. '
                                          f"Rename it first. Nothing was saved.")
        for sound in sounds:
            if not os.path.isfile(sound) and not os.path.isfile(os.path.join(folder, sound_file(sound))):
                raise FilterError(f"The sound file is missing: {sound}. Nothing was saved.")
        for sound in sounds:
            if os.path.isfile(sound):
                shutil.copyfile(sound, os.path.join(folder, sound_file(sound)))
        for name, text in files.items():
            path = os.path.join(folder, name)
            with open(path + ".tmp", "w", encoding="utf-8", newline="\r\n") as f:
                f.write(text)
            os.replace(path + ".tmp", path)
    except OSError as e:
        raise FilterError(f"Could not save the filters: {e.strerror or e}") from e
    return folder
