"""Builds a regex for the in-game stash and vendor search (Path of Exile 2 accepts regex there).

The text is only copied to the clipboard; the user pastes it in game with Ctrl+V.
Stash search rules: a quoted term may be a regex, "a|b" matches either, "a" "b" (space) needs both.
"""
import re

MAX_LENGTH = 250  # the game cuts longer search texts

# (group, label, mod text as the game shows it, # = the number). Checked against the trade site's stat list
# (there without the leading "+") in tests/test_regex.py.
PRESETS = [
    ("Life and defence", "Life", "+# to maximum Life"),
    ("Life and defence", "Energy Shield", "+# to maximum Energy Shield"),
    ("Life and defence", "Mana", "+# to maximum Mana"),
    ("Life and defence", "Spirit", "+# to Spirit"),
    ("Resistances", "Fire resistance", "+#% to Fire Resistance"),
    ("Resistances", "Cold resistance", "+#% to Cold Resistance"),
    ("Resistances", "Lightning resistance", "+#% to Lightning Resistance"),
    ("Resistances", "Chaos resistance", "+#% to Chaos Resistance"),
    ("Resistances", "All elemental res.", "+#% to all Elemental Resistances"),
    ("Speed", "Movement speed", "#% increased Movement Speed"),
    ("Speed", "Attack speed", "#% increased Attack Speed"),
    ("Speed", "Cast speed", "#% increased Cast Speed"),
    ("Damage", "Physical damage %", "#% increased Physical Damage"),
    ("Damage", "Spell damage %", "#% increased Spell Damage"),
    ("Damage", "Critical hit chance %", "#% increased Critical Hit Chance"),
    ("Skill levels", "All skills", "+# to Level of all Skills"),
    ("Skill levels", "Spell skills", "+# to Level of all Spell Skills"),
    ("Skill levels", "Projectile skills", "+# to Level of all Projectile Skills"),
    ("Skill levels", "Melee skills", "+# to Level of all Melee Skills"),
    ("Skill levels", "Minion skills", "+# to Level of all Minion Skills"),
    ("Attributes and loot", "Strength", "+# to Strength"),
    ("Attributes and loot", "Dexterity", "+# to Dexterity"),
    ("Attributes and loot", "Intelligence", "+# to Intelligence"),
    ("Attributes and loot", "All attributes", "+# to all Attributes"),
    ("Attributes and loot", "Item rarity", "#% increased Rarity of Items found"),
]


def _digits_from(d):
    """Regex for one digit d..9."""
    return r"\d" if d == 0 else "9" if d == 9 else f"[{d}-9]"


def at_least(n, max_digits=3):
    """Regex for a whole number >= n, up to max_digits digits (mod values in PoE 2 stay below 1000).
    Used as a substring match: every alternative starts with a non-zero digit or the full prefix of n,
    so a match inside a bigger number still means that number is >= n."""
    if n <= 0:
        return r"\d"
    s = str(n)
    parts = []
    for i, ch in enumerate(s):
        d = int(ch)
        rest = r"\d" * (len(s) - i - 1)
        if set(s[i + 1:]) <= {"0"}:  # the rest of n is zeros: this digit or more, any digits after
            parts.append(s[:i] + _digits_from(d) + rest)
            break
        if d < 9:
            parts.append(s[:i] + _digits_from(d + 1) + rest)
    for length in range(len(s) + 1, max_digits + 1):  # longer numbers
        parts.append("[1-9]" + r"\d" * (length - 1))
    return parts[0] if len(parts) == 1 else "(" + "|".join(parts) + ")"


def term(text, minimum=None):
    """One search term for a mod text: the text after the number, with a number pattern when a minimum is set."""
    after = text.split("#", 1)[1]
    if not minimum or minimum <= 0:
        return after.strip()
    return at_least(int(minimum)) + after


def build(chosen, need_all=False):
    """chosen: [(mod text, minimum or None)]. Any one of them (default) or all of them must match."""
    terms = [term(text, minimum) for text, minimum in chosen]
    if not terms:
        return ""
    if need_all:
        return " ".join(f'"{t}"' for t in terms)
    return '"' + "|".join(terms) + '"'


def matches(search, item_text):
    """How the game applies a built search to an item's text (for tests): every quoted term must match."""
    return all(re.search(t, item_text, re.IGNORECASE) for t in re.findall(r'"([^"]*)"', search))
