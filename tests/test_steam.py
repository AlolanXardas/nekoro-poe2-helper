"""Offline checks of the Steam source for the Discord status (steam.py): parsing what Steam shows, finding the
account in loginusers.vdf, and that a computer without Steam, a private profile or no internet breaks nothing.
Run: python tests/test_steam.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nekoro import presence, steam  # noqa: E402

failed = 0


def check(name, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"FAIL {name}: {got!r} != {want!r}")


check("full", steam.parse("Forbidden Rites: Level 93 Disciple of Varashta - Atziri's Temple"),
      {"league": "Forbidden Rites", "level": 93, "class": "Disciple of Varashta", "area": "Atziri's Temple"})
check("no area", steam.parse("Standard: Level 2 Witch"),
      {"league": "Standard", "level": 2, "class": "Witch", "area": None})
check("dash in area", steam.parse("Hardcore Runes of Aldur: Level 70 Chronomancer - The Ziggurat Refuge - Upper"),
      {"league": "Hardcore Runes of Aldur", "level": 70, "class": "Chronomancer",
       "area": "The Ziggurat Refuge - Upper"})
check("other text", steam.parse("In Login Screen"), None)
check("empty", steam.parse(""), None)
check("none", steam.parse(None), None)

VDF = '''"users"
{
\t"76561198241529882"
\t{
\t\t"AccountName"\t\t"old"
\t\t"Timestamp"\t\t"1700000000"
\t}
\t"76561198241529883"
\t{
\t\t"AccountName"\t\t"new"
\t\t"Timestamp"\t\t"1800000000"
\t}
}'''
check("latest", steam.account_from_loginusers(VDF), 76561198241529883 - steam.STEAMID64_BASE)
check("most recent wins", steam.account_from_loginusers(VDF.replace('"old"', '"old"\n\t\t"MostRecent"\t\t"1"')),
      76561198241529882 - steam.STEAMID64_BASE)
check("empty vdf", steam.account_from_loginusers(""), None)

# No Steam on the computer: no request at all, a note, None.
steam.account_id = lambda: None
calls = []
steam.request_json = lambda *a, **k: calls.append(a) or {}
s = steam.SteamStatus()
check("no steam", (s.info(now=1000), calls, bool(s.note)), (None, [], True))
check("waits", s.next_check, 1000 + steam.CHECK_S)

# Steam there, but the request fails / the profile hides the game / another game / it works.
steam.account_id = lambda: 123


def boom(*a, **k):
    raise OSError("no internet")


for name, reply, want in [
    ("network error", boom, None),
    ("private", lambda *a, **k: {"level": 10}, None),
    ("not a dict", lambda *a, **k: [], None),
    ("other game", lambda *a, **k: {"in_game": {"name": "Dota 2", "rich_presence": "Level 3 x"}}, None),
    ("login screen", lambda *a, **k: {"in_game": {"name": "Path of Exile 2", "rich_presence": None}}, None),
    ("works", lambda *a, **k: {"in_game": {"name": "Path of Exile 2",
                                           "rich_presence": "Forbidden Rites: Level 93 Witch - Ogham"}},
     {"league": "Forbidden Rites", "level": 93, "class": "Witch", "area": "Ogham"}),
]:
    steam.request_json = reply
    s = steam.SteamStatus()
    got = s.info(now=1000)
    check(name, got, want)
    if want is None:
        check(name + " note", bool(s.note), True)
check("retry later after an error", (lambda s: (s.info(now=1000), s.next_check))(
    (setattr(steam, "request_json", boom), steam.SteamStatus())[1]), (None, 1000 + steam.RETRY_S))

# Discord texts from Steam, with the log adding the act and the name of the only matching character.
log = presence.GameLog.__new__(presence.GameLog)
log.characters = {"Nekoro": {"class": "Witch", "level": 93, "seen": 1}, "Alt": {"class": "Witch", "level": 12,
                                                                                "seen": 2}}
log.others, log.last = set(), "Alt"
log.area, log.area_level, log.area_code = "Ogham", 20, "G1_town"
info = steam.parse("Forbidden Rites: Level 93 Witch - Ogham")
check("steam activity", log.steam_activity(info, True),
      ("Level 93 Witch", "Act 1 · Ogham", "Witch", "Nekoro"))
check("log says the other one", log.activity(True), ("Level 12 Witch", "Act 1 · Ogham", "Witch", "Alt"))
check("other area", log.steam_activity(steam.parse("X: Level 93 Witch - Clearfell"), True),
      ("Level 93 Witch", "Clearfell", "Witch", "Nekoro"))
check("no area shown", log.steam_activity(info, False)[1], None)
check("name unknown", log.steam_activity(steam.parse("X: Level 50 Witch - Ogham"), True)[3], None)

check("hover", presence.steam_hover(info), "Forbidden Rites: Level 93 Witch")

# names after the area: account (typed in) and character, each only when on, in the chosen order
cfg = {"discord_account": "Me#1234", "discord_show_account": True, "discord_show_name": True}
check("account first", presence.add_names("Ogham", cfg, "Nekoro"), "Ogham · Me#1234 · Nekoro")
check("character first", presence.add_names("Ogham", dict(cfg, discord_name_order="character"), "Nekoro"),
      "Ogham · Nekoro · Me#1234")
check("no area", presence.add_names(None, cfg, "Nekoro"), "Me#1234 · Nekoro")
check("name off", presence.add_names("Ogham", dict(cfg, discord_show_name=False), "Nekoro"), "Ogham · Me#1234")
check("account off", presence.add_names("Ogham", dict(cfg, discord_show_account=False), None), "Ogham")
check("hint never sent", presence.add_names(None, dict(cfg, discord_account="AccountName#Tag"), None), None)

print("FAILED" if failed else "all Steam checks passed", failed or "")
sys.exit(1 if failed else 0)
