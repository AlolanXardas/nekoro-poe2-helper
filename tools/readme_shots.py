"""README screenshots from the real panel: temp data folder (default settings, Discord off, no game log), default
size and colour, real prices, seller names made up. About 3 trade searches and poe.ninja.
The window is see-through, so this can run while the game does (only "search" takes the keyboard for a moment).
Run: python tools/readme_shots.py <program folder> docs/screenshots [names of the pictures to take; none = all]"""
import ctypes
import json
import os
import shutil
import struct
import sys
import tempfile
import time
import zlib

ctypes.windll.shcore.SetProcessDpiAwareness(1)
ROOT, OUT, NAMES = sys.argv[1], sys.argv[2], sys.argv[3:]
os.makedirs(OUT, exist_ok=True)
sys.path.insert(0, ROOT)
import nekoro.trade as trade  # noqa: E402
import nekoro.ui as ui  # noqa: E402
from nekoro import regex as stash_regex  # noqa: E402

data = tempfile.mkdtemp()
cache = os.path.join(data, "cache")
os.makedirs(cache)
for name in ("stats.json", "items.json", "filters.json", "leagues.json", "leagues_seen.json", "last_league.txt",
             "trade_requests.json", "trade_blocked_until.txt"):
    src = os.path.join(ROOT, "cache", name)
    if os.path.exists(src):
        shutil.copy(src, os.path.join(cache, name))
json.dump({"discord_enabled": False, "client_log": "none",
           "filter_rules": {"other": {"state": "hide"}, "item:Ruby Charm": {"state": "highlight"},
                            "weapons": {"state": "hide", "rarity": ["Normal", "Magic"]}, "uniques": {"state": "show"},
                            "armour": {"state": "hide", "keep": ["quality"]}}}, open(os.path.join(data, "config.json"), "w"))
labels = [label for _, label, _ in stash_regex.PRESETS]
json.dump({"chosen": {labels[0]: 70, labels[3]: 30, labels[4]: 30}, "all": False},
          open(os.path.join(cache, "regex.json"), "w"))
res = [{"id": f"pseudo.pseudo_total_{e}_resistance", "value": {"min": 30}} for e in ("fire", "cold", "lightning")]
ring = {"status": {"option": "securable"}, "type": "Sapphire Ring",
        "stats": [{"type": "and", "filters": [{"id": "pseudo.pseudo_total_life", "value": {"min": 70}}]},
                  {"type": "count", "value": {"min": 2}, "filters": res}],
        "filters": {"trade_filters": {"filters": {"price": {"max": 50}}}}}
boots = {"status": {"option": "securable"},
         "stats": [{"type": "and", "filters": [{"id": "explicit.stat_2250533757", "value": {"min": 30}}]}],
         "filters": {"type_filters": {"filters": {"category": {"option": "armour.boots"}}}}}
weighted = {"status": {"option": "securable"},
            "stats": [{"type": "weight", "value": {"min": 150},
                       "filters": [{"id": "pseudo.pseudo_total_life", "value": {"weight": 1}}] +
                                  [dict(r, value={"weight": 0.8}) for r in res]}],
            "filters": {"type_filters": {"filters": {"category": {"option": "armour.helmet"}}}}}
json.dump({"mods": [{"name": "Cheap life and resistance ring", "query": ring, "watch": True},
                    {"name": "Fast boots", "query": boots},
                    {"name": "Helmet by life and resistances", "query": weighted}],
           "regex": [{"name": "Life and resistances", "text": "", "chosen": {}, "all": False}]},
          open(os.path.join(data, "presets.json"), "w"))

fake = {}
real_fetch = trade.fetch_listings


def fetch(ids, search_id, prices):
    listings = real_fetch(ids, search_id, prices)
    for listing in listings:  # real players' names never go into the pictures
        listing.seller = fake.setdefault(listing.seller, f"Exile{len(fake) + 1}#{1000 + 7 * len(fake)}")
    return listings


trade.fetch_listings = fetch
ui.fetch_listings = fetch


class Dummy:
    listening = True

    def __init__(self, *a, **k): self.open_key = None
    def remove(self): pass
    def stop(self): pass


ui.TrayIcon = Dummy
ui.CopyKeyWatcher = Dummy
ui.App.toast = lambda self, *a, **k: None
ui.App._poll_clipboard = lambda self: None
ui.App._poll_pointer = lambda self: None
ui.App._watch_tick = lambda self: None
ui.Panel.place_at_cursor = lambda self: self._move(80, 60, self.win.winfo_reqwidth(), self.win.winfo_reqheight())
app = ui.App(ROOT, data)
app.presence.characters = lambda: ({}, None)


def see_through():
    win = app._get_panel().win
    win.attributes("-alpha", 0.0)
    win.attributes("-topmost", False)
    win.lower()


def shot(name):
    if NAMES and name not in NAMES:
        return
    win = app.panel.win
    see_through()
    win.update()
    time.sleep(0.3)
    win.update()
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    for make in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap):
        make.restype = ctypes.c_void_p
    w, h = win.winfo_width(), win.winfo_height()
    screen = ctypes.c_void_p(user32.GetDC(None))
    dc = ctypes.c_void_p(gdi32.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi32.CreateCompatibleBitmap(screen, w, h))
    gdi32.SelectObject(dc, bitmap)
    user32.PrintWindow(ctypes.c_void_p(int(win.wm_frame(), 16)), dc, 2)  # 2: also what is see-through
    info = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0), 60)
    pixels = ctypes.create_string_buffer(w * h * 4)  # blue, green, red, unused
    gdi32.GetDIBits(dc, bitmap, 0, h, pixels, info, 0)
    gdi32.DeleteDC(dc)
    gdi32.DeleteObject(bitmap)
    user32.ReleaseDC(None, screen)
    rows = bytearray()
    for y in range(h):
        row, line = pixels.raw[y * w * 4:(y + 1) * w * 4], bytearray(w * 3)
        line[0::3], line[1::3], line[2::3] = row[2::4], row[1::4], row[0::4]
        rows += b"\0" + line

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    with open(os.path.join(OUT, name + ".png"), "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))
    print("saved", name, w, h)


plan = []


def run_plan():
    if not plan:
        app.quit()
        return
    action, wait = plan.pop(0)
    try:
        action()
    except Exception:
        import traceback
        traceback.print_exc()
    app.root.after(wait, run_plan)


def sample(name):
    return open(os.path.join(ROOT, "tests", "samples", name), encoding="utf-8").read()


def start():
    if app.matcher is None:
        app.root.after(300, start)
        return

    def market():
        app.panel._tool("mods")
        m = app.panel.mods
        m._open_saved("Cheap life and resistance ring")
        m.open_sections.discard("type_filters")
        m.open_sections.add("trade_filters")
        m._render_sections()
        app.panel.area.top()

    def search():
        app.open_search()
        s = app.panel.search
        s.entry.delete(0, "end")
        s.entry.insert(0, "div")
        s._on_key()

    steps = [  # picture, [(action, wait in ms)]
        ("price", [(lambda: app._show_item(sample("ring_advanced.txt"), 0), 9000)]),
        ("unique", [(lambda: app._show_item(sample("unique_quiver_advanced.txt"), 0), 12000)]),
        ("history", [(lambda: app._show_item(sample("currency_exalted.txt"), 0), 4000),
                     (lambda: app.panel._tool("history"), 600)]),
        ("market", [(market, 1500)]),
        ("market_saved", [(lambda: app.panel.mods.show_tab("saved"), 600)]),
        ("rates", [(lambda: app.panel._tool("rates"), 5000)]),
        ("regex", [(lambda: app.panel._tool("regex"), 600)]),
        ("search", [(search, 3000)]),
        ("loot_filter", [(lambda: app.loot_unfolded.update({"other", "Charms"}), 10),
                         (lambda: app.panel._tool("loot"), 3000)]),
        ("settings", [(lambda: app.settings_open.update({"keys", "discord"}), 10),
                      (lambda: app.panel.show_tool("settings"), 800)]),
    ]
    needs = {"history": ("price", "unique"), "market_saved": ("market",)}
    wanted = set(NAMES) | {n for name in NAMES for n in needs.get(name, ())}
    plan.append((see_through, 300))
    for name, actions in steps:
        if not NAMES or name in wanted:
            plan.extend([*actions, (lambda name=name: shot(name), 300)])
    plan.append((lambda: print("sellers renamed:", len(fake)), 50))
    run_plan()


app.root.after(300, start)
app.run()
shutil.rmtree(data, ignore_errors=True)
