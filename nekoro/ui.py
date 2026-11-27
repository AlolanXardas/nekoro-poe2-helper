"""The program's window and logic: clipboard watcher, the panel (a view on the left: price, history, search,
currency rates, regex, settings, about) and its square tool buttons on the right. New tools go into TOOLS,
not into new shortcuts."""
import ctypes
import ctypes.wintypes
import json
import logging
import math
import os
import queue
import threading
import time
import shutil
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from collections import Counter
from dataclasses import dataclass

from .data import Prices, load_stats, load_uniques, resolve_league, site_url
from .item import Item, parse_item
from .keys import CopyKeyWatcher
from .matcher import GOOD_ROLL, StatMatcher, apply_defaults
from . import __version__
from . import regex as stash_regex
from .net import LIMITER, RateLimitError
from .presence import DEFAULT_BUTTONS, Presence
from .trade import TYPICAL_OF, Options, age, analyze, build_query, estimate, search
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
RETRY_LOAD_MS = 60_000  # trade data that could not load (e.g. no internet yet at start) is tried again after this
POKE_DELAY_MS = 1500  # Discord settings typed in a field: the status changes once typing stops

BG, PANEL, FG, DIM, ACCENT = "#1b1b1f", "#26262c", "#dcdcdc", "#85858d", "#c8a85a"
TOOL_BG, TOOL_HOVER, TOOL_OFF = "#303037", "#3d3d46", "#4f4f57"
WARN, LOW = "#e8a04c", "#d9776b"
RARITY_COLORS = {
    "Rare": "#ffff77", "Unique": "#c87a3a", "Magic": "#8888ff", "Normal": "#c8c8c8",
    "Gem": "#1ba29b", "Currency": "#aa9e82",
}
TAG_COLORS = {"P": "#7fb2ff", "S": "#ffb27f", "Total": "#9be29b"}
FONT, FONT_B, FONT_S = ("Segoe UI", 10), ("Segoe UI", 10, "bold"), ("Segoe UI", 9)
FONT_BIG = ("Segoe UI", 14, "bold")

DISCORD_URL = "https://discord.gg/QxRtHCJ57R"  # questions, problems, ideas
GITHUB_URL = "https://gh.ali360.cloudns.ch/AlolanXardas/nekoro-poe2-helper"
# Donation page; its button in the "about" tab shows only when this is set.
DONATE_URL = "https://streamelements.com/alolanxardas/tip"
# key, icon (Segoe Fluent Icons / Segoe MDL2 Assets code point), tooltip
TOOLS = [
    ("price", "", "Price of the last item"),
    ("history", "", "Price history (this session)"),
    ("search", "", "Search a price by name"),
    ("rates", "", "Currency rates"),
    ("regex", "", "Stash search regex"),
    ("browser", "", "Open in browser (trade site)"),
    ("settings", "", "Settings"),
    ("about", "\uE006", "Discord, GitHub and support"),
    ("help", "", "Help"),
]

HELP = (
    "P = prefix, S = suffix. A rare item has up to 3 of each.\n"
    "T1 = best tier. A higher number means a weaker roll range.\n"
    "Total = all elemental resistances added up.\n"
    "Checked mods are searched with at least the 'min' value.\n"
    "Uncheck mods to find more listings, check more to be stricter.\n"
    "Only instant buyout listings are counted.\n"
    "Ctrl+Alt+C in game also copies tiers, Ctrl+C does not.\n"
    "Uniques: mods rolled in the top quarter of their range are checked,\n"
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
SETTINGS_HELP = (
    "Discord status: your Discord profile shows that you play Path of Exile 2,\n"
    "with your class or ascendancy and its picture, level and area.\n"
    "The character changes when another of yours levels up or dies: the game\n"
    "does not tell which one is logged in.\n"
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
SEARCH_HELP = (
    "Type part of a name: currency, omens, runes, fragments,\n"
    "or any unique item. Several words: all must match.\n"
    "Up/Down picks, Enter or double click shows the price.\n"
    "In game, Ctrl+C where there is no item opens this search."
)

ACCOUNT_HINT = "AccountName#Tag"  # shown in the empty account field; never sent to Discord

DEFAULT_CONFIG = {
    "league": "auto",
    "min_roll_percent": 85,
    "listings": 10,
    "min_open_s": 4,  # before this the popup ignores the mouse unless it was hovered
    "far_away_px": 700,  # not hovered: closes when the mouse moves this far from where it opened
    "leave_margin_px": 120,  # hovered: closes when the mouse is this far outside the popup...
    "leave_delay_s": 0.5,  # ...for this long
    "min_worth_ex": 1,  # items typically cheaper than this are marked "not worth listing"
    "close_on_mouse_leave": False,  # true: the popup closes when the mouse leaves it (rules above)
    "popup_offset_px": 160,  # how far from the cursor the popup opens (left of it on the right half of the screen)
    "discord_enabled": False,  # Discord status "Playing Path of Exile 2" (needs discord_client_id)
    # Application ID of the Discord application "Path of Exile 2" made for this program (it has the class pictures);
    # an ID is public, it only names the app Discord shows. Anyone may use their own instead.
    "discord_client_id": "1575639047634817034",
    "discord_large_image": "poe2",  # Rich Presence picture name of the logo in that application (skipped if missing)
    "discord_show_area": True,
    "discord_show_name": False,  # character name in the status (off: class and level only)
    "discord_show_account": False,  # account name in the status, so friends can add you
    "discord_account": ACCOUNT_HINT,
    "discord_buttons": True,  # link buttons under the status (others see them)
    "discord_button1_text": DEFAULT_BUTTONS[0][0],
    "discord_button1_link": DEFAULT_BUTTONS[0][1],
    "discord_button2_text": DEFAULT_BUTTONS[1][0],
    "discord_button2_link": DEFAULT_BUTTONS[1][1],
    "client_log": "auto",  # path of the game's logs\Client.txt, "auto" = usual Steam / standalone places
}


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
    config.update(saved)
    try:
        config["listings"] = max(1, min(10, int(config["listings"])))  # the trade site fetches up to 10 at once
    except (TypeError, ValueError):
        config["listings"] = DEFAULT_CONFIG["listings"]
    if set(config) - set(saved):  # write new settings into the file so they can be edited
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=2)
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
        self.config = load_config(self.config_path)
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
                             lambda: self.events.put(("ui", self._check_clipboard)))
        self.keys = CopyKeyWatcher(
            lambda game, seq: self.events.put(("ui", lambda: self._on_copy_key(game, seq))))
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
        LIMITER.load(os.path.join(self.cache_dir, "trade_blocked_until.txt"))
        LIMITER.on_wait = lambda seconds: self.events.put(("ui", lambda: self._show_wait(seconds)))
        threading.Thread(target=self._load, daemon=True).start()
        log.info("Clipboard listener: %s, copy key listener: %s", "on" if self.tray.listening else "off, polling",
                 "on" if self.keys.listening else "off")
        self.root.after(200, self._poll_clipboard)
        self.pump_job = self.root.after(50, self._pump)
        self.toast("Nekoro PoE2 Helper is running.\nCopy an item in game with Ctrl+Alt+C.\n"
                   "Ctrl+C where there is no item opens the search.")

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
            matcher = StatMatcher(load_stats(self.cache_dir))
            league = resolve_league(self.cache_dir, self.config["league"])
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
        if text and text.startswith("Item Class:"):
            self._on_item(text)

    def _on_copy_key(self, game, seq):
        """Ctrl+C in game: when the game copies nothing (no item under the cursor), open the search."""

        def check():
            if user32.GetClipboardSequenceNumber() == seq:
                log.info("Copy key in game, nothing copied: search opened")
                self.open_search(game)

        self.root.after(EMPTY_COPY_WAIT_MS, check)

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

    def open_settings(self):
        new = self.panel is None or not self.panel.win.winfo_exists()
        self._get_panel().show_tool("settings", place=new)

    def set_config(self, key, value):
        self.config[key] = value
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2)
        except OSError:
            log.exception("Saving config.json failed")
        log.info("Setting %s = %r", key, "(hidden)" if key == "discord_client_id" else value)
        if key.startswith("discord"):  # once typing stops: Discord limits how often a status may change
            if self.poke_job:
                self.root.after_cancel(self.poke_job)
            self.poke_job = self.root.after(POKE_DELAY_MS, self.presence.poke)

    def change_league(self, league):
        if league == self.config.get("league"):
            return
        self.set_config("league", league)
        self.recent.clear()
        self.matcher = self.league = self.prices = None
        self.busy += 1
        self.loading = True
        threading.Thread(target=self._load, daemon=True).start()
        self.toast(f"Loading prices for league: {league}…", 2500)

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

    def toast(self, text, ms=4000):
        win = tk.Toplevel(self.root, bg=ACCENT)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        tk.Label(win, text=text, bg=PANEL, fg=FG, font=FONT, justify="left", padx=12, pady=8).pack(
            padx=1, pady=1
        )
        win.update_idletasks()
        left, top, right, bottom = 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"+{right - win.winfo_reqwidth() - 24}+{bottom - win.winfo_reqheight() - 64}")
        win.after(ms, win.destroy)


class ToolButton:
    """Square icon button for the panel's right column; the name shows when the mouse rests on it."""

    def __init__(self, parent, app, icon, tip, command):
        size = round(34 * app.scale)
        self.tip, self.command = tip, command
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
        self.canvas.config(bg=TOOL_HOVER if self.hover and self.enabled else TOOL_BG,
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


class Panel:
    """The one window. Left: the current view. Right: the tool buttons (TOOLS)."""

    def __init__(self, app, game_hwnd):
        self.app, self.game_hwnd = app, game_hwnd
        self.price = self.search = self.rates = self.history = self.regex = self.settings = None
        self.about = self.view = None
        self.entered = False
        self.away_since = None
        self.opened_at = time.monotonic()
        self.had_focus = False
        self.anchor_right = False  # opened left of the cursor: keep the right edge when the size changes
        self.last_w = 0
        win = self.win = tk.Toplevel(app.root, bg=BG)
        win.title("Nekoro PoE2 Helper")
        win.attributes("-topmost", True)
        win.attributes("-toolwindow", True)
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", lambda: app.close_panel("X button"))
        win.bind("<Escape>", lambda e: app.close_panel("Esc"))
        win.bind("<Return>", self._enter)
        win.bind("<FocusIn>", lambda e: setattr(self, "had_focus", True))
        win.bind("<ButtonRelease-1>", self._released, add="+")
        win.bind("<KeyPress-c>", self._copy_key)
        win.bind("<KeyPress-C>", self._copy_key)
        side = tk.Frame(win, bg=PANEL, padx=5, pady=6)
        side.pack(side="right", fill="y")
        self.content = tk.Frame(win, bg=BG)
        self.content.pack(side="left", fill="both", expand=True)
        self.tools = {key: ToolButton(side, app, icon, tip, lambda k=key: self._tool(k)) for key, icon, tip in TOOLS}
        self.spawn = app.root.winfo_pointerxy()

    # keyboard: the game must get it back, or Ctrl+C on the next item lands here -------
    def _enter(self, event):
        if self.view:
            self.view.on_enter()
            self.give_back_focus()

    def _released(self, event):
        """A click on a button or checkbox: the keyboard goes back to the game. Typing fields keep it."""
        if event.widget.winfo_class() in ("Entry", "Listbox", "Menubutton"):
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
        if self.view is self.search and not force:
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
        elif key == "settings":
            self.show_tool("settings")
        elif key == "about":
            self.show_tool("about")
        elif key == "browser" and self.view is self.price:
            self.price.open_browser()
        elif key == "help" and self.view:
            self.view.toggle_help()
            self.relayout()

    def show(self, view, place=False):
        if self.view is not view:
            if self.view is not None and self.view.frame.winfo_exists():
                self.view.frame.pack_forget()
            view.frame.pack(fill="both", expand=True)
            self.view = view
        self.tools["price"].set_state(self.price is not None, view is self.price)
        self.tools["search"].set_state(True, view is self.search)
        self.tools["rates"].set_state(True, view is self.rates)
        self.tools["history"].set_state(True, view is self.history)
        self.tools["regex"].set_state(True, view is self.regex)
        self.tools["settings"].set_state(True, view is self.settings)
        self.tools["about"].set_state(True, view is self.about)
        self.tools["browser"].set_state(view is self.price, False)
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
        if not cfg["close_on_mouse_leave"]:
            return
        now = time.monotonic()
        x, y = win.winfo_rootx(), win.winfo_rooty() - 32  # include the title bar
        w, h = win.winfo_width(), win.winfo_height() + 32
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

    def close(self):
        for tool in self.tools.values():
            tool._hide_tip()
        if self.win.winfo_exists():
            self.win.destroy()
        if self.had_focus and self.game_hwnd:
            user32.SetForegroundWindow(self.game_hwnd)


class SearchView:
    """Type a name, pick it from the list: currency, fragments, runes and other exchange items from poe.ninja,
    and every unique item from the trade site."""

    MAX_SHOWN = 14

    def __init__(self, panel):
        self.panel, self.app = panel, panel.app
        self.names = []  # (name, kind, base)
        self.shown = []
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Search a price", bg=BG, fg=ACCENT, font=FONT_B, anchor="w").pack(fill="x")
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
        self.list = tk.Listbox(body, height=self.MAX_SHOWN, bg=PANEL, fg=FG, font=FONT, relief="flat",
                               selectbackground=ACCENT, selectforeground=BG, highlightthickness=0, activestyle="none")
        self.list.pack(fill="x")
        self.list.bind("<Double-Button-1>", lambda e: self._choose())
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
        self.status.config(text=f"{len(names)} names. Enter or double click shows the price.")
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
        for name, kind, base in self.shown:
            self.list.insert("end", f"{name}   ({base}, unique)" if kind == "unique" and base else name)
        if self.shown:
            self.list.selection_set(0)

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
        tk.Label(body, text="Currency rates", bg=BG, fg=ACCENT, font=FONT_B, anchor="w").pack(fill="x")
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
        self.table = tk.Text(body, width=54, height=18, bg=BG, fg=FG, font=FONT_S, relief="flat", bd=0,
                             highlightthickness=0, cursor="arrow", wrap="none",
                             tabs=(round(270 * s), "right", round(345 * s), "right"))
        self.table.pack(fill="x")
        self.table.tag_config("head", foreground=DIM)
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
        t.insert("end", "Currency\tValue\t7 days\n", "head")
        for name, value, change, volume in rows:
            rare = ("rare",) if volume < 1 else ()
            t.insert("end", f"{name}\t{self._value_text(value)}\t", rare)
            if change is None:
                t.insert("end", "\n")
            else:
                color = "up" if change >= 5 else "down" if change <= -5 else "same"
                t.insert("end", f"{change:+.0f}%\n", rare or (color,))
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
        tk.Label(body, text="Price history", bg=BG, fg=ACCENT, font=FONT_B, anchor="w").pack(fill="x")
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
        self.table = tk.Text(body, width=62, height=18, bg=BG, fg=FG, font=FONT_S, relief="flat", bd=0,
                             highlightthickness=0, cursor="arrow", wrap="none",
                             tabs=(round(300 * s), "right", round(370 * s), "right"))
        self.table.pack(fill="x")
        self.table.tag_config("head", foreground=DIM)
        self.table.tag_config("dim", foreground=DIM)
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
            t.insert("end", "Item\tPrice\tWhen\n", "head")
        for i, entry in enumerate(entries):
            tag = f"row{i}"
            item = entry.item
            name = item.name or item.base or "?"
            if item.rarity in ("Rare", "Magic") and item.base and item.base != name:
                name += f" · {item.base}"
            if len(name) > 44:
                name = name[:43] + "…"
            t.insert("end", name, ("r_" + item.rarity, tag))
            t.insert("end", f"\t{entry.text}\t{ago(entry.when)}\n", ("dim", tag) if entry.value_ex is None else (tag,))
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
        tk.Label(body, text="Stash search regex", bg=BG, fg=ACCENT, font=FONT_B, anchor="w").pack(fill="x")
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
                tk.Label(col, text=group, bg=BG, fg=DIM, font=FONT_S, anchor="w").grid(
                    row=r, column=0, columnspan=2, sticky="w", pady=(6 if r else 0, 0))
                r += 1
                for g, label, text in stash_regex.PRESETS:
                    if g != group:
                        continue
                    var = tk.BooleanVar(value=label in chosen)
                    tk.Checkbutton(col, text=label, variable=var, command=self._update, bg=BG, fg=FG,
                                   activebackground=BG, activeforeground=FG, selectcolor=PANEL, font=FONT_S,
                                   highlightthickness=0, bd=0, anchor="w").grid(row=r, column=0, sticky="w")
                    entry = tk.Entry(col, width=4, bg=PANEL, fg=FG, insertbackground=FG, relief="flat",
                                     font=FONT_S, justify="right")
                    if chosen.get(label):
                        entry.insert(0, str(chosen[label]))
                    entry.grid(row=r, column=1, sticky="e", padx=(6, 0), pady=1)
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
        self.out = tk.StringVar()
        tk.Label(body, textvariable=self.out, bg=PANEL, fg=ACCENT, font=("Consolas", 9), anchor="w", justify="left",
                 wraplength=round(420 * self.app.scale), padx=6, pady=4).pack(fill="x")
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(6, 0))
        small_button(bar, "Copy", self._copy)
        small_button(bar, "Clear", self._clear)
        self.status = tk.Label(bar, text="", bg=BG, fg=DIM, font=FONT_S)
        self.status.pack(side="left", padx=(6, 0))
        self._update(save=False)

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

    def _update(self, save=True):
        chosen = self._chosen()
        text = stash_regex.build([(t, m) for _, t, m in chosen], self.need_all.get())
        self.out.set(text)
        if not text:
            self.status.config(text="Nothing picked yet.", fg=DIM)
        elif len(text) > stash_regex.MAX_LENGTH:
            self.status.config(text=f"{len(text)} / {stash_regex.MAX_LENGTH} characters: too long for the game, "
                                    "pick fewer.", fg=WARN)
        else:
            self.status.config(text=f"{len(text)} / {stash_regex.MAX_LENGTH} characters", fg=DIM)
        if save:
            try:
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump({"chosen": {label: m for label, _, m in chosen}, "all": self.need_all.get()}, f)
            except OSError:
                pass

    def _copy(self):
        text = self.out.get()
        if not text:
            return
        root = self.app.root
        root.clipboard_clear()
        root.clipboard_append(text)
        log.info("Regex copied: %s", text)
        self.status.config(text="Copied. In game: click the search box, Ctrl+V.", fg=ACCENT)

    def _clear(self):
        for _, _, var, entry in self.rows:
            var.set(False)
            entry.delete(0, "end")
        self._update()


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
        wrap = round(400 * self.app.scale)
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Nekoro PoE2 Helper", bg=BG, fg=ACCENT, font=FONT_B, anchor="w").pack(fill="x")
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
        for title, text, button, url in sections:
            if not url:
                continue
            tk.Label(body, text=title, bg=BG, fg=ACCENT, font=FONT_S, anchor="w").pack(fill="x", pady=(10, 2))
            tk.Label(body, text=text, bg=BG, fg=FG, font=FONT_S, anchor="w", justify="left",
                     wraplength=wrap).pack(fill="x")
            bar = tk.Frame(body, bg=BG)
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
        cfg = self.app.config
        body = self.frame = tk.Frame(panel.content, bg=BG, padx=12, pady=10)
        tk.Label(body, text="Settings", bg=BG, fg=ACCENT, font=FONT_B, anchor="w").pack(fill="x")
        tk.Label(body, text="Changes are saved at once.", bg=BG, fg=DIM, font=FONT_S, anchor="w").pack(fill="x")
        self.help_anchor = tk.Frame(body, bg=BG)
        self.help_anchor.pack(fill="x")
        self.help = tk.Label(body, text=SETTINGS_HELP, bg=PANEL, fg=FG, font=FONT_S, justify="left", padx=8, pady=6)

        self._section(body, "Discord status")
        self.discord_on = self._check(body, 'Show "Playing Path of Exile 2" on Discord', "discord_enabled")
        grid = self._grid(body)
        tk.Label(grid, text="Character", bg=BG, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0, sticky="w")
        self.character = tk.Label(grid, text="", bg=BG, fg=FG, font=FONT_S, anchor="w")
        self.character.grid(row=0, column=1, sticky="w", pady=1)
        tk.Label(body, text="Changes when another of your characters levels up or dies.",
                 bg=BG, fg=DIM, font=FONT_S, anchor="w").pack(fill="x")
        self._check(body, "Show the location", "discord_show_area")
        self._check(body, "Show the character name", "discord_show_name")
        grid = self._grid(body)
        show_account = tk.BooleanVar(value=bool(self.app.config.get("discord_show_account")))
        tk.Checkbutton(grid, text="Show the account name", variable=show_account, **CHECK_STYLE,
                       command=lambda: self.app.set_config("discord_show_account", show_account.get())).grid(
            row=0, column=0, sticky="w")
        self._entry(grid, 0, None, "discord_account", width=24, kind=str)
        self._check(body, "Show link buttons under the status", "discord_buttons")
        grid = self._grid(body)
        for i in (1, 2):
            self._entry(grid, 2 * i - 2, f"Button {i} text", f"discord_button{i}_text", width=32, kind=str)
            self._entry(grid, 2 * i - 1, f"Button {i} link", f"discord_button{i}_link", width=32, kind=str)
        self.discord_status = tk.Label(body, text="", bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left",
                                       wraplength=round(400 * self.app.scale))
        self.discord_status.pack(fill="x", pady=(2, 0))

        self._section(body, "Price check")
        grid = self._grid(body)
        tk.Label(grid, text="League", bg=BG, fg=FG, font=FONT_S, anchor="w").grid(row=0, column=0, sticky="w")
        self.league = tk.StringVar()
        self.league_menu = tk.OptionMenu(grid, self.league, "")
        style_menu(self.league_menu)
        self.league_menu.grid(row=0, column=1, sticky="w", pady=1)
        self._entry(grid, 1, "Rare mods: search from % of the roll", "min_roll_percent", kind=int, low=1, high=100)
        self._entry(grid, 2, '"Not worth listing" below (ex)', "min_worth_ex", kind=float, low=0)
        self._entry(grid, 3, "Panel distance from the cursor (px)", "popup_offset_px", kind=int, low=0, high=2000)
        self._check(body, "Close the panel when the mouse leaves it", "close_on_mouse_leave")

        self._section(body, "Program")
        self.autostart = tk.BooleanVar(value=os.path.exists(STARTUP_LINK))
        tk.Checkbutton(body, text="Start with Windows", variable=self.autostart, command=self._autostart,
                       **CHECK_STYLE).pack(anchor="w")
        bar = tk.Frame(body, bg=BG)
        bar.pack(fill="x", pady=(6, 0))
        small_button(bar, "Open logs folder", lambda: os.startfile(self.app.logs_dir))
        self.refresh()
        self._tick()

    # building blocks ---------------------------------------------------------
    def _section(self, body, text):
        tk.Label(body, text=text, bg=BG, fg=ACCENT, font=FONT_S, anchor="w").pack(fill="x", pady=(10, 2))

    def _grid(self, body):
        grid = tk.Frame(body, bg=BG)
        grid.pack(fill="x")
        grid.columnconfigure(0, minsize=round(230 * self.app.scale))
        return grid

    def _check(self, body, text, key):
        var = tk.BooleanVar(value=bool(self.app.config.get(key)))

        def changed():
            self.app.set_config(key, var.get())

        tk.Checkbutton(body, text=text, variable=var, command=changed, **CHECK_STYLE).pack(anchor="w")
        return var

    def _entry(self, grid, row, label, key, width=8, kind=float, low=None, high=None):
        if label is not None:  # None: column 0 already holds something (e.g. a checkbox)
            tk.Label(grid, text=label, bg=BG, fg=FG, font=FONT_S, anchor="w").grid(row=row, column=0, sticky="w")
        entry = tk.Entry(grid, width=width, bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=FONT_S)
        value = self.app.config.get(key)
        entry.insert(0, "" if value is None else f"{value:g}" if isinstance(value, float) else str(value))
        entry.grid(row=row, column=1, sticky="w", pady=1)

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
        if current:
            info = chars[current]
            self.character.config(text=f"{info['class']} · Level {info['level']}  ({current})", fg=FG)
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

    def _tick(self):
        if not self.frame.winfo_exists():
            return
        self.discord_status.config(text="Discord: " + self.app.presence.status)
        self.frame.after(1500, self._tick)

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
                   highlightthickness=0, bd=0)
STARTUP_LINK = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup",
                            "Nekoro PoE2 Helper.lnk")
START_MENU_LINK = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs",
                               "Nekoro PoE2 Helper.lnk")


def set_autostart(on):
    if not on:
        if os.path.exists(STARTUP_LINK):
            os.remove(STARTUP_LINK)
        return
    if not os.path.exists(START_MENU_LINK):
        raise OSError("the Start menu shortcut is missing")
    shutil.copyfile(START_MENU_LINK, STARTUP_LINK)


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
        for r, stat in enumerate(shown):
            var = tk.BooleanVar(value=stat.checked)
            box = tk.Checkbutton(grid, variable=var, bg=BG, activebackground=BG, selectcolor=PANEL,
                                 highlightthickness=0, bd=0)
            tag_color = TAG_COLORS.get(stat.tag[:1] if stat.kind != "pseudo" else "Total", DIM)
            tag_text = stat.tag
            if not tag_text and stat.roll is not None:  # uniques: how good the roll is, 100% = best
                tag_text, tag_color = f"{stat.roll:.0%}", ACCENT if stat.roll >= GOOD_ROLL else DIM
            tag = tk.Label(grid, text=tag_text, bg=BG, fg=tag_color, font=FONT_S, width=8, anchor="w")
            text = tk.Label(grid, text=stat.text, bg=BG, fg=FG if stat.stat_id else DIM, font=FONT,
                            anchor="w", wraplength=360, justify="left")
            entry = None
            if stat.stat_id:
                box.grid(row=r, column=0, sticky="w")
                if stat.value is not None:
                    entry = tk.Entry(grid, width=6, bg=PANEL, fg=FG, insertbackground=FG, relief="flat",
                                     font=FONT_S, justify="right")
                    if stat.min is not None:
                        entry.insert(0, f"{stat.min:g}")
                    entry.grid(row=r, column=3, sticky="e", padx=(8, 0))
            tag.grid(row=r, column=1, sticky="w")
            text.grid(row=r, column=2, sticky="w")
            self.rows.append((stat, var, entry))
        if any(s.stat_id for s in shown):
            tk.Label(grid, text="min", bg=BG, fg=DIM, font=FONT_S).grid(row=len(shown), column=3, sticky="e")
        if any(s.roll is not None for s in shown) and self.item.rarity == "Unique":
            note = ("% = how good the roll is (100% = best). Rolls of 75% or more are checked:\n"
                    "the price is that of copies about as good." if any(s.auto for s in shown) else
                    "% = how good the roll is (100% = best). No roll is 75% or more,\n"
                    "so the price is that of any copy.")
            tk.Label(body, text=note, bg=BG, fg=DIM, font=FONT_S, anchor="w", justify="left").pack(fill="x")

        opts = tk.Frame(body, bg=BG)
        opts.pack(fill="x", pady=(2, 6))
        plain = self.item.rarity == "Normal" or self.item.unidentified
        self.same_base = tk.BooleanVar(value=plain)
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
                             wraplength=420)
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
        if force:
            self.first, self.note, self.stored = False, "", None
        query = self._query()
        app = self.app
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
                fmt = app.prices.format_exalted
                cheapest, typical = estimate(result.listings)
                log.info("Result: %d listings, typical %s, cheapest %s, prices %s", result.total, fmt(typical),
                         fmt(cheapest), [f"{l.amount:g} {l.currency} {l.seller}" for l in result.listings])
            self._finish(result, err, then)

        app.run_bg(lambda: search(app.league, query, app.prices, count), done)

    def _finish(self, result, err, then):
        if not self.alive():
            return
        if self.search_btn is not None:
            self.search_btn.config(state="normal")
        first, self.first = self.first, False
        if first and result is not None and not result.listings and self._drop_auto():
            log.info("No listings with these good rolls, searching any roll")
            self.note = "No listings with rolls this good: the price is that of any copy."
            self.search(then=then)
            return
        self._show_result(result, err)
        if then and result:
            then()

    def open_browser(self):
        if self.search_id:
            log.info("Opened in browser")
            webbrowser.open(site_url(self.app.league, self.search_id))
        else:
            self.search(then=self.open_browser)

    def _relayout(self):
        if self.panel.view is self:
            self.panel.relayout()

    def _retry_after_block(self):
        if self.alive() and self.panel.price is self and self.summary.cget("text") == "Searches paused":
            log.info("Block over: searching the shown item again")
            self.search()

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
            self.detail.config(text=f"The trade site limit was reached: searches wait {left}.\n"
                                    "This item is searched again by itself then (if it is still shown).")
            if err.wait <= 1800:
                self.frame.after((err.wait + 3) * 1000, self._retry_after_block)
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
            self.detail.config(text="Uncheck some mods or lower the min values, then Search.")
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
        counts = Counter(l.seller for l in result.listings)
        for i, listing in enumerate(result.listings):
            price = f"{listing.amount:g} {listing.currency}"
            tk.Label(self.listing_box, text=price, bg=BG, fg=FG, font=FONT_S, anchor="w").grid(
                row=i, column=0, sticky="w")
            tk.Label(self.listing_box, text=age(listing.indexed), bg=BG, fg=DIM, font=FONT_S, anchor="e").grid(
                row=i, column=1, sticky="e", padx=(16, 0))
            repeated = counts[listing.seller] > 1  # one seller with several of the cheapest listings
            seller = listing.seller + (f"  ×{counts[listing.seller]}" if repeated else "")
            tk.Label(self.listing_box, text=seller, bg=BG, fg=ACCENT if repeated else DIM, font=FONT_S,
                     anchor="w").grid(row=i, column=2, sticky="w", padx=(16, 0))
        if any(n > 1 for n in counts.values()):
            tk.Label(self.listing_box, text="×N = same seller listed N of these", bg=BG, fg=DIM,
                     font=FONT_S).grid(row=len(result.listings), column=0, columnspan=3, sticky="w", pady=(4, 0))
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
