"""Trade site data (stats, leagues) and poe.ninja prices, cached on disk."""
import json
import math
import os
import time
import urllib.parse

from .net import request_json

TRADE_API = "https://www.pathofexile.com/api/trade2"
TRADE_SITE = "https://www.pathofexile.com/trade2/search/poe2"
NINJA_API = "https://poe.ninja/poe2/api/economy/exchange/current/overview"

# poe.ninja exchange categories searched for currency-like items.
NINJA_TYPES = [
    "Currency", "Fragments", "Runes", "SoulCores", "Essences", "Ritual", "Delirium", "Breach", "Abyss", "Expedition",
    "UncutGems", "Idols", "Talismans", "LineageSupportGems", "Verisium", "Forgemarks",  # the last two: new in 1.0
]


def write_json(path, data, indent=None):
    """Through a second file, so a crash or power cut while writing never leaves half a file."""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent)
    os.replace(path + ".tmp", path)


def read_json(path):
    """The file's content, or None when it is missing or damaged."""
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def cached_json(path, url, max_age):
    """max_age 0: always asks the site (the cached copy is used only if that fails)."""
    if max_age and os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        data = read_json(path)
        if data is not None:
            return data
    try:
        data = request_json(url)
    except Exception:
        data = read_json(path)  # stale cache is better than nothing
        if data is None:
            raise
        return data
    try:
        write_json(path, data)
    except OSError:  # e.g. another thread is writing the same file
        pass
    return data


def load_stats(cache_dir, max_age=86400):
    return cached_json(os.path.join(cache_dir, "stats.json"), f"{TRADE_API}/data/stats", max_age)


def load_uniques(cache_dir, max_age=86400):
    """(name, base type) of every unique item, from the trade site's item list (cached for a day)."""
    data = cached_json(os.path.join(cache_dir, "items.json"), f"{TRADE_API}/data/items", max_age)
    out = []
    for group in data.get("result", []):
        for entry in group.get("entries", []):
            if entry.get("flags", {}).get("unique") and entry.get("name"):
                out.append((entry["name"], entry.get("type")))
    return out


# Leagues that are never "the current league": permanent ones, and the one early access characters move to
# at 1.0 (2026-12-11, GGG's 1.0 FAQ: "Early Access", no new characters there).
PERMANENT_LEAGUES = ("Standard", "Hardcore", "Early Access")


def is_trade_league(name):
    """A challenge league to price in automatically: not permanent, hardcore, solo self-found or ruthless."""
    low = name.lower()
    if name in PERMANENT_LEAGUES or low.startswith(("hc ", "early access", "hardcore")):
        return False
    return not any(word in low for word in ("ssf", "hardcore", "ruthless", "(pl"))


def league_list(cache_dir, max_age=3600):
    data = cached_json(os.path.join(cache_dir, "leagues.json"), f"{TRADE_API}/data/leagues", max_age)
    return [league["id"] for league in data.get("result", []) if league.get("id")]


def load_filter_groups(cache_dir, max_age=86400):
    """The trade site's filter groups (status, type, equipment, requirements, endgame, misc, trade) as it sends them:
    [{"id", "title", "filters": [{"id", "text", "minMax", "option": {"options": [{"id", "text"}]}, "input"}]}]."""
    data = cached_json(os.path.join(cache_dir, "filters.json"), f"{TRADE_API}/data/filters", max_age)
    return [g for g in data.get("result", []) if isinstance(g, dict) and g.get("id")]


def load_item_names(cache_dir, max_age=86400):
    """Everything the trade site's "Search Items" box knows: [(name or None, base type, group label)]: uniques
    with their base, and every base type."""
    data = cached_json(os.path.join(cache_dir, "items.json"), f"{TRADE_API}/data/items", max_age)
    out = []
    for group in data.get("result", []):
        label = group.get("label") or group.get("id") or ""
        for entry in group.get("entries", []):
            if entry.get("type"):
                out.append((entry.get("name") if entry.get("flags", {}).get("unique") else None, entry["type"], label))
    return out


def current_bases(cache_dir, max_age=600):
    """Base types the trade site knows now, or None when its list could not be loaded again (names may have changed)."""
    path = os.path.join(cache_dir, "items.json")
    bases = {base for _, base, _ in load_item_names(cache_dir, max_age)}
    return bases if bases and time.time() - os.path.getmtime(path) < max_age + 60 else None


def stat_choices(stats_data):
    """Every searchable mod: [(text, group label, id)], from the trade site's stat list."""
    out = []
    for group in stats_data.get("result", []):
        label = group.get("label") or group.get("id") or ""
        for entry in group.get("entries", []):
            if entry.get("id") and entry.get("text"):
                out.append((entry["text"], label, entry["id"]))
    return out


def resolve_league(cache_dir, setting, max_age=3600):
    """The league to price in. "auto": the newest challenge league; when a new league starts (it appears in the
    trade site's list) it is preferred over older ones that are still listed. The time each league was first
    seen is kept in cache/leagues_seen.json."""
    if setting and setting != "auto":
        return setting
    names = league_list(cache_dir, max_age)
    path = os.path.join(cache_dir, "leagues_seen.json")
    try:
        with open(path, encoding="utf-8") as f:
            seen = json.load(f)
    except (OSError, ValueError):
        seen = {}
    if not isinstance(seen, dict):
        seen = {}
    now = time.time()
    first_time = not seen
    added = False
    for name in names:
        if name not in seen:
            seen[name] = 0 if first_time else now  # the first run: no league counts as new
            added = True
    if added:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(seen, f)
        except OSError:
            pass
    candidates = [n for n in names if is_trade_league(n)]
    if not candidates:
        return "Standard"
    # newest first; leagues first seen together keep the site's order
    return max(candidates, key=lambda n: (seen.get(n, 0), -names.index(n)))


def search_url(league):
    return f"{TRADE_API}/search/poe2/{urllib.parse.quote(league)}"


def site_url(league, search_id):
    return f"{TRADE_SITE}/{urllib.parse.quote(league)}/{search_id}"


class Prices:
    """Currency values from poe.ninja, in divine orbs per unit."""

    def __init__(self, league):
        self.league = league
        self.loaded_at = 0.0
        self.full_at = 0.0  # the last load of every category, not only Currency
        self.by_id = {}  # trade currency id -> divine value
        self.by_name = {}  # item name -> divine value
        self.traded = {}  # item name -> daily volume in divine
        self.exalted_per_divine = None
        self.chaos_per_divine = None
        self.rates = []  # Currency category: (name, divine value, 7-day change %, daily volume in divine)

    def _fetch(self, kind):
        q = urllib.parse.urlencode({"league": self.league, "type": kind})
        return request_json(f"{NINJA_API}?{q}")

    def refresh(self, everything=False):
        if time.time() - (self.full_at if everything else self.loaded_at) < 1800:
            return
        kinds = NINJA_TYPES if everything else ["Currency"]
        for kind in kinds:
            data = self._fetch(kind)
            names = {i["id"]: i["name"] for i in data.get("items", [])}
            core = data.get("core", {})
            if kind == "Currency" and core.get("primary") == "divine":
                self.exalted_per_divine = core.get("rates", {}).get("exalted")
                self.chaos_per_divine = core.get("rates", {}).get("chaos")
            rates = []
            for line in data.get("lines", []):
                value = line.get("primaryValue")
                if value is None:
                    continue
                if kind == "Currency":
                    self.by_id[line["id"]] = value
                    if line["id"] in names:
                        change = (line.get("sparkline") or {}).get("totalChange")
                        rates.append((names[line["id"]], value, change, line.get("volumePrimaryValue") or 0))
                if line["id"] in names:
                    self.by_name[names[line["id"]]] = value
                    self.traded[names[line["id"]]] = line.get("volumePrimaryValue") or 0
            if kind == "Currency":
                self.rates = rates
        self.by_id.setdefault("divine", 1.0)
        self.loaded_at = time.time()
        if everything:
            self.full_at = self.loaded_at

    def to_exalted(self, amount, currency):
        value = self.by_id.get(currency)
        if value is None or not self.exalted_per_divine:
            return None
        return amount * value * self.exalted_per_divine

    def format_exalted(self, exalted):
        if exalted is None:
            return "?"
        if self.exalted_per_divine and exalted >= self.exalted_per_divine:
            return f"{exalted / self.exalted_per_divine:.1f} div"
        if exalted < 0.995:
            return f"{exalted:.2f} ex"
        return f"{math.floor(exalted + 0.5):g} ex"

    def listable(self, exalted):
        """A price that can be set in game: whole exalted orbs, or divines with one decimal."""
        if self.exalted_per_divine and exalted >= self.exalted_per_divine:
            return f"{math.floor(exalted / self.exalted_per_divine * 10) / 10:g} div"
        return f"{max(1, math.floor(exalted))} ex"
