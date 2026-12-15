"""README screenshots from the real panel: temp data folder (default settings, Discord off, no game log), default
size and colour, real prices, seller names made up. About 3 trade searches and poe.ninja.
Run: python tools/readme_shots.py <program folder> docs/screenshots"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile

ctypes.windll.shcore.SetProcessDpiAwareness(1)
ROOT, OUT = sys.argv[1], sys.argv[2]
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
json.dump({"discord_enabled": False, "client_log": "none"}, open(os.path.join(data, "config.json"), "w"))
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


def shot(name):
    w = app.panel.win
    w.update()
    x, y, wd, ht = w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height()
    path = os.path.join(OUT, name + ".png")
    ps = ("Add-Type -AssemblyName System.Drawing;"
          f"$b=New-Object System.Drawing.Bitmap {wd},{ht};$g=[System.Drawing.Graphics]::FromImage($b);"
          f"$g.CopyFromScreen({x},{y},0,0,$b.Size);$b.Save('{path}');")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    print("saved", name, wd, ht)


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

    plan.extend([
        (lambda: app._show_item(sample("ring_advanced.txt"), 0), 9000),
        (lambda: shot("price"), 300),
        (lambda: app._show_item(sample("unique_quiver_advanced.txt"), 0), 12000),
        (lambda: shot("unique"), 300),
        (lambda: app._show_item(sample("currency_exalted.txt"), 0), 4000),
        (lambda: app.panel._tool("history"), 600),
        (lambda: shot("history"), 300),
        (market, 1500),
        (lambda: shot("market"), 300),
        (lambda: app.panel.mods.show_tab("saved"), 600),
        (lambda: shot("market_saved"), 300),
        (lambda: app.panel._tool("rates"), 5000),
        (lambda: shot("rates"), 300),
        (lambda: app.panel._tool("regex"), 600),
        (lambda: shot("regex"), 300),
        (search, 3000),
        (lambda: shot("search"), 300),
        (lambda: app.panel._tool("loot"), 3000),
        (lambda: shot("loot_filter"), 300),
        (lambda: (app.settings_open.update({"keys", "discord"}), app.panel.show_tool("settings")), 800),
        (lambda: shot("settings"), 300),
        (lambda: print("sellers renamed:", len(fake)), 50),
    ])
    run_plan()


app.root.after(300, start)
app.run()
shutil.rmtree(data, ignore_errors=True)
