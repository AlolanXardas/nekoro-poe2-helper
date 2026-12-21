"""Offline checks of items copied since PoE2 1.0. Run: python -I tests/test_items_1_0.py"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro.data import Prices
from nekoro.item import parse_item
from nekoro.matcher import StatMatcher, apply_defaults
from nekoro.trade import Options, build_query

with open(os.path.join(ROOT, "cache", "stats.json"), encoding="utf-8") as f:
    matcher = StatMatcher(json.load(f))


def load(text):
    item = parse_item(text)
    stats = matcher.match_item(item)
    apply_defaults(item, stats, 85)
    return item, stats, build_query(item, stats, Options())["query"]


def make(cls, rarity, names, mods, pre=""):
    return load(f"Item Class: {cls}\nRarity: {rarity}\n{pre}{names}\n--------\nItem Level: 70\n--------\n{mods}")


def one(line, cls="Belts"):
    item, stats, _ = make(cls, "Unique", "Name\nBase", line)
    assert len(stats) == 1, [s.text for s in stats]
    return stats[0]


# waystones: tier from the name, own rarity, no mod checked, the usage text is not a mod
with open(os.path.join(ROOT, "tests", "samples", "waystone_rare_1_0.txt"), encoding="utf-8") as f:
    item, stats, query = load(f.read())
assert item.waystone_tier == 15 and len(stats) == 4 and not any(s.checked for s in stats)
assert query["filters"]["map_filters"]["filters"]["map_tier"] == {"min": 15, "max": 15}
assert query["filters"]["type_filters"]["filters"]["rarity"] == {"option": "rare"}
item, _, _ = make("Waystones", "Magic", "Destructive Waystone (Tier 1) of Overpowering", "+20% Monster Elemental Resistances")
assert item.waystone_tier == 1

# fixed numbers, changed fixed values, mods the trade site has the other way round
s = one("Gain 6(4-8) Rage when any Life Flask effect ends if you have at least 200 Strength")
assert (s.stat_id, s.value, s.low, s.high) == ("explicit.stat_3342433734", 6, 4, 8), s
s = one("86(100)% increased Flask Charges gained")
assert (s.stat_id, s.value, s.roll) == ("explicit.stat_1836676211", 86, None), s
s = one("59(50)% increased Flask Charges used")
assert (s.stat_id, s.value, s.checked) == ("explicit.stat_644456512", -59, False), s
s = one("Using a Mana Flask grants Guard equal to 100% of Flask's recovery amount for 4 seconds")
assert (s.stat_id, s.value) == ("explicit.stat_2777675751", 100), s
s = one("Your Totems Ignite Enemies within a radius of 2 metres as though dealing Base Fire Damage equal to 174% of their maximum Life")
assert (s.stat_id, s.value) == ("explicit.stat_4014597130", 174), s
s = one("Passives in Radius of Oasis() can be Allocated\nwithout being connected to your tree", "Jewels")
assert s.stat_id == "explicit.stat_2422708892|25100", s
s = one("Grants Skill: Level 14 Unleash", "Staves")
assert (s.stat_id, s.value, s.checked, s.tag) == ("skill.unleash", 14, False, "Skill"), s
s = one("+40(36-40)% to Lightning Resistance")
assert (s.stat_id, s.value, s.low, s.high) == ("explicit.stat_1671376347", 40, 36, 40), s

# new classes; an item the character cannot use still has its name
for rarity, names in (("Rare", "A\nCrescent Targe"), ("Magic", "Sturdy Crescent Targe of the Bear")):
    item, _, query = make("Targes", rarity, names, "+30 to maximum Life")
    assert item.category is None and query["type"] == "Crescent Targe", query
item, _, query = make("Crest Shields", "Magic", "Sturdy Blazon Crest Shield of the Bear", "+30 to maximum Life")
assert item.category is None and query["type"] == "Blazon Crest Shield", query
for item_class, base in (("Targes", "Crescent Targe"), ("Crest Shields", "Blazon Crest Shield"), ("Tower Shields", "B")):
    mods = make(item_class, "Rare", "A\n" + base, "60% increased Armour")[1]
    assert mods[0].stat_id == make("Body Armours", "Rare", "A\nB", "60% increased Armour")[1][0].stat_id, item_class
assert make("Tower Shields", "Rare", "A\nB", "+30 to maximum Life")[0].category == "armour.shield"
assert make("Traps", "Rare", "A\nJaw Trap", "+30 to maximum Life")[0].category == "weapon.trap"
item, stats, _ = make("Talismans", "Rare", "Pandemonium Scratch\nRabid Talisman", "+30 to maximum Life",
                      "You cannot use this item. Its stats will be ignored\n--------\n")
assert (item.name, item.base, item.item_level, len(stats)) == ("Pandemonium Scratch", "Rabid Talisman", 70, 1), item

# the same mod twice is one mod with the sum, like on the trade site
with open(os.path.join(ROOT, "tests", "samples", "chest_same_mods_1_0.txt"), encoding="utf-8") as f:
    item, stats, query = load(f.read())
found = {s.text: (s.value, s.tier, s.checked, s.min) for s in stats}
assert found["75% increased Armour"] == (75, 1, True, 63), found
assert found["+279 to Armour"] == (279, 2, True, 237), found
ids = [f["id"] for f in query["stats"][0]["filters"]]
assert len(ids) == len(set(ids)) == 4, ids

# T1 is the best tier: the weak mod (a high number) stays unchecked
item, stats, _ = make("Two Hand Swords", "Rare", "A\nB", '{ Prefix Modifier "x" (Tier: 1) }\n+90 to maximum Life\n'
                      '{ Prefix Modifier "y" (Tier: 16) }\n+10 to maximum Mana')
assert [s.checked for s in stats] == [True, False]


# a weak tier of a mod with few tiers and minor mods stay unchecked, also when nothing else is strong
def ring(*mods):
    return {s.text: s.checked for s in make("Rings", "Rare", "A\nB", "\n".join(mods))[1]}


weak = '{ Suffix Modifier "of Plunder" (Tier: 3) }\n8% increased Rarity of Items found'
good = '{ Suffix Modifier "of Archaeology" (Tier: 1) }\n17% increased Rarity of Items found'
life = '{ Prefix Modifier "Robust" (Tier: 3) }\n+90 to maximum Life'
kill = '{ Suffix Modifier "x" (Tier: 1) }\nGain 20 Mana per enemy killed'
assert ring(weak, life, kill) == {"8% increased Rarity of Items found": False, "+90 to maximum Life": True,
                                  "Gain 20 Mana per enemy killed": False}
assert ring(good, life)["17% increased Rarity of Items found"]
assert ring(weak, kill) == {"8% increased Rarity of Items found": True, "Gain 20 Mana per enemy killed": False}
assert matcher.tiers["Gloves"]["prefix Hale"] == 9 and "Targes" in matcher.tiers and "Traps" in matcher.tiers


# a normal item with quality is "Superior <base>": the trade site knows only the base (HTTP 400 on 2026-12-20)
assert parse_item("Item Class: Body Armours\nRarity: Normal\nSuperior Monastic Garb\n--------\nQuality: +5% (augmented)\n"
                  "--------\nItem Level: 79\n").base == "Monastic Garb"


# runes and the other categories load also right after a currency-only load
class Fake(Prices):
    def _fetch(self, kind):
        return {"items": [{"id": kind, "name": kind}], "lines": [{"id": kind, "primaryValue": 1}],
                "core": {"primary": "divine", "rates": {"exalted": 100, "chaos": 10}}}


p = Fake("x")
p.refresh()
assert "Runes" not in p.by_name
p.refresh(everything=True)
assert "Runes" in p.by_name
p.by_name.clear()
p.refresh(everything=True)
assert not p.by_name  # fresh: not loaded again
print("OK")
