"""Parses the text Path of Exile 2 puts in the clipboard (Ctrl+C or Ctrl+Alt+C on an item)."""
import re
from dataclasses import dataclass, field

SEPARATOR = "--------"
KIND_MARKERS = ("implicit", "rune", "enchant", "crafted", "fractured", "desecrated")
MARKER_RE = re.compile(r"\s+\((" + "|".join(KIND_MARKERS) + r")\)$")
# roll range after a value: 41(30-50), or the one fixed value of a mod changed since: 59(50)
RANGE_RE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(?<=\d)\((-?\d+(?:\.\d+)?)\)")
WAYSTONE_RE = re.compile(r"Waystone \(Tier (\d+)\)")  # since 1.0 the tier is only in the name
# Targes and Crest Shields are in no trade category (0 listings in armour.shield): searched by their base
NO_CATEGORY_RE = re.compile(r"(?:(?:Runeforged|Runemastered) )?\S+ (?:Targe|Crest Shield)\b")
SKILL_RE = re.compile(r"Grants Skill: Level \d+ ")
UNUSABLE = "You cannot use this item."  # stands before the name, in a section of its own
USAGE_LINES = ("Can be used in a ", "Place into an allocated Jewel Socket", "Right click to ")  # not mods
NOTE_RE = re.compile(r"\s+—\s+Unscalable Value$")  # advanced copy note on some unique mods
MARKUP_RE = re.compile(r"\[([^\]|]*)\|([^\]]*)\]")
MARKUP_SIMPLE_RE = re.compile(r"\[([^\]|]*)\]")
STATUS_LINES = {
    "Corrupted", "Unidentified", "Mirrored", "Sanctified", "Split", "Twice Corrupted",
    "Unmodifiable", "Fractured Item", "Desecrated Item",
}

# Item Class text -> trade category. Checked in order, first match wins.
CATEGORIES = [
    ("body armour", "armour.chest"), ("helmet", "armour.helmet"), ("glove", "armour.gloves"),
    ("boot", "armour.boots"), ("crest shield", None), ("shield", "armour.shield"), ("foci", "armour.focus"),
    ("focus", "armour.focus"), ("buckler", "armour.buckler"), ("quiver", "armour.quiver"),
    ("amulet", "accessory.amulet"), ("ring", "accessory.ring"), ("belt", "accessory.belt"),
    ("jewel", "jewel"), ("charm", "flask.charm"), ("life flask", "flask.life"),
    ("mana flask", "flask.mana"), ("wand", "weapon.wand"), ("sceptre", "weapon.sceptre"),
    ("quartersta", "weapon.warstaff"), ("staves", "weapon.staff"), ("staff", "weapon.staff"),
    ("crossbow", "weapon.crossbow"), ("bow", "weapon.bow"), ("one hand mace", "weapon.onemace"),
    ("two hand mace", "weapon.twomace"), ("spear", "weapon.spear"), ("flail", "weapon.flail"),
    ("claw", "weapon.claw"), ("dagger", "weapon.dagger"), ("one hand sword", "weapon.onesword"),
    ("two hand sword", "weapon.twosword"), ("one hand axe", "weapon.oneaxe"),
    ("two hand axe", "weapon.twoaxe"), ("talisman", "weapon.talisman"), ("trap", "weapon.trap"),
    ("waystone", "map.waystone"), ("tablet", "map.tablet"), ("relic", "sanctum.relic"),
    ("omen", "currency.omen"), ("soul core", "currency.soulcore"), ("idol", "currency.idol"),
    ("support gem", "gem.supportgem"), ("meta gem", "gem.metagem"), ("skill gem", "gem.activegem"),
]


@dataclass
class Mod:
    """One modifier block: a single line, or several lines under one advanced-copy header."""

    lines: list
    kind: str = "explicit"
    ranges: list = field(default_factory=list)  # per line: [(low, high), ...] from advanced copy
    affix: str = None  # "prefix" / "suffix"
    tier: int = None
    name: str = None


@dataclass
class Item:
    raw: str
    item_class: str = ""
    rarity: str = ""
    name: str = ""
    base: str = None
    item_level: int = None
    quality: int = None
    gem_level: int = None
    waystone_tier: int = None
    stack_size: int = None
    corrupted: bool = False
    unidentified: bool = False
    has_tiers: bool = False
    mods: list = field(default_factory=list)

    @property
    def category(self):
        cls = self.item_class.lower()
        for key, cat in CATEGORIES:
            if key in cls:
                return cat
        return None

    @property
    def is_currency_like(self):
        return self.rarity == "Currency" or "stackable" in self.item_class.lower()


def clean_line(line):
    """Returns (text, kind marker or None, roll ranges)."""
    line = MARKUP_RE.sub(r"\2", line)
    line = MARKUP_SIMPLE_RE.sub(r"\1", line)
    ranges = [(float(a or one), float(b or one)) for a, b, one in RANGE_RE.findall(line)]
    line = RANGE_RE.sub("", line).replace("()", "")
    line = NOTE_RE.sub("", line)
    kind = None
    while True:
        m = MARKER_RE.search(line)
        if not m:
            break
        kind = kind or m.group(1)
        line = line[: m.start()]
    line = line.strip()
    if SKILL_RE.match(line):
        kind = "skill"
    return line, kind, ranges


def parse_header(line):
    text = line.strip("{} ")
    mod = Mod(lines=[])
    if "Prefix Modifier" in text:
        mod.affix = "prefix"
    elif "Suffix Modifier" in text:
        mod.affix = "suffix"
    if "Implicit" in text:
        mod.kind = "implicit"
    if "Corruption" in text:
        mod.kind = "corruption"
    for kind in ("desecrated", "fractured", "crafted", "enchant"):
        if kind in text.lower():
            mod.kind = kind
    m = re.search(r"\((?:Tier|Rank):\s*(\d+)\)", text)
    if m:
        mod.tier = int(m.group(1))
    m = re.search(r'"([^"]+)"', text)
    if m:
        mod.name = m.group(1)
    return mod


def _int(text):
    m = re.search(r"\d[\d,]*", text)
    return int(m.group(0).replace(",", "")) if m else None


def parse_item(text):
    text = text.replace("\r", "").strip()
    lines = text.split("\n")
    if not lines or not lines[0].startswith("Item Class:"):
        return None
    sections, current = [], []
    for line in lines:
        if line.strip() == SEPARATOR:
            sections.append(current)
            current = []
        elif line.strip():
            current.append(line.strip())
    sections.append(current)

    item = Item(raw=text)
    names = []
    if any(line.startswith(UNUSABLE) for line in sections[0]):
        sections[0] = [line for line in sections[0] if not line.startswith(UNUSABLE)]
        if len(sections[0]) <= 2 and len(sections) > 1:  # only class and rarity: the names are in the next one
            sections[0] += sections.pop(1)
    for line in sections[0]:
        if line.startswith("Item Class:"):
            item.item_class = line.split(":", 1)[1].strip()
        elif line.startswith("Rarity:"):
            item.rarity = line.split(":", 1)[1].strip()
        else:
            names.append(line)
    if item.rarity in ("Rare", "Unique") and len(names) >= 2:
        item.name, item.base = names[0], names[1]
    elif names:
        item.name = names[0]
        if item.rarity in ("Normal", "Gem", "Currency", "Unique") or len(names) == 1 and item.rarity == "Rare":
            item.base = names[-1]
            if item.rarity == "Normal" and item.base.startswith("Superior "):  # normal items with quality
                item.base = item.base[len("Superior "):]

    if item.base is None and (m := NO_CATEGORY_RE.search(item.name)):
        item.base = m.group()
    m = WAYSTONE_RE.search(item.base or item.name)
    if m:
        item.waystone_tier = int(m.group(1))

    mods_start = None
    for i, sec in enumerate(sections[1:], start=1):
        for line in sec:
            if line.startswith("Item Level:"):
                item.item_level = _int(line)
                mods_start = i + 1
            elif line.startswith("Quality:"):
                item.quality = _int(line)
            elif line.startswith("Level:") and item.rarity == "Gem":
                item.gem_level = _int(line)
            elif line.startswith("Waystone Tier:"):
                item.waystone_tier = _int(line)
            elif line.startswith("Stack Size:"):
                item.stack_size = _int(line.split(":", 1)[1].split("/")[0])
            elif line == "Corrupted":
                item.corrupted = True
            elif line == "Unidentified":
                item.unidentified = True

    if mods_start is None or item.rarity in ("Gem", "Currency"):
        return item

    explicit_seen = False  # uniques: sections after the unique mods are flavour text and equip notes
    for sec in sections[mods_start:]:
        if all(line in STATUS_LINES or line.startswith("Note:") for line in sec):
            continue
        if item.rarity == "Unique" and explicit_seen and not any(
                line.startswith("{") or any(c.isdigit() for c in line) for line in sec):
            continue
        block = None  # Mod collecting lines without a header (normal copy)
        mod = None  # Mod opened by an advanced-copy header
        for line in sec:
            if line in STATUS_LINES or line.startswith(("Note:", *USAGE_LINES)):
                continue
            if line.startswith("{") and line.endswith("}"):
                mod = parse_header(line)
                item.has_tiers = item.has_tiers or mod.tier is not None
                item.mods.append(mod)
                continue
            clean, kind, ranges = clean_line(line)
            if not clean:
                continue
            if mod is not None:
                mod.lines.append(clean)
                mod.ranges.append(ranges)
                if kind and mod.kind == "explicit":
                    mod.kind = kind
                continue
            kind = kind or "explicit"
            if block is None or block.kind != kind:
                block = Mod(lines=[], kind=kind)
                item.mods.append(block)
            block.lines.append(clean)
            block.ranges.append(ranges)
        if any(m.kind == "explicit" for m in item.mods if m.lines):
            explicit_seen = True
    item.mods = [m for m in item.mods if m.lines]
    return item
