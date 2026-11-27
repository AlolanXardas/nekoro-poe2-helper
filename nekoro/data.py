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
    "Currency", "Fragments", "Runes", "SoulCores", "Essences", "Ritual", "Delirium",
    "Breach", "Abyss", "Expedition", "UncutGems", "Idols", "Talismans", "LineageSupportGems",
]


def cached_json(path, url, max_age):
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    try:
        data = request_json(url)
    except Exception:
        if os.path.exists(path):  # stale cache is better than nothing
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        raise
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data


def load_stats(cache_dir):
    return cached_json(os.path.join(cache_dir, "stats.json"), f"{TRADE_API}/data/stats", 86400)


def load_uniques(cache_dir):
    """(name, base type) of every unique item, from the trade site's item list (cached for a day)."""
    data = cached_json(os.path.join(cache_dir, "items.json"), f"{TRADE_API}/data/items", 86400)
    out = []
    for group in data.get("result", []):
        for entry in group.get("entries", []):
            if entry.get("flags", {}).get("unique") and entry.get("name"):
                out.append((entry["name"], entry.get("type")))
    return out


def resolve_league(cache_dir, setting):
    if setting and setting != "auto":
        return setting
    data = cached_json(os.path.join(cache_dir, "leagues.json"), f"{TRADE_API}/data/leagues", 3600)
    for league in data["result"]:
        name = league["id"]
        if name not in ("Standard", "Hardcore") and not name.startswith("HC ") and "SSF" not in name:
            return name
    return "Standard"


def search_url(league):
    return f"{TRADE_API}/search/poe2/{urllib.parse.quote(league)}"


def site_url(league, search_id):
    return f"{TRADE_SITE}/{urllib.parse.quote(league)}/{search_id}"


class Prices:
    """Currency values from poe.ninja, in divine orbs per unit."""

    def __init__(self, league):
        self.league = league
        self.loaded_at = 0.0
        self.by_id = {}  # trade currency id -> divine value
        self.by_name = {}  # item name -> divine value
        self.exalted_per_divine = None
        self.chaos_per_divine = None
        self.rates = []  # Currency category: (name, divine value, 7-day change %, daily volume in divine)

    def _fetch(self, kind):
        q = urllib.parse.urlencode({"league": self.league, "type": kind})
        return request_json(f"{NINJA_API}?{q}")

    def refresh(self, everything=False):
        if time.time() - self.loaded_at < 1800 and (self.by_name or not everything):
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
            if kind == "Currency":
                self.rates = rates
        self.by_id.setdefault("divine", 1.0)
        self.loaded_at = time.time()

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
