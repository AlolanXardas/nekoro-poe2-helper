"""What Steam shows the user's friends while they play ("Forbidden Rites: Level 93 Disciple of Varashta -
Atziri's Temple"), for a more exact Discord status (Settings > Discord status > "Use Steam for exact info", off by
default).

The game itself tells Steam this text; the program reads it from the user's public Steam mini profile
(steamcommunity.com/miniprofile/<account>/json), the same small card friends see on hover. Nothing touches the game
or the Steam program: only the registry and loginusers.vdf are read to know which Steam account is the user's.
Every failure (no Steam, not logged in, private profile, playing outside Steam, no internet) only gives None, and
the status falls back to the game's log.
"""
import logging
import os
import re
import time

from .net import request_json

log = logging.getLogger("nekoro")

MINIPROFILE_URL = "https://steamcommunity.com/miniprofile/{}/json"
STEAMID64_BASE = 76561197960265728  # steamid64 = this + the 32-bit account id
GAME_NAME = "Path of Exile 2"
CHECK_S = 60  # the profile is read at most this often
RETRY_S = 300  # ...and this long after a network error
# "Forbidden Rites: Level 93 Disciple of Varashta - Atziri's Temple" (the area part may be missing)
RICH_RE = re.compile(r"^\s*(?P<league>[^:]+?)\s*:\s*Level\s+(?P<level>\d+)\s+(?P<cls>.+?)(?:\s+-\s+(?P<area>.+?))?\s*$")


def parse(text):
    """Steam's text -> {"league", "level", "class", "area" (or None)}; None when it is not in that shape (e.g. at
    the login screen)."""
    m = RICH_RE.match(text or "")
    if not m:
        return None
    return {"league": m.group("league"), "level": int(m.group("level")), "class": m.group("cls"),
            "area": m.group("area")}


def _registry(path, name, root="HKEY_CURRENT_USER"):
    try:
        import winreg
        with winreg.OpenKey(getattr(winreg, root), path) as key:
            return winreg.QueryValueEx(key, name)[0]
    except (OSError, ImportError):
        return None


def steam_folder():
    folder = _registry(r"Software\Valve\Steam", "SteamPath")
    if not folder:
        folder = _registry(r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath", "HKEY_LOCAL_MACHINE")
    return os.path.normpath(folder) if folder else None


def account_from_loginusers(text):
    """loginusers.vdf -> the 32-bit account id of the account marked MostRecent, else the one used last."""
    best, best_key = None, None
    for steamid, body in re.findall(r'"(\d{17})"\s*\{([^{}]*)\}', text):
        values = {k.lower(): v for k, v in re.findall(r'"([^"]+)"\s*"([^"]*)"', body)}
        try:
            key = (values.get("mostrecent") == "1", int(values.get("timestamp") or 0))
        except ValueError:
            key = (values.get("mostrecent") == "1", 0)
        if best_key is None or key > best_key:
            best, best_key = int(steamid) - STEAMID64_BASE, key
    return best if best and best > 0 else None


def account_id():
    """The Steam account logged in now (Steam writes it to the registry while it runs), else the last one used
    on this computer; None without Steam."""
    active = _registry(r"Software\Valve\Steam\ActiveProcess", "ActiveUser")
    if isinstance(active, int) and active > 0:
        return active
    folder = steam_folder()
    if not folder:
        return None
    try:
        with open(os.path.join(folder, "config", "loginusers.vdf"), encoding="utf-8", errors="replace") as f:
            return account_from_loginusers(f.read())
    except OSError:
        return None


class SteamStatus:
    """Reads the mini profile at most once a minute. info() -> parsed text or None; note says why there is none."""

    def __init__(self):
        self.next_check = 0.0
        self.last = None
        self.note = ""

    def reset(self):
        self.next_check, self.last, self.note = 0.0, None, ""

    def info(self, now=None):
        now = now or time.time()
        if now < self.next_check:
            return self.last
        self.next_check = now + CHECK_S
        self.last = None
        account = account_id()
        if not account:
            self.note = "Steam not found on this computer"
            return None
        try:
            data = request_json(MINIPROFILE_URL.format(account), timeout=8)
        except Exception as err:
            log.info("Steam profile not read: %s", err)
            self.note = "Steam profile could not be read, trying again later"
            self.next_check = now + RETRY_S
            return None
        game = data.get("in_game") if isinstance(data, dict) else None
        if not isinstance(game, dict) or game.get("name") != GAME_NAME:
            self.note = ("Steam does not show the game: start it from Steam, and set game details in your Steam "
                         "profile's privacy settings to Public")
            return None
        self.last = parse(game.get("rich_presence"))
        if self.last is None:
            log.info("Steam text not understood: %r", game.get("rich_presence"))
            self.note = "Steam does not show the character right now"
        else:
            self.note = ""
        return self.last
