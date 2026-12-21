"""The program's window and logic: clipboard watcher, the panel (a view on the left: price, history, search,
market search, currency rates, regex, loot filter, settings, about) and its square tool buttons on the right, watched market
searches. New tools go into TOOLS, not into new shortcuts."""
import copy
import ctypes
import ctypes.wintypes
import json
import logging
import math
import os
import queue
import re
import threading
import subprocess
import sys
import time
import shutil
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from collections import Counter
from dataclasses import dataclass

from .data import (Prices, current_bases, load_filter_groups, load_item_names, load_stats, load_uniques,
                   resolve_league, site_url, stat_choices, write_json)
from .item import Item, parse_item
from .market import (GROUP_HELP, GROUP_TYPES, GROUP_VALUE, WEIGHTED, LinkError, blank_query, clean, describe, is_empty,
                     link, needs_login, preset_query, read_link, request)
from .keys import CopyKeyWatcher, combo_text, is_game
from .matcher import GOOD_ROLL, StatMatcher, apply_defaults
from . import __version__
from . import lootfilter
from . import regex as stash_regex
from .net import LIMITER, PACES, RateLimitError
from .presence import DEFAULT_BUTTONS, Presence
from .presets import Presets
from .trade import TYPICAL_OF, Options, Result, age, analyze, build_query, estimate, fetch_listings, search, search_ids
from .watch import DEFAULT_MINUTES, MIN_MINUTES, WATCH_MAX, Watcher
from .tray import TrayIcon

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
user32.GetWindowThreadProcessId.argtypes = [ctypes.wintypes.HWND, ctypes.c_void_p]
user32.AttachThreadInput.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.DWORD, ctypes.wintypes.BOOL]
log = logging.getLogger("nekoro")
RECENT_S = 120  # the same search within this time reuses the last result
SAME_SEARCH_S = 60  # ...even when asked for with the Search button
HISTORY_MAX = 50
NAMES_S = 3600  # names for the search view are loaded again after this
EMPTY_COPY_WAIT_MS = 400  # Ctrl+C in game that copied nothing within this time opens the search
COPY_KEY_S = 2  # an item copied this soon after a copy key in game was copied with that key
RETRY_LOAD_MS = 60_000  # trade data that could not load (e.g. no internet yet at start) is tried again after this
POKE_DELAY_MS = 1500  # Discord settings typed in a field: the status changes once typing stops
PANEL_W, PANEL_H = 490, 600  # default size of the view area (at 100% scaling); taller views scroll
MIN_W, MIN_H = 440, 300  # the smallest size it can be dragged to (narrower would cut off the settings;
# the height is also never below the tool column's, about 460)
WATCH_TICK_MS = 60_000  # watched market searches: how often the program looks whether one is due
LEAGUE_CHECK_MS = 3_600_000  # "auto" league: the league list is checked again this often (a new league starts)

FG, ACCENT = "#dcdcdc", "#c8a85a"
WARN, LOW = "#e8a04c", "#d9776b"
# Window colour (Settings > Appearance): any colour, given as #rrggbb; the stripes are a darker shade of it.
DEFAULT_COLOR = "#2a1f3d"  # purple
MAX_LIGHTNESS = 70  # lighter colours are darkened to this (0-255), or the light text would be hard to read
# set by apply_theme() from the chosen colour
BG = STRIPE = PANEL = DIM = TOOL_BG = TOOL_HOVER = TOOL_OFF = None
STRIPES = True  # alternating lighter and darker rows
RARITY_COLORS = {
    "Rare": "#ffff77", "Unique": "#c87a3a", "Magic": "#8888ff", "Normal": "#c8c8c8",
    "Gem": "#1ba29b", "Currency": "#aa9e82",
}
TAG_COLORS = {"P": "#7fb2ff", "S": "#ffb27f", "Total": "#9be29b"}
# Text size (Settings > Appearance, config text_size): points added to every font; set by apply_fonts().
TEXT_SIZES = [(-1, "Small"), (0, "Normal"), (1, "Large"), (2, "Very large")]
FONT = FONT_B = FONT_S = FONT_BIG = FONT_TITLE = FONT_H = None


def apply_fonts(step=0):
    """Sets the fonts every view is built with: text, bold, small, the big price, view titles, section heads."""
    global FONT, FONT_B, FONT_S, FONT_BIG, FONT_TITLE, FONT_H
    step = step if step in dict(TEXT_SIZES) else 0
    FONT, FONT_B, FONT_S = ("Segoe UI", 10 + step), ("Segoe UI", 10 + step, "bold"), ("Segoe UI", 9 + step)
    FONT_BIG = ("Segoe UI", 14 + step, "bold")
    FONT_TITLE = ("Segoe UI", 13 + step, "bold")
    FONT_H = ("Segoe UI", 11 + step, "bold")
    if "CHECK_STYLE" in globals():
        CHECK_STYLE["font"] = FONT_S


apply_fonts()



def mix(color, other, share):
    """color moved share (0..1) of the way towards other; both "#rrggbb"."""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(a, b))


def parse_color(text):
    """"#rrggbb" (also without "#", or "#rgb") in lower case, or None."""
    text = (text or "").strip().lstrip("#").lower()
    if len(text) == 3:
        text = "".join(c * 2 for c in text)
    if len(text) != 6 or any(c not in "0123456789abcdef" for c in text):
        return None
    return "#" + text


def lightness(color):
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def window_color(text):
    """The colour the panel really uses for this setting: a valid colour, darkened if too light."""
    color = parse_color(text) or DEFAULT_COLOR
    light = lightness(color)
    if light > MAX_LIGHTNESS:
        color = mix(color, "#000000", 1 - MAX_LIGHTNESS / light)
    return color


def apply_theme(color, stripes=True):
    """Sets the colours every view is built with (views built before keep their colours: rebuild them)."""
    global BG, STRIPE, PANEL, DIM, TOOL_BG, TOOL_HOVER, TOOL_OFF, STRIPES
    base = window_color(color)
    BG = base
    STRIPE = mix(base, "#000000", 0.38)
    PANEL = mix(base, "#ffffff", 0.07)  # fields, buttons, the tool column
    TOOL_BG = mix(base, "#ffffff", 0.10)
    TOOL_HOVER = mix(base, "#ffffff", 0.18)
    TOOL_OFF = mix(base, "#ffffff", 0.27)
    DIM = mix(FG, base, 0.42)
    STRIPES = bool(stripes)
    CHECK_STYLE.update(bg=BG, activebackground=BG, selectcolor=PANEL)


def row_color(i):
    """Background of the i-th row of a list: darker and lighter by turns (stripes off: plain)."""
    return STRIPE if STRIPES and i % 2 == 0 else BG


def stripe_row(grid, row, columns, i):
    """Paints grid row `row` (all `columns`) as the i-th stripe; returns the colour for its widgets."""
    color = row_color(i)
    if color != BG:
        band = tk.Frame(grid, bg=color)
        band.grid(row=row, column=0, columnspan=columns, sticky="nsew")
        band.lower()
    return color


def check_style(color):
    """Checkbox colours on a stripe of this colour."""
    return dict(CHECK_STYLE, bg=color, activebackground=color)


DISCORD_URL = "https://discord.gg/QxRtHCJ57R"  # questions, problems, ideas
GITHUB_URL = "https://github.com/AlolanXardas/nekoro-poe2-helper"
# Donation page; its button in the "about" tab shows only when this is set.
DONATE_URL = "https://streamelements.com/alolanxardas/tip"
# key, icon (Segoe Fluent Icons / Segoe MDL2 Assets code point), tooltip
TOOLS = [
    ("price", "", "Price of the last item"),
    ("history", "", "Price history (this session)"),
    ("search", "", "Search a price by name"),
    ("mods", "\uE728", "Market search (like in game) and saved searches"),
    ("rates", "", "Currency rates"),
    ("regex", "", "Stash search regex"),
    ("loot", "\uE790", "Loot Filter"),
    ("browser", "", "Open in browser (trade site)"),
    ("settings", "", "Settings"),
    ("about", "\uE006", "Discord, GitHub and support"),
    ("help", "", "Help"),
]

HELP = (
    "P = prefix, S = suffix. A rare item has up to 3 of each.\n"
    "T1 = best tier. A higher number means a weaker roll range.\n"
    "Total = all elemental resistances added up.\n"
    "Ticked by itself: T1 to T3, unless that is a weak tier of the mod\n"
    "(T3 of 3 is the worst), and no minor mods such as light radius.\n"
    "Ticked mods are searched with at least the 'min' value.\n"
    "Untick mods to find more listings, tick more to be stricter.\n"
    "Only instant buyout listings are counted.\n"
    "Ctrl+Alt+C in game also copies tiers, Ctrl+C does not.\n"
    "Uniques: mods rolled in the top quarter of their range are ticked,\n"
    "so the price is that of copies about as good (needs Ctrl+Alt+C)."
)
HISTORY_HELP = (
    "Every item priced since the program started, newest first or by price.\n"
    "Click a row to see that price again (no new search: press Search for that).\n"
    "Handy at a ritual: copy each reward, then compare them here."
)
REGEX_HELP = (
    "Pick mods and an optional minimum, then Copy. In game, click the search box\n"
    "of the stash or a vendor and paste with Ctrl+V: matching items light up.\n"
    "Any = an item with at least one of the mods, All = items with every one.\n"
    "The game reads at most 250 characters."
)
FILTER_HELP = (
    "Save To Game writes 7 filters, from Nekoro 1 Soft (shows the most) to Nekoro 7 Uber plus (shows the least); your "
    "other filters stay as they are. NeverSink recommends Semi-strict for beginners, and nothing above Strict while "
    "levelling. After every save, press the reload button next to Item Filter in the game's options.\n"
    "Items: what the filters show, for every kind of item. Action: Default leaves it to the chosen strictness version "
    "(NeverSink's filter). Show: always, in the look of its group. Highlight: in the look of Your Highlights, with its "
    "sound, beam and map icon. Hide: hidden like what the filter hides; its most valuable drops and special equipment "
    "still show. A row without an action of its own does what the row above it does (dim), and the most specific row "
    "wins: one item can differ from its category.\n"
    "Rarity: which rarities the action is for (Not Rare: normal and magic); uniques have their own row. Except: what a "
    "Hide leaves shown, items with quality or sockets, to sell for currency. They look as the filter shows them, or as "
    "Quality Equipment where it would hide them.\n"
    "Find: shows the row of an item or category. A class lists all its items when opened, unless it has more than 60 "
    "(body armours, runes...): then it lists those with an action of their own and those found.\n"
    "Show Hidden Items: in small text, instead of hiding them.\n"
    "Highlight Valuable Items: everything on the currency exchange (currency, runes, omens, essences, uncut and lineage "
    "gems...), also stacks worth enough together; not uniques or equipment. The prices are those of the moment you save: "
    "save again for new ones. A price highlight goes before the rows above.\n"
    "Looks: Nekoro, NeverSink and PoE (items look as the game draws them) are presets you can change. Each keeps its own "
    "changes, and Default takes back those of the chosen one. Change: colours, text size and sound of a group. In Nekoro "
    "every item of a group has the colours of its example; elsewhere what you do not set stays as NeverSink made it (it "
    "differs within a group: better items stand out more), and a text that could not be read on your background turns "
    "black or white.\n"
    "Sounds 1 to 16 are the game's own and can be heard only there. An own file (mp3 or wav) is copied into the filter "
    "folder. 100% is as loud as NeverSink's filter; the game's own item filter volume comes on top of it.\n"
    "Special Equipment: much sought bases, more quality or sockets than usual, high unidentified tiers."
)
SETTINGS_HELP = (
    "Click a category to show or hide its settings.\n"
    "Keys: the game copies an item with Ctrl+C (Ctrl+Alt+C adds the mod tiers);\n"
    "the program reads the copy and checks its price. 'Only Ctrl+Alt+C' lets you copy\n"
    "items with Ctrl+C without a price check (no trade site search).\n"
    "The panel key is only listened to: the game gets it too.\n"
    "Discord status: your Discord profile shows that you play Path of Exile 2,\n"
    "with your class or ascendancy and its picture, level and area.\n"
    "The character changes when another of yours levels up or dies: the game's\n"
    "log does not tell which one is logged in. 'Use Steam for exact info' reads it\n"
    "from your public Steam profile instead, when you play from Steam.\n"
    "The link buttons under the status are for others to click; change or hide them."
)
ABOUT_HELP = (
    "The buttons open the pages in your browser.\n"
    "Nekoro PoE2 Helper is not affiliated with Grinding Gear Games."
)
RATES_HELP = (
    "In-game currency exchange rates from poe.ninja (updated about hourly).\n"
    "7 days = price change over the last week, against the currency it is\n"
    "traded for most (for Divine Orb that is exalted).\n"
    "Grey rows are rarely traded: their rate is less reliable.\n"
    "Scroll the list with the mouse wheel."
)
MODS_HELP = (
    "Built like the Market in game: the same filters and names.\n"
    "Search Items: an item name or base type (empty = any item).\n"
    "Stat groups: And = every stat, Not = none of them, If = only checked when the item has the stat, "
    "Count = at least Min of them, Weighted Sum = values times weights added up (opens in your browser: "
    "the trade site needs a login for it). Untick a stat or a group to keep it without using it.\n"
    "Trade link: paste a link from the trade site to load that search. Open in browser shows this search there.\n"
    "Saved: your searches; Watch on one shows a note when a new listing appears.\n"
    "In a price check, 'To market search' brings that item's search here."
)
SEARCH_HELP = (
    "Type part of a name: currency, omens, runes, fragments,\n"
    "or any unique item. Several words: all must match.\n"
    "Up/Down picks, Enter or double click shows the price.\n"
    "In game, Ctrl+C where there is no item opens this search\n"
    "(or your own panel key, see Settings > Keys)."
)

ACCOUNT_HINT = "AccountName#Tag"  # shown in the empty account field; never sent to Discord

DEFAULT_CONFIG = {
    "league": "auto",
    "min_roll_percent": 85,
    "listings": 10,
    "min_open_s": 4,  # before this the popup ignores the mouse unless it was hovered
    "far_away_px": 400,  # not hovered: closes when the mouse moves this far from where it opened (was 700)
    "leave_margin_px": 120,  # hovered: closes when the mouse is this far outside the popup...
    "leave_delay_s": 0.5,  # ...for this long
    "text_size": 0,  # points added to every font, TEXT_SIZES (Settings > Appearance)
    "search_pace": "safe",  # trade search pace, net.PACES (Settings > Price check)
    "min_worth_ex": 1,  # items typically cheaper than this are marked "not worth listing"
    "close_on_mouse_leave": False,  # true: the popup closes when the mouse leaves it (rules above)
    "popup_offset_px": 160,  # how far from the cursor the popup opens (left of it on the right half of the screen)
    "discord_enabled": False,  # Discord status "Playing Path of Exile 2" (needs discord_client_id)
    # Application ID of the Discord application "Path of Exile 2" made for this program (it has the class pictures);
    # an ID is public, it only names the app Discord shows. Anyone may use their own instead.
    "discord_client_id": "1575639047634817034",
    "discord_large_image": "poe2",  # Rich Presence picture name of the logo in that application (skipped if missing)
    "discord_use_steam": False,  # Discord status from what Steam shows friends (steam.py), log as fallback
    "discord_show_area": True,
    "discord_show_name": False,  # character name in the status (off: class and level only)
    "discord_name_order": "account",  # account and character names after the area: "account" or "character" first
    "discord_show_account": False,  # account name in the status, so friends can add you
    "discord_account": ACCOUNT_HINT,
    "discord_buttons": True,  # link buttons under the status (others see them)
    "discord_button1_text": DEFAULT_BUTTONS[0][0],
    "discord_button1_link": DEFAULT_BUTTONS[0][1],
    "discord_button2_text": DEFAULT_BUTTONS[1][0],
    "discord_button2_link": DEFAULT_BUTTONS[1][1],
    "client_log": "auto",  # path of the game's logs\Client.txt, "auto" = usual Steam / standalone places
    "panel_width": PANEL_W,  # size of the panel's view area at 100% scaling (drag an edge or corner to change)
    "panel_height": PANEL_H,
    "window_color": DEFAULT_COLOR,  # inside of the panel, #rrggbb (too light colours are darkened)
    "stripes": True,  # alternating lighter and darker rows
    # Settings > Keys. Price check on items copied with: "both" Ctrl+Alt+C and Ctrl+C, "advanced" Ctrl+Alt+C only,
    # "plain" Ctrl+C only (the game copies the item; the program only reads the copy)
    "price_check_keys": "both",
    "empty_copy_opens": True,  # Ctrl+C in game where there is no item opens the search
    "open_key": None,  # own key that opens and closes the panel: {"vk", "ctrl", "alt", "shift", "name"}
    "watch_minutes": DEFAULT_MINUTES,  # watched market searches (Saved tab) are checked this often
    "filter_small": True,  # loot filter: items it hides are shown in small text instead
    "filter_volume": lootfilter.DEFAULT_VOLUME,  # its sounds, percent of the loudest
    "filter_preset": "nekoro",  # the chosen one of lootfilter.PRESETS
    # what the user changed in each: {preset: {group key of lootfilter.LOOKS: {"text", "back", "border": "#rrggbb",
    # "size": 1-45, "sound": "none", 1-16 or a file, "volume": percent}}}
    "filter_presets": {},
    "filter_rules": {},  # what is shown: {category key or "item:<base type>": rule}, see lootfilter.clean_rules
    "filter_prices": True,  # items worth at least these are highlighted (poe.ninja prices when the filter is saved)
    "filter_price_high": [1, "div"],
    "filter_price_mid": [20, "ex"],
    "watch_sound": True,  # a sound with the note about new listings
}
SEARCH_PACES = [("safe", "Safe"), ("fast", "Fast")]
SEARCH_PACE_NOTE = ("Safe keeps well under the trade site's limits: a few searches may wait some seconds. Fast uses "
                    "the limits the site states, like other price checkers; the site then pauses all searches for 10 "
                    "minutes now and then (also in your browser).")
NAME_ORDERS = [("account", "Account, then character"), ("character", "Character, then account")]
PRICE_KEYS = [("both", "Ctrl+Alt+C or Ctrl+C"), ("advanced", "Only Ctrl+Alt+C"), ("plain", "Only Ctrl+C")]


@dataclass
class HistoryEntry:
    key: object
    item: Item
    stats: list
    result: object  # trade Result, None for poe.ninja prices
    value_ex: float  # None: no price
    text: str
    when: float


def ago(when):
    s = time.time() - when
    if s < 60:
        return "now"
    if s < 3600:
        return f"{s // 60:.0f} min"
    return f"{s // 3600:.0f} h"


def load_config(path):
    config = dict(DEFAULT_CONFIG)
    saved = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            logging.exception("Bad config, using defaults")
            return config
    if not isinstance(saved, dict):
        saved = {}
    config.update(saved)
    config.pop("theme", None)  # 1.1.0 test builds had named themes; the colour is "window_color" now
    looks = config.pop("filter_looks", None)  # 1.2.0 had one set of looks, and one group for normal and magic items
    if looks is not None and "filter_preset" not in saved:
        looks = lootfilter.clean_looks(looks)
        for new in ("magic", "quality"):
            if "normal" in looks:
                looks.setdefault(new, dict(looks["normal"]))
        config["filter_presets"] = {"neversink": looks} if looks else {}
        config["filter_preset"] = "neversink"
    hidden, lists = config.pop("filter_hide", None), config.pop("filter_lists", None)  # 1.3: own ways to hide and show
    keep = config.pop("filter_keep_quality", None)  # 1.3: one box for every Hide; now a choice of each
    if "filter_rules" not in saved and (hidden or lists):
        config["filter_rules"] = lootfilter.rules_from_old(hidden, lists, keep)
        saved = {}  # written back below
    elif keep is not None:
        rules = config["filter_rules"] = lootfilter.clean_rules(config.get("filter_rules"))
        for key, rule in rules.items():
            if keep and rule["state"] == "hide":
                rule["keep"] = list(lootfilter.KEEPS)
        config["filter_rules"] = lootfilter.clean_rules(rules)
        saved = {}
    if saved.get("far_away_px") == 700:  # the old default (until 1.1.0), lowered at the user's wish
        config["far_away_px"] = 400
        saved = {}  # written back below
    try:
        config["listings"] = max(1, min(10, int(config["listings"])))  # the trade site fetches up to 10 at once
    except (TypeError, ValueError):
        config["listings"] = DEFAULT_CONFIG["listings"]
    if set(config) - set(saved):  # write new settings into the file so they can be edited
        try:
            write_json(path, config, indent=2)
        except OSError:
            logging.exception("Could not write config.json")
    return config


def virtual_screen():
    x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    return x, y, x + user32.GetSystemMetrics(78), y + user32.GetSystemMetrics(79)


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", ctypes.c_long * 4), ("rcWork", ctypes.c_long * 4),
                ("dwFlags", ctypes.c_ulong)]


def monitor_at(x, y):
    """Work area (left, top, right, bottom) of the monitor under the point."""
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    handle = user32.MonitorFromPoint(ctypes.wintypes.POINT(x, y), 2)  # MONITOR_DEFAULTTONEAREST
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if handle and user32.GetMonitorInfoW(ctypes.c_void_p(handle), ctypes.byref(info)):
        return tuple(info.rcWork)
    return virtual_screen()


class App:
    def __init__(self, root_dir, data_dir=None):
        data_dir = data_dir or root_dir  # settings, cache and logs (root_dir: the program itself)
        self.cache_dir = os.path.join(data_dir, "cache")
        self.logs_dir = os.path.join(data_dir, "logs")
        os.makedirs(self.cache_dir, exist_ok=True)
        os.makedirs(self.logs_dir, exist_ok=True)
        self.config_path = os.path.join(data_dir, "config.json")
        self.presets = Presets(os.path.join(data_dir, "presets.json"))
        self._stat_list = None  # every searchable mod, for the market search
        self.market_data = None  # (filter groups, item names) for the market search, once loaded
        self.settings_open = set()  # Settings categories opened (kept while the program runs)
        self.loot_open = None  # group whose look is being changed in the loot filter view
        # the loot filter's tab, its categories shown open, items shown with Find (while the program runs)
        self.loot_tab, self.loot_unfolded, self.loot_found = "items", set(), set()
        self.config = load_config(self.config_path)
        apply_theme(self.config.get("window_color"), self.config.get("stripes", True))
        apply_fonts(self.config.get("text_size", 0))
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Nekoro PoE2 Helper")
        self.root.report_callback_exception = lambda *exc: log.error("Tk callback failed", exc_info=exc)
        icon = os.path.join(root_dir, "assets", "icon.ico")
        self.root.iconbitmap(default=icon)
        families = set(tkfont.families(self.root))
        self.icon_font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families),
                              "Segoe UI Symbol")
        self.scale = self.root.winfo_fpixels("1i") / 96  # 1.0 at 100% Windows scaling
        self.tray_menu = [
            ("Nekoro PoE2 Helper", None),
            ("League: loading…", None),
            (None, None),
            ("Search a price…", lambda: self.events.put(("ui", self.open_search))),
            ("Currency rates", lambda: self.events.put(("ui", self.open_rates))),
            ("Settings", lambda: self.events.put(("ui", self.open_settings))),
            ("Open logs folder", lambda: os.startfile(self.logs_dir)),
            ("Quit", lambda: self.events.put(("ui", self.quit))),
        ]
        self.events = queue.Queue()  # the only way other threads talk to Tk
        self.tray = TrayIcon(icon, "Nekoro PoE2 Helper: running", self.tray_menu,
                             lambda: self.events.put(("ui", self._tray_click)),
                             lambda: self.events.put(("ui", self._check_clipboard)),
                             lambda: self.events.put(("ui", self.quit)))
        self.keys = CopyKeyWatcher(
            lambda game, seq, alt, letter: self.events.put(("ui", lambda: self._on_copy_key(game, seq, alt, letter))),
            lambda front: self.events.put(("ui", lambda: self._on_open_key(front))))
        self.keys.open_key = self.config.get("open_key") or None
        self.last_copy_key = None  # (time, Alt held) of the last Ctrl+C in game
        self.capturing_key = False  # Settings waits for a key: Esc must not close the panel
        self.presence = Presence(self.config, self.cache_dir)
        self.matcher = self.league = self.prices = None
        self.load_error = None
        self.pending = None
        self.panel = None
        self.names = None  # (time, [(name, kind, base)]) for the search view
        self.names_waiting = []
        self.recent = {}  # query -> (time, result)
        self.history = []  # HistoryEntry, newest first
        self.busy = 1  # background tasks running; the event pump runs fast only while > 0
        self.loading = True
        self.poke_job = None
        self.pointer_polling = False
        self.clip_seq = user32.GetClipboardSequenceNumber()
        LIMITER.load(os.path.join(self.cache_dir, "trade_blocked_until.txt"),
                     os.path.join(self.cache_dir, "trade_requests.json"))
        LIMITER.pace = self.config.get("search_pace") if self.config.get("search_pace") in PACES else "safe"
        LIMITER.on_wait = lambda seconds: self.events.put(("ui", lambda: self._show_wait(seconds)))
        threading.Thread(target=self._load, daemon=True).start()
        log.info("Clipboard listener: %s, copy key listener: %s", "on" if self.tray.listening else "off, polling",
                 "on" if self.keys.listening else "off")
        self.root.after(200, self._poll_clipboard)
        self.pump_job = self.root.after(50, self._pump)
        self.root.after(LEAGUE_CHECK_MS, self._check_league)
        self.watcher = Watcher(os.path.join(self.cache_dir, "watch_seen.json"))
        self.watch_busy = False
        self.watch_found = {}  # saved search name -> Result with its new listings (shown when the note is clicked)
        self.root.after(WATCH_TICK_MS, self._watch_tick)
        self.toast(self.start_text())

    def start_text(self):
        cfg = self.config
        lines = ["Nekoro PoE2 Helper is running.",
                 "Price check: copy an item in game with " + dict(PRICE_KEYS).get(cfg.get("price_check_keys"),
                                                                                  PRICE_KEYS[0][1]) + "."]
        if cfg.get("empty_copy_opens", True):
            lines.append("Ctrl+C where there is no item opens the search.")
        if cfg.get("open_key"):
            lines.append(f"{combo_text(cfg['open_key'])} opens and closes the panel.")
        return "\n".join(lines)

    def run(self):
        self.root.mainloop()

    def quit(self):
        log.info("Quit")
        self.presence.stop()
        self.keys.stop()
        self.tray.remove()
        self.root.destroy()

    def _tray_click(self):
        state = f"League: {self.league}" if self.league else "Loading trade data…"
        self.toast(f"Nekoro PoE2 Helper is running.\n{state}\nRight click the icon to quit.", 2500)

    # background work -------------------------------------------------------
    def _load(self):
        self.loading = True
        try:
            league = resolve_league(self.cache_dir, self.config["league"])
            # another league than last time (a new one started): new mods and uniques may exist, load them anew
            last_path = os.path.join(self.cache_dir, "last_league.txt")
            try:
                with open(last_path, encoding="utf-8") as f:
                    last = f.read().strip()
            except OSError:
                last = None
            fresh = last is not None and last != league
            if fresh:
                log.info("League changed from %s to %s: loading mods and uniques anew", last, league)
                self.names = None
                self._stat_list = None
                self.market_data = None
            matcher = StatMatcher(load_stats(self.cache_dir, 0 if fresh else 86400))
            if fresh:
                load_uniques(self.cache_dir, 0)
            try:
                with open(last_path, "w", encoding="utf-8") as f:
                    f.write(league)
            except OSError:
                pass
            prices = Prices(league)
            prices.refresh()
            self.events.put(("ready", (matcher, league, prices)))
        except Exception as err:
            log.exception("Loading trade data failed")
            self.events.put(("load_error", str(err)))

    def run_bg(self, work, done):
        self.busy += 1
        self.root.after_cancel(self.pump_job)  # wake the idle pump right away
        self.pump_job = self.root.after(50, self._pump)

        def worker():
            try:
                result = work()
            except Exception as err:
                if isinstance(err, RateLimitError):
                    log.info("Rate limited: %s", err)
                else:
                    log.exception("Background task failed")
                self.events.put(("call", lambda e=err: done(None, e)))
            else:
                self.events.put(("call", lambda: done(result, None)))

        threading.Thread(target=worker, daemon=True).start()

    def _pump(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                try:
                    self._handle_event(kind, payload)
                except Exception:
                    log.exception("Event %s failed", kind)
        except queue.Empty:
            pass
        finally:
            self.pump_job = self.root.after(50 if self.busy > 0 else 100, self._pump)

    def _handle_event(self, kind, payload):
        if kind in ("ready", "load_error", "call"):
            self.busy = max(0, self.busy - 1)
        if kind in ("ready", "load_error"):
            self.loading = False
        if kind == "ready":
            self.load_error = None
            self.matcher, self.league, self.prices = payload
            self.tray_menu[1] = (f"League: {self.league}", None)
            log.info("Ready, league %s, %s ex per divine", self.league, self.prices.exalted_per_divine)
            if self.pending:
                self._show_item(*self.pending)
        elif kind == "load_error":
            self.load_error = payload
            if self.pending:
                self.toast(f"Could not load trade data:\n{payload}")
            self.root.after(RETRY_LOAD_MS, self.retry_load)
        elif kind in ("call", "ui"):
            payload()

    def retry_load(self):
        """Loads the trade data again after a failure (no internet at start, the site was down)."""
        if self.matcher is not None or self.loading:
            return
        log.info("Loading trade data again")
        self.busy += 1
        self.loading = True
        threading.Thread(target=self._load, daemon=True).start()

    def load_names(self, done):
        """done(names, err) with every name the search view knows; loaded once an hour."""
        if self.names and time.monotonic() - self.names[0] < NAMES_S:
            done(self.names[1], None)
            return
        self.names_waiting.append(done)
        if len(self.names_waiting) > 1:
            return
        prices, cache_dir = self.prices, self.cache_dir

        def work():
            prices.refresh(everything=True)
            names = [(n, "currency", None) for n in prices.by_name]
            names += [(n, "unique", base) for n, base in load_uniques(cache_dir)]
            return sorted(set(names), key=lambda e: e[0].lower())

        def loaded(names, err):
            if names:
                self.names = (time.monotonic(), names)
            waiting, self.names_waiting = self.names_waiting, []
            for callback in waiting:
                callback(names, err)

        self.run_bg(work, loaded)

    # clipboard, copy key and pointer ---------------------------------------
    def _poll_clipboard(self):
        """Backup for the clipboard listener; slow when the listener works."""
        self._check_clipboard()
        self.root.after(2000 if self.tray.listening else 200, self._poll_clipboard)

    def _check_clipboard(self):
        seq = user32.GetClipboardSequenceNumber()
        if seq == self.clip_seq:
            return
        self.clip_seq = seq
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = None
        if text and text.startswith("Item Class:") and self._wanted_copy():
            self._on_item(text)

    def _wanted_copy(self):
        """Settings > Keys can limit price checks to Ctrl+Alt+C or to Ctrl+C. An item copied without a copy key
        in game just before (another program, the keyboard hook off) is always checked."""
        mode = self.config.get("price_check_keys", "both")
        last = self.last_copy_key
        if mode == "both" or last is None or time.monotonic() - last[0] > COPY_KEY_S:
            return True
        alt = last[1]
        if (mode == "advanced" and not alt) or (mode == "plain" and alt):
            log.info("Item copied with %s: no price check (Settings > Keys)", "Ctrl+Alt+C" if alt else "Ctrl+C")
            return False
        return True

    def _on_copy_key(self, game, seq, alt=False, letter=False):
        """Ctrl+C in game: when the game copies nothing (no item under the cursor), open the search. Not with the
        right Alt (letter): Windows reports it as Ctrl+Alt, and with C it types "ć" in the chat on a Polish keyboard."""
        self.last_copy_key = (time.monotonic(), alt)
        if letter or not self.config.get("empty_copy_opens", True):
            return

        def check():
            if user32.GetClipboardSequenceNumber() == seq:
                log.info("Copy key in game, nothing copied: search opened")
                self.open_search(game)

        self.root.after(EMPTY_COPY_WAIT_MS, check)

    def _on_open_key(self, front):
        """The own panel key (Settings > Keys): opens the panel on the search over the game, closes it when it is
        open. Ignored while another program is in front, so it does not get in the way there."""
        if self.capturing_key:
            return
        panel = self.panel if self.panel and self.panel.win.winfo_exists() else None
        mine = False
        if panel is not None:
            try:
                mine = front == int(panel.win.wm_frame(), 16)
            except (ValueError, tk.TclError):
                pass
        if panel is not None and (mine or is_game(front)):
            self.close_panel("panel key")
        elif is_game(front):
            log.info("Panel key in game: search opened")
            self.open_search(front)

    def _on_item(self, text):
        try:
            with open(os.path.join(self.logs_dir, "last_item.txt"), "w", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass
        game = user32.GetForegroundWindow()
        log.info("Item copied: %s", " | ".join(text.split("\n")[:4]))
        if self.matcher is None:
            self.pending = (text, game)
            if self.load_error and not self.loading:
                self.toast(f"Could not load trade data, trying again:\n{self.load_error}")
                self.retry_load()
            return
        self._show_item(text, game)

    def _show_item(self, text, game):
        self.pending = None
        item = parse_item(text)
        if item is None:
            return
        stats = self.matcher.match_item(item)
        apply_defaults(item, stats, self.config["min_roll_percent"])
        log.info("Parsed: %s %s / %s, %s, ilvl %s, tiers %s, %d stats (%d matched, %d checked)",
                 item.rarity, item.name, item.base, item.category, item.item_level, item.has_tiers, len(stats),
                 sum(1 for s in stats if s.stat_id), sum(1 for s in stats if s.checked))
        for s in stats:
            if not s.stat_id:
                log.info("  not matched: %s (%s)", s.text, s.kind)
        self._get_panel(game).show_price(item, stats, place=True)

    def _get_panel(self, game=None):
        if self.panel and not self.panel.win.winfo_exists():
            self.panel = None
        if self.panel is None:
            self.panel = Panel(self, game)
            if not self.pointer_polling:
                self.pointer_polling = True
                self.root.after(150, self._poll_pointer)
        elif game:
            self.panel.game_hwnd = game
        return self.panel

    # price search by name ----------------------------------------------------
    def open_search(self, game=None):
        if self.prices is None:
            self.toast(f"Could not load trade data:\n{self.load_error}" if self.load_error else "Still loading trade data…")
            return
        new = self.panel is None or not self.panel.win.winfo_exists()
        panel = self._get_panel(game)
        panel.show_search(place=new)
        panel.bring_to_front()
        panel.search.focus()

    def stat_list(self):
        """[(text, group, id)] of every mod the trade site knows (from the cached stat list)."""
        if self._stat_list is None:
            try:
                self._stat_list = stat_choices(load_stats(self.cache_dir))
            except Exception:
                log.exception("Stat list for the market search failed")
                return []
        return self._stat_list

    def open_settings(self):
        new = self.panel is None or not self.panel.win.winfo_exists()
        self._get_panel().show_tool("settings", place=new)

    def set_config(self, key, value):
        self.config[key] = value
        try:
            write_json(self.config_path, self.config, indent=2)
        except OSError:
            log.exception("Saving config.json failed")
        log.info("Setting %s = %r", key, "(hidden)" if key == "discord_client_id" else value)
        if key.startswith("discord"):  # once typing stops: Discord limits how often a status may change
            if self.poke_job:
                self.root.after_cancel(self.poke_job)
            self.poke_job = self.root.after(POKE_DELAY_MS, self.presence.poke)

    def set_look(self, key, value):
        """Window colour or stripes changed: the panel is built anew in the new colours, at the same place."""
        if self.config.get(key) == value:
            return
        self.set_config(key, value)
        apply_theme(self.config.get("window_color"), self.config.get("stripes", True))
        apply_fonts(self.config.get("text_size", 0))
        self.root.after(10, self.rebuild_panel)

    def rebuild_panel(self, view="settings"):
        """Builds the panel anew (new colours, new width) at the same place, showing `view` again."""
        old = self.panel
        if old is None or not old.win.winfo_exists():
            return
        old.win.update_idletasks()
        x, y, old_w = old.win.winfo_x(), old.win.winfo_y(), old.win.winfo_width()
        anchor, game = old.anchor_right, old.game_hwnd
        shown = None  # the last price, shown again from the history without a new search
        if old.price is not None:
            key = old.price.item.raw or ("name", old.price.item.name)
            shown = next((e for e in self.history if e.key == key), None)
        draft = old.mods.read() if old.mods is not None else None  # a market search being edited, maybe unsaved
        old.had_focus = False  # no focus change: the panel comes back at once
        old.close()
        self.panel = None
        panel = self._get_panel(game)
        if shown is not None:
            panel.show_price(shown.item, shown.stats, place=False, stored=shown)
        if draft is not None:
            panel.show_mods(draft)
        if view in ("settings", "about"):
            panel.show_tool(view)
        elif view != "price" or shown is None:
            panel._tool(view if view != "price" else "settings")
        panel.win.update_idletasks()
        w, h = panel.win.winfo_reqwidth(), panel.win.winfo_reqheight()
        panel.anchor_right = anchor
        panel._move(x + (old_w - w if anchor else 0), y, w, h)

    def change_league(self, league):
        if league == self.config.get("league"):
            return
        self.set_config("league", league)
        self._reload_league()
        self.toast(f"Loading prices for league: {league}…", 2500)

    def _reload_league(self):
        self.recent.clear()
        self.names = None
        self.matcher = self.league = self.prices = None
        self.busy += 1
        self.loading = True
        threading.Thread(target=self._load, daemon=True).start()

    def _check_league(self):
        """"auto" league: once an hour the trade site's league list is read again; a new league (1.0 started)
        replaces the old one without a restart."""
        self.root.after(LEAGUE_CHECK_MS, self._check_league)
        if self.config.get("league") != "auto" or self.loading or not self.league:
            return

        def done(league, err):
            if err or not league or league == self.league or self.config.get("league") != "auto":
                return
            log.info("New league in the list: %s (was %s)", league, self.league)
            self._reload_league()
            self.toast(f"New league: {league}.\nPrices now come from it.", 6000)

        self.run_bg(lambda: resolve_league(self.cache_dir, "auto"), done)

    def open_rates(self):
        if self.prices is None:
            self.toast(f"Could not load trade data:\n{self.load_error}" if self.load_error else "Still loading trade data…")
            return
        new = self.panel is None or not self.panel.win.winfo_exists()
        self._get_panel().show_rates(place=new)

    def show_named(self, entry):
        """Shows the price of a name picked in the search view."""
        name, kind, base = entry
        if kind == "unique":
            item = Item(raw="", item_class="", rarity="Unique", name=name, base=base)
        else:
            item = Item(raw="", item_class="Stackable Currency", rarity="Currency", name=name, base=name)
        log.info("Searched by name: %s (%s)", name, kind)
        panel = self._get_panel()
        panel.show_price(item, [], place=False)
        panel.give_back_focus()

    def close_panel(self, reason="closed"):
        if self.panel:
            log.info("Panel closed: %s", reason)
            self.panel.close()
            self.panel = None

    def record(self, view, result, value_ex, text):
        """Remembers a shown price for the history view (one entry per item, newest first)."""
        if view.stored is not None:
            return  # shown again from the history
        item = view.item
        key = item.raw or ("name", item.name)
        self.history = [e for e in self.history if e.key != key]
        self.history.insert(0, HistoryEntry(key, item, view.stats, result, value_ex, text, time.time()))
        del self.history[HISTORY_MAX:]
        if self.panel and self.panel.history and self.panel.view is self.panel.history:
            self.panel.history.render()

    # watched market searches ---------------------------------------------------------------------------------------
    def watched(self):
        return [p for p in self.presets.data["mods"] if p.get("watch")]

    def _watch_tick(self):
        """Once a minute: checks the watched search that is due, if the trade limit has room for it."""
        self.root.after(WATCH_TICK_MS, self._watch_tick)
        if self.watch_busy or self.prices is None or self.loading:
            return
        watched = self.watched()
        if not watched:
            return
        try:
            minutes = max(MIN_MINUTES, float(self.config.get("watch_minutes") or DEFAULT_MINUTES))
        except (TypeError, ValueError):
            minutes = DEFAULT_MINUTES
        name = self.watcher.due([p["name"] for p in watched], time.time(), minutes * 60)
        if name is None or not LIMITER.headroom("search"):
            return
        preset = next(p for p in watched if p["name"] == name)
        query = preset_query(preset)
        if needs_login(query) or is_empty(query):
            self.watcher.checked(name)
            return
        payload = request(query)
        key = self.league + json.dumps(payload, sort_keys=True)
        league, prices = self.league, self.prices
        self.watch_busy = True
        log.info("Watch '%s': checking", name)

        def searched(found, err):
            if err or not found:
                self.watch_busy = False
                self.watcher.checked(name)
                log.info("Watch '%s' failed: %s", name, err)
                return
            ids = found.get("result", [])
            new = self.watcher.update(name, key, ids)
            if not new:
                self.watch_busy = False
                return
            log.info("Watch '%s': %d new listings", name, len(new))
            self.run_bg(lambda: fetch_listings(new[:10], found["id"], prices),
                        lambda listings, e: self._watch_found(name, found, new, listings, e))

        self.run_bg(lambda: search_ids(league, payload), searched)

    def _watch_found(self, name, found, new, listings, err):
        self.watch_busy = False
        listings = sorted(listings or [], key=lambda l: (l.exalted is None, l.exalted or 0))
        result = Result(found["id"], len(new), listings)
        self.watch_found[name] = result
        lines = [f"New on the market: {name}",
                 f"{len(new)} new listing{'s' if len(new) != 1 else ''}"
                 + (f", from {self.prices.format_exalted(listings[0].exalted)}"
                    if listings and listings[0].exalted is not None else "")]
        if listings and listings[0].item:
            lines.append(listings[0].item)
        lines.append("Click to see them.")
        if self.config.get("watch_sound", True):
            try:
                import winsound
                winsound.MessageBeep(0x40)  # the Windows "information" sound
            except Exception:
                pass
        self.toast("\n".join(lines), 20000, on_click=lambda: self.show_watch(name))

    def show_watch(self, name):
        preset = self.presets.get("mods", name)
        if preset is None:
            return
        new = self.panel is None or not self.panel.win.winfo_exists()
        panel = self._get_panel()
        panel.show_mods(preset)
        if new:
            panel.place_at_cursor()
        result = self.watch_found.get(name)
        if result is not None:
            panel.mods.show_new(result)

    def _show_wait(self, seconds):
        if self.panel and self.panel.price and self.panel.price.alive():
            self.panel.price.show_wait(seconds)

    def _poll_pointer(self):
        """Runs only while the panel is open."""
        if not self.panel:
            self.pointer_polling = False
            return
        self.panel.check_pointer(*self.root.winfo_pointerxy())
        self.root.after(150, self._poll_pointer)

    def toast(self, text, ms=4000, on_click=None):
        win = tk.Toplevel(self.root, bg=ACCENT)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        label = tk.Label(win, text=text, bg=PANEL, fg=FG, font=FONT, justify="left", padx=12, pady=8)
        label.pack(padx=1, pady=1)
        if on_click is not None:
            label.config(cursor="hand2")
            label.bind("<ButtonRelease-1>", lambda e: (win.destroy(), on_click()))
        win.update_idletasks()
        left, top, right, bottom = 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"+{right - win.winfo_reqwidth() - 24}+{bottom - win.winfo_reqheight() - 64}")
        win.after(ms, win.destroy)


class ToolButton:
    """Square icon button for the panel's right column; the name shows when the mouse rests on it."""

    def __init__(self, parent, app, icon, tip, command, hover=None):
        size = round(34 * app.scale)
        self.tip, self.command = tip, command
        self.hover_bg = hover  # None: the usual hover colour
        self.enabled, self.active, self.hover = True, False, False
        self.tip_win = self.tip_job = None
        c = self.canvas = tk.Canvas(parent, width=size, height=size, bg=TOOL_BG, highlightthickness=0, bd=0,
                                    cursor="hand2")
        c.pack(pady=(0, 4))
        self.text = c.create_text(size / 2, size / 2, text=icon, font=(app.icon_font, 13), fill=FG)
        c.bind("<Enter>", self._enter)
        c.bind("<Leave>", self._leave)
        c.bind("<ButtonRelease-1>", self._click)

    def set_state(self, enabled, active):
        self.enabled, self.active = enabled, active
        self._paint()

    def _paint(self):
        self.canvas.config(bg=(self.hover_bg or TOOL_HOVER) if self.hover and self.enabled else TOOL_BG,
                           cursor="hand2" if self.enabled else "arrow")
        color = TOOL_OFF if not self.enabled else ACCENT if self.active else FG
        self.canvas.itemconfig(self.text, fill=color)

    def _enter(self, event):
        self.hover = True
        self._paint()
        self.tip_job = self.canvas.after(350, self._show_tip)

    def _leave(self, event):
        self.hover = False
        self._paint()
        self._hide_tip()

    def _click(self, event):
        self._hide_tip()
        inside = 0 <= event.x < self.canvas.winfo_width() and 0 <= event.y < self.canvas.winfo_height()
        if self.enabled and inside:
            self.command()

    def _show_tip(self):
        self.tip_job = None
        win = self.tip_win = tk.Toplevel(self.canvas, bg=ACCENT)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        tk.Label(win, text=self.tip, bg=PANEL, fg=FG, font=FONT_S, padx=8, pady=3).pack(padx=1, pady=1)
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x = self.canvas.winfo_rootx() - w - 6  # left of the button, over the panel
        if x < virtual_screen()[0]:
            x = self.canvas.winfo_rootx() + self.canvas.winfo_width() + 6
        y = self.canvas.winfo_rooty() + (self.canvas.winfo_height() - h) // 2
        win.geometry(f"+{x}+{y}")

    def _hide_tip(self):
        if self.tip_job:
            self.canvas.after_cancel(self.tip_job)
            self.tip_job = None
        if self.tip_win:
            self.tip_win.destroy()
            self.tip_win = None


class ScrollArea:
    """A fixed-size area whose content scrolls up and down; the thin scrollbar shows only when needed."""

    BAR = 8

    def __init__(self, parent, width, height):
        self.width, self.height = width, height
        self.outer = tk.Frame(parent, bg=BG)
        self.canvas = tk.Canvas(self.outer, width=width, height=height, bg=BG, highlightthickness=0, bd=0,
                                yscrollincrement=20)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.bar = tk.Canvas(self.outer, width=self.BAR, height=height, bg=BG, highlightthickness=0, bd=0)
        self.bar.pack(side="left", fill="y")
        self.inner = tk.Frame(self.canvas, bg=BG)
        self.item = self.canvas.create_window(0, 0, window=self.inner, anchor="nw", width=width)
        self.inner.bind("<Configure>", lambda e: self._update())
        self.canvas.bind("<Configure>", lambda e: self._update())  # may be stretched taller than asked
        self.bar.bind("<Button-1>", self._drag)
        self.bar.bind("<B1-Motion>", self._drag)
        self.thumb = None

    def _shown_height(self):
        """The height really shown: the tool column can stretch the area taller than it was asked to be."""
        return max(self.height, self.canvas.winfo_height())

    def _update(self):
        h = max(self.inner.winfo_reqheight(), self._shown_height())
        self.canvas.configure(scrollregion=(0, 0, self.width, h))
        if h <= self._shown_height():
            self.canvas.yview_moveto(0)
        self._paint()

    def _paint(self):
        self.bar.delete("all")
        top, bottom = self.canvas.yview()
        if bottom - top >= 0.999:
            return
        h = self._shown_height()
        self.bar.create_rectangle(2, top * h, self.BAR - 1, max(bottom * h, top * h + 20), fill=TOOL_HOVER,
                                  outline="")

    def _drag(self, event):
        top, bottom = self.canvas.yview()
        if bottom - top >= 0.999:
            return
        self.canvas.yview_moveto(max(0.0, event.y / self._shown_height() - (bottom - top) / 2))
        self._paint()

    def resize(self, width, height):
        self.width, self.height = width, height
        self.canvas.configure(width=width, height=height)
        self.bar.configure(height=height)
        self.canvas.itemconfigure(self.item, width=width)
        self._update()

    def scroll(self, units):
        top, bottom = self.canvas.yview()
        if bottom - top < 0.999:
            self.canvas.yview_scroll(units, "units")
            self._paint()

    def top(self):
        self.canvas.yview_moveto(0)
        self._paint()

    def see(self, widget):
        """Scrolls so the widget is near the top (e.g. results under a long form, with the listings below it)."""
        self.inner.update_idletasks()
        self._update()  # the scroll region of the content as it is now (the Configure event comes later)
        total = max(self.inner.winfo_reqheight(), self._shown_height())
        top, bottom = self.canvas.yview()
        if bottom - top >= 0.999:
            return
        y = widget.winfo_rooty() - self.inner.winfo_rooty()
        if abs(y - 10 - top * total) > 30:
            self.canvas.yview_moveto(max(0.0, (y - 10) / total))
            self._paint()


class Panel:
    """The one window. Left: the current view. Right: the tool buttons (TOOLS)."""

    def __init__(self, app, game_hwnd):
        self.app, self.game_hwnd = app, game_hwnd
        self.price = self.search = self.rates = self.history = self.regex = self.settings = self.loot = self.mods = None
        self.about = self.view = None
        self.entered = False
        self.away_since = None
        self.opened_at = time.monotonic()
        self.had_focus = False
        self.anchor_right = False  # opened left of the cursor: keep the right edge when the size changes
        self.last_w = 0
        # no Windows title bar: the X is in the tool column, the column moves the panel, the grip sizes it
        win = self.win = tk.Toplevel(app.root, bg=TOOL_HOVER)  # the colour of the thin border
        win.title("Nekoro PoE2 Helper")
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", lambda: app.close_panel("X button"))
        win.bind("<Escape>", lambda e: None if app.capturing_key else app.close_panel("Esc"))
        win.bind("<Return>", self._enter)
        win.bind("<FocusIn>", lambda e: setattr(self, "had_focus", True))
        win.bind("<ButtonRelease-1>", self._released, add="+")
        win.bind("<KeyPress-c>", self._copy_key)
        win.bind("<KeyPress-C>", self._copy_key)
        # a frame a few pixels wide in the tool column's colour: every edge and corner can be dragged
        edge = self.edge = tk.Frame(win, bg=PANEL)
        edge.pack(fill="both", expand=True, padx=1, pady=1)
        self.border = max(4, round(5 * app.scale))
        shell = tk.Frame(edge, bg=BG, cursor="arrow")  # inside, never the frame's resize cursor
        shell.pack(fill="both", expand=True, padx=self.border - 1, pady=self.border - 1)
        for widget in (win, edge):  # bound on the window: the handlers ignore events from inside the panel
            widget.bind("<Motion>", self._edge_hover, add="+")
            widget.bind("<ButtonPress-1>", self._edge_press, add="+")
            widget.bind("<B1-Motion>", self._edge_drag, add="+")
            widget.bind("<ButtonRelease-1>", self._resize_end, add="+")
        side = self.side = tk.Frame(shell, bg=PANEL, padx=5, pady=6, cursor="fleur")
        side.pack(side="right", fill="y")
        width, height = self.size_from_config()
        self.area = ScrollArea(shell, width, height)
        self.area.outer.pack(side="left", fill="both", expand=True)
        self.content = self.area.inner
        win.bind("<MouseWheel>", self._wheel)
        self.close_button = ToolButton(side, app, "", "Close (Esc)", lambda: app.close_panel("X button"),
                                       hover="#b33a3a")
        tk.Frame(side, bg=PANEL, height=6).pack()  # a gap between the X and the tools
        self.tools = {key: ToolButton(side, app, icon, tip, lambda k=key: self._tool(k)) for key, icon, tip in TOOLS}
        size, gh = round(34 * app.scale), round(16 * app.scale)
        grip = self.grip = tk.Canvas(side, width=size, height=gh, bg=PANEL, highlightthickness=0, bd=0,
                                     cursor="size_nw_se")
        grip.pack(side="bottom")
        for i in range(3):  # three short diagonal lines in the corner
            d = (i + 1) * 4 * app.scale
            grip.create_line(size - 2 - d, gh - 2, size - 2, gh - 2 - d, fill=TOOL_OFF, width=1)
        grip.bind("<ButtonPress-1>", lambda e: self._resize_start("se", e))
        grip.bind("<B1-Motion>", self._resize_drag)
        grip.bind("<ButtonRelease-1>", self._resize_end)
        # anywhere without something to click (background, texts, stripes) the panel can be dragged to move it
        win.bind("<ButtonPress-1>", self._move_press, add="+")
        win.bind("<B1-Motion>", self._move_drag, add="+")
        win.bind("<ButtonRelease-1>", lambda e: setattr(self, "dragging", None), add="+")
        self.dragging = None  # moving: (dx, dy)
        self.resizing = None  # sizing: (edges, x, y, window x, window y, width, height)
        self.spawn = app.root.winfo_pointerxy()
        self.asking = False  # a Windows dialog of the panel is open

    def size_from_config(self):
        cfg, scale = self.app.config, self.app.scale
        try:
            w, h = float(cfg.get("panel_width") or PANEL_W), float(cfg.get("panel_height") or PANEL_H)
        except (TypeError, ValueError):
            w, h = PANEL_W, PANEL_H
        left, top, right, bottom = virtual_screen()
        w = min(max(w, MIN_W) * scale, right - left - 100)
        h = min(max(h, MIN_H) * scale, bottom - top - 100)
        return round(w), round(h)

    @property
    def text_width(self):
        """Room for text in a view (the view area minus the views' side padding), in pixels."""
        return self.area.width - round(26 * self.app.scale)

    # moving and sizing (no Windows frame) ---------------------------------------
    def _movable(self, widget):
        """True for what can be grabbed to move the panel: frames, plain texts and the view's background, but not
        the resize frame, buttons, fields, lists, checkboxes or texts that do something when clicked."""
        if widget in (self.win, self.edge):
            return False
        try:
            if widget.winfo_class() not in ("Frame", "Label", "Canvas"):
                return False
            own = widget.bind()  # the widget's own bindings: a click on it does something
        except (AttributeError, tk.TclError):
            return False
        return not any("Button" in seq or "B1" in seq for seq in own)

    def _move_press(self, event):
        if self.resizing or not self._movable(event.widget):
            self.dragging = None
            return
        self.dragging = (event.x_root - self.win.winfo_x(), event.y_root - self.win.winfo_y())

    def _move_drag(self, event):
        if self.dragging and not self.resizing:
            self.win.geometry(f"+{event.x_root - self.dragging[0]}+{event.y_root - self.dragging[1]}")

    EDGE_CURSORS = {"w": "size_we", "e": "size_we", "n": "size_ns", "s": "size_ns", "nw": "size_nw_se",
                    "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw"}

    def _edges(self, event):
        """Which edges the pointer is on ("n", "se", ...), or "" when it is not on the frame."""
        if event.widget not in (self.win, self.edge):
            return ""
        win = self.win
        x, y = event.x_root - win.winfo_rootx(), event.y_root - win.winfo_rooty()
        w, h = win.winfo_width(), win.winfo_height()
        corner = round(18 * self.app.scale)  # near a corner both edges move
        vertical = "n" if y < corner else "s" if y > h - corner else ""
        horizontal = "w" if x < corner else "e" if x > w - corner else ""
        return vertical + horizontal

    def _edge_hover(self, event):
        edges = self._edges(event)
        if edges and not self.resizing:
            event.widget.configure(cursor=self.EDGE_CURSORS.get(edges, "arrow"))

    def _edge_press(self, event):
        edges = self._edges(event)
        if edges:
            self._resize_start(edges, event)

    def _edge_drag(self, event):
        if self.resizing:
            self._resize_drag(event)

    def _resize_start(self, edges, event):
        win = self.win
        self.resizing = (edges, event.x_root, event.y_root, win.winfo_x(), win.winfo_y(), self.area.width,
                         self.area.height)

    def _resize_drag(self, event):
        if not self.resizing:
            return
        edges, x0, y0, wx, wy, w0, h0 = self.resizing
        scale = self.app.scale
        left, top, right, bottom = virtual_screen()
        dx, dy = event.x_root - x0, event.y_root - y0
        w, h, x, y = w0, h0, wx, wy
        # the panel is never lower than its tool column, so the view area need not be either
        min_w, min_h = round(MIN_W * scale), max(round(MIN_H * scale), self.side.winfo_reqheight())
        if "e" in edges:
            w = min(max(w0 + dx, min_w), right - wx - 60)
        elif "w" in edges:
            w = min(max(w0 - dx, min_w), w0 + wx - left)
            x = wx + (w0 - w)  # the right edge stays
        if "s" in edges:
            h = min(max(h0 + dy, min_h), bottom - wy - 20)
        elif "n" in edges:
            h = min(max(h0 - dy, min_h), h0 + wy - top)
            y = wy + (h0 - h)  # the bottom edge stays
        if (w, h) != (self.area.width, self.area.height):
            self.area.resize(w, h)
            self.win.geometry(f"+{x}+{y}")
            self.win.update_idletasks()
            self.last_w = self.win.winfo_reqwidth()

    def _resize_end(self, event=None):
        if not self.resizing:
            return
        old_w = self.resizing[5]
        self.resizing = None
        scale = self.app.scale
        self.app.set_config("panel_width", round(self.area.width / scale))
        self.app.set_config("panel_height", round(self.area.height / scale))
        log.info("Panel size: %d x %d", self.area.width, self.area.height)
        if self.area.width != old_w:  # texts wrap at the width a view was built with: build them anew
            self.app.root.after(10, lambda: self.app.rebuild_panel(self.current_key()))

    def current_key(self):
        for key in ("price", "search", "mods", "rates", "history", "regex", "loot", "settings", "about"):
            if getattr(self, key) is self.view and self.view is not None:
                return key
        return "settings"

    def _wheel(self, event):
        """The mouse wheel scrolls the view, unless it is over a list or table that scrolls itself."""
        widget = event.widget
        try:
            if widget.winfo_class() in ("Text", "Listbox") and widget.yview() != (0.0, 1.0):
                return
        except (AttributeError, tk.TclError):
            pass
        self.area.scroll(-3 if event.delta > 0 else 3)

    # keyboard: the game must get it back, or Ctrl+C on the next item lands here -------
    def _enter(self, event):
        if self.view:
            self.view.on_enter()
            self.give_back_focus()

    def _released(self, event):
        """A click on a button or checkbox: the keyboard goes back to the game. Typing fields keep it."""
        try:
            cls = event.widget.winfo_class()
            if cls in ("Entry", "Listbox", "Menubutton") or (cls == "Text" and str(event.widget["state"]) == "normal"):
                return
        except (AttributeError, tk.TclError):
            return
        self.win.after(50, self.give_back_focus)

    def _copy_key(self, event):
        """Ctrl+C / Ctrl+Alt+C reached the panel instead of the game, so the game copied nothing."""
        if not event.state & 0x4:  # Control
            return None
        alt = bool(event.state & 0x20000)
        widget = event.widget
        if not alt and widget.winfo_class() == "Entry" and widget.selection_present():
            return None  # copying text from a field
        if not self.game_hwnd:
            return None
        log.info("Copy key while the panel had the keyboard: keyboard given back to the game")
        self.give_back_focus(force=True)
        self.app.toast("The price panel had the keyboard.\nPress the copy key on the item again.", 2500)
        return "break"

    def give_back_focus(self, force=False):
        """Hands the keyboard back to the game. Not while the search view waits for typing (unless forced)."""
        if not self.game_hwnd or not self.win.winfo_exists():
            return
        if getattr(self.view, "keeps_keyboard", False) and not force:
            return
        try:
            me = int(self.win.wm_frame(), 16)
        except (ValueError, tk.TclError):
            return
        if user32.GetForegroundWindow() == me:
            user32.SetForegroundWindow(self.game_hwnd)

    # views -----------------------------------------------------------------
    def _tool(self, key):
        if key == "price" and self.price:
            self.show(self.price)
        elif key == "search":
            self.show_search()
            self.search.focus()
        elif key == "rates":
            self.show_rates()
        elif key == "history":
            if self.history is None:
                self.history = HistoryView(self)
            self.show(self.history)
            self.history.render()
        elif key == "regex":
            if self.regex is None:
                self.regex = RegexView(self)
            self.show(self.regex)
        elif key == "loot":
            if self.loot is None:
                self.loot = LootFilterView(self)
            self.show(self.loot)
        elif key == "settings":
            self.show_tool("settings")
        elif key == "about":
            self.show_tool("about")
        elif key == "mods":
            self.show_mods()
        elif key == "browser" and hasattr(self.view, "open_browser"):
            self.view.open_browser()
        elif key == "help" and self.view:
            self.view.toggle_help()
            self.relayout()

    def show(self, view, place=False):
        if self.view is not view:
            if self.view is not None and self.view.frame.winfo_exists():
                self.view.frame.pack_forget()
            view.frame.pack(fill="both", expand=True)
            self.view = view
            self.area.top()
        self.tools["price"].set_state(self.price is not None, view is self.price)
        self.tools["search"].set_state(True, view is self.search)
        self.tools["rates"].set_state(True, view is self.rates)
        self.tools["history"].set_state(True, view is self.history)
        self.tools["regex"].set_state(True, view is self.regex)
        self.tools["loot"].set_state(True, view is self.loot)
        self.tools["settings"].set_state(True, view is self.settings)
        self.tools["about"].set_state(True, view is self.about)
        self.tools["mods"].set_state(True, view is self.mods)
        self.tools["browser"].set_state(hasattr(view, "open_browser"), False)
        self.tools["help"].set_state(True, False)
        if place:
            self.place_at_cursor()
        else:
            self.relayout()

    def show_price(self, item, stats, place, stored=None):
        old = self.price
        self.price = PriceView(self, item, stats, stored)
        self.show(self.price, place)
        if old is not None:
            old.frame.destroy()
        self.price.start()

    def show_search(self, place=False):
        if self.search is None:
            self.search = SearchView(self)
        self.show(self.search, place)

    def show_tool(self, key, place=False):
        if key == "about":
            if self.about is None:
                self.about = AboutView(self)
            self.show(self.about, place)
        elif key == "settings":
            if self.settings is None:
                self.settings = SettingsView(self)
            else:
                self.settings.refresh()
            self.show(self.settings, place)

    def show_mods(self, preset=None):
        if self.mods is None:
            self.mods = MarketView(self)
        self.show(self.mods)
        if preset is not None:
            self.mods.load(preset)

    def show_rates(self, place=False):
        if self.rates is None:
            self.rates = RatesView(self)
        self.show(self.rates, place)
        self.rates.load()

    # position --------------------------------------------------------------
    def place_at_cursor(self):
        win = self.win
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        px, py = self.app.root.winfo_pointerxy()
        offset = self.app.config["popup_offset_px"]
        m_left, _, m_right, _ = monitor_at(px, py)
        # the cursor on the right half (inventory): open on its left; on the left half (e.g. the ritual
        # window): open on its right, so the panel never covers what is being checked
        self.anchor_right = px >= (m_left + m_right) // 2
        x = px - offset - w if self.anchor_right else px + offset
        self._move(x, py - h // 3, w, h)

    def relayout(self):
        """After the content changed size: stay where it is (right edge fixed if it opened left of the cursor)."""
        win = self.win
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x, y = win.winfo_x(), win.winfo_y()
        if self.anchor_right and self.last_w:
            x += self.last_w - w
        self._move(x, y, w, h)

    def _move(self, x, y, w, h):
        left, top, right, bottom = virtual_screen()
        x = min(max(x, left), right - w - 8)
        y = min(max(y, top), bottom - h - 48)
        self.win.geometry(f"+{x}+{y}")
        self.last_w = w

    def bring_to_front(self):
        """Takes the keyboard focus from the game so typing goes into the search box. Windows only lets the
        program in front give away focus, so this joins the front window's input for a moment."""
        win = self.win
        win.update_idletasks()
        try:
            hwnd = int(win.wm_frame(), 16)
        except (ValueError, tk.TclError):
            return
        front = user32.GetForegroundWindow()
        if front == hwnd:
            return
        me = kernel32.GetCurrentThreadId()
        other = user32.GetWindowThreadProcessId(front, None) if front else 0
        if other and other != me:
            user32.AttachThreadInput(me, other, True)
        user32.SetForegroundWindow(hwnd)
        if other and other != me:
            user32.AttachThreadInput(me, other, False)

    # closing ---------------------------------------------------------------
    def check_pointer(self, px, py):
        """Closes the panel when the mouse leaves it, or moves far away if it never came in."""
        win = self.win
        if not win.winfo_exists():
            return
        cfg = self.app.config
        if not cfg["close_on_mouse_leave"] or self.asking:
            return
        now = time.monotonic()
        x, y = win.winfo_rootx(), win.winfo_rooty()
        w, h = win.winfo_width(), win.winfo_height()
        margin = cfg["leave_margin_px"]
        near = x - margin <= px <= x + w + margin and y - margin <= py <= y + h + margin
        if x <= px <= x + w and y <= py <= y + h:
            self.entered = True
        if near:
            self.away_since = None
        elif self.away_since is None:
            self.away_since = now
        if self.entered:
            if self.away_since is not None and now - self.away_since >= cfg["leave_delay_s"]:
                self.app.close_panel("mouse left")
        elif now - self.opened_at >= cfg["min_open_s"]:
            if abs(px - self.spawn[0]) + abs(py - self.spawn[1]) > cfg["far_away_px"]:
                self.app.close_panel("mouse moved away")

    def _ask(self, dialog, **options):
        """A Windows dialog over the panel. The mouse leaves the panel for it, so the panel does not close meanwhile, and
        after it waits for the mouse as if it had just opened."""
        self.asking = True
        try:
            return dialog(parent=self.win, **options)
        finally:
            self.asking, self.entered, self.away_since = False, False, None
            self.opened_at, self.spawn = time.monotonic(), self.app.root.winfo_pointerxy()

    def ask_color(self, color, title):
        """The Windows colour window: "#rrggbb", or None when cancelled."""
        from tkinter import colorchooser
        picked = self._ask(colorchooser.askcolor, color=color, title=title)
        return parse_color(picked[1]) if picked and picked[1] else None

    def ask_file(self, title, types):
        from tkinter import filedialog
        return self._ask(filedialog.askopenfilename, title=title, filetypes=types) or None

    def close(self):
        for tool in [*self.tools.values(), self.close_button]:
            tool._hide_tip()
        if self.win.winfo_exists():
            self.win.destroy()
        if self.had_focus and self.game_hwnd:
            user32.SetForegroundWindow(self.game_hwnd)


class SearchView:
    """Type a name, pick it from the list: currency, fragments, runes and other exchange items from poe.ninja,
    and every unique item from the trade site."""

    MAX_SHOWN = 14
    keeps_keyboard = True  # typing goes here: clicks do not give the keyboard back to the game

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.names = []  # (name, kind, base)
        self.shown = []
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Search a price", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(body, text=f"Currency or unique · {self.app.league}", bg=BG, fg=DIM, font=FONT_S,
                 anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=SEARCH_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)
        self.entry = tk.Entry(body, width=42, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT)
        self.entry.pack(fill="x", pady=(8, 6), ipady=3)
        self.entry.bind("<KeyRelease>", self._on_key)
        self.entry.bind("<Down>", lambda e: self._move(1))
        self.entry.bind("<Up>", lambda e: self._move(-1))
        self.list = tk.Listbox(body, height=self.MAX_SHOWN, bg=BG, fg=FG, font=FONT, relief="flat",
                               selectbackground=ACCENT, selectforeground=BG, highlightthickness=0, activestyle="none")
        self.list.bind("<Double-Button-1>", lambda e: self._choose())  # shown only with something to pick
        self.status = tk.Label(body, text="Loading names…", bg=BG, fg=DIM, font=FONT_S, anchor="w")
        self.status.pack(fill="x", pady=(6, 0))
        self.app.load_names(self._loaded)

    def focus(self):
        self.entry.focus_force()
        self.entry.select_range(0, "end")

    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        self._choose()

    def _loaded(self, names, err):
        if not self.frame.winfo_exists():
            return
        if err:
            self.status.config(text=f"Could not load names: {err}")
            return
        self.names = names
        self._on_key()

    def _on_key(self, event=None):
        if event is not None and event.keysym in ("Up", "Down", "Return", "Escape"):
            return
        words = self.entry.get().lower().split()
        if not words:
            matches = []
        else:
            matches = [e for e in self.names if all(w in e[0].lower() for w in words)]
            text = " ".join(words)
            matches.sort(key=lambda e: (not e[0].lower().startswith(text), len(e[0])))
        self.shown = matches[:self.MAX_SHOWN]
        self.list.delete(0, "end")
        for i, (name, kind, base) in enumerate(self.shown):
            self.list.insert("end", f" {name}   ({base}, unique)" if kind == "unique" and base else f" {name}")
            self.list.itemconfig(i, background=row_color(i))
        if self.shown:
            self.list.selection_set(0)
            self.list.config(height=len(self.shown))
            if not self.list.winfo_manager():
                self.list.pack(fill="x", before=self.status)
        elif self.list.winfo_manager():
            self.list.pack_forget()
        if not self.names:
            return  # still "Loading names…" or the error
        if not words:
            text = ""  # the user, 2026-12-06: no hint rather than a vague one
        elif self.shown:
            more = len(matches) - len(self.shown)
            text = ("Up/Down picks, Enter or double click shows the price."
                    + (f" {more} more: type more of the name." if more > 0 else ""))
        else:
            text = "Nothing found. Here are currency and unique items; for other items copy them in game."
        self.status.config(text=text)

    def _move(self, step):
        if not self.shown:
            return "break"
        current = self.list.curselection()
        i = max(0, min(len(self.shown) - 1, (current[0] if current else -1) + step))
        self.list.selection_clear(0, "end")
        self.list.selection_set(i)
        self.list.see(i)
        return "break"

    def _choose(self):
        current = self.list.curselection()
        if not self.shown or not current:
            return
        self.app.show_named(self.shown[current[0]])


def short_number(x):
    if x >= 100:
        return f"{x:,.0f}".replace(",", " ")
    return f"{x:.3g}" if x >= 0.001 else f"{x:.1e}"


class RatesView:
    """Currency exchange rates from poe.ninja (Currency category) and a small converter."""

    CONVERT_COUNT = 16  # currencies offered in the converter: the most traded ones

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.values = {}  # name -> divine value
        self.shown_at = None
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Currency rates", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        self.info = tk.Label(body, text="poe.ninja", bg=BG, fg=DIM, font=FONT_S, anchor="w")
        self.info.pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=RATES_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)
        self.main = tk.Label(body, text="Loading…", bg=BG, fg=FG, font=FONT_B, anchor="w")
        self.main.pack(fill="x", pady=(8, 6))
        conv = tk.Frame(body, bg=BG)
        conv.pack(fill="x", pady=(0, 8))
        self.amount = tk.Entry(conv, width=7, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S,
                               justify="right")
        self.amount.insert(0, "1")
        self.amount.pack(side="left", ipady=3)
        self.amount.bind("<KeyRelease>", lambda e: self._convert())
        self.choice = tk.StringVar(value="Divine Orb")
        self.menu = tk.OptionMenu(conv, self.choice, "Divine Orb")
        self.menu.config(bg=PANEL, fg=FG, activebackground=TOOL_HOVER, activeforeground=FG, relief="flat",
                         highlightthickness=0, bd=0, font=FONT_S, indicatoron=False, padx=8, pady=2)
        self.menu["menu"].config(bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=BG, font=FONT_S)
        self.menu.pack(side="left", padx=6)
        self.result = tk.Label(conv, text="", bg=BG, fg=ACCENT, font=FONT_S, anchor="w")
        self.result.pack(side="left")
        s = self.app.scale
        self.table = tk.Text(body, width=54, height=23, bg=BG, fg=FG, font=FONT_S, relief="flat", bd=0,
                             highlightthickness=0, cursor="arrow", wrap="none",
                             tabs=(round(270 * s), "right", round(345 * s), "right"))
        self.table.pack(fill="x")
        self.table.tag_config("head", foreground=DIM)
        self.table.tag_config("band", background=STRIPE)
        self.table.config(spacing1=2, spacing3=2)
        self.table.tag_config("rare", foreground=TOOL_OFF)
        self.table.tag_config("up", foreground="#9be29b")
        self.table.tag_config("down", foreground=LOW)
        self.table.tag_config("same", foreground=DIM)
        self.table.config(state="disabled")

    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        self._convert()

    def load(self):
        """Shows the rates, loading them again from poe.ninja when older than half an hour."""
        if self.app.prices is None:  # a league is loading: try again shortly
            self.main.config(text="Loading…")
            self.frame.after(1000, lambda: self.panel.view is self and self.load())
            return
        self.app.run_bg(self.app.prices.refresh, self._loaded)

    def _loaded(self, _, err):
        if not self.frame.winfo_exists():
            return
        prices = self.app.prices
        if err and not prices.rates:
            self.main.config(text="Could not load rates")
            self.info.config(text=str(err))
            return
        if prices.loaded_at != self.shown_at:
            self._render()

    def _value_text(self, value):
        epd = self.app.prices.exalted_per_divine or 0
        ex = value * epd
        if value >= 1 or not epd:
            return f"{short_number(value)} div"
        if ex >= 1:
            return f"{short_number(ex)} ex"
        return f"{short_number(1 / ex)} per ex" if ex > 0 else "?"

    def _render(self):
        prices = self.app.prices
        self.shown_at = prices.loaded_at
        epd, cpd = prices.exalted_per_divine, prices.chaos_per_divine
        rows = sorted(prices.rates, key=lambda r: -r[1])
        self.values = {name: value for name, value, _, _ in rows}
        when = time.strftime("%H:%M", time.localtime(prices.loaded_at))
        self.info.config(text=f"poe.ninja · in-game exchange · {self.app.league} · loaded {when}")
        main = []
        if epd:
            main.append(f"1 div = {short_number(epd)} ex")
        if cpd:
            main.append(f"1 div = {short_number(cpd)} chaos")
        if epd and cpd:
            main.append(f"1 chaos = {short_number(epd / cpd)} ex")
        self.main.config(text="   ·   ".join(main) or "No rates")
        names = [r[0] for r in sorted(rows, key=lambda r: -r[3])[:self.CONVERT_COUNT]]
        names.sort(key=lambda n: -self.values[n])
        menu = self.menu["menu"]
        menu.delete(0, "end")
        for name in names:
            menu.add_command(label=name, command=lambda n=name: self._pick(n))
        if self.choice.get() not in self.values:
            self.choice.set("Divine Orb")
        self._convert()
        t = self.table
        t.config(state="normal")
        t.delete("1.0", "end")
        t.insert("end", " Currency\tValue\t7 days \n", "head")
        for i, (name, value, change, volume) in enumerate(rows):
            band = ("band",) if row_color(i) != BG else ()
            rare = ("rare",) if volume < 1 else ()
            t.insert("end", f" {name}\t{self._value_text(value)}\t", rare + band)
            if change is None:
                t.insert("end", "\n", band)
            else:
                color = "up" if change >= 5 else "down" if change <= -5 else "same"
                t.insert("end", f"{change:+.0f}% \n", (rare or (color,)) + band)
        t.config(state="disabled")
        if self.panel.view is self:
            self.panel.relayout()

    def _pick(self, name):
        self.choice.set(name)
        self._convert()
        self.panel.give_back_focus()

    def _convert(self):
        prices = self.app.prices
        try:
            amount = float(self.amount.get().replace(",", "."))
        except ValueError:
            self.result.config(text="")
            return
        value = self.values.get(self.choice.get())
        if value is None or not prices.exalted_per_divine:
            self.result.config(text="")
            return
        div = amount * value
        parts = [f"{short_number(div * prices.exalted_per_divine)} ex", f"{short_number(div)} div"]
        if prices.chaos_per_divine:
            parts.append(f"{short_number(div * prices.chaos_per_divine)} chaos")
        self.result.config(text="= " + " · ".join(parts))


class HistoryView:
    """Every item priced in this session: newest first or by price; a click shows that price again."""

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.by_price = False
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Price history", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        self.info = tk.Label(body, text="", bg=BG, fg=DIM, font=FONT_S, anchor="w")
        self.info.pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=HISTORY_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(8, 6))
        self.sort_buttons = {}
        for key, text in (("new", "Newest"), ("price", "Highest price")):
            self.sort_buttons[key] = small_button(bar, text, lambda k=key: self._sort(k))
        small_button(bar, "Clear", self._clear, side="right")
        s = self.app.scale
        self.table = tk.Text(body, width=58, height=24, bg=BG, fg=FG, font=FONT_S, relief="flat", bd=0,
                             highlightthickness=0, cursor="arrow", wrap="none",
                             tabs=(round(300 * s), "right", round(370 * s), "right"))
        self.table.pack(fill="x")
        self.table.tag_config("head", foreground=DIM)
        self.table.tag_config("dim", foreground=DIM)
        self.table.tag_config("band", background=STRIPE)
        self.table.config(spacing1=2, spacing3=2)
        for rarity, color in RARITY_COLORS.items():
            self.table.tag_config("r_" + rarity, foreground=color)
        self.table.config(state="disabled")

    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        pass

    def _sort(self, key):
        self.by_price = key == "price"
        self.render()

    def _clear(self):
        self.app.history.clear()
        self.render()

    def render(self):
        entries = list(self.app.history)
        if self.by_price:
            entries.sort(key=lambda e: -1 if e.value_ex is None else e.value_ex, reverse=True)
        for key, button in self.sort_buttons.items():
            active = (key == "price") == self.by_price
            button.config(bg=ACCENT if active else PANEL, fg=BG if active else FG)
        self.info.config(text=f"{len(entries)} items priced since the program started · click one to see it again")
        t = self.table
        t.config(state="normal")
        t.delete("1.0", "end")
        if not entries:
            t.insert("end", "Nothing priced yet. Copy an item in game.", "dim")
        else:
            t.insert("end", " Item\tPrice\tWhen \n", "head")
        for i, entry in enumerate(entries):
            tag = f"row{i}"
            item = entry.item
            name = item.name or item.base or "?"
            if item.rarity in ("Rare", "Magic") and item.base and item.base != name:
                name += f" · {item.base}"
            if len(name) > 44:
                name = name[:43] + "…"
            band = ("band",) if row_color(i) != BG else ()
            t.insert("end", " " + name, ("r_" + item.rarity, tag) + band)
            t.insert("end", f"\t{entry.text}\t{ago(entry.when)} \n",
                     (("dim", tag) if entry.value_ex is None else (tag,)) + band)
            t.tag_bind(tag, "<Button-1>", lambda e, entry=entry: self._open(entry))
            t.tag_bind(tag, "<Enter>", lambda e: t.config(cursor="hand2"))
            t.tag_bind(tag, "<Leave>", lambda e: t.config(cursor="arrow"))
        t.config(state="disabled")
        if self.panel.view is self:
            self.panel.relayout()

    def _open(self, entry):
        log.info("History: shown again %s", entry.item.name or entry.item.base)
        self.panel.show_price(entry.item, entry.stats, place=False, stored=entry)


class RegexView:
    """Builds a regex for the stash or vendor search from common mods; Copy puts it in the clipboard."""

    COLUMNS = [("Life and defence", "Resistances", "Speed"), ("Damage", "Skill levels", "Attributes and loot")]

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.path = os.path.join(self.app.cache_dir, "regex.json")
        saved = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            pass
        chosen = saved.get("chosen", {})
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Stash search regex", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(body, text="Pick mods, Copy, then Ctrl+V in the stash or vendor search box.", bg=BG, fg=DIM,
                 font=FONT_S, anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=REGEX_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)
        columns = tk.Frame(body, bg=BG)
        columns.pack(fill="x", pady=(8, 4))
        self.rows = []  # (label, mod text, BooleanVar, Entry)
        for c, groups in enumerate(self.COLUMNS):
            col = tk.Frame(columns, bg=BG)
            col.grid(row=0, column=c, sticky="nw", padx=(0, 18) if c == 0 else 0)
            r = 0
            for group in groups:
                tk.Label(col, text=group, bg=BG, fg=ACCENT, font=FONT_H, anchor="w").grid(
                    row=r, column=0, columnspan=2, sticky="w", pady=(6 if r else 0, 0))
                r += 1
                n = 0
                for g, label, text in stash_regex.PRESETS:
                    if g != group:
                        continue
                    color = stripe_row(col, r, 2, n)
                    n += 1
                    var = tk.BooleanVar(value=label in chosen)
                    tk.Checkbutton(col, text=label, variable=var, command=self._update, anchor="w",
                                   **check_style(color)).grid(row=r, column=0, sticky="w", padx=(2, 0))
                    entry = tk.Entry(col, width=4, bg=PANEL, fg=FG, insertbackground=FG, relief="flat",
                                     font=FONT_S, justify="right")
                    if chosen.get(label):
                        entry.insert(0, str(chosen[label]))
                    entry.grid(row=r, column=1, sticky="e", padx=(6, 3), pady=2)
                    entry.bind("<KeyRelease>", lambda e: self._update())
                    self.rows.append((label, text, var, entry))
                    r += 1
        tk.Label(columns, text="Box = minimum value (empty: any value).", bg=BG, fg=DIM, font=FONT_S).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        mode = tk.Frame(body, bg=BG)
        mode.pack(fill="x", pady=(4, 6))
        self.need_all = tk.BooleanVar(value=bool(saved.get("all")))
        for value, text in ((False, "Any of them"), (True, "All of them")):
            tk.Radiobutton(mode, text=text, variable=self.need_all, value=value, command=self._update, bg=BG, fg=FG,
                           activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=FONT_S,
                           highlightthickness=0, bd=0).pack(side="left", padx=(0, 12))
        self.out = tk.Text(body, height=3, wrap="char", bg=PANEL, fg=ACCENT, insertbackground=FG, relief="flat",
                           font=("Consolas", 9), padx=6, pady=4, bd=0, highlightthickness=0)
        self.out.pack(fill="x")
        self.out.bind("<KeyRelease>", lambda e: self._show_length())
        self.out.bind("<Return>", lambda e: "break")  # one line: Enter does not add a new line
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(6, 0))
        small_button(bar, "Copy", self._copy)
        small_button(bar, "Clear", self._clear)
        self.status = tk.Label(bar, text="", bg=BG, fg=DIM, font=FONT_S)
        self.status.pack(side="left", padx=(6, 0))

        tk.Label(body, text="Saved regexes", bg=BG, fg=ACCENT, font=FONT_H, anchor="w").pack(fill="x", pady=(12, 2))
        tk.Label(body, text="The box above can also be typed in (e.g. a regex from a website).", bg=BG, fg=DIM,
                 font=FONT_S, anchor="w").pack(fill="x")
        save = tk.Frame(body, bg=BG)
        save.pack(fill="x", pady=(4, 4))
        self.name = tk.Entry(save, width=28, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S)
        self.name.pack(side="left", ipady=2)
        self.name.bind("<Return>", lambda e: (self._save_preset(), "break")[1])
        small_button(save, "Save as", self._save_preset).pack_configure(padx=(6, 0))
        self.saved_box = tk.Frame(body, bg=BG)
        self.saved_box.pack(fill="x")
        self._update(save=False)
        self._render_saved()

    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        self._copy()

    def _chosen(self):
        out = []
        for label, text, var, entry in self.rows:
            if var.get():
                try:
                    minimum = int(float(entry.get().replace(",", ".")))
                except ValueError:
                    minimum = None
                out.append((label, text, minimum))
        return out

    def _text(self):
        return self.out.get("1.0", "end").strip()

    def _set_text(self, text):
        self.out.delete("1.0", "end")
        self.out.insert("1.0", text)
        self._show_length()

    def _show_length(self):
        text = self._text()
        if not text:
            self.status.config(text="Nothing picked yet.", fg=DIM)
        elif len(text) > stash_regex.MAX_LENGTH:
            self.status.config(text=f"{len(text)} / {stash_regex.MAX_LENGTH} characters: too long for the game, "
                                    "pick fewer.", fg=WARN)
        else:
            self.status.config(text=f"{len(text)} / {stash_regex.MAX_LENGTH} characters", fg=DIM)

    def _update(self, save=True):
        chosen = self._chosen()
        text = stash_regex.build([(t, m) for _, t, m in chosen], self.need_all.get())
        self._set_text(text)
        if save:
            try:
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump({"chosen": {label: m for label, _, m in chosen}, "all": self.need_all.get()}, f)
            except OSError:
                pass

    def _copy(self, text=None, name=None):
        text = self._text() if text is None else text
        if not text:
            return
        root = self.app.root
        root.clipboard_clear()
        root.clipboard_append(text)
        log.info("Regex copied: %s", text)
        what = f"'{name}' copied" if name else "Copied"
        self.status.config(text=f"{what}. In game: click the search box, Ctrl+V.", fg=ACCENT)

    # saved regexes -------------------------------------------------------------------
    def _save_preset(self):
        name, text = self.name.get().strip(), self._text()
        if not name or not text:
            self.status.config(text="Type a name and pick mods (or type a regex) first.", fg=WARN)
            return
        chosen = {label: m for label, _, m in self._chosen()}
        self.app.presets.put("regex", {"name": name, "text": text, "chosen": chosen, "all": self.need_all.get()})
        log.info("Regex preset saved: %s", name)
        self.status.config(text=f"Saved as '{name}'.", fg=ACCENT)
        self._render_saved()

    def _render_saved(self):
        box = self.saved_box
        for child in box.winfo_children():
            child.destroy()
        names = self.app.presets.names("regex")
        if not names:
            tk.Label(box, text="Nothing saved yet: pick mods, type a name, Save as.", bg=BG, fg=DIM,
                     font=FONT_S, anchor="w").grid(row=0, column=0, sticky="w")
            return
        box.columnconfigure(0, weight=1)
        for i, name in enumerate(names):
            color = stripe_row(box, i, 3, i)
            label = tk.Label(box, text=name, bg=color, fg=FG, font=FONT_S, anchor="w", padx=4, cursor="hand2")
            label.grid(row=i, column=0, sticky="we", pady=1)
            label.bind("<ButtonRelease-1>", lambda e, n=name: self._load_preset(n))
            small_button(box, "Copy", lambda n=name: self._copy_preset(n), side=None).grid(row=i, column=1, padx=4,
                                                                                          pady=2)
            small_button(box, "×", lambda n=name: self._delete_preset(n), side=None).grid(row=i, column=2,
                                                                                         padx=(0, 4), pady=2)
        tk.Label(box, text="Click a name to load it into the boxes above.", bg=BG, fg=DIM, font=FONT_S,
                 anchor="w").grid(row=len(names), column=0, columnspan=3, sticky="w", pady=(4, 0))
        self.panel.relayout()

    def _copy_preset(self, name):
        preset = self.app.presets.get("regex", name)
        if preset:
            self._copy(preset.get("text", ""), name)

    def _load_preset(self, name):
        preset = self.app.presets.get("regex", name)
        if not preset:
            return
        chosen = preset.get("chosen") or {}
        for label, _, var, entry in self.rows:
            var.set(label in chosen)
            entry.delete(0, "end")
            if chosen.get(label) is not None:
                entry.insert(0, str(chosen[label]))
        self.need_all.set(bool(preset.get("all")))
        self._update()
        self._set_text(preset.get("text", ""))  # it may have been typed by hand
        self.name.delete(0, "end")
        self.name.insert(0, name)
        self.status.config(text=f"'{name}' loaded.", fg=ACCENT)

    def _delete_preset(self, name):
        self.app.presets.remove("regex", name)
        log.info("Regex preset deleted: %s", name)
        self.status.config(text=f"'{name}' deleted.", fg=DIM)
        self._render_saved()

    def _clear(self):
        for _, _, var, entry in self.rows:
            var.set(False)
            entry.delete(0, "end")
        self._update()


class LootFilterView:
    """Makes loot filters from NeverSink's (lootfilter.py) and saves every strictness version into the game's filter
    folder. Two tabs in the same order: Items (what is shown: a rule for any category or item) and Looks (how)."""

    PARTS = [("text", "Text"), ("back", "Background"), ("border", "Border")]
    TABS = [("items", "Items"), ("looks", "Looks")]

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Loot Filter", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(body, text=f"Based on NeverSink's filter {lootfilter.version()}.", bg=BG, fg=DIM, font=FONT_S,
                 anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=FILTER_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6,
                             wraplength=panel.text_width)
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(8, 0))
        small_button(bar, "Save To Game", self._save)
        small_button(bar, "Open Folder", self._open_folder)
        self.status = tk.Label(body, text="Saves all 7 strictness versions, Nekoro 1 Soft to Nekoro 7 Uber plus.", bg=BG,
                               fg=DIM, font=FONT_S, anchor="w", justify="left", wraplength=panel.text_width)
        self.status.pack(fill="x", pady=(4, 0))
        tabs = tk.Frame(body, bg=BG)
        tabs.pack(fill="x", pady=(10, 0))
        self.tab_labels = {}
        for key, text in self.TABS:
            label = self.tab_labels[key] = tk.Label(tabs, text=text, font=FONT_S, padx=16, pady=4, cursor="hand2")
            label.pack(side="left", padx=(0, 4))
            label.bind("<ButtonRelease-1>", lambda e, k=key: self.show_tab(k))
        self.items_tab, self.looks_tab = tk.Frame(body, bg=BG), tk.Frame(body, bg=BG)
        self.rows = {}  # look key: (its frame, the example label, the frame around it, the button)
        self.fields = {}  # part: Entry, of the look being changed
        self.editor = None
        self.saving = False
        self._build_items(self.items_tab)
        self._build_looks(self.looks_tab)
        self.show_tab(self.app.loot_tab)

    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        pass

    def show_tab(self, key):
        self.app.loot_tab = key
        for name, label in self.tab_labels.items():
            on = name == key
            label.config(bg=ACCENT if on else PANEL, fg=BG if on else FG)
        (self.looks_tab if key == "items" else self.items_tab).pack_forget()
        (self.items_tab if key == "items" else self.looks_tab).pack(fill="x", pady=(8, 0))
        self.panel.area.top()
        self.panel.relayout()

    def _change(self, key, value):
        self.app.set_config(key, value)
        self.status.config(text="Changed. Press Save To Game to use it.", fg=ACCENT)

    def _check(self, parent, text, setting, on_change=None):
        on = tk.BooleanVar(value=bool(self.app.config.get(setting)))

        def changed():
            self._change(setting, on.get())
            if on_change:
                on_change(on.get())

        tk.Checkbutton(parent, text=text, variable=on, anchor="w", command=changed, **check_style(BG)).pack(
            fill="x", pady=(2, 0))
        return on

    def _number(self, parent, value, setter, low, high, width=5):
        """A field for a number from low to high; a wrong one turns red and is not used."""
        entry = tk.Entry(parent, width=width, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S,
                         justify="right")
        entry.insert(0, f"{value:g}")

        def changed(event=None):
            try:
                number = float(entry.get().replace(",", "."))
            except ValueError:
                number = None
            valid = number is not None and low <= number <= high
            entry.config(fg=FG if valid else LOW)
            if valid:
                setter(int(number) if number.is_integer() else number)

        entry.bind("<KeyRelease>", changed)
        entry.bind("<FocusOut>", changed)
        return entry

    def _menu(self, parent, options, current, on_pick, width=None):
        var = tk.StringVar()
        menu = tk.OptionMenu(parent, var, "")
        style_menu(menu)
        if width:
            menu.config(width=width)
        SettingsView._fill(self, menu, var, options, current, on_pick)
        return menu, var

    # items: what is shown ----------------------------------------------------------
    def _build_items(self, body):
        line = tk.Frame(body, bg=BG)
        line.pack(fill="x")
        tk.Label(line, text="Find", bg=BG, fg=FG, font=FONT_S).pack(side="left", padx=(0, 8))
        self.add_entry = tk.Entry(line, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S)
        self.add_entry.pack(side="left", fill="x", expand=True, ipady=2)
        self.add_entry.bind("<KeyRelease>", self._find)
        self.add_entry.bind("<Return>", lambda e: (self._add_found(), "break")[1])
        self.add_entry.bind("<Down>", lambda e: self._move_found(1))
        self.add_entry.bind("<Up>", lambda e: self._move_found(-1))
        self.add_entry.bind("<Escape>", lambda e: self._clear_found())
        self.found = []  # (text shown, what to do: category key or "item:<name>")
        self.found_box = tk.Frame(body, bg=BG)
        self.found_box.pack(fill="x")
        self.found_list = tk.Listbox(self.found_box, bg=PANEL, fg=FG, font=FONT_S, relief="flat", selectbackground=ACCENT,
                                     selectforeground=BG, highlightthickness=0, activestyle="none")
        self.found_list.bind("<ButtonRelease-1>", lambda e: self.frame.after(1, self._add_found))
        self.nothing = tk.Label(self.found_box, text="Nothing found. A unique is listed under its base type.", bg=BG,
                                fg=DIM, font=FONT_S, anchor="w")
        self.tree_box = tk.Frame(body, bg=BG)
        self.tree_box.pack(fill="x", pady=(6, 0))
        self.tree_rows = {}  # rule key: its row frame
        self._show_tree()

        self._check(body, "Show Hidden Items", "filter_small")
        holder = tk.Frame(body, bg=BG)
        prices = tk.Frame(holder, bg=BG)

        def show_prices(on):
            if on:
                prices.pack(fill="x")
            else:
                prices.pack_forget()
                holder.configure(height=1)
            self.panel.relayout()

        self._check(holder, "Highlight Valuable Items", "filter_prices", show_prices)
        holder.pack(fill="x")
        for key in ("price_high", "price_mid"):
            self._price_line(prices, key)
        if self.app.config.get("filter_prices"):
            prices.pack(fill="x")

    def _rules(self):
        return lootfilter.clean_rules(self.app.config.get("filter_rules"))

    def _set_rule(self, key, rule):
        rules = self._rules()
        rules.pop(key, None)
        if rule:
            rules[key] = rule
        self._change("filter_rules", rules)
        self.frame.after(1, self._show_tree)  # not inside the menu's own callback

    def _unfolded(self):
        return self.app.loot_unfolded

    def _fold(self, key):
        self._unfolded().symmetric_difference_update({key})
        self._show_tree()

    LIST_MAX = 60  # a class with more items lists only those with a rule or shown with Find

    def _items_in(self, rules, leaf):
        names = lootfilter.names_in(leaf)
        if not 2 <= len(names) <= self.LIST_MAX:
            names = [k[5:] for k in {*rules, *self.app.loot_found} if k.startswith("item:")
                     and lootfilter.item_data()["leaf_of"].get(k[5:]) == leaf.key]
        # Waystone (Tier 2) before (Tier 10)
        return ["item:" + n for n in sorted(names, key=lambda n: [int(p) if p.isdigit() else p
                                                                   for p in re.split(r"(\d+)", n)])]

    COLUMNS = ["Item", "Action", "Rarity", "Except"]  # the head of the tree
    KEEP_TEXT = {(): "Nothing", ("quality",): "Quality", ("sockets",): "Sockets", ("quality", "sockets"): "Both"}

    def _show_tree(self):
        box = self.tree_box
        for child in box.winfo_children():
            child.destroy()
        box.columnconfigure(0, weight=1)
        self.tree_rows = {}
        rules, shown = self._rules(), []

        def walk(nodes):
            for node in nodes:
                items = self._items_in(rules, node) if not node.children else []
                many = 0 if node.children else len(lootfilter.names_in(node))
                many = many if many > self.LIST_MAX else 0
                shown.append((node, None, bool(node.children or items or many)))
                if node.key in self._unfolded():
                    walk(node.children)
                    shown.extend((node, key, False) for key in items)
                    if many:
                        shown.append((node, f"{many} items: type the name of one in Find above.", None))

        walk(lootfilter.TREE)
        for column, text in enumerate(self.COLUMNS):
            tk.Label(box, text=text, bg=BG, fg=ACCENT, font=FONT_S, anchor="w", padx=8 if column else 4).grid(
                row=0, column=column, sticky="we", pady=(0, 2))
        for i, (node, item, foldable) in enumerate(shown):
            if foldable is None:  # a note under a class too long to list
                color = stripe_row(box, i + 1, len(self.COLUMNS), i)
                tk.Label(box, text=item, bg=color, fg=DIM, font=FONT_S, anchor="w", padx=node.depth() * 14 + 26,
                         pady=3).grid(row=i + 1, column=0, columnspan=len(self.COLUMNS), sticky="we")
                continue
            self._tree_row(box, i, node, item, foldable, rules)
        self.panel.relayout()

    def _inherited(self, rules, node):
        """The rule a category without its own follows: of the nearest category above with one."""
        while node is not None:
            if node.key in rules:
                return rules[node.key]
            node = node.parent
        return None

    def _tree_row(self, box, i, node, item, foldable, rules):
        """One row: the name, then its own choices (or, dim, those it follows): action, rarity, what a Hide keeps."""
        color, line = row_color(i), i + 1
        band = tk.Frame(box, bg=color)
        band.grid(row=line, column=0, columnspan=len(self.COLUMNS), sticky="nsew")
        key = item or node.key
        name_cell = tk.Frame(box, bg=color)
        name_cell.grid(row=line, column=0, sticky="we", pady=2)
        parts = self.tree_rows[key] = [band, name_cell]  # what has the row's colour (to flash it)
        depth = node.depth() - 1 + (1 if item else 0)
        icons = ("\uE70D", "\uE76C") if self.app.icon_font != "Segoe UI Symbol" else ("▾", "▸")  # chevrons
        arrow = tk.Label(name_cell, text=icons[node.key not in self._unfolded()] if foldable else "", bg=color, fg=FG,
                         font=(self.app.icon_font, max(7, FONT_S[1] - 2)), width=2, cursor="hand2" if foldable else "")
        arrow.pack(side="left", padx=(depth * 14, 0))
        name = tk.Label(name_cell, text=item[5:] if item else node.label, bg=color, fg=FG, font=FONT_S, anchor="w",
                        cursor="hand2" if foldable else "")
        name.pack(side="left", fill="x", expand=True)
        parts += [arrow, name]
        if foldable:
            for widget in (arrow, name):
                widget.bind("<ButtonRelease-1>", lambda e, k=node.key: self._fold(k))
        rule = rules.get(key)
        options = [(label, state) for state, label in lootfilter.STATES]
        options = [("As Above", None)] + options if item or node.parent else [("Default", None)] + options[1:]
        menu, var = self._menu(box, options, rule["state"] if rule else None,
                               lambda state: self._set_rule(key, {**(rule or {}), "state": state} if state else None),
                               width=9)
        menu.grid(row=line, column=1, sticky="we", padx=(6, 0), pady=1)

        def dim(column, text):
            label = tk.Label(box, text=text, bg=color, fg=DIM, font=FONT_S, anchor="w", padx=8)
            label.grid(row=line, column=column, sticky="we", padx=(6, 0))
            parts.append(label)

        if rule is None:  # what it follows, dim
            above = self._inherited(rules, node if item else node.parent)
            var.set(dict(lootfilter.STATES)[above["state"]] if above else "Default")
            menu.config(fg=DIM)
            if above and above["state"] != "neversink" and node.rarities:
                dim(2, self._rarity_text(above.get("rarity"), node.rarities))
            if above and above["state"] == "hide" and node.keeps:
                dim(3, self.KEEP_TEXT[tuple(k for k in above.get("keep", ()) if k in node.keeps)])
            return
        if node.rarities and rule["state"] != "neversink":
            self._rarity_menu(box, node.rarities, rule, key).grid(row=line, column=2, sticky="we", padx=(6, 0), pady=1)
        if node.keeps and rule["state"] == "hide":
            self._keep_menu(box, node.keeps, rule, key).grid(row=line, column=3, sticky="we", padx=(6, 0), pady=1)

    @staticmethod
    def _rarity_text(rarity, allowed):
        """A choice of rarities in a word or two: All, Rare, Not Rare."""
        chosen = [r for r in allowed if r in (rarity or allowed)]
        if len(chosen) == len(allowed):
            return "All"
        if len(chosen) == 1:
            return chosen[0]
        return "Not " + next(r for r in allowed if r not in chosen)

    def _keep_menu(self, parent, allowed, rule, key):
        """Which items a Hide leaves shown: those with quality, with sockets (to sell for currency)."""
        options = [(self.KEEP_TEXT[()], None)] + [(self.KEEP_TEXT[(k,)], [k]) for k in allowed]
        if len(allowed) == 2:
            options.append((self.KEEP_TEXT[tuple(allowed)], list(allowed)))
        menu, _ = self._menu(parent, options, rule.get("keep"),
                             lambda value: self._set_rule(key, {k: v for k, v in rule.items() if k != "keep"}
                                                          | ({"keep": value} if value else {})), width=7)
        return menu

    def _rarity_menu(self, parent, allowed, rule, key):
        subsets = [[r] for r in allowed]
        if len(allowed) == 3:
            subsets += [[r for r in allowed if r != left] for left in reversed(allowed)]  # Not Rare first
        options = [("All", None)] + [(self._rarity_text(s, allowed), s) for s in subsets]
        menu, _ = self._menu(parent, options, rule.get("rarity"),
                             lambda value: self._set_rule(key, {k: v for k, v in rule.items() if k != "rarity"}
                                                          | ({"rarity": value} if value else {})),
                             width=8)
        return menu

    def _names(self):
        """(text shown, rule key, words to find it by) for every category and item."""
        if not hasattr(self, "_all_names"):
            names = [(f"{n.label}   (category)", n.key, n.label.lower()) for n in lootfilter.NODES.values()]
            for item, leaf in sorted(lootfilter.item_data()["leaf_of"].items()):
                names.append((f"{item}   ({lootfilter.NODES[leaf].label.lower()})", "item:" + item, item.lower()))
            self._all_names = names
        return self._all_names

    def _find(self, event=None):
        if event is not None and event.keysym in ("Up", "Down", "Return", "Escape"):
            return
        words = self.add_entry.get().lower().split()
        text = " ".join(words)
        found = [n for n in self._names() if all(w in n[2] for w in words)] if words else []
        self.found = sorted(found, key=lambda n: (not n[2].startswith(text), len(n[2])))[:8]
        lst = self.found_list
        lst.delete(0, "end")
        for i, (shown, _, _) in enumerate(self.found):
            lst.insert("end", " " + shown)
            lst.itemconfig(i, background=PANEL if i % 2 else STRIPE)
        if self.found:
            lst.config(height=len(self.found))
            lst.selection_set(0)
            lst.pack(fill="x", pady=(2, 4))
        else:
            lst.pack_forget()
            self.found_box.configure(height=1)
        if words and not self.found:
            self.nothing.pack(fill="x")
        else:
            self.nothing.pack_forget()
        self.panel.relayout()

    def _clear_found(self):
        """Esc: closes the list of names first, the panel with the next press."""
        if not self.found:
            return None
        self.add_entry.delete(0, "end")
        self._find()
        return "break"

    def _move_found(self, step):
        if self.found:
            current = self.found_list.curselection()
            i = max(0, min(len(self.found) - 1, (current[0] if current else -1) + step))
            self.found_list.selection_clear(0, "end")
            self.found_list.selection_set(i)
        return "break"

    def _add_found(self):
        """Shows the row of the item or category found."""
        current = self.found_list.curselection()
        if not self.found or not current:
            return
        _, key, _ = self.found[current[0]]
        node = lootfilter.leaf_of(key[5:]) if key.startswith("item:") else lootfilter.NODES[key]
        if key.startswith("item:"):
            self.app.loot_found.add(key)
        up = node if key.startswith("item:") or node.children else node.parent
        while up:
            self._unfolded().add(up.key)
            up = up.parent
        self.add_entry.delete(0, "end")
        self._find()
        self._show_tree()
        row = self.tree_rows.get(key)
        if row:
            self.panel.area.see(row[0])
            self._flash(row)

    def _flash(self, row, times=4, usual=None):
        """Makes a row (its widgets of the row's colour) stand out for a moment."""
        if not row[0].winfo_exists():
            return
        usual = usual or row[0].cget("bg")
        for widget in row:
            widget.config(bg=TOOL_HOVER if times % 2 == 0 and times else usual)
        if times:
            self.frame.after(300, lambda: self._flash(row, times - 1, usual))

    # prices ------------------------------------------------------------------------
    def _price(self, key):
        """(number, "div" or "ex") from which items get the look `key`."""
        value = self.app.config.get(f"filter_{key}")
        if (isinstance(value, list) and len(value) == 2 and type(value[0]) in (int, float) and value[0] > 0
                and value[1] in ("div", "ex")):
            return tuple(value)
        return tuple(DEFAULT_CONFIG[f"filter_{key}"])

    def _price_label(self, key):
        number, unit = self._price(key)
        return f"Worth {number:g}+ {unit}"

    def _price_line(self, parent, key):
        line = tk.Frame(parent, bg=BG)
        line.pack(fill="x", padx=(24, 0), pady=1)
        tk.Label(line, text="Worth At Least", bg=BG, fg=FG, font=FONT_S).pack(side="left", padx=(0, 6))
        number, unit = self._price(key)

        def change(number=None, unit=None):
            old = self._price(key)
            new = (old[0] if number is None else number, unit or old[1])
            if new != old:
                self._change(f"filter_{key}", list(new))
                if key in self.rows:
                    self.rows[key][1].config(text=self._price_label(key))

        self._number(line, number, lambda n: change(number=n), 0.01, 100000).pack(side="left", ipady=1)
        self._menu(line, [("div", "div"), ("ex", "ex")], unit, lambda u: change(unit=u))[0].pack(side="left", padx=4)

    # looks: how it is shown ------------------------------------------------------------
    LOOK_SECTIONS = [
        ("Highlights", ["always", "price_high", "price_mid", "top"]),
        ("Groups", ["currency", "currency_low", "sockets", "uniques", "uniques_low", "gems", "waystones", "waystones_low",
                    "fragments", "special", "quality", "rares", "magic", "normal", "jewels", "flasks", "materials", "gold",
                    "small"]),
    ]

    def _build_looks(self, body):
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x")
        tk.Label(bar, text="Preset", bg=BG, fg=FG, font=FONT_S).pack(side="left", padx=(0, 8))
        self.presets = {}
        for key, label in lootfilter.PRESETS:
            button = self.presets[key] = tk.Label(bar, text=label, font=FONT_S, padx=12, pady=4, cursor="hand2")
            button.pack(side="left", padx=(0, 4))
            button.bind("<ButtonRelease-1>", lambda e, k=key: self._choose_preset(k))
        self.sure = False  # Default was clicked once
        self.reset = small_button(bar, "Default", self._reset_preset, side="right")
        self._show_preset()
        line = tk.Frame(body, bg=BG)
        line.pack(fill="x", pady=(8, 0))
        tk.Label(line, text="Sound Volume", bg=BG, fg=FG, font=FONT_S).pack(side="left", padx=(0, 8))
        self._number(line, self._volume(), self._set_volume, 1, 100).pack(side="left", ipady=1)
        tk.Label(line, text="%", bg=BG, fg=FG, font=FONT_S).pack(side="left", padx=(3, 0))
        labels = {key: label for key, label, _ in lootfilter.GROUPS} | {"always": "Your Highlights"}
        for title, keys in self.LOOK_SECTIONS:
            tk.Label(body, text=title, bg=BG, fg=ACCENT, font=FONT_H, anchor="w").pack(fill="x", pady=(10, 2))
            for i, key in enumerate(keys):
                label = self._price_label(key) if key.startswith("price") else labels[key]
                self._row(body, key, label, row_color(i))
        if self.app.loot_open in self.rows:
            self._open_editor(self.app.loot_open)

    def _preset(self):
        chosen = self.app.config.get("filter_preset")
        return chosen if chosen in dict(lootfilter.PRESETS) else "nekoro"

    def _changes(self):
        """What the user changed in the chosen preset."""
        saved = self.app.config.get("filter_presets")
        return lootfilter.changes(self._preset(), saved.get(self._preset()) if isinstance(saved, dict) else None)

    def _looks(self):
        return lootfilter.preset_looks(self._preset(), self._changes())

    def _set_changes(self, looks):
        saved = self.app.config.get("filter_presets")
        self._change("filter_presets", {**(saved if isinstance(saved, dict) else {}), self._preset(): looks})
        self._show_preset()

    def _show_preset(self):
        for key, button in self.presets.items():
            on = key == self._preset()
            button.config(bg=ACCENT if on else PANEL, fg=BG if on else FG)
        self.sure = False
        self.reset.config(text="Default", fg=FG if self._changes() else DIM)

    def _choose_preset(self, key):
        if key == self._preset():
            return
        if self.editor is not None:
            self._close_editor()
        self._change("filter_preset", key)
        self._show_all()

    def _reset_preset(self):
        name = dict(lootfilter.PRESETS)[self._preset()]
        self._typed_all()  # a colour still being typed is a change too
        if not self._changes():
            self.status.config(text=f"{name} is at its default already.", fg=DIM)
            return
        if not self.sure:  # the first click asks
            self.sure = True
            self.reset.config(text=f"Reset {name}?", fg=WARN)
            return
        if self.editor is not None:
            self._close_editor()
        self._set_changes({})
        self._show_all()

    def _show_all(self):
        self._show_preset()
        for key in self.rows:
            self._show(key)
        self.panel.relayout()

    def _volume(self):
        volume = self.app.config.get("filter_volume")
        return volume if type(volume) in (int, float) and 1 <= volume <= 100 else lootfilter.DEFAULT_VOLUME

    def _set_volume(self, value):
        if value != self._volume():
            self._change("filter_volume", value)

    # changing a look -----------------------------------------------------------------
    def _row(self, parent, key, label, color):
        """One group: its name drawn like its usual drops, and a button for its colours and size."""
        row = tk.Frame(parent, bg=color, padx=4, pady=3)
        row.pack(fill="x")
        head = tk.Frame(row, bg=color)
        head.pack(fill="x")
        border = tk.Frame(head)
        border.pack(side="left")
        example = tk.Label(border, text=label, padx=8, pady=1, cursor="hand2")
        example.pack(padx=1, pady=1)
        example.bind("<ButtonRelease-1>", lambda e: self._toggle(key))
        button = small_button(head, "Change", lambda: self._toggle(key), side="right")
        self.rows[key] = row, example, border, button
        self._show(key)

    def _show(self, key):
        _, example, border, _ = self.rows[key]
        text, back, edge, size = lootfilter.preview(key, self._looks().get(key, {}))
        dark = "#%02x%02x%02x" % lootfilter.DARK
        example.config(fg=text, bg=back or dark, font=("Segoe UI", -max(7, round(size * 0.4 * self.app.scale))))
        border.config(bg=edge or back or dark)

    def _toggle(self, key):
        opened = self.app.loot_open
        if opened:
            self._close_editor()
        if opened != key:
            self._open_editor(key)
        self.panel.relayout()

    def _close_editor(self):
        self._typed_all()
        self.rows[self.app.loot_open][3].config(text="Change")
        editor, self.app.loot_open, self.editor, self.fields = self.editor, None, None, {}
        editor.destroy()

    def _open_editor(self, key):
        self.app.loot_open = key
        row, button = self.rows[key][0], self.rows[key][3]
        button.config(text="Close")
        color = row.cget("bg")
        grid = self.editor = tk.Frame(row, bg=color, padx=8, pady=4)
        grid.pack(fill="x")
        for r, (part, label) in enumerate(self.PARTS):
            tk.Label(grid, text=label, bg=color, fg=FG, font=FONT_S, anchor="w").grid(row=r, column=0, sticky="w",
                                                                                    padx=(0, 10))
            entry = tk.Entry(grid, width=9, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S)
            entry.grid(row=r, column=1, ipady=1)
            entry.bind("<Return>", lambda e, p=part: (self._typed(p), "break")[1])
            entry.bind("<FocusOut>", lambda e, p=part: self._typed(p))
            self.fields[part] = entry
            small_button(grid, "Pick…", lambda p=part: self._pick(p), side=None).grid(row=r, column=2, padx=(6, 0),
                                                                                     pady=2)
            small_button(grid, "Default", lambda p=part: self._set(p, None), side=None).grid(row=r, column=3,
                                                                                          padx=(6, 0))
            if part != "text":
                small_button(grid, "None", lambda p=part: self._set(p, "none"), side=None).grid(row=r, column=4,
                                                                                              padx=(6, 0))
        r = len(self.PARTS)
        tk.Label(grid, text="Size", bg=color, fg=FG, font=FONT_S, anchor="w").grid(row=r, column=0, sticky="w")
        look = self._changes().get(key, {})
        base = lootfilter.built_in(self._preset()).get(key, {})
        size, current = tk.StringVar(), look.get("size")
        menu = tk.OptionMenu(grid, size, "")
        style_menu(menu)
        menu.grid(row=r, column=1, columnspan=2, sticky="w", pady=2)
        default = base.get("size", lootfilter.SMALL_SIZE if key == "small" else None)
        default = f"Default ({default})" if type(default) is int else "Default"
        sizes = sorted({*lootfilter.SIZES, *([current] if current else [])})
        SettingsView._fill(self, menu, size, [(default, None)] + [(str(n), n) for n in sizes], current,
                           lambda n: self._set("size", n))
        tk.Label(grid, text="Sound", bg=color, fg=FG, font=FONT_S, anchor="w").grid(row=r + 1, column=0, sticky="w")
        box = tk.Frame(grid, bg=color)
        box.grid(row=r + 1, column=1, columnspan=4, sticky="w", pady=2)
        sound, current = tk.StringVar(), look.get("sound")
        menu = tk.OptionMenu(box, sound, "")
        style_menu(menu)
        menu.pack(side="left")
        default = base.get("sound")
        default = {None: "Default", "none": "Default (None)"}.get(default, f"Default (Sound {default})")
        options = [(default, None), ("None", "none")] + [(f"Sound {n}", n) for n in lootfilter.SOUNDS]
        if isinstance(current, str) and current != "none":
            options.append((os.path.basename(current), current))
        SettingsView._fill(self, menu, sound, options + [("Own file…", "file")], current, self._set_sound)
        tk.Label(box, text="Volume", bg=color, fg=FG, font=FONT_S).pack(side="left", padx=(12, 6))
        volume, current = tk.StringVar(), look.get("volume")
        menu = tk.OptionMenu(box, volume, "")
        style_menu(menu)
        menu.pack(side="left")
        volumes = sorted({5, 10, 15, 20, 30, 40, 50, 75, 100, *([current] if current else [])})
        SettingsView._fill(self, menu, volume, [(f"Default ({base['volume']}%)" if "volume" in base else "Default", None)]
                           + [(f"{n}%", n) for n in volumes], current,
                           lambda n: self._set("volume", n))
        for part in self.fields:
            self._show_field(part)

    def _show_field(self, part):
        look, entry = self._looks().get(self.app.loot_open, {}), self.fields[part]
        entry.delete(0, "end")
        entry.insert(0, "default" if look.get(part) == lootfilter.GAME else look.get(part, "default"))
        entry.config(fg=FG if part in self._changes().get(self.app.loot_open, {}) else DIM)

    def _read(self, part):
        """(is it valid, value) of a typed colour; None = as in the preset."""
        text = self.fields[part].get().strip().lower()
        if text in ("", "default") or text == "none" and part != "text":
            return True, "none" if text == "none" else None
        color = parse_color(text)
        return color is not None, color

    def _typed(self, part):
        if part not in self.fields or not self.fields[part].winfo_exists():
            return True
        valid, value = self._read(part)
        if valid:
            self._set(part, value)
        else:
            self.fields[part].config(fg=LOW)
        return valid

    def _typed_all(self):
        return all([self._typed(part) for part in list(self.fields)])

    def _pick(self, part):
        key = self.app.loot_open
        shown = dict(zip(("text", "back", "border"), lootfilter.preview(key, self._looks().get(key, {}))))
        title = f"{self.rows[key][1].cget('text')}: {dict(self.PARTS)[part].lower()}"
        color = self.panel.ask_color(shown[part] or "#141414", title)
        if color and self.frame.winfo_exists() and self.app.loot_open == key:
            self._set(part, color)

    def _set(self, part, value):
        key, looks = self.app.loot_open, self._changes()
        look = looks.setdefault(key, {})
        if value == lootfilter.built_in(self._preset()).get(key, {}).get(part):
            value = None
        if look.get(part) != value:
            look.pop(part, None)
            if value is not None:
                look[part] = value
            self._set_changes({k: l for k, l in looks.items() if l})
            self._show(key)
        if part in self.fields:  # only this one: another may hold a colour still being typed
            self._show_field(part)

    def _set_sound(self, value):
        key = self.app.loot_open
        if value == "file":
            value = self.panel.ask_file("Sound for the loot filter", [("Sounds", "*.mp3 *.wav")])
            if not value or not self.frame.winfo_exists() or self.app.loot_open != key:
                value = self._changes().get(key, {}).get("sound")  # cancelled: the menu shows the old one again
        if self.frame.winfo_exists() and self.app.loot_open == key:
            self._set("sound", value)
            self.frame.after(1, self._reopen_editor)  # the menu lists the chosen file

    def _reopen_editor(self):
        key = self.app.loot_open
        if key and self.frame.winfo_exists():
            self._close_editor()
            self._open_editor(key)

    # saving ----------------------------------------------------------------------------
    def _save(self):
        if not self._typed_all():  # a colour still being typed counts too
            self.status.config(text="Write colours as #rrggbb, for example #ff8800. Nothing was saved.", fg=WARN)
            return
        if self.saving:
            return
        wanted, prices = bool(self.app.config.get("filter_prices")), self.app.prices
        if wanted and prices is None:
            self.status.config(text="Still loading the league: try again in a moment.", fg=WARN)
            return
        self.saving = True
        self.status.config(text="Loading prices…" if wanted else "Loading item names…", fg=DIM)
        cfg = self.app.config
        settings = dict(looks=self._looks(), rules=self._rules(), small=bool(cfg.get("filter_small")),
                        volume=self._volume(),
                        limits=[self._price(key) for key in ("price_high", "price_mid")])

        def work():  # in the background: with many rules the filters take a moment to make
            if wanted:
                try:
                    prices.refresh(everything=True)
                except Exception as err:
                    raise lootfilter.FilterError("Could not load the prices. Nothing was saved: try again, or untick "
                                                 "the highlight by prices.") from err
                if not prices.exalted_per_divine:
                    raise lootfilter.FilterError("Could not load the prices. Nothing was saved: try again, or untick "
                                                 "the highlight by prices.")
            try:
                bases = current_bases(self.app.cache_dir)
            except Exception as err:  # the filter's own names are enough to go on
                log.warning("Item names for the loot filter not loaded: %s", err)
                bases = None
            return self._write(prices if wanted else None, bases, **settings)

        def saved(note, err):
            self.saving = False
            if err:
                log.warning("Loot filters not saved: %s", err)
            if not self.frame.winfo_exists():
                return
            if err:
                self.status.config(text=str(err) if isinstance(err, (lootfilter.FilterError, OSError)) else
                                   f"Could not save the filters: {err}", fg=WARN)
                return
            self.status.config(text="Saved Nekoro 1 Soft to Nekoro 7 Uber plus. In game: Options > Game > Item Filter, "
                                    f"press the reload button and choose one.{note}", fg=FG)

        self.app.run_bg(work, saved)

    @staticmethod
    def _write(prices, bases, looks, rules, small, volume, limits):
        """Makes and saves the filters (no window code: this runs in the background); returns a note for the status.
        prices: None without the highlight by prices; bases: the trade site's base types now, None when not known.
        One name the game does not know (renamed by a patch) would keep it from loading a filter."""
        known, gone, note = lootfilter.known_names()[0], set(), ""
        if bases:
            gone = lootfilter.gone_names(bases)
            known = known - gone | bases
        missing = sorted(k[5:] for k in rules if k.startswith("item:") and k[5:] not in known)
        if gone or missing:
            log.info("Not in the game any more, left out of the loot filters: %s", sorted(gone | set(missing)))
        if missing:
            note = f" Left out, the game has no such item now: {', '.join(missing)}."
        own = ""
        if prices:
            rate = prices.exalted_per_divine
            values = {name: value for name, value in prices.by_name.items()
                      if prices.traded.get(name, 0) >= 1}  # hardly traded: the price says little (as in the rates)
            high, mid = (n if unit == "div" else n / rate for n, unit in limits)
            own += lootfilter.price_blocks(values, high, mid, known, looks)
            note += f" Prices from {time.strftime('%H:%M', time.localtime(prices.full_at))}."
        sounds = {look["sound"] for look in looks.values() if isinstance(look.get("sound"), str)} - {"none"}
        folder = lootfilter.save(lootfilter.make(looks, small, volume, own, lootfilter.regions(rules, known), gone),
                                 sounds=sorted(sounds))
        log.info("Loot filters saved: %s", folder)
        return note

    def _open_folder(self):
        folder = lootfilter.game_folder()
        if os.path.isdir(folder):
            os.startfile(folder)
        else:
            self.status.config(text=f"The game's folder is missing: {folder}", fg=WARN)


class MarketView:
    """Trade search built like the Market in game and the trade site: Search Items, listing status, stat groups
    (And / Not / If / Count / Weighted Sum / v2) and every filter group the trade site offers, with a Saved tab.
    The form edits one query in the trade site's own shape (market.py), so trade links load into it and back.
    Weighted sums open in the browser: the trade site refuses them to searches that are not logged in."""

    MAX_PICK = 8
    GROUP_ORDER = {"Pseudo": 0, "Explicit": 1, "Implicit": 2, "Fractured": 3, "Desecrated": 4}
    STATUS = [("securable", "Instant Buyout"), ("available", "Instant Buyout and In Person"), ("any", "Any")]

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.query = blank_query()
        self.filter_groups = []  # the trade site's filter groups (data/filters)
        self.open_sections = {"type_filters"}
        self.section_heads = {}  # group id -> header Label (shows how many filters are set)
        self.item_names = []  # [(name or None, base, group label)] for Search Items
        self.labels = {}  # option ids -> texts, for the saved list
        self.picks = []  # what the pick list shows: ("item", entry) or ("stat", (text, group, id))
        self.pick_for = None  # ("item",) or ("stat", group index)
        self._stat_names = None
        self.search_id = None
        self.confirm = None  # saved search waiting for a second click on ×
        self.confirm_save = None  # name of a saved search that Save would replace (a second Save replaces it)
        self.opened_name = None  # the saved search opened from the Saved tab: Save replaces it without asking
        self.tab = "search"
        wrap = panel.text_width
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Market search", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(body, text=f"Like the Market in game · {self.app.league}", bg=BG, fg=DIM, font=FONT_S,
                 anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=MODS_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6,
                             wraplength=wrap - 16)
        tabs = tk.Frame(body, bg=BG)
        tabs.pack(fill="x", pady=(8, 0))
        self.tab_labels = {}
        for key, text in (("search", "Search"), ("saved", "Saved")):
            label = tk.Label(tabs, text=text, font=FONT_S, padx=16, pady=4, cursor="hand2")
            label.pack(side="left", padx=(0, 4))
            label.bind("<ButtonRelease-1>", lambda e, k=key: self.show_tab(k))
            self.tab_labels[key] = label
        tk.Frame(body, bg=ACCENT, height=1).pack(fill="x")
        self.search_tab = tk.Frame(body, bg=BG)
        self.saved_tab = tk.Frame(body, bg=BG)
        self._build_search(self.search_tab)
        # one pick list for Search Items and every "+ Add Stat Filter" (made last: it must lie above the tabs)
        self.pick_list = tk.Listbox(body, height=self.MAX_PICK, bg=PANEL, fg=FG, font=FONT_S, relief="flat",
                                    selectbackground=ACCENT, selectforeground=BG, highlightthickness=0,
                                    activestyle="none")
        self.pick_list.bind("<ButtonRelease-1>", lambda e: self.frame.after(1, self._take_pick))
        self.show_tab("search")
        self._render_all()
        if self.app.market_data is not None:  # loaded by an earlier view in this session
            self._data_loaded(self.app.market_data, None)
        else:
            cache = self.app.cache_dir
            self.app.run_bg(lambda: (load_filter_groups(cache), load_item_names(cache)), self._data_loaded)

    # building blocks ---------------------------------------------------------------------------------------
    def _row(self, parent, label, color=None):
        color = color or BG  # BG is set by apply_theme() after this module loads
        line = tk.Frame(parent, bg=color, padx=4, pady=3)
        line.pack(fill="x")
        tk.Label(line, text=label, bg=color, fg=FG, font=FONT_S, anchor="w", width=12).pack(side="left")
        return line

    def _entry(self, parent, width=None, **kw):
        entry = tk.Entry(parent, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S, **kw)
        if width:
            entry.configure(width=width)
        return entry

    def _number(self, parent, value, setter, width=5):
        """A small number field: what is typed goes into the query at once (empty = no limit)."""
        entry = self._entry(parent, width, justify="right")
        if value is not None:
            entry.insert(0, f"{value:g}")

        def changed(event=None):
            text = entry.get().strip().replace(",", ".")
            if not text:
                entry.config(fg=FG)
                setter(None)
                return
            try:
                number = float(text)
            except ValueError:
                entry.config(fg=LOW)
                return
            entry.config(fg=FG)
            setter(int(number) if number.is_integer() else number)

        entry.bind("<KeyRelease>", changed)
        entry.bind("<FocusOut>", changed)
        return entry

    def _menu(self, parent, options, current, on_pick, width=None):
        """Drop-down list of (value, label); on_pick(value)."""
        var = tk.StringVar()
        button = tk.OptionMenu(parent, var, "")
        style_menu(button)
        if width:
            button.configure(width=width)
        menu = button["menu"]
        menu.delete(0, "end")
        for value, label in options:
            menu.add_command(label=label, command=lambda v=value, l=label: (var.set(l), on_pick(v)))
        var.set(next((label for value, label in options if value == current), options[0][1] if options else ""))
        return button

    @staticmethod
    def _put(target, key, value):
        if value is None or value == "":
            target.pop(key, None)
        else:
            target[key] = value

    def stat_name(self, stat_id):
        if self._stat_names is None:
            self._stat_names = {i: (text, group) for text, group, i in self.app.stat_list()}
        text, group = self._stat_names.get(stat_id, (stat_id, ""))
        return text if group in ("Explicit", "Pseudo", "") else f"{text} ({group.lower()})"

    # tabs -----------------------------------------------------------------------------------------------------
    def show_tab(self, key):
        self.tab = key
        self._hide_picks()
        for name, label in self.tab_labels.items():
            on = name == key
            label.config(bg=ACCENT if on else PANEL, fg=BG if on else FG)
        count = len(self.app.presets.names("mods"))
        self.tab_labels["saved"].config(text=f"Saved ({count})" if count else "Saved")
        (self.saved_tab if key == "search" else self.search_tab).pack_forget()
        if key == "saved":
            self._render_saved()
            self.saved_tab.pack(fill="x", pady=(8, 0))
        else:
            self.search_tab.pack(fill="x", pady=(8, 0))
        self.panel.area.top()
        self.panel.relayout()

    # the Search tab -----------------------------------------------------------------------------------------------
    def _build_search(self, tab):
        line = self._row(tab, "Search Items")
        self.item_entry = self._entry(line)
        self.item_entry.pack(side="left", fill="x", expand=True, ipady=2)
        self._pick_keys(self.item_entry, ("item",))
        small_button(line, "×", self._clear_item, side=None).pack(side="left", padx=(6, 0))
        self.item_anchor = tk.Frame(tab, bg=BG)
        self.item_anchor.pack(fill="x")
        line = self._row(tab, "Listing")
        self.status_box = tk.Frame(line, bg=BG)
        self.status_box.pack(side="left")
        line = self._row(tab, "Trade link")
        self.link_entry = self._entry(line)
        self.link_entry.pack(side="left", fill="x", expand=True, ipady=2)
        self.link_entry.bind("<Return>", lambda e: (self._load_link(), "break")[1])
        small_button(line, "Load", self._load_link, side=None).pack(side="left", padx=(6, 0))

        tk.Label(tab, text="Stat Filters", bg=BG, fg=ACCENT, font=FONT_H, anchor="w").pack(fill="x", pady=(10, 2))
        self.groups_box = tk.Frame(tab, bg=BG)
        self.groups_box.pack(fill="x")
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=(2, 0))
        self.add_group_btn = small_button(bar, "+ Add Stat Group", self._add_group_menu)
        self.sections_box = tk.Frame(tab, bg=BG)
        self.sections_box.pack(fill="x", pady=(8, 0))

        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill="x", pady=(12, 0))
        self.search_btn = tk.Button(bar, text="Search", command=self.search, bg=PANEL, fg=FG, relief="flat",
                                    font=FONT_S, padx=12, pady=3, activebackground=ACCENT, activeforeground=BG)
        self.search_btn.pack(side="left")
        small_button(bar, "Open in browser", self.open_browser).pack_configure(padx=(6, 0))
        small_button(bar, "Clear", self.clear).pack_configure(padx=(6, 0))
        line = tk.Frame(tab, bg=BG)
        line.pack(fill="x", pady=(6, 0))
        tk.Label(line, text="Save as", bg=BG, fg=FG, font=FONT_S).pack(side="left")
        self.save_name = self._entry(line)
        self.save_name.pack(side="left", fill="x", expand=True, padx=(8, 0), ipady=2)
        self.save_name.bind("<Return>", lambda e: (self._save(), "break")[1])
        small_button(line, "Save", self._save, side=None).pack(side="left", padx=(6, 0))
        self.summary = tk.Label(tab, text="", bg=BG, fg=ACCENT, font=FONT_BIG, anchor="w")
        self.summary.pack(fill="x", pady=(8, 0))
        self.detail = tk.Label(tab, text="", bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left",
                               wraplength=self.panel.text_width)
        self.detail.pack(fill="x")
        self.listing_box = tk.Frame(tab, bg=BG)
        self.listing_box.pack(fill="x", pady=(4, 0))

    def _data_loaded(self, found, err):
        if err or not found or not self.frame.winfo_exists():
            if err:
                log.warning("Market filters could not load: %s", err)
            return
        self.filter_groups, self.item_names = found
        self.app.market_data = found
        for group in self.filter_groups:
            for f in group.get("filters", []):
                for o in (f.get("option") or {}).get("options", []):
                    if o.get("id") is not None:
                        key = ("status:" if group["id"] == "status_filters" else "") + str(o["id"])
                        self.labels.setdefault(key, o.get("text", key))
        self._render_status()
        self._render_sections()
        if self.tab == "saved":
            self._render_saved()
        self.panel.relayout()
        if self.listing_box.winfo_children():  # results shown meanwhile: the sections pushed them down
            self.panel.area.see(self.summary)

    def _render_all(self):
        q = self.query
        self.item_entry.delete(0, "end")
        name, base = q.get("name"), q.get("type")
        self.item_entry.insert(0, f"{name} ({base})" if name and base else name or base or q.get("term") or "")
        self._render_status()
        self._render_groups()
        self._render_sections()
        self.panel.relayout()

    def _render_status(self):
        for child in self.status_box.winfo_children():
            child.destroy()
        options = self.STATUS
        for group in self.filter_groups:
            if group["id"] == "status_filters":
                for f in group.get("filters", []):
                    found = [(o.get("id"), o.get("text", "?")) for o in (f.get("option") or {}).get("options", [])]
                    options = found or options
        self._menu(self.status_box, options, self.query["status"]["option"],
                   lambda v: self.query["status"].update(option=v)).pack(side="left")

    # Search Items ---------------------------------------------------------------------------------------------
    def _clear_item(self):
        for key in ("name", "type", "term"):
            self.query.pop(key, None)
        self.item_entry.delete(0, "end")
        self._hide_picks()

    def _item_matches(self, words):
        found = []
        for name, base, group in self.item_names:
            text = f"{name} {base}".lower() if name else base.lower()
            if all(w in text for w in words):
                found.append((name, base, group))
        text = " ".join(words)
        found.sort(key=lambda e: (not (e[0] or e[1]).lower().startswith(text), e[0] is None, len(e[0] or e[1])))
        return found

    # pick list (Search Items and + Add Stat Filter) ---------------------------------------------------------------
    def _pick_keys(self, entry, target):
        entry.bind("<KeyRelease>", lambda e: self._on_pick_key(e, entry, target))
        entry.bind("<Return>", lambda e: (self._take_pick() if self.picks else self.search(), "break")[1])
        entry.bind("<Down>", lambda e: self._move_pick(1))
        entry.bind("<Up>", lambda e: self._move_pick(-1))
        entry.bind("<Escape>", lambda e: (self._hide_picks(), "break")[1] if self.picks else None)

    def _on_pick_key(self, event, entry, target):
        if event.keysym in ("Up", "Down", "Return", "Escape"):
            return
        words = entry.get().lower().split()
        self.pick_for, self.pick_entry = target, entry
        lst = self.pick_list
        lst.delete(0, "end")
        self.picks = []
        if words and target[0] == "item":
            for e in self._item_matches(words)[:60]:
                self.picks.append(("item", e))
                name, base, group = e
                lst.insert("end", f" {name} ({base})   unique" if name else f" {base}   {group.lower()}")
        elif words:
            text = " ".join(words)
            matches = [c for c in self.app.stat_list() if all(w in c[0].lower() for w in words)]
            matches.sort(key=lambda c: (self.GROUP_ORDER.get(c[1], 9), text not in c[0].lower(), len(c[0])))
            for c in matches[:60]:
                self.picks.append(("stat", c))
                lst.insert("end", f" {c[0]}   ({c[1]})")
        for i in range(len(self.picks)):
            lst.itemconfig(i, background=PANEL if i % 2 else STRIPE)
        if not self.picks:
            self._hide_picks()
            self.panel.relayout()
            return
        anchor = self.item_anchor if target[0] == "item" else self.stat_anchors.get(target[1])
        if anchor is None or not anchor.winfo_exists():
            return
        lst.config(height=min(len(self.picks), self.MAX_PICK))
        lst.selection_set(0)
        lst.see(0)
        if lst.winfo_manager() != "pack" or lst.pack_info().get("in") != anchor:
            lst.pack_forget()
            lst.pack(in_=anchor, fill="x", pady=(2, 4))
            lst.lift()
        self.panel.relayout()

    def _hide_picks(self):
        self.picks = []
        if self.pick_list.winfo_manager():
            self.pick_list.pack_forget()
        for anchor in [self.item_anchor, *getattr(self, "stat_anchors", {}).values()]:
            if anchor.winfo_exists():
                anchor.configure(height=1)

    def _move_pick(self, step):
        if not self.picks:
            return "break"
        current = self.pick_list.curselection()
        i = max(0, min(len(self.picks) - 1, (current[0] if current else -1) + step))
        self.pick_list.selection_clear(0, "end")
        self.pick_list.selection_set(i)
        self.pick_list.see(i)
        return "break"

    def _take_pick(self):
        current = self.pick_list.curselection()
        if not self.picks or not current:
            return
        kind, value = self.picks[current[0]]
        target = self.pick_for
        self._hide_picks()
        if kind == "item":
            name, base, _ = value
            self.query.pop("term", None)
            self._put(self.query, "name", name)
            self.query["type"] = base
            self.item_entry.delete(0, "end")
            self.item_entry.insert(0, f"{name} ({base})" if name else base)
            self.panel.relayout()
            return
        text, group, stat_id = value
        groups = self.query["stats"]
        gi = target[1] if target and target[0] == "stat" and target[1] < len(groups) else 0
        if not any(f["id"] == stat_id for f in groups[gi]["filters"]):
            groups[gi]["filters"].append({"id": stat_id,
                                          "value": {"weight": 1} if groups[gi]["type"] in WEIGHTED else {}})
        self._render_groups()
        entry = self.stat_entries.get(gi)
        if entry is not None:
            entry.focus_set()

    # stat groups ---------------------------------------------------------------------------------------------
    def _render_groups(self):
        box = self.groups_box
        for child in box.winfo_children():
            child.destroy()
        self.stat_anchors, self.stat_entries = {}, {}
        wrap = self.panel.text_width
        for gi, group in enumerate(self.query["stats"]):
            self._render_group(box, gi, group, wrap)
        self.panel.relayout()

    def _render_group(self, box, gi, group, wrap):
        kind = group["type"]
        frame = tk.Frame(box, bg=BG, highlightthickness=1, highlightbackground=TOOL_HOVER, padx=6, pady=4)
        frame.pack(fill="x", pady=(0, 6))
        head = tk.Frame(frame, bg=BG)
        head.pack(fill="x")
        on = tk.BooleanVar(value=not group.get("disabled"))

        def toggle():
            self._put(group, "disabled", None if on.get() else True)

        tk.Checkbutton(head, variable=on, command=toggle, **check_style(BG)).pack(side="left")
        self._menu(head, GROUP_TYPES, kind, lambda v: self._group_type(gi, v), width=14).pack(side="left",
                                                                                             padx=(2, 0))
        if kind in GROUP_VALUE:
            value = group.setdefault("value", {})
            for key in ("min", "max"):
                tk.Label(head, text=key.capitalize(), bg=BG, fg=DIM, font=FONT_S).pack(side="left", padx=(8, 2))
                self._number(head, value.get(key), lambda v, k=key: self._put(value, k, v)).pack(side="left")
        remove = small_button(head, "×", lambda: self._remove_group(gi), side=None)
        remove.pack(side="right")
        tk.Label(frame, text=GROUP_HELP[kind], bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left",
                 wraplength=wrap - 30).pack(fill="x", pady=(2, 2))
        weighted = kind in WEIGHTED
        rows = tk.Frame(frame, bg=BG)
        rows.pack(fill="x")
        rows.columnconfigure(1, weight=1)
        if group["filters"]:
            heads = ["", "Stat", "min", "max"] + (["weight"] if weighted else [])
            for c, text in enumerate(heads):
                tk.Label(rows, text=text, bg=BG, fg=DIM, font=FONT_S).grid(row=0, column=c, sticky="w" if c < 2 else "e",
                                                                         padx=(0, 4))
        text_wrap = wrap - round((215 if weighted else 170) * self.app.scale)
        for fi, f in enumerate(group["filters"]):
            r = fi + 1
            color = stripe_row(rows, r, 6, fi)
            var = tk.BooleanVar(value=not f.get("disabled"))
            tk.Checkbutton(rows, variable=var, **check_style(color),
                           command=lambda f=f, var=var: self._put(f, "disabled", None if var.get() else True)).grid(
                row=r, column=0, sticky="w")
            tk.Label(rows, text=self.stat_name(f["id"]), bg=color, fg=FG, font=FONT_S, anchor="w", justify="left",
                     wraplength=text_wrap).grid(row=r, column=1, sticky="w", pady=2)
            value = f.setdefault("value", {})
            keys = ("min", "max", "weight") if weighted else ("min", "max")
            for c, key in enumerate(keys):
                self._number(rows, value.get(key), lambda v, value=value, k=key: self._put(value, k, v),
                             width=5).grid(row=r, column=2 + c, padx=(0, 4))
            small_button(rows, "×", lambda gi=gi, fi=fi: self._remove_stat(gi, fi), side=None).grid(
                row=r, column=5, padx=(0, 2))
        add = tk.Frame(frame, bg=BG)
        add.pack(fill="x", pady=(4, 0))
        tk.Label(add, text="+ Add Stat Filter", bg=BG, fg=ACCENT, font=FONT_S).pack(side="left")
        entry = self._entry(add)
        entry.pack(side="left", fill="x", expand=True, padx=(8, 0), ipady=2)
        self._pick_keys(entry, ("stat", gi))
        self.stat_entries[gi] = entry
        anchor = tk.Frame(frame, bg=BG)
        anchor.pack(fill="x")
        self.stat_anchors[gi] = anchor

    def _group_type(self, gi, kind):
        group = self.query["stats"][gi]
        group["type"] = kind
        if kind not in GROUP_VALUE:
            group.pop("value", None)
        for f in group["filters"]:
            if kind in WEIGHTED:
                f.setdefault("value", {}).setdefault("weight", 1)
            else:
                f.get("value", {}).pop("weight", None)
        self.frame.after(1, self._render_groups)  # not inside the menu's own callback

    def _remove_group(self, gi):
        groups = self.query["stats"]
        if len(groups) > 1:
            del groups[gi]
        else:
            groups[0] = {"type": "and", "filters": []}
        self._hide_picks()
        self._render_groups()

    def _remove_stat(self, gi, fi):
        filters = self.query["stats"][gi]["filters"]
        if 0 <= fi < len(filters):
            del filters[fi]
        self._render_groups()

    def _add_group_menu(self):
        menu = tk.Menu(self.frame, tearoff=False, bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=BG,
                       font=FONT_S)
        for kind, label in GROUP_TYPES:
            menu.add_command(label=label, command=lambda k=kind: self._add_group(k))
        button = self.add_group_btn
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _add_group(self, kind):
        self.query["stats"].append({"type": kind, "filters": []})
        self._render_groups()
        entry = self.stat_entries.get(len(self.query["stats"]) - 1)
        if entry is not None:
            entry.focus_set()

    # filter groups (Type Filters, Equipment Filters, ...) -------------------------------------------------------------
    def _filter_value(self, gid, fid):
        return self.query["filters"].get(gid, {}).get("filters", {}).get(fid, {})

    def _set_filter(self, gid, fid, key, value):
        groups = self.query["filters"]
        values = groups.setdefault(gid, {"filters": {}})["filters"].setdefault(fid, {})
        self._put(values, key, value)
        if not values:
            del groups[gid]["filters"][fid]
        if not groups[gid]["filters"]:
            del groups[gid]
        self._head_text(gid)

    def _head_text(self, gid):
        head = self.section_heads.get(gid)
        if head is None or not head.winfo_exists():
            return
        title = next((g.get("title") or gid for g in self.filter_groups if g["id"] == gid), gid)
        count = len(self.query["filters"].get(gid, {}).get("filters", {}))
        head.config(text=f"{'▾' if gid in self.open_sections else '▸'}  {title}" + (f"  ({count})" if count else ""))

    def _render_sections(self):
        box = self.sections_box
        for child in box.winfo_children():
            child.destroy()
        self.section_heads = {}
        if not self.filter_groups:
            tk.Label(box, text="Loading the trade site's filters…", bg=BG, fg=DIM, font=FONT_S, anchor="w").pack(
                fill="x")
            return
        for group in self.filter_groups:
            gid = group["id"]
            if gid == "status_filters":
                continue
            head = tk.Label(box, text="", bg=PANEL, fg=ACCENT, font=FONT_H, anchor="w", padx=6, pady=3,
                            cursor="hand2")
            head.pack(fill="x", pady=(4, 0))
            head.bind("<ButtonRelease-1>", lambda e, g=gid: self._toggle_section(g))
            self.section_heads[gid] = head
            self._head_text(gid)
            if gid not in self.open_sections:
                continue
            content = tk.Frame(box, bg=BG)
            content.pack(fill="x")
            for i, f in enumerate(group.get("filters", [])):
                self._render_filter(content, gid, f, row_color(i))

    def _render_filter(self, parent, gid, f, color):
        fid = f.get("id")
        if not fid:
            return
        value = self._filter_value(gid, fid)
        line = tk.Frame(parent, bg=color, padx=4, pady=2)
        line.pack(fill="x")
        tk.Label(line, text=f.get("text") or fid, bg=color, fg=FG, font=FONT_S, anchor="w").pack(side="left")
        options = (f.get("option") or {}).get("options")
        if options:
            items = [(o.get("id"), o.get("text", "?")) for o in options]
            self._menu(line, items, value.get("option"),
                       lambda v: self._set_filter(gid, fid, "option", v)).pack(side="right")
        if f.get("minMax"):
            for key in ("max", "min"):  # packed from the right
                self._number(line, value.get(key), lambda v, k=key: self._set_filter(gid, fid, k, v)).pack(
                    side="right", padx=(4, 0))
                tk.Label(line, text=key, bg=color, fg=DIM, font=FONT_S).pack(side="right", padx=(6, 0))
        if f.get("input") is not None:
            entry = self._entry(line, 22)
            entry.insert(0, value.get("input", ""))
            entry.pack(side="right")

            def typed(event=None, entry=entry):
                self._set_filter(gid, fid, "input", entry.get().strip())

            entry.bind("<KeyRelease>", typed)
            entry.bind("<FocusOut>", typed)

    def _toggle_section(self, gid):
        self.open_sections ^= {gid}
        self._render_sections()
        self.panel.relayout()

    # loading and saving --------------------------------------------------------------------------------------------
    def load(self, preset):
        """Puts a saved search (or a price check's item) into the Search tab."""
        self.query = preset_query(preset)
        self.opened_name = self.confirm_save = None
        self.save_name.delete(0, "end")
        self.save_name.insert(0, preset.get("name", ""))
        self.open_sections |= set(self.query["filters"])  # show the filters that are set
        self.search_id = None
        self._message("")
        if self.tab != "search":
            self.show_tab("search")
        self._render_all()

    def read(self):
        return {"name": self.save_name.get().strip(), "query": copy.deepcopy(self.query)}

    def clear(self):
        self.load({"name": "", "query": blank_query()})

    def _load_link(self):
        try:
            league, query = read_link(self.link_entry.get())
        except LinkError as err:
            self._message(str(err))
            return
        self.load({"name": self.save_name.get().strip(), "query": query})
        self.link_entry.delete(0, "end")
        note = "Search loaded from the link."
        if league and self.app.league and league != self.app.league:
            note += f" It was made in {league}; searches here use {self.app.league}."
        log.info("Trade link loaded (%s)", league or "no league")
        self._message(note, ACCENT)

    def _save(self):
        preset = self.read()
        if not preset["name"]:
            self._message("Type a name next to 'Save as' first.")
            self.save_name.focus_set()
            return
        if is_empty(preset["query"]):
            self._message("Choose an item, a stat or a filter first.")
            return
        old = self.app.presets.get("mods", preset["name"]) or {}
        preset["query"] = clean(preset["query"])
        if (old and old.get("query") != preset["query"] and preset["name"] != self.opened_name
                and self.confirm_save != preset["name"]):
            self.confirm_save = preset["name"]
            self._message(f"A saved search is named '{preset['name']}': press Save again to replace it, or type "
                          "another name.")
            return
        self.confirm_save = None
        self.opened_name = preset["name"]
        if old.get("watch") and not needs_login(preset["query"]):
            preset["watch"] = True
        self.app.presets.put("mods", preset)
        log.info("Market search saved: %s (%s)", preset["name"], describe(preset["query"], self.labels))
        self.show_tab("search")
        self._message(f"Saved as '{preset['name']}' (Saved tab).", ACCENT)

    # the Saved tab ---------------------------------------------------------------------------------------------------
    def _render_saved(self):
        tab = self.saved_tab
        for child in tab.winfo_children():
            child.destroy()
        names = self.app.presets.names("mods")
        cfg = self.app.config
        tk.Label(tab, text=f"Watch: a note pops up when a new listing appears (at most {WATCH_MAX} searches; set a "
                           "max price in Trade Filters to hear only about cheap ones).", bg=BG, fg=DIM, font=FONT_S,
                 anchor="w", justify="left", wraplength=self.panel.text_width).pack(fill="x")
        line = tk.Frame(tab, bg=BG)
        line.pack(fill="x", pady=(2, 6))
        tk.Label(line, text="Check every", bg=BG, fg=DIM, font=FONT_S).pack(side="left")
        minutes = self._entry(line, 4, justify="right")
        minutes.insert(0, f"{cfg.get('watch_minutes', DEFAULT_MINUTES):g}")
        minutes.pack(side="left", padx=(4, 4))

        def typed(event=None):
            try:
                value = float(minutes.get().replace(",", "."))
            except ValueError:
                minutes.config(fg=LOW)
                return
            if value < MIN_MINUTES:
                minutes.config(fg=LOW)
                return
            minutes.config(fg=FG)
            if cfg.get("watch_minutes") != value:
                self.app.set_config("watch_minutes", int(value) if value.is_integer() else value)

        minutes.bind("<KeyRelease>", typed)
        minutes.bind("<FocusOut>", typed)
        tk.Label(line, text="min", bg=BG, fg=DIM, font=FONT_S).pack(side="left")
        sound = tk.BooleanVar(value=bool(cfg.get("watch_sound", True)))
        tk.Checkbutton(line, text="Sound", variable=sound, **check_style(BG),
                       command=lambda: self.app.set_config("watch_sound", sound.get())).pack(side="left",
                                                                                           padx=(8, 0))
        if not names:
            tk.Label(tab, text="Nothing saved yet. Build a search in the Search tab, type a name next to 'Save as' "
                               "and press Save.", bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left",
                     wraplength=self.panel.text_width).pack(fill="x")
            return
        for i, name in enumerate(names):
            preset = self.app.presets.get("mods", name)
            query = preset_query(preset)
            color = row_color(i)
            row = tk.Frame(tab, bg=color, padx=6, pady=4)
            row.pack(fill="x")
            tk.Label(row, text=name, bg=color, fg=FG, font=FONT_B, anchor="w").pack(fill="x")
            tk.Label(row, text=describe(query, self.labels), bg=color, fg=DIM, font=FONT_S, anchor="w",
                     justify="left", wraplength=self.panel.text_width - 20).pack(fill="x")
            bar = tk.Frame(row, bg=color)
            bar.pack(fill="x", pady=(3, 0))
            small_button(bar, "Open", lambda n=name: self._open_saved(n))
            small_button(bar, "Search", lambda n=name: self._open_saved(n, search=True))
            small_button(bar, "Browser", lambda n=name: self._browser_saved(n))
            watch = tk.BooleanVar(value=bool(preset.get("watch")))
            if needs_login(query):
                tk.Label(bar, text="no watch: weighted sum", bg=color, fg=DIM, font=FONT_S).pack(side="left",
                                                                                              padx=(4, 0))
            else:
                tk.Checkbutton(bar, text="Watch", variable=watch, **check_style(color),
                               command=lambda n=name, v=watch: self._watch(n, v)).pack(side="left", padx=(4, 0))
            sure = self.confirm == name
            delete = small_button(bar, "Delete?" if sure else "×", lambda n=name: self._delete_saved(n), side="right")
            if sure:
                delete.config(bg=LOW, fg=BG)
        self.panel.relayout()

    def _watch(self, name, var):
        preset = self.app.presets.get("mods", name)
        if preset is None:
            return
        if var.get() and len(self.app.watched()) >= WATCH_MAX:
            var.set(False)
            self.app.toast(f"At most {WATCH_MAX} searches can be watched:\nuntick another one first.", 3000)
            return
        if var.get():
            preset["watch"] = True
        else:
            preset.pop("watch", None)
            self.app.watcher.forget(name)
        self.app.presets.put("mods", preset)
        log.info("Watch %s: %s", "on" if var.get() else "off", name)

    def show_new(self, result):
        """The new listings a watched search found (after a click on its note)."""
        self._show(result, None)
        self.summary.config(text=f"{result.total} new listing{'s' if result.total != 1 else ''}")
        self.detail.config(text="Found by the watch, cheapest first · Search shows every listing now")

    def _open_saved(self, name, search=False):
        preset = self.app.presets.get("mods", name)
        if preset is None:
            return
        self.confirm = None
        self.load(preset)
        self.opened_name = name
        if search:
            self.search()

    def _browser_saved(self, name):
        preset = self.app.presets.get("mods", name)
        if preset is not None:
            self._browser(preset_query(preset))

    def _delete_saved(self, name):
        if self.confirm != name:  # the first click asks, the second deletes
            self.confirm = name
            self._render_saved()
            return
        self.confirm = None
        self.app.presets.remove("mods", name)
        self.app.watcher.forget(name)
        log.info("Market search deleted: %s", name)
        self.show_tab("saved")

    # searching -------------------------------------------------------------------------------------------------------
    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        if self.tab == "search":
            self.search()

    def _message(self, text, color=WARN):
        self.summary.config(text="")
        self.detail.config(text=text, fg=color)
        for child in self.listing_box.winfo_children():
            child.destroy()
        self.panel.relayout()

    def open_browser(self):
        self._browser(self.query)

    def _browser(self, query):
        log.info("Market search opened in browser: %s", describe(query, self.labels))
        LIMITER.note("search")  # the browser searches on this IP: the same limit
        webbrowser.open(link(self.app.league, query))

    def search(self):
        if str(self.search_btn["state"]) == "disabled":
            return
        self._hide_picks()
        query = self.query
        if is_empty(query):
            self._message("Choose an item, a stat or a filter first: an empty search lists everything.")
            return
        if needs_login(query):
            self.open_browser()
            self.summary.config(text="Opened in your browser", fg=ACCENT)
            self.detail.config(text="The trade site runs weighted sums only for logged-in searches, so this one "
                                    "opens on the trade site page (best sum first).", fg=DIM)
            self.panel.relayout()
            return
        payload = request(query)
        app = self.app
        if app.prices is None:
            self._message("Still loading the league: try again in a moment.")
            return
        league, prices = app.league, app.prices  # a new league may replace them during the search
        key = json.dumps(payload, sort_keys=True)
        cached = app.recent.get(key)
        if cached and time.monotonic() - cached[0] < SAME_SEARCH_S:
            log.info("Market search reused from %.0f s ago", time.monotonic() - cached[0])
            self._show(cached[1], None)
            return
        log.info("Market search: %s", json.dumps(payload, separators=(",", ":")))
        self.summary.config(text="Searching…", fg=ACCENT)
        self.detail.config(text="", fg=DIM)
        self.search_btn.config(state="disabled")

        def done(result, err):
            if result:
                app.recent[key] = (time.monotonic(), result)
                log.info("Market search result: %d listings", result.total)
            self._show(result, err)

        app.run_bg(lambda: search(league, payload, prices, app.config["listings"]), done)

    def _show(self, result, err):
        if not self.frame.winfo_exists():
            return
        if self.app.prices is None:
            self.frame.after(1000, lambda: self._show(result, err))
            return
        self.search_btn.config(state="normal")
        for child in self.listing_box.winfo_children():
            child.destroy()
        self.detail.config(fg=DIM)
        if isinstance(err, RateLimitError):
            minutes, seconds = divmod(err.wait, 60)
            left = f"{minutes} min {seconds} s" if minutes else f"{seconds} s"
            self.summary.config(text="Searches paused")
            self.detail.config(text=f"Many searches in a short time: wait {left}, then press Search again."
                               if err.own else f"The trade site limit was reached: wait {left}.")
        elif err:
            self.summary.config(text="Error")
            self.detail.config(text=str(err))
        elif not result.listings:
            self.search_id = result.search_id
            self.summary.config(text="No listings found")
            self.detail.config(text="Lower some min values, untick a stat, or use Count instead of And.")
        else:
            self.search_id = result.search_id
            fmt = self.app.prices.format_exalted
            known = [l.exalted for l in result.listings if l.exalted is not None]
            self.summary.config(text=f"from {fmt(min(known))}" if known else "Listings found")
            self.detail.config(text=f"{result.total} listings, cheapest first · Open in browser shows them all")
            fill_listings(self.listing_box, result.listings, with_item=True)
        self.panel.relayout()
        self.panel.area.see(self.summary)


def toggle_help(view):
    """Shows or hides a view's help box. A Tk frame keeps its size when its last child is removed, so the
    anchor frame is shrunk by hand; otherwise the panel stays as big as with the help shown."""
    if view.help.winfo_manager():
        view.help.pack_forget()
        view.help_anchor.configure(height=1)
    else:
        view.help.pack(in_=view.help_anchor, fill="x", pady=(6, 0))


def small_button(parent, text, command, side="left"):
    """Flat text button; a Label, so a click does not keep the keyboard (Panel._released gives it back)."""
    button = tk.Label(parent, text=text, bg=PANEL, fg=FG, font=FONT_S, padx=10, pady=3, cursor="hand2")
    if side:  # side=None: the caller places it (e.g. with grid)
        button.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
    button.bind("<ButtonRelease-1>", lambda e: command())
    button.bind("<Enter>", lambda e: button.config(bg=TOOL_HOVER) if button.cget("bg") == PANEL else None)
    button.bind("<Leave>", lambda e: button.config(bg=PANEL) if button.cget("bg") == TOOL_HOVER else None)
    return button


class AboutView:
    """Discord, GitHub and support links, each with a few words; the links open only from their buttons."""

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        wrap = panel.text_width - round(20 * self.app.scale)
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Nekoro PoE2 Helper", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(body, text=f"Version {__version__} · free, no ads", bg=BG, fg=DIM, font=FONT_S,
                 anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=ABOUT_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)
        sections = [
            ("Discord", "Questions, problems or ideas about the program: write to me on Discord. Many things "
                        "cannot be added, because the program must stay safe to use and keep to GGG's rules. "
                        "If you think something works wrong, please explain why: about some parts of the game "
                        "I only know what I need to play.", "Join Discord", DISCORD_URL),
            ("GitHub", "Source code, new versions and bug reports.", "Open GitHub", GITHUB_URL),
            ("Support", "If the program helps you, you can support me.\nGood to know: the program's code was "
                        "written with the help of AI (Claude).", "Support the author", DONATE_URL),
        ]
        sections = [s for s in sections if s[3]]
        for i, (title, text, button, url) in enumerate(sections):
            color = row_color(i)
            box = tk.Frame(body, bg=color, padx=8, pady=6)
            box.pack(fill="x", pady=(10 if i == 0 else 0, 0))
            tk.Label(box, text=title, bg=color, fg=ACCENT, font=FONT_H, anchor="w").pack(fill="x", pady=(0, 2))
            tk.Label(box, text=text, bg=color, fg=FG, font=FONT_S, anchor="w", justify="left",
                     wraplength=wrap).pack(fill="x")
            bar = tk.Frame(box, bg=color)
            bar.pack(fill="x", pady=(4, 0))
            small_button(bar, button, lambda t=title, u=url: self._open(t, u))

    def _open(self, title, url):
        log.info("Link opened: %s", title)
        webbrowser.open(url)

    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        pass


class SettingsView:
    """Discord status and price check settings; every change is saved to config.json at once."""

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.rows_in_section = 0
        cfg = self.app.config
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Settings", bg=BG, fg=ACCENT, font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(body, text="Changes are saved at once.", bg=BG, fg=DIM, font=FONT_S, anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=SETTINGS_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)

        self._section(body, "keys", "Keys", "Price check keys, own key for the panel")
        line = self._line(body)
        tk.Label(line, text="Price check after the game's copy key", bg=line.color, fg=FG, font=FONT_S,
                 anchor="w").grid(row=0, column=0, sticky="w")
        price_keys = tk.StringVar()
        menu = tk.OptionMenu(line, price_keys, "")
        style_menu(menu)
        menu.grid(row=0, column=1, sticky="w", pady=1)
        self._fill(menu, price_keys, [(label, value) for value, label in PRICE_KEYS],
                   cfg.get("price_check_keys", "both"), lambda v: self.app.set_config("price_check_keys", v))
        tk.Label(line, text="These are the game's own keys: the game copies the item, the program reads the copy (it never "
                      "presses keys in the game). Ctrl+Alt+C also copies the mod tiers. With an 'Only' choice, items "
                      "copied with the other key get no price check.",
                 bg=line.color, fg=DIM, font=FONT_S, anchor="w", justify="left",
                 wraplength=panel.text_width - round(12 * self.app.scale)).grid(row=1, column=0, columnspan=2,
                                                                               sticky="w")
        self._check(body, "Ctrl+C where there is no item opens the search", "empty_copy_opens")
        line = self._line(body)
        tk.Label(line, text="Own key to open and close the panel", bg=line.color, fg=FG, font=FONT_S,
                 anchor="w").grid(row=0, column=0, sticky="w")
        box = tk.Frame(line, bg=line.color)
        box.grid(row=0, column=1, sticky="w", pady=1)
        self.open_key = tk.Label(box, text="", bg=PANEL, fg=FG, font=FONT_S, padx=8, pady=3)
        self.open_key.pack(side="left")
        small_button(box, "Set…", self._set_key).pack_configure(padx=(6, 0))
        small_button(box, "Remove", lambda: self._key_captured(None, clear=True)).pack_configure(padx=(6, 0))
        self.key_note = tk.Label(line, text="", bg=line.color, fg=DIM, font=FONT_S, anchor="w", justify="left",
                                 wraplength=panel.text_width - round(12 * self.app.scale))
        self.key_note.grid(row=1, column=0, columnspan=2, sticky="w")
        self._show_key()

        self._section(body, "discord", "Discord status", "On or off, Steam, area, names, link buttons")
        self.discord_on = self._check(body, 'Show "Playing Path of Exile 2" on Discord', "discord_enabled")
        self._check(body, "Use Steam for exact info", "discord_use_steam")
        line = self.last_line
        tk.Label(line, text="Steam shows your friends the character you play. With this on, the program reads that "
                            "from your public Steam profile, so Discord shows that character, its level and area, "
                            "and the league on its picture. Only when the game runs from Steam and your profile's "
                            "game details are public; otherwise the game's log is used as before.",
                 bg=line.color, fg=DIM, font=FONT_S, anchor="w", justify="left",
                 wraplength=panel.text_width - round(12 * self.app.scale)).grid(row=1, column=0, columnspan=2,
                                                                                sticky="w")
        line = self._line(body)
        tk.Label(line, text="Character", bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0,
                                                                                          sticky="w")
        self.character = tk.Label(line, text="", bg=line.color, fg=FG, font=FONT_S, anchor="w")
        self.character.grid(row=0, column=1, sticky="w", pady=1)
        self.character_note = tk.Label(line, text=self.CHARACTER_LOG, bg=line.color, fg=DIM, font=FONT_S, anchor="w")
        self.character_note.grid(row=1, column=0, columnspan=2, sticky="w")
        self._check(body, "Show the area", "discord_show_area")
        self._check(body, "Show the character name", "discord_show_name")
        line = self._line(body)
        show_account = tk.BooleanVar(value=bool(self.app.config.get("discord_show_account")))
        tk.Checkbutton(line, text="Show the account name", variable=show_account, **check_style(line.color),
                       command=lambda: self.app.set_config("discord_show_account", show_account.get())).grid(
            row=0, column=0, sticky="w")
        self._entry(line, None, "discord_account", width=24, kind=str)
        line = self._line(body)
        tk.Label(line, text="Order of the names", bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(
            row=0, column=0, sticky="w")
        order = tk.StringVar()
        menu = tk.OptionMenu(line, order, "")
        style_menu(menu)
        menu.grid(row=0, column=1, sticky="w", pady=1)
        self._fill(menu, order, [(label, value) for value, label in NAME_ORDERS],
                   self.app.config.get("discord_name_order", "account"),
                   lambda v: self.app.set_config("discord_name_order", v))
        tk.Label(line, text="Both names go after the area: a line too long for Discord's small card loses them first.",
                 bg=line.color, fg=DIM, font=FONT_S, anchor="w", justify="left",
                 wraplength=panel.text_width - round(12 * self.app.scale)).grid(row=1, column=0, columnspan=2,
                                                                                sticky="w")
        self._check(body, "Show link buttons under the status", "discord_buttons")
        for i in (1, 2):
            self._entry(self._line(body), f"Button {i} text", f"discord_button{i}_text", width=28, kind=str)
            self._entry(self._line(body), f"Button {i} link", f"discord_button{i}_link", width=28, kind=str)
        line = self._line(body)
        self.discord_status = tk.Label(line, text="", bg=line.color, fg=DIM, font=FONT_S, anchor="w",
                                       justify="left", wraplength=panel.text_width - round(12 * self.app.scale))
        self.discord_status.grid(row=0, column=0, columnspan=2, sticky="w")

        self._section(body, "look", "Appearance", "Window colour, stripes, text size, panel size")
        line = self._line(body)
        tk.Label(line, text="Window colour", bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0,
                                                                                              sticky="w")
        box = tk.Frame(line, bg=line.color)
        box.grid(row=0, column=1, sticky="w", pady=1)
        tk.Label(box, text="", bg=BG, width=2, relief="flat", highlightthickness=1,
                 highlightbackground=FG).pack(side="left", padx=(0, 6))  # the colour in use
        self.color = tk.Entry(box, width=9, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S)
        self.color.insert(0, cfg.get("window_color") or DEFAULT_COLOR)
        self.color.pack(side="left", ipady=1)
        self.color.bind("<Return>", lambda e: (self._color_typed(), "break")[1])
        self.color.bind("<FocusOut>", lambda e: self._color_typed())
        small_button(box, "Pick…", self._pick_color).pack_configure(padx=(6, 0))
        small_button(box, "Default", lambda: self._set_color(DEFAULT_COLOR)).pack_configure(padx=(6, 0))
        used = window_color(cfg.get("window_color"))
        if parse_color(cfg.get("window_color")) not in (None, used):
            tk.Label(line, text=f"Darkened to {used}, so the text stays readable.", bg=line.color, fg=DIM,
                     font=FONT_S, anchor="w").grid(row=1, column=0, columnspan=2, sticky="w")
        stripes = tk.BooleanVar(value=bool(cfg.get("stripes", True)))
        line = self._line(body)
        tk.Checkbutton(line, text="Rows in lighter and darker stripes", variable=stripes, **check_style(line.color),
                       command=lambda: self.app.set_look("stripes", stripes.get())).grid(row=0, column=0,
                                                                                         columnspan=2, sticky="w")
        line = self._line(body)
        tk.Label(line, text="Text size", bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0,
                                                                                          sticky="w")
        size = tk.StringVar()
        menu = tk.OptionMenu(line, size, "")
        style_menu(menu)
        menu.grid(row=0, column=1, sticky="w", pady=1)
        self._fill(menu, size, [(label, value) for value, label in TEXT_SIZES], cfg.get("text_size", 0),
                   lambda v: self.app.set_look("text_size", v))
        line = self._line(body)
        tk.Label(line, text="Panel size: drag any edge or corner", bg=line.color, fg=FG, font=FONT_S,
                 anchor="w").grid(row=0, column=0, sticky="w")
        small_button(line, "Default size", self._default_size, side=None).grid(row=0, column=1, sticky="e")
        line.columnconfigure(1, weight=1)

        self._section(body, "price", "Price check", "League, search pace, mod rolls, panel distance and closing")
        line = self._line(body)
        tk.Label(line, text="League", bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0, sticky="w")
        self.league = tk.StringVar()
        self.league_menu = tk.OptionMenu(line, self.league, "")
        style_menu(self.league_menu)
        self.league_menu.grid(row=0, column=1, sticky="w", pady=1)
        line = self._line(body)
        tk.Label(line, text="Search pace", bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0,
                                                                                            sticky="w")
        pace = tk.StringVar()
        menu = tk.OptionMenu(line, pace, "")
        style_menu(menu)
        menu.grid(row=0, column=1, sticky="w", pady=1)
        self._fill(menu, pace, [(label, value) for value, label in SEARCH_PACES], LIMITER.pace, self._set_pace)
        tk.Label(line, text=SEARCH_PACE_NOTE, bg=line.color, fg=DIM, font=FONT_S, anchor="w", justify="left",
                 wraplength=panel.text_width - round(12 * self.app.scale)).grid(row=1, column=0, columnspan=2,
                                                                                sticky="w")
        self._entry(self._line(body), "Rare mods: search from % of the roll", "min_roll_percent", kind=int, low=1,
                    high=100)
        self._entry(self._line(body), '"Not worth listing" below (ex)', "min_worth_ex", kind=float, low=0)
        self._entry(self._line(body), "Panel distance from the cursor (px)", "popup_offset_px", kind=int, low=0,
                    high=2000)
        self._check(body, "Close the panel when the mouse leaves it", "close_on_mouse_leave")
        line = self.last_line
        cfg = self.app.config
        tk.Label(line, text=f"After the mouse was over the panel: when it stays over {cfg['leave_margin_px']} px "
                            f"outside it for {cfg['leave_delay_s']:g} s. If it never came over the panel: when it "
                            f"is {cfg['far_away_px']} px from where the panel opened (not in the first "
                            f"{cfg['min_open_s']:g} s).",
                 bg=line.color, fg=DIM, font=FONT_S, anchor="w", justify="left",
                 wraplength=panel.text_width - round(12 * self.app.scale)).grid(row=1, column=0, columnspan=2,
                                                                                sticky="w")

        self._section(body, "program", "Program", "Start with Windows, logs folder")
        self.autostart = tk.BooleanVar(value=os.path.exists(STARTUP_LINK))
        line = self._line(body)
        tk.Checkbutton(line, text="Start with Windows", variable=self.autostart, command=self._autostart,
                       **check_style(line.color)).grid(row=0, column=0, columnspan=2, sticky="w")
        bar = tk.Frame(self.section_body, bg=BG)
        bar.pack(fill="x", pady=(6, 0))
        small_button(bar, "Open logs folder", lambda: os.startfile(self.app.logs_dir))
        self.refresh()
        self._tick()

    # building blocks ---------------------------------------------------------
    def _section(self, body, key, text, summary):
        """A category: its name and a few words on what is inside; a click shows or hides its settings (all
        hidden at first, so the page is short; the ones opened stay open while the program runs)."""
        head = tk.Frame(body, bg=PANEL, padx=8, pady=4, cursor="hand2")
        head.pack(fill="x", pady=(8, 0))
        title = tk.Label(head, text="", bg=PANEL, fg=ACCENT, font=FONT_H, anchor="w", cursor="hand2")
        title.pack(fill="x")
        words = tk.Label(head, text=summary, bg=PANEL, fg=DIM, font=FONT_S, anchor="w", cursor="hand2")
        words.pack(fill="x")
        inside = tk.Frame(body, bg=BG)

        def show():
            opened = key in self.app.settings_open
            title.config(text=f"{'▾' if opened else '▸'}  {text}")
            if opened:
                inside.pack(fill="x", after=head)
            else:
                inside.pack_forget()

        def toggle(event=None):
            self.app.settings_open ^= {key}
            show()
            self.panel.area._update()

        for widget in (head, title, words):
            widget.bind("<ButtonRelease-1>", toggle)
            widget.bind("<Enter>", lambda e: [w.config(bg=TOOL_HOVER) for w in (head, title, words)])
            widget.bind("<Leave>", lambda e: [w.config(bg=PANEL) for w in (head, title, words)])
        show()
        self.section_body = inside
        self.rows_in_section = 0

    def _line(self, body):
        """One setting: a full-width stripe with the label in column 0 and the field in column 1."""
        color = row_color(self.rows_in_section)
        self.rows_in_section += 1
        line = tk.Frame(self.section_body, bg=color, padx=4, pady=2)
        line.pack(fill="x")
        step = FONT_S[1] - 9  # text size: names get longer, so does their column (pad: a gap before the field)
        line.columnconfigure(0, minsize=round((214 + 22 * step) * self.app.scale), pad=round(8 * self.app.scale))
        line.columnconfigure(1, weight=1)  # a long note spanning both columns widens the field column, not the names
        line.color = color
        self.last_line = line
        return line

    def _check(self, body, text, key):
        var = tk.BooleanVar(value=bool(self.app.config.get(key)))

        def changed():
            self.app.set_config(key, var.get())

        line = self._line(body)
        tk.Checkbutton(line, text=text, variable=var, command=changed, **check_style(line.color)).grid(
            row=0, column=0, columnspan=2, sticky="w")
        return var

    def _entry(self, line, label, key, width=8, kind=float, low=None, high=None):
        if label is not None:  # None: column 0 already holds something (e.g. a checkbox)
            tk.Label(line, text=label, bg=line.color, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0,
                                                                                         sticky="w")
        entry = tk.Entry(line, width=width, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S)
        value = self.app.config.get(key)
        entry.insert(0, "" if value is None else f"{value:g}" if isinstance(value, float) else str(value))
        entry.grid(row=0, column=1, sticky="w", pady=1)

        def changed(event=None):
            text = entry.get().strip()
            if kind is str:
                value = text
            else:
                try:
                    value = kind(float(text.replace(",", ".")))
                except ValueError:
                    entry.config(fg=LOW)
                    return
                if (low is not None and value < low) or (high is not None and value > high):
                    entry.config(fg=LOW)
                    return
            entry.config(fg=FG)
            if self.app.config.get(key) != value:
                self.app.set_config(key, value)

        entry.bind("<KeyRelease>", changed)
        entry.bind("<FocusOut>", changed)
        return entry

    # view ----------------------------------------------------------------------
    def toggle_help(self):
        toggle_help(self)

    def on_enter(self):
        pass

    def refresh(self):
        """Character and league lists may have changed since the view was built."""
        cfg = self.app.config
        chars, current = self.app.presence.characters()
        steam = self.app.presence.steam.last if cfg.get("discord_use_steam") else None
        self.character_note.config(text=self.CHARACTER_STEAM if steam else self.CHARACTER_LOG)
        if steam:
            self.character.config(text=f"Level {steam['level']} {steam['class']}  (from Steam)", fg=FG)
        elif current:
            info = chars[current]
            self.character.config(text=f"Level {info['level']} {info['class']}  ({current})", fg=FG)
        else:
            self.character.config(text="none yet: shown after a level-up or death", fg=DIM)
        leagues = [("auto: " + (self.app.league or "current league"), "auto")]
        leagues += [(name, name) for name in known_leagues(self.app.cache_dir)]
        self._fill(self.league_menu, self.league, leagues, cfg.get("league", "auto"), self.app.change_league)

    def _fill(self, menu_button, var, options, current, on_pick):
        menu = menu_button["menu"]
        menu.delete(0, "end")
        for label, value in options:
            def pick(label=label, value=value):
                var.set(label)
                on_pick(value)
                self.panel.give_back_focus()
            menu.add_command(label=label, command=pick)
        var.set(next((label for label, value in options if value == current), options[0][0]))

    def _set_pace(self, value):
        LIMITER.pace = value
        self.app.set_config("search_pace", value)

    CHARACTER_LOG = "Changes when another of your characters levels up or dies."
    CHARACTER_STEAM = "The character you play now, as Steam shows it."

    def _tick(self):
        if not self.frame.winfo_exists():
            return
        self.discord_status.config(text="Discord: " + self.app.presence.status)
        self.frame.after(1500, self._tick)

    KEY_NOTE = ("Works while the game or the panel is in front. The game gets the key too: pick one you do not "
                "use in the game.")

    def _show_key(self, note=None, color=DIM):
        key = self.app.config.get("open_key")
        self.open_key.config(text=combo_text(key) if key else "none", fg=FG if key else DIM)
        self.key_note.config(text=note or self.KEY_NOTE, fg=color)

    def _set_key(self):
        if not self.app.keys.listening:
            self._show_key("The keyboard listener is off (see the log), so no key can be set.", WARN)
            return
        self.app.capturing_key = True
        self.open_key.config(text="press the keys…", fg=ACCENT)
        self.key_note.config(text="Press the key, with Ctrl, Alt or Shift if you like. Esc cancels.", fg=ACCENT)
        self.app.keys.capture(lambda key: self.app.events.put(("ui", lambda: self._key_captured(key))))

    def _key_captured(self, key, clear=False):
        app = self.app
        app.keys.capture(None)
        app.root.after(300, lambda: setattr(app, "capturing_key", False))  # after the panel saw the Esc
        if not self.frame.winfo_exists():
            return
        if key is None and not clear:
            self._show_key()
            return
        if key is not None and key["vk"] == 0x43 and key["ctrl"]:
            self._show_key("Ctrl+C is the game's copy key: pick another one.", WARN)
            return
        app.config["open_key"] = None  # set_config compares: always save
        app.set_config("open_key", key)
        app.keys.open_key = key
        note = None
        if key is not None and not (key["ctrl"] or key["alt"]) and (0x30 <= key["vk"] <= 0x5A or key["vk"] == 0x20):
            note = "A letter, digit or space without Ctrl or Alt also fires while you type in the game's chat."
        self._show_key(note, WARN if note else DIM)
        self.panel.give_back_focus()

    def _color_typed(self):
        text = self.color.get()
        color = parse_color(text)
        if color is None:
            self.color.config(fg=LOW)
            return
        self.color.config(fg=FG)
        self._set_color(color)

    def _pick_color(self):
        color = self.panel.ask_color(parse_color(self.color.get()) or DEFAULT_COLOR, "Window colour")
        if color:
            self._set_color(color)

    def _set_color(self, color):
        color = parse_color(color)
        if color and color != self.app.config.get("window_color"):
            self.app.set_look("window_color", color)

    def _default_size(self):
        self.app.set_config("panel_width", PANEL_W)
        self.app.set_config("panel_height", PANEL_H)
        self.app.root.after(10, lambda: self.app.rebuild_panel("settings"))

    def _autostart(self):
        try:
            if self.autostart.get():
                set_autostart(True)
                log.info("Start with Windows: on")
            else:
                set_autostart(False)
                log.info("Start with Windows: off")
        except Exception as err:
            log.exception("Start with Windows failed")
            self.autostart.set(os.path.exists(STARTUP_LINK))
            self.app.toast(f"Could not change Start with Windows:\n{err}")


CHECK_STYLE = dict(bg=BG, fg=FG, activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=FONT_S,
                   highlightthickness=0, bd=0)  # colours set by apply_theme()
STARTUP_LINK = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup",
                            "Nekoro PoE2 Helper.lnk")
START_MENU_LINK = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs",
                               "Nekoro PoE2 Helper.lnk")


def set_autostart(on):
    if not on:
        if os.path.exists(STARTUP_LINK):
            os.remove(STARTUP_LINK)
        return
    if os.path.exists(START_MENU_LINK):  # made by Install.cmd
        shutil.copyfile(START_MENU_LINK, STARTUP_LINK)
        return
    # run from source or the Start menu shortcut was removed: make the shortcut here, like Install.cmd does
    program = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    env = dict(os.environ, NEKORO_LINK=STARTUP_LINK, NEKORO_PY=pythonw, NEKORO_DIR=program,
               NEKORO_PYW=os.path.join(program, "Nekoro PoE2 Helper.pyw"),
               NEKORO_ICON=os.path.join(program, "assets", "icon.ico"))
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:NEKORO_LINK); "
              "$s.TargetPath = $env:NEKORO_PY; $s.Arguments = '\"' + $env:NEKORO_PYW + '\"'; "
              "$s.WorkingDirectory = $env:NEKORO_DIR; $s.IconLocation = $env:NEKORO_ICON; "
              "$s.Description = 'Nekoro PoE2 Helper'; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], env=env, check=True, timeout=30,
                   creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True)
    if not os.path.exists(STARTUP_LINK):
        raise OSError("the shortcut could not be made")


def known_leagues(cache_dir):
    try:
        with open(os.path.join(cache_dir, "leagues.json"), encoding="utf-8") as f:
            return [l["id"] for l in json.load(f)["result"] if "SSF" not in l["id"]]
    except (OSError, ValueError, KeyError):
        return []


def style_menu(button):
    button.config(bg=PANEL, fg=FG, activebackground=TOOL_HOVER, activeforeground=FG, relief="flat",
                  highlightthickness=0, bd=0, font=FONT_S, indicatoron=False, padx=8, pady=2, anchor="w")
    button["menu"].config(bg=PANEL, fg=FG, activebackground=ACCENT, activeforeground=BG, font=FONT_S)


def fill_listings(box, listings, with_item=False):
    """The listings in stripes: price, age (or the item's name), seller; ×N marks a seller with several.
    Cheapest first by the poe.ninja rates the prices above use (the trade site orders by its own rates, so a chaos
    listing could stand before a cheaper exalted one); unknown currencies last."""
    for child in box.winfo_children():
        child.destroy()
    listings = sorted(listings, key=lambda l: (l.exalted is None, l.exalted or 0))
    counts = Counter(l.seller for l in listings)
    box.columnconfigure(2, weight=1)
    for i, listing in enumerate(listings):
        color = stripe_row(box, i, 3, i)
        price = f"{listing.amount:g} {listing.currency}"
        tk.Label(box, text=price, bg=color, fg=FG, font=FONT_S, anchor="w", padx=4).grid(row=i, column=0,
                                                                                      sticky="w", pady=1)
        if with_item:
            name = listing.item if len(listing.item) <= 34 else listing.item[:33] + "…"
            tk.Label(box, text=name, bg=color, fg=FG, font=FONT_S, anchor="w").grid(row=i, column=1, sticky="w",
                                                                                    padx=(10, 0))
        else:
            tk.Label(box, text=age(listing.indexed), bg=color, fg=DIM, font=FONT_S, anchor="e").grid(
                row=i, column=1, sticky="e", padx=(16, 0))
        repeated = counts[listing.seller] > 1  # one seller with several of the cheapest listings
        seller = listing.seller + (f"  ×{counts[listing.seller]}" if repeated else "")
        tk.Label(box, text=seller, bg=color, fg=ACCENT if repeated else DIM, font=FONT_S, anchor="w").grid(
            row=i, column=2, sticky="w", padx=(10 if with_item else 16, 0))
    if any(n > 1 for n in counts.values()):
        tk.Label(box, text="×N = same seller listed N of these", bg=BG, fg=DIM, font=FONT_S).grid(
            row=len(listings), column=0, columnspan=3, sticky="w", pady=(4, 0))


class PriceView:
    def __init__(self, panel, item, stats, stored=None):
        self.panel, self.app = panel, panel.app
        self.item, self.stats = item, stats
        self.stored = stored  # HistoryEntry when shown again from the history
        self.search_id = None
        self.search_btn = None
        self.rows = []
        self.first = True  # the automatic first search may drop good-roll filters once
        self.note = ""  # shown with the warnings of the next result
        if item.waystone_tier and item.rarity != "Unique":
            self.note = (f"The price of any {item.rarity.lower()} Tier {item.waystone_tier} waystone. "
                         "Tick mods to narrow the search.")
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        self._header(body)
        self.help = tk.Label(body, text=HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)
        if item.is_currency_like:
            self._currency_layout(body)
        else:
            self._mods(body)

    def start(self):
        """Called once the view is on screen: asks for the price (or shows the one from the history)."""
        if self.stored is not None and self.stored.result is not None:
            self.first = False
            self.note = (f"Price from {time.strftime('%H:%M', time.localtime(self.stored.when))} (history). "
                         "Press Search for a new one.")
            self.summary.config(text="Searching…")
            self.app.root.after(0, lambda: self._finish(self.stored.result, None, None))
            return
        if self.item.is_currency_like:
            self._currency_price()
        else:
            self.search()

    def alive(self):
        return self.frame.winfo_exists()

    def on_enter(self):
        self.search(force=True)

    # layout ----------------------------------------------------------------
    def _header(self, body):
        item = self.item
        title = item.name or item.base or "?"
        tk.Label(body, text=title, bg=BG, fg=RARITY_COLORS.get(item.rarity, FG), font=FONT_B, anchor="w").pack(
            fill="x")
        info = [item.base if item.base and item.base != title else None, item.item_class,
                f"ilvl {item.item_level}" if item.item_level else None,
                "Corrupted" if item.corrupted else None, self.app.league]
        tk.Label(body, text=" · ".join(x for x in info if x), bg=BG, fg=DIM, font=FONT_S).pack(anchor="w")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")

    def toggle_help(self):
        toggle_help(self)

    def _mods(self, body):
        grid = tk.Frame(body, bg=BG)
        grid.pack(fill="x", pady=(8, 4))
        shown = [s for s in self.stats if s.stat_id or any(c.isdigit() for c in s.text)]
        grid.columnconfigure(2, weight=1)
        for r, stat in enumerate(shown):
            color = stripe_row(grid, r, 4, r)
            var = tk.BooleanVar(value=stat.checked)
            box = tk.Checkbutton(grid, variable=var, bg=color, activebackground=color, selectcolor=PANEL,
                                 highlightthickness=0, bd=0)
            tag_color = TAG_COLORS.get("Total" if stat.kind == "pseudo" else stat.tag[:1] if stat.affix else "", DIM)
            tag_text = stat.tag
            if not tag_text and stat.roll is not None:  # uniques: how good the roll is, 100% = best
                tag_text, tag_color = f"{stat.roll:.0%}", ACCENT if stat.roll >= GOOD_ROLL else DIM
            tag = tk.Label(grid, text=tag_text, bg=color, fg=tag_color, font=FONT_S, width=8, anchor="w")
            text = tk.Label(grid, text=stat.text, bg=color, fg=FG if stat.stat_id else DIM, font=FONT,
                            anchor="w", wraplength=self.panel.text_width - round(150 * self.app.scale),
                            justify="left")
            entry = None
            if stat.stat_id:
                box.grid(row=r, column=0, sticky="w", padx=(2, 0))
                if stat.value is not None:
                    entry = tk.Entry(grid, width=6, bg=PANEL, fg=FG, insertbackground=FG, relief="flat",
                                     font=FONT_S, justify="right")
                    if stat.min is not None:
                        entry.insert(0, f"{stat.min:g}")
                    entry.grid(row=r, column=3, sticky="e", padx=(8, 3), pady=2)
            tag.grid(row=r, column=1, sticky="w")
            text.grid(row=r, column=2, sticky="w")
            self.rows.append((stat, var, entry))
        if any(s.stat_id for s in shown):
            tk.Label(grid, text="min", bg=BG, fg=DIM, font=FONT_S).grid(row=len(shown), column=3, sticky="e",
                                                                        padx=(0, 3))
        if any(s.roll is not None for s in shown) and self.item.rarity == "Unique":
            note = ("% = how good the roll is (100% = best). Rolls of 75% or more are ticked:\n"
                    "the price is that of copies about as good." if any(s.auto for s in shown) else
                    "% = how good the roll is (100% = best). No roll is 75% or more,\n"
                    "so the price is that of any copy.")
            tk.Label(body, text=note, bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left").pack(fill="x")

        opts = tk.Frame(body, bg=BG)
        opts.pack(fill="x", pady=(2, 6))
        plain = self.item.rarity == "Normal" or self.item.unidentified
        self.same_base = tk.BooleanVar(value=plain or not self.item.category)
        self.min_ilvl = tk.BooleanVar(value=plain)
        if self.item.base and self.item.rarity not in ("Unique", "Gem"):
            self._check(opts, "Same base type", self.same_base)
        if self.item.item_level and self.item.rarity not in ("Unique", "Gem"):
            self._check(opts, f"Item level ≥ {self.item.item_level}", self.min_ilvl)
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x")
        self.search_btn = tk.Button(bar, text="Search", command=lambda: self.search(force=True), bg=PANEL, fg=FG,
                                    relief="flat", font=FONT_S, padx=10, pady=3, activebackground=ACCENT,
                                    activeforeground=BG)
        self.search_btn.pack(side="left")
        if any(s.stat_id for s in shown):
            small_button(bar, "To market search", self._to_preset, side="right")
        self._result_labels(body)

    def _check(self, parent, text, var):
        tk.Checkbutton(parent, text=text, variable=var, bg=BG, fg=FG, activebackground=BG, activeforeground=FG,
                       selectcolor=PANEL, font=FONT_S, highlightthickness=0, bd=0).pack(side="left", padx=(0, 12))

    def _result_labels(self, body):
        self.summary = tk.Label(body, text="", bg=BG, fg=ACCENT, font=FONT_BIG, anchor="w")
        self.summary.pack(fill="x", pady=(10, 0))
        self.detail = tk.Label(body, text="", bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left")
        self.detail.pack(fill="x")
        self.warn = tk.Label(body, text="", bg=BG, fg=WARN, font=FONT_S, anchor="w", justify="left",
                             wraplength=self.panel.text_width)
        self.warn.pack(fill="x")
        self.listing_box = tk.Frame(body, bg=BG)
        self.listing_box.pack(fill="x", pady=(4, 0))

    def _currency_layout(self, body):
        self.same_base = tk.BooleanVar(value=True)
        self.min_ilvl = tk.BooleanVar(value=False)
        self._result_labels(body)
        self.summary.config(text="Checking poe.ninja…")

    def _currency_price(self):
        prices, name = self.app.prices, self.item.base or self.item.name

        def work():
            prices.refresh(everything=True)
            return prices.by_name.get(name)

        self.app.run_bg(work, self._show_currency)

    # actions ---------------------------------------------------------------
    def _query(self):
        for stat, var, entry in self.rows:
            stat.checked = var.get() and bool(stat.stat_id)
            if entry is not None:
                try:
                    stat.min = float(entry.get().replace(",", "."))
                except ValueError:
                    stat.min = None
        options = Options(self.same_base.get(), self.min_ilvl.get())
        return build_query(self.item, self.stats, options)

    def _to_preset(self):
        """Opens the market search with this item's search (checked mods, min values), to change and save."""
        query = self._query()["query"]  # with the min values from the fields
        item = self.item
        preset = {"name": item.name or item.base or "", "query": query}
        log.info("Item %s taken into the market search", item.name or item.base)
        self.panel.show_mods(preset)

    def _drop_auto(self):
        """Unchecks the mods checked for a good roll; True if there were any."""
        dropped = False
        for stat, var, entry in self.rows:
            if stat.auto and var.get():
                var.set(False)
                dropped = True
        return dropped

    def search(self, then=None, force=False):
        """force (the Search button, Enter): asks the trade site again, unless the very same search ran less than
        SAME_SEARCH_S ago (then the result is reused and the note says so, to spare the trade site limit)."""
        if self.search_btn is not None and str(self.search_btn["state"]) == "disabled":
            return
        app = self.app
        if app.prices is None:  # a league is loading
            self.summary.config(text="Loading the league…")
            self.frame.after(1000, lambda: self.summary.cget("text") == "Loading the league…"
                             and self.search(then, force))
            return
        if force:
            self.first, self.note, self.stored = False, "", None
        query = self._query()
        league, prices = app.league, app.prices  # a new league may replace them during the search
        self.summary.config(text="Searching…")
        self.detail.config(text="")
        if self.search_btn is not None:
            self.search_btn.config(state="disabled")
        count = app.config["listings"]
        key = json.dumps(query, sort_keys=True)
        cached = app.recent.get(key)
        old = time.monotonic() - cached[0] if cached else None
        if cached and (old < SAME_SEARCH_S or not force and old < RECENT_S):
            log.info("Search reused from %.0f s ago", old)
            if force:
                self.note = (f"Same search as {old:.0f} s ago: that result is shown again to spare the trade site "
                             f"limit. Change a mod or wait {SAME_SEARCH_S - old:.0f} s to search anew.")
            self.app.root.after(0, lambda: self._finish(cached[1], None, then))
            return
        log.info("Search: %s", json.dumps(query, separators=(",", ":")))

        def done(result, err):
            if result:
                app.recent[key] = (time.monotonic(), result)
                fmt = prices.format_exalted
                cheapest, typical = estimate(result.listings)
                log.info("Result: %d listings, typical %s, cheapest %s, prices %s", result.total, fmt(typical),
                         fmt(cheapest), [f"{l.amount:g} {l.currency} {l.seller}" for l in result.listings])
            self._finish(result, err, then)

        app.run_bg(lambda: search(league, query, prices, count), done)

    def _finish(self, result, err, then):
        if not self.alive():
            return
        if self.app.prices is None:  # a league is loading: its rates are needed to show the prices
            self.frame.after(1000, lambda: self._finish(result, err, then))
            return
        if self.search_btn is not None:
            self.search_btn.config(state="normal")
        first, self.first = self.first, False
        if first and result is not None and not result.listings and self._drop_auto():
            log.info("No listings with these good rolls, searching any roll")
            self.note = "No listings with rolls this good: the price is that of any copy."
            self.search(then=then)
            return
        if result is not None and not result.listings and self.item.rarity == "Gem":
            log.info("No listings of this gem, asking poe.ninja")  # lineage gems sell on the currency exchange
            self._currency_price()
            return
        self._show_result(result, err)
        if then and result:
            then()

    def open_browser(self):
        if self.search_id:
            log.info("Opened in browser")
            LIMITER.note("search")  # the browser searches again on this IP: the same limit
            webbrowser.open(site_url(self.app.league, self.search_id))
        else:
            self.search(then=self.open_browser)

    def _relayout(self):
        if self.panel.view is self:
            self.panel.relayout()

    def _retry_after_block(self):
        if self.alive() and self.panel.price is self and self.summary.cget("text").startswith(
                ("Searches paused", "Next search in")):
            log.info("Block over: searching the shown item again")
            self.search()

    def _count_down(self, until):
        """Keeps "Next search in N s" up to date while the program spaces searches out."""
        if not self.alive() or not self.summary.cget("text").startswith("Next search in"):
            return
        left = max(0, math.ceil(until - time.time()))
        minutes, seconds = divmod(left, 60)
        self.summary.config(text=f"Next search in {minutes} min {seconds} s" if minutes else
                            f"Next search in {seconds} s")
        if left > 0:
            self.frame.after(1000, lambda: self._count_down(until))

    def show_wait(self, seconds):
        if self.summary.cget("text").startswith(("Searching", "Waiting")):
            self.summary.config(text=f"Waiting {math.ceil(seconds)} s (trade site limit)…")

    def _show_result(self, result, err):
        for child in self.listing_box.winfo_children():
            child.destroy()
        self.warn.config(text="")
        self.summary.config(fg=ACCENT)
        if isinstance(err, RateLimitError):
            self.summary.config(text="Searches paused")
            minutes, seconds = divmod(err.wait, 60)
            left = f"{minutes} min {seconds} s" if minutes else f"{seconds} s"
            if err.own:
                self.summary.config(text=f"Next search in {left}")
                self.detail.config(text="Many searches in a short time: the program waits, so the trade site\n"
                                        "does not block searches for 10 minutes. This item is searched by\n"
                                        "itself then (if it is still shown). Price history keeps earlier ones.")
            else:
                self.detail.config(text=f"The trade site limit was reached: searches wait {left}.\n"
                                        "This item is searched again by itself then (if it is still shown).")
            if err.wait <= 1800:
                self.frame.after((err.wait + 3) * 1000, self._retry_after_block)
            if err.own:
                self._count_down(time.time() + err.wait)
            self._relayout()
            return
        if err:
            self.summary.config(text="Error")
            self.detail.config(text=str(err))
            self._relayout()
            return
        self.search_id = result.search_id
        if not result.listings:
            self.summary.config(text="No instant buyout listings")
            self.detail.config(text="Untick some mods or lower the min values, then Search.")
            self.app.record(self, result, None, "no listings")
            self._relayout()
            return
        fmt = self.app.prices.format_exalted
        a = analyze(result.listings, result.total, self.app.config["min_worth_ex"], fmt)
        if a is None:
            self.summary.config(text="Prices in unknown currencies")
            self.detail.config(text="Open in browser to see them.")
            self._relayout()
            return
        log.info("Analysis: typical %s, sell %s, worth %s, warnings %s", fmt(a.typical), fmt(a.sell), a.worth,
                 a.warnings)
        self.app.record(self, result, a.typical, fmt(a.typical))
        if a.worth:
            self.summary.config(text=f"≈ {fmt(a.typical)}")
            sell = f"sell fast: {self.app.prices.listable(a.sell)} · "
        else:
            self.summary.config(text=f"≈ {fmt(a.typical)} · not worth listing", fg=LOW)
            sell = ""
        self.detail.config(text=f"{sell}cheapest {fmt(a.cheapest)} · {result.total} listings · typical = median "
                                f"of the {min(TYPICAL_OF, len(result.listings))} cheapest")
        self.warn.config(text="\n".join("⚠ " + w for w in ([self.note] if self.note else []) + a.warnings))
        fill_listings(self.listing_box, result.listings)
        self._relayout()

    def _show_currency(self, value, err):
        log.info("Exchange price for %s: %s divine", self.item.base or self.item.name, value)
        if not self.alive():
            return
        if err:
            self.summary.config(text="Error")
            self.detail.config(text=str(err))
            self._relayout()
            return
        prices = self.app.prices
        if value is None:
            self.summary.config(text="No poe.ninja price")
            self.detail.config(text="Use the browser button to search the trade site.")
            self._relayout()
            return
        each = value * (prices.exalted_per_divine or 0)
        self.summary.config(text=f"≈ {prices.format_exalted(each)} each")
        stack = self.item.stack_size
        total = each * stack if stack and stack > 1 else each
        self.app.record(self, None, total, prices.format_exalted(total) + (f" ({stack}×)" if stack and stack > 1 else ""))
        if stack and stack > 1:
            self.detail.config(text=f"stack of {stack} ≈ {prices.format_exalted(each * stack)} · in-game exchange "
                                    "rate from poe.ninja")
        else:
            self.detail.config(text="in-game exchange rate from poe.ninja")
        self._relayout()
