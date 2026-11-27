"""Matches item modifier lines to trade site stat ids and picks default search filters."""
import math
import re
from dataclasses import dataclass

NUMBER_RE = re.compile(r"[+-]?\d+(?:\.\d+)?")
SWAPS = [("reduced", "increased"), ("less", "more")]
FALLBACK_TO_EXPLICIT = ("fractured", "desecrated", "crafted", "corruption")
KIND_GROUPS = {"corruption": "enchant"}  # trade site lists corruption enhancements as enchants
EXPLICIT_KINDS = ("explicit", "fractured", "desecrated", "crafted")

FIRE, COLD, LIGHTNING, ALL_ELE = "stat_3372524247", "stat_4220027924", "stat_1671376347", "stat_2901986750"
PSEUDO_ELE = "pseudo.pseudo_total_elemental_resistance"


@dataclass
class Stat:
    text: str
    stat_id: str = None
    value: float = None
    kind: str = "explicit"
    affix: str = None
    tier: int = None
    checked: bool = False
    min: float = None
    low: float = None  # roll range of value (advanced copy only)
    high: float = None
    auto: bool = False  # checked because of a good roll (uniques)

    @property
    def roll(self):
        """0 = worst roll, 1 = best; None without a range."""
        if self.value is None or self.low is None or self.high is None or self.high <= self.low:
            return None
        return min(1.0, max(0.0, (self.value - self.low) / (self.high - self.low)))

    @property
    def tag(self):
        if self.kind == "pseudo":
            return "Total"
        if self.kind in ("implicit", "rune", "enchant", "corruption"):
            return {"implicit": "Impl", "rune": "Rune", "enchant": "Ench", "corruption": "Corr"}[self.kind]
        letter = {"prefix": "P", "suffix": "S"}.get(self.affix, "")
        tier = f"T{self.tier}" if self.tier is not None else ""
        extra = {"fractured": " Frac", "desecrated": " Des", "crafted": " Craft"}.get(self.kind, "")
        return (f"{letter} {tier}".strip() + extra).strip()


def normalize(template):
    template = re.sub(r"\s*\n\s*", "\n", template)
    template = re.sub(r"[+-]?#", "#", template)
    return re.sub(r"[ \t]+", " ", template).strip()


def to_template(line):
    return normalize(NUMBER_RE.sub("#", line))


class StatMatcher:
    def __init__(self, stats_json):
        self.index = {}  # group -> {template: stat_id}
        self.text = {}  # stat_id -> trade text
        for group in stats_json["result"]:
            table = self.index.setdefault(group["id"], {})
            for entry in group["entries"]:
                if "option" in entry:
                    continue
                table.setdefault(normalize(entry["text"]), entry["id"])
                self.text[entry["id"]] = entry["text"]

    def _lookup(self, group, template, local):
        table = self.index.get(group, {})
        if local and template + " (Local)" in table:
            return table[template + " (Local)"]
        return table.get(template)

    def match_line(self, line, kind, local):
        """Returns (stat_id, value) or (None, None)."""
        numbers = [float(n) for n in NUMBER_RE.findall(line)]
        if not numbers:
            value = None
        elif line.startswith("Adds ") and len(numbers) >= 2:
            value = (numbers[0] + numbers[1]) / 2
        else:
            value = numbers[0]
        group = KIND_GROUPS.get(kind, kind)
        groups = [group] + (["explicit"] if kind in FALLBACK_TO_EXPLICIT else [])
        for group in groups:
            template = to_template(line)
            stat_id = self._lookup(group, template, local)
            if stat_id:
                return stat_id, value
            for word, replacement in SWAPS:
                if re.search(rf"\b{word}\b", template):
                    swapped = re.sub(rf"\b{word}\b", replacement, template)
                    stat_id = self._lookup(group, swapped, local)
                    if stat_id:
                        return stat_id, -value if value is not None else None
            stat_id = self._lookup(group, normalize(line), local)  # fixed numbers in the text
            if stat_id:
                return stat_id, None
            for plural in re.finditer(r"\b\w+(s)\b", template):  # game: "2 Charm Slots", trade: "# Charm Slot"
                singular = template[: plural.start(1)] + template[plural.end(1):]
                stat_id = self._lookup(group, singular, local)
                if stat_id:
                    return stat_id, value
        return None, None

    def match_item(self, item):
        local = (item.category or "").startswith(("weapon", "armour"))
        stats = []
        for mod in item.mods:
            i = 0
            while i < len(mod.lines):
                line = mod.lines[i]
                stat_id, value = self.match_line(line, mod.kind, local)
                used = 1
                if stat_id is None and i + 1 < len(mod.lines):
                    joined = line + "\n" + mod.lines[i + 1]
                    stat_id, value = self.match_line(joined, mod.kind, local)
                    if stat_id:
                        line, used = line + " / " + mod.lines[i + 1], 2
                ranges = [r for k in range(i, i + used) if k < len(mod.ranges) for r in mod.ranges[k]]
                low, high = value_range(line, ranges, value)
                stats.append(Stat(line, stat_id, value, mod.kind, mod.affix, mod.tier, low=low, high=high))
                i += used
        add_pseudo(stats)
        return stats


def value_range(line, ranges, value):
    """Roll range in the same units as the matched value ("Adds # to #" = average of both numbers)."""
    if not ranges or value is None:
        return None, None
    if line.startswith("Adds ") and len(ranges) >= 2:
        low, high = (ranges[0][0] + ranges[1][0]) / 2, (ranges[0][1] + ranges[1][1]) / 2
    else:
        low, high = ranges[0]
    low, high = min(low, high), max(low, high)
    if value < 0 <= low:  # "reduced" searched as negative "increased"
        low, high = -high, -low
    return low, high


def add_pseudo(stats):
    total, count = 0.0, 0
    for s in stats:
        if not s.stat_id or s.value is None:
            continue
        suffix = s.stat_id.split(".", 1)[1]
        if suffix in (FIRE, COLD, LIGHTNING):
            total, count = total + s.value, count + 1
        elif suffix == ALL_ELE:
            total, count = total + 3 * s.value, count + 1
    if count >= 2:
        stats.insert(0, Stat(f"+{total:g}% total Elemental Resistance", PSEUDO_ELE, total, "pseudo"))


GOOD_ROLL = 0.75  # uniques: a mod rolled in the top quarter of its range is searched for...
ROLL_SLACK = 0.25  # ...counting listings down to a quarter of the range below this roll


def unique_defaults(stats):
    """A unique's price depends on its rolls: good rolls are checked, so the price is that of copies at least
    about as good. Mods without a range (normal Ctrl+C, fixed values) stay unchecked."""
    for s in stats:
        roll = s.roll
        if not s.stat_id or s.kind != "explicit" or roll is None or s.low < 0:
            continue
        lowest = max(s.low, s.value - ROLL_SLACK * (s.high - s.low))
        whole = all(float(x).is_integer() for x in (s.value, s.low, s.high))
        s.min = math.floor(lowest) if whole else math.floor(lowest * 10) / 10
        if roll >= GOOD_ROLL:
            s.checked = s.auto = True


def default_min(value, percent):
    if value is None or value <= 0:
        return None
    scaled = value * percent / 100
    if value != int(value):
        return round(scaled, 1)
    if value < 10:  # small values like +2 skill levels: every point matters
        return int(value)
    return math.floor(scaled)


def apply_defaults(item, stats, percent):
    for s in stats:
        s.min = default_min(s.value, percent)
        s.checked = False
    if item.rarity == "Unique":
        unique_defaults(stats)
        return
    has_pseudo = any(s.kind == "pseudo" for s in stats)
    explicit = [s for s in stats if s.stat_id and s.kind in EXPLICIT_KINDS]
    if has_pseudo:
        res_ids = (FIRE, COLD, LIGHTNING, ALL_ELE)
        explicit = [s for s in explicit if s.stat_id.split(".", 1)[1] not in res_ids]
        for s in stats:
            if s.kind == "pseudo":
                s.checked = True
    if item.has_tiers:
        chosen = [s for s in explicit if s.tier is not None and s.tier <= 3]
        if not chosen:
            chosen = sorted((s for s in explicit if s.tier is not None), key=lambda s: s.tier)[:3]
    else:
        chosen = explicit
    for s in chosen:
        s.checked = s.value is None or s.value > 0
