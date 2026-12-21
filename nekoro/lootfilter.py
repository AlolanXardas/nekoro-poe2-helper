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
ITEM_CLASSES = os.path.join(os.path.dirname(FILES), "item_classes.json")  # made by tools/update_item_classes.py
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
    ("top", "Most Valuable", ("#ff0000", "#ffffff", "#ff0000", 45)),
    ("currency", "Currency", ("#000000", "#f5695a", "#000000", 42)),
    ("currency_low", "Cheap Currency", ("#dcaf84", None, "#dcaf84", 38)),
    ("sockets", "Socketables", ("#000000", "#f5695a", "#000000", 42)),
    ("uniques", "Uniques", ("#000000", "#bc6025", "#000000", 42)),
    ("uniques_low", "Cheap Uniques", ("#bc6025", "#350d0d", "#bc6025", 42)),
    ("waystones", "Waystones", ("#000000", "#c8c8c8", "#c8c8c8", 40)),
    ("waystones_low", "Low Waystones", ("#ffffff", "#141400", "#c8c8c8", 40)),
    ("fragments", "Endgame", ("#000000", "#dc00ff", "#000000", 42)),
    ("gems", "Gems", ("#14f0f0", None, "#14f0f0", 42)),
    ("jewels", "Jewels", ("#dcdc00", "#4b4b00", "#dcdc00", 42)),
    ("special", "Special Equipment", ("#00f0be", "#004b1e", "#00f0be", 42)),
    ("quality", "Quality Equipment", ("#c8c8c8", None, "#b4b4b4", 38)),
    ("rares", "Rare Equipment", ("#ffff77", "#141400", None, 40)),
    ("magic", "Magic Equipment", ("#8888ff", None, None, 38)),
    ("normal", "Normal Equipment", ("#c8c8c8", None, None, 38)),
    ("flasks", "Flasks", ("#8888ff", "#0a3c28", "#646464", 40)),
    ("materials", "Crafting Materials", ("#000000", "#4682e1", "#000000", 42)),
    ("gold", "Gold", ("#ffffff", None, "#ffffff", 40)),
    ("small", "Hidden Items", ("#c8c8c8", "#141400", None, SMALL_SIZE)),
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
        looks = clean_looks(json.load(f))
    # every colour set, so each item of a group looks like its example in the Looks tab (NeverSink's own backgrounds
    # and borders, which differ within a group, showed colours the user could not find there; 2026-12-21)
    for key in LOOKS:
        look = looks.setdefault(key, {})
        for part, color in zip(PARTS, preview(key, look)):  # no background: dark like the game's own label
            look.setdefault(part, color or ("#%02x%02x%02x" % DARK if part == "back" else "none"))
    return looks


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


_KNOWN = []


def known_names():
    """(base types, item classes) NeverSink's filter names: the game surely knows them."""
    if not _KNOWN:
        bases, classes = set(), set()
        for source, _, _ in VERSIONS:
            for what, names in re.findall(r"^[ \t]+(BaseType|Class) == ([^\n]*)", _read(source + ".filter"), re.M):
                (bases if what == "BaseType" else classes).update(re.findall(r'"([^"]+)"', names))
        _KNOWN.append((frozenset(bases), frozenset(classes - NOT_OFFERED)))
    return set(_KNOWN[0][0]), set(_KNOWN[0][1])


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


# --- what is shown: the categories of the Items tab and the user's rules for them ----------------------------------
STATES = [("neversink", "Default"), ("show", "Show"), ("highlight", "Highlight"), ("hide", "Hide")]
RARITY_ORDER = ("Normal", "Magic", "Rare", "Unique")
EQUIPMENT_LOOK = {"Normal": "normal", "Magic": "magic", "Rare": "rares"}  # Show: the look of equipment by rarity
KEEPS = {"quality": "Quality", "sockets": "Sockets"}  # what a Hide can leave shown: rule "keep", filter condition


class Node:
    """A category of the Items tab. `holds`: ("class", names) whole item classes, ("group", name) a group of
    item_classes.json, ("pattern", texts) base types with a text in them (uncut gems: the filter asks for their level
    apart), ("unique",) every unique, or None: what its children hold. `rarities`: those a rule can be limited to (a
    rule always leaves uniques out: they have their own row). `look`: the group whose look Show gives (None: by rarity).
    `keeps`: keys of KEEPS a Hide can leave shown (items with quality or sockets, for the vendor)."""

    def __init__(self, key, label, holds=None, look=None, rarities=None, children=(), equipment=False, keeps=()):
        self.key, self.label, self.holds, self.look = key, label, holds, look
        self.rarities, self.children, self.equipment, self.parent = rarities, list(children), equipment, None
        self.keeps = tuple(keeps)

    def depth(self):
        return 1 + (self.parent.depth() if self.parent else 0)

    def leaves(self):
        return [self] if not self.children else [leaf for child in self.children for leaf in child.leaves()]


def _classes(names, **kw):
    return [Node(name, name, ("class", name), **kw) for name in names]


NMR = ("Normal", "Magic", "Rare")
TREE = [  # labels in title case without "and" or commas (the user's wish)
    Node("currency", "Currency", look="currency_low", children=[
        Node("orbs", "Orbs", ("group", "orbs")),
        Node("essences", "Essences", ("group", "essences")),
        Node("omens", "Omens", ("class", "Omen")),
        Node("catalysts", "Catalysts", ("group", "catalysts")),
        Node("emotions", "Liquid Emotions", ("group", "emotions")),
        Node("abyss", "Abyss Bones", ("group", "abyss")),
        Node("runes", "Runes", ("group", "runes")),
        Node("soul_cores", "Soul Cores", ("group", "soul_cores")),
        Node("socketables", "Socketables", ("group", "socketables"))]),
    Node("uniques", "Uniques", ("unique",), look="uniques_low"),
    Node("gems", "Gems", look="gems", children=[
        Node("uncut_skill", "Uncut Skill Gems", ("pattern", "Uncut Skill Gem")),
        Node("uncut_spirit", "Uncut Spirit Gems", ("pattern", "Uncut Spirit Gem")),
        Node("uncut_support", "Uncut Support Gems", ("pattern", "Uncut Support Gem")),
        Node("lineage_gems", "Lineage Gems", ("group", "lineage_gems"))]),
    Node("maps", "Endgame", look="fragments", children=[
        Node("waystones", "Waystones", ("class", "Waystones"), look="waystones_low"),
        Node("tablets", "Tablets", ("group", "tablets")),
        Node("fragments", "Fragments", ("group", "fragments")),
        Node("keys", "Keys", ("class", "Pinnacle Keys", "Vault Keys")),
        Node("expedition", "Expedition", ("group", "expedition")),
        Node("trials", "Trials", ("group", "trials")),
        Node("wombgifts", "Wombgifts", ("class", "Wombgifts"))]),
    Node("weapons", "Weapons", rarities=NMR, equipment=True, keeps=tuple(KEEPS), children=_classes([
        "Bows", "Crossbows", "Daggers", "Flails", "One Hand Axes", "One Hand Maces", "One Hand Swords", "Quarterstaves",
        "Sceptres", "Spears", "Staves", "Talismans", "Traps", "Two Hand Axes", "Two Hand Maces", "Two Hand Swords",
        "Wands"])),
    Node("armour", "Armour", rarities=NMR, equipment=True, keeps=tuple(KEEPS), children=_classes([
        "Body Armours", "Helmets", "Gloves", "Boots", "Bucklers", "Crest Shields", "Targes", "Tower Shields", "Foci",
        "Quivers"])),
    Node("jewellery", "Jewellery", rarities=NMR, equipment=True, children=_classes(["Amulets", "Rings", "Belts"])),
    Node("jewels", "Jewels", ("class", "Jewels"), look="jewels", rarities=("Magic", "Rare")),
    Node("other", "Other", children=[
        *_classes(["Life Flasks", "Mana Flasks", "Charms"], look="flasks", rarities=("Normal", "Magic"),
                  keeps=("quality",)),
        Node("materials", "Crafting Materials", ("group", "materials"), look="materials"),  # Verisium, Bloodvials...
        Node("gold", "Gold", ("group", "gold"), look="gold")]),
]
NODES = {}


def _index(nodes, parent=None):
    """Children take what their parent sets and they do not."""
    for node in nodes:
        NODES[node.key] = node
        if parent:
            node.parent = parent
            node.rarities, node.look = node.rarities or parent.rarities, node.look or parent.look
            node.equipment, node.keeps = node.equipment or parent.equipment, node.keeps or parent.keeps
        _index(node.children, node)


_index(TREE)
_ITEMS = {}


def item_data():
    """{"classes": {class: [base types]}, "groups": {group: [base types]}} (assets/item_classes.json), and "class_of"
    and "leaf_of": {base type: its class, its category key}."""
    if not _ITEMS:
        with open(ITEM_CLASSES, encoding="utf-8") as f:
            _ITEMS.update(json.load(f))
        _ITEMS["class_of"] = {name: c for c, names in _ITEMS["classes"].items() for name in names}
        _ITEMS["leaf_of"] = {name: leaf.key for node in TREE for leaf in node.leaves() for name in names_in(leaf)}
    return _ITEMS


def names_in(node):
    """The base types a category holds (none for uniques and uncut gems: the filter cannot list those by name)."""
    if node.holds is None:
        return [name for child in node.children for name in names_in(child)]
    kind, *what = node.holds
    data = item_data()
    if kind == "class":
        return [name for c in what for name in data["classes"].get(c, [])]
    return list(data["groups"].get(what[0], [])) if kind == "group" else []


def leaf_of(name):
    """The category an item belongs to, or None."""
    key = item_data()["leaf_of"].get(name)
    return NODES[key] if key else None


def class_of(name):
    return item_data()["class_of"].get(name)


def clean_rules(rules):
    """The rules from config.json: {category key or "item:<base type>": {"state": a key of STATES, "rarity": [rarities]
    (left out: all the category's), "keep": [keys of KEEPS] (a Hide only)}}, without what is not known."""
    out = {}
    for key, rule in (rules.items() if isinstance(rules, dict) else ()):
        if not isinstance(rule, dict) or rule.get("state") not in dict(STATES):
            continue
        node = NODES.get(key)
        if node is None and not (key.startswith("item:") and re.fullmatch(r'[^"\n]+', key[5:])):
            continue
        node = node or leaf_of(key[5:]) or Node("", "")
        allowed, rarity, keep = node.rarities or (), rule.get("rarity"), rule.get("keep")
        kept = {"state": rule["state"]}
        if isinstance(rarity, list) and allowed and set(rarity) < set(allowed) and rarity:
            kept["rarity"] = [r for r in allowed if r in rarity]
        if rule["state"] == "hide" and isinstance(keep, list) and any(k in keep for k in node.keeps):
            kept["keep"] = [k for k in node.keeps if k in keep]
        out[key] = kept
    return out


def describe(rule):
    """The rule in words: "Hide", "Hide normal, magic"."""
    text = dict(STATES)[rule["state"]]
    return text + (" " + ", ".join(r.lower() for r in rule["rarity"]) if rule.get("rarity") else "")


def rules_from_old(hidden, lists, keep=False):
    """The rules for the settings of 1.3 and older: "Hide equipment" (keys normal, magic, rares), "Do not hide equipment
    with quality or sockets" (keep) and the "Always show or hide" list ({"name", "class", "show", "rarity"})."""
    old = {"any": NMR, "nmr": NMR, "nm": ("Normal", "Magic"), "normal": ("Normal",), "magic": ("Magic",),
           "rare": ("Rare",), "unique": ()}
    rules = {}
    rarity = [r for k, r in (("normal", "Normal"), ("magic", "Magic"), ("rares", "Rare"))
              if k in (hidden if isinstance(hidden, list) else ())]
    for key in ("weapons", "armour", "jewellery") if rarity else ():
        rules[key] = {"state": "hide", "rarity": rarity, "keep": list(KEEPS) if keep else []}
    for entry in lists if isinstance(lists, list) else ():
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            continue
        if entry.get("class"):
            key = next((n.key for n in NODES.values() if n.holds == ("class", entry["name"])), None)
        else:
            key = "item:" + entry["name"]
        wanted = old.get(entry.get("rarity"), NMR)
        if key and wanted:
            rules[key] = {"state": "highlight" if entry.get("show") else "hide", "rarity": list(wanted)}
    return clean_rules(rules)


class Region:
    """Items one rule applies to, as filter conditions: `classes` (Class ==), `bases` (BaseType ==), `patterns`
    (BaseType containing a text) or `unique`, and `rarities` (None: any). `keep`: words of KEEPS whose items a Hide
    leaves out; `extra`: more conditions (a Show of those items)."""

    def __init__(self, state, rank, rarities=None, look=None, classes=(), bases=(), patterns=(), unique=False,
                 equipment=False, key="", inside=(), keep=(), extra=()):
        self.state, self.rank, self.rarities, self.look = state, rank, rarities, look
        self.key, self.inside = key, set(inside)  # its rule's key; that and every category it is in
        self.top = False  # a Highlight no more specific rule overlaps: written once at the top of the filter
        self.classes, self.bases, self.patterns, self.unique = tuple(classes), tuple(bases), tuple(patterns), unique
        self.equipment, self.keep, self.extra = equipment, tuple(keep), tuple(extra)


def _parts(node, known, filter_classes):
    """(classes, bases, patterns, unique) a category holds; classes the filter does not name are listed by base type."""
    if node.holds is None:
        parts = [_parts(child, known, filter_classes) for child in node.children]
        return ([c for p in parts for c in p[0]], [b for p in parts for b in p[1]], [t for p in parts for t in p[2]],
                any(p[3] for p in parts))
    kind, *what = node.holds
    if kind == "unique":
        return [], [], [], True
    if kind == "pattern":
        return [], [], list(what), False
    if kind == "class":
        classes = [c for c in what if c in filter_classes]
        bases = [b for c in what if c not in filter_classes for b in item_data()["classes"].get(c, [])]
    else:
        classes, bases = [], names_in(node)
    return classes, [b for b in bases if known is None or b in known], [], False


def regions(rules, known=None, filter_classes=None):
    """The rules as Regions, the most specific first (the first one that fits an item decides). `known`: base types the
    game knows (others are left out: one unknown name keeps the game from loading the filter)."""
    rules = clean_rules(rules)
    filter_classes = known_names()[1] if filter_classes is None else filter_classes

    def ruled_above(node):
        node = node.parent if node else None
        while node:
            if rules.get(node.key, {}).get("state", "neversink") != "neversink":
                return True
            node = node.parent
        return False

    out = []
    for key, rule in rules.items():
        if key.startswith("item:"):
            name, leaf = key[5:], leaf_of(key[5:])
            if known is not None and name not in known or leaf is None:
                continue
            node, rank, targets = leaf, 0, [(leaf, ([], [name], [], False))]
            above = rules.get(leaf.key, {}).get("state", "neversink") != "neversink" or ruled_above(leaf)
            inside = {key, leaf.key}
        else:
            node = NODES[key]
            rank, above, inside = 100 - node.depth(), ruled_above(node), {key}
            kinds = {}  # its classes by what they differ in (Other: flasks with rarities, gold without)
            for leaf in node.leaves():
                kinds.setdefault((leaf.rarities, leaf.look, leaf.equipment, leaf.keeps), []).append(leaf)
            targets = []
            for leaves in kinds.values():
                parts = [_parts(leaf, known, filter_classes) for leaf in leaves]
                targets.append((leaves[0], ([c for p in parts for c in p[0]], [b for p in parts for b in p[1]],
                                            [t for p in parts for t in p[2]], any(p[3] for p in parts))))
        up = node.parent
        while up:
            inside.add(up.key)
            up = up.parent
        if rule["state"] == "neversink" and not above:
            continue  # nothing to undo
        for leaf, (classes, bases, patterns, unique) in targets:
            rarities = tuple(rule.get("rarity") or leaf.rarities or ()) or None
            keep = tuple(KEEPS[k] for k in rule.get("keep", ()) if k in leaf.keeps)
            looks = [(rule["state"], rarities, leaf.look, ())]
            if rule["state"] == "show" and leaf.look is None:  # equipment: the look of its rarity
                looks = [("show", (r,), EQUIPMENT_LOOK[r], ()) for r in rarities]
            # a Hide that keeps items with quality or sockets shows them first (also where NeverSink hides them)
            looks[:0] = [("show", rarities, "quality" if leaf.equipment else leaf.look, (f"{word} >= 1",))
                         for word in keep]
            for state, rarity, look, extra in looks:
                for kind in ("classes", "bases", "patterns", "unique"):
                    what = {"classes": classes, "bases": bases, "patterns": patterns, "unique": unique}[kind]
                    if what:
                        out.append(Region(state, rank, rarity, look, equipment=leaf.equipment, key=key, inside=inside,
                                          keep=keep if state == "hide" else (), extra=extra, **{kind: what}))
    out.sort(key=lambda r: r.rank)
    for i, region in enumerate(out):
        region.top = region.state == "highlight" and not any(region.key in e.inside and e.key != region.key
                                                              for e in out[:i])
    return out


def top_blocks(rules, looks):
    """The Highlights written once at the top (Region.top)."""
    return "".join(own_block("always", intersect("\tRarity Unique\n" if region.unique else "", region), looks)
                   for region in rules if region.top)


_LINE = re.compile(r"^[ \t]+(\w+)\b[ \t]*(.*?)[ \t]*$")


def _names(rest):
    """(exact, [names]) of a Class or BaseType condition; None for an operator this does not know."""
    m = re.fullmatch(r'(==)?[ \t]*((?:"[^"]*"[ \t]*)+)', rest)
    return (bool(m.group(1)), re.findall(r'"([^"]+)"', m.group(2))) if m else None


def _quoted(names):
    return " ".join(f'"{n}"' for n in names)


def _zero_ok(rest):
    """Can an item with 0 match this Quality or Sockets condition."""
    m = re.fullmatch(r"(==|=|>=|<=|<|>)?[ \t]*(\d+)", rest)
    if not m:
        return True
    sign, n = m.group(1) or "==", int(m.group(2))
    return {"==": n == 0, "=": n == 0, ">=": n <= 0, ">": False, "<=": True, "<": n > 0}[sign]


def intersect(body, region, keep=()):
    """The conditions of a block narrowed to the region's items ([lines] without the actions), or None when none of its
    items is in the region. `keep` (words of KEEPS, for a Hide): items with quality or sockets are left out."""
    lines, cls, base, rarity = [], None, None, None
    for line in body.splitlines():
        m = _LINE.match(line)
        if not m or m.group(1).startswith("#") or m.group(1) in (*ACTIONS, "SetTextColor", "Continue"):
            continue
        word, rest = m.groups()
        if word in ("Class", "BaseType"):
            parsed = _names(rest)
            if parsed is None:
                return None
            if word == "Class":
                cls = parsed
            else:
                base = parsed
        elif word == "Rarity":
            if not re.fullmatch(r"(\w+ ?)+", rest):
                return None
            rarity = rest.split()
        else:
            lines.append(f"{word} {rest}".rstrip())
    fits = lambda value, cond: value in cond[1] if cond[0] else any(s in value for s in cond[1])
    if region.unique and (rarity is None or "Unique" not in rarity):
        return None  # NeverSink always asks for uniques by rarity
    if region.classes:
        kept = [c for c in region.classes if cls is None or fits(c, cls)]
        if not kept:
            return None
        if base and base[0]:  # only the names of these classes (a shorter copy, none for a block of others)
            names = [b for b in base[1] if class_of(b) in kept]
            if not names:
                return None
            base = (True, names)
        cls = (True, kept)
    elif region.bases:
        def fits_class(name):  # a class the filter does not name cannot be in its list of classes
            c = class_of(name)
            return cls is None or c is not None and fits(c, cls)

        kept = [b for b in region.bases if (base and base[0] and b in base[1]) or (
            (base is None or not base[0] and fits(b, base)) and fits_class(b))]
        if not kept:
            return None
        base = (True, kept)
    elif region.patterns:
        if base is None:
            base = (False, list(region.patterns))
        elif base[0]:
            base = (True, [n for n in base[1] if any(p in n for p in region.patterns)])
        else:
            base = (False, sorted({p for p in region.patterns if any(s in p for s in base[1])}
                                  | {s for s in base[1] if any(p in s for p in region.patterns)}))
        if not base[1]:
            return None
    wanted = ("Unique",) if region.unique else region.rarities
    if wanted:
        rarity = [r for r in RARITY_ORDER if r in wanted and (rarity is None or r in rarity)]
        if not rarity:
            return None
    for word in keep:
        if any(l.split()[0] == word and not _zero_ok(l.split(None, 1)[1]) for l in lines):
            return None
        lines = [l for l in lines if l.split()[0] != word] + [f"{word} 0"]
    lines += region.extra
    head = [f"Class {'== ' if cls[0] else ''}{_quoted(cls[1])}"] if cls else []
    head += [f"BaseType {'== ' if base[0] else ''}{_quoted(base[1])}"] if base else []
    head += [f"Rarity {' '.join(rarity)}"] if rarity else []
    return head + lines


def own_block(key, conditions, looks):
    """A Show block of the program's own, in the look of its group."""
    text, back, border, size = LOOKS[key]
    actions = next(a for k, _, a in OWN_GROUPS if k == key)
    body = "".join(f"\t{c}\n" for c in conditions) + f"\tSetFontSize {size}\n"
    for name, color in (("SetTextColor", text), ("SetBorderColor", border), ("SetBackgroundColor", back)):
        body += f"\t{name} {' '.join(map(str, rgb(color)))} 255\n"
    look = looks.get(key, {})
    return f"Show # Nekoro {key}\n{restyle(body + actions, look, usual_text(key, look))}\n"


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


def build(source, looks=None, show_hidden=False, volume=100, own="", rules=()):
    """The filter text with the groups' looks ({group key: look}, see restyle), hidden items shown small, every sound at
    `volume` percent, the program's own blocks (`own`) first, and the user's `rules` (Regions, the most specific first).
    The game takes the first block that fits an item, so each rule is written just before every block of NeverSink's
    that it changes, as a copy of it for the rule's items only: Hide before what NeverSink shows (not its most valuable
    drops and special equipment), Show before what it hides, Highlight
    before everything, and NeverSink (a rule that undoes one of a wider category) as the block itself."""
    looks = clean_looks(looks)
    plain = any(GAME in look.values() for look in looks.values())

    def shrunk(head, body):
        look = looks.get("small", {})
        return f"Show{head}\n{set_sound(small(body, look), look, volume)}"

    def styled(key, head, body):
        look = looks.get(key, {})
        if look:
            body = restyle(body, look, usual_text(key, look))
        return f"Show{head}\n{set_sound(body, look, volume)}"

    def change(kind, head, body):
        key = group_of(kind, head, body)
        if key is None:
            if plain and is_decorator(body):  # or its colours would stay on the items the game is to draw
                body = restyle(body, dict.fromkeys((*PARTS, "size"), GAME))
            return f"{kind}{head}\n{set_sound(body, {}, volume)}"
        if key == "small":
            return shrunk(head, body) if show_hidden else f"{kind}{head}\n{set_sound(body, {}, volume)}"
        if key == "normal" and rarities(body) == ["Normal", "Magic"] and (looks.get("normal") or looks.get("magic")):
            return "\n".join(styled(k, head, with_rarity(body, r)) for k, r in (("normal", "Normal"), ("magic", "Magic")))
        return styled(key, head, body)

    def copies(kind, head, body):
        """The rules' blocks to put before this one of NeverSink's."""
        group = group_of(kind, head, body)
        states = []
        short = " # " + " ".join(w for w in head.split() if w.startswith(("$type->", "$tier->", "!")))  # what group_of reads
        actions = "".join(l + "\n" for l in body.splitlines()
                          if l.split() and l.split()[0] in (*ACTIONS, "SetTextColor"))
        out = []
        for region in rules:
            state = region.state
            if region.top:
                continue
            if (state == "hide" and (kind == "Hide" or group in (None, "top", "special"))
                    or state == "show" and group != "small"):
                state = "neversink"  # as NeverSink has it here; it still keeps a wider rule from these items
            lines = intersect(body, region, region.keep if state == "hide" else ())
            if lines is None:
                continue
            conditions = "".join(f"\t{l}\n" for l in lines)
            if state == "neversink":
                out.append(change(kind, short, conditions + actions))
            elif state == "hide":
                out.append(shrunk(short, conditions + actions) if show_hidden else hide(short, conditions + actions))
            elif state == "show":
                text, back, border, size = LOOKS[region.look]
                look = looks.get(region.look, {})
                block = conditions + f"\tSetFontSize {size}\n" + "".join(
                    f"\t{name} {' '.join(map(str, rgb(color)))} 255\n"
                    for name, color in (("SetTextColor", text), ("SetBorderColor", border), ("SetBackgroundColor", back))
                    if color)
                out.append(f"Show # Nekoro show\n" + set_sound(restyle(block, look, usual_text(region.look, look)),
                                                                     look, volume))
            else:
                out.append(set_sound_block(own_block("always", lines, looks), looks.get("always", {}), volume))
            states.append((state, region))
        # a copy as NeverSink has it is needed only before a copy of a wider rule (a category it is in)
        return [text for i, (text, (state, region)) in enumerate(zip(out, states))
                if state != "neversink" or any(s != "neversink" and r.key in region.inside and r.key != region.key
                                               for s, r in states[i + 1:])]

    def each(m):
        kind, head, body = m.groups()
        if is_decorator(body):
            return change(kind, head, body)
        return "\n".join([*(copies(kind, head, body) if rules else ()), change(kind, head, body)])

    own = top_blocks(rules, looks) + own
    if own:
        own = BLOCK.sub(lambda m: f"{m.group(1)}{m.group(2)}\n" + set_sound(
            m.group(3), looks.get(m.group(2).split()[-1], {}), volume), own) + "\n"
    return own + BLOCK.sub(each, source)


def set_sound_block(block, look, volume):
    """set_sound for a whole block with its first line."""
    first, _, body = block.partition("\n")
    return f"{first}\n{set_sound(body, look, volume)}"


def _read(name):
    with open(os.path.join(FILES, name), encoding="utf-8-sig") as f:
        return f.read()


def version():
    return _read("version.txt").strip()


def make(looks=None, show_hidden=False, volume=100, own="", rules=(), gone=()):
    """Every strictness version: {file name: text}, each with a note on where it comes from and NeverSink's licence."""
    licence = "\n".join(("# " + line).rstrip() for line in _read("LICENSE").strip().splitlines())
    return {name + ".filter": f"{MARK}: saving there again replaces this file.\n"
                              f"# Based on NeverSink's filter for Path of Exile 2, version {version()}, {label}, changed "
                              f"by the program.\n#\n{licence}\n\n"
                              + build(without(_read(source + ".filter"), gone), looks, show_hidden, volume, own, rules)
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
