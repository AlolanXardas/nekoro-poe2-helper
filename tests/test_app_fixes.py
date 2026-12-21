"""Offline checks of the window's logic with a hidden window, a fake trade search and a temporary data folder: a league
change during a price check, the right Alt with C, damaged files. Run: python -I tests/test_app_fixes.py"""
import json, os, sys, tempfile, time, tkinter as tk
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import nekoro.data as data
import nekoro.ui as ui


class Hidden(tk.Toplevel):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.withdraw()


class Dummy:
    listening = True

    def __init__(self, *a, **k): pass
    def __getattr__(self, name): return lambda *a, **k: None


ui.tk.Toplevel = Hidden
ui.TrayIcon = ui.CopyKeyWatcher = ui.Presence = Dummy
ui.App.toast = lambda self, *a, **k: None
ui.App._load = ui.App._poll_clipboard = ui.App._poll_pointer = lambda self: None
ui.Panel._move = ui.Panel.place_at_cursor = lambda self, *a: None


def prices():
    p = data.Prices("Test")
    p.by_id, p.exalted_per_divine = {"exalted": 0.01, "divine": 1.0}, 100
    return p


def wait(app, until, seconds=5):
    end = time.time() + seconds
    while not until() and time.time() < end:
        app.root.update()
        time.sleep(0.02)
    assert until()


with tempfile.TemporaryDirectory() as folder:
    # damaged files: defaults and a new download instead of an error at every start
    path = os.path.join(folder, "config.json")
    for text in ("[]", '{"listings": ', ""):
        open(path, "w").write(text)
        assert ui.load_config(path)["listings"] == 10, text
    # loot filter settings of 1.3 become rules, once
    open(path, "w").write(json.dumps({"filter_hide": ["normal", "magic"], "filter_lists": [
        {"name": "Ruby Charm", "class": False, "show": True, "rarity": "any"}]}))
    config = ui.load_config(path)
    assert config["filter_rules"]["armour"] == {"state": "hide", "rarity": ["Normal", "Magic"]}, config["filter_rules"]
    assert config["filter_rules"]["item:Ruby Charm"] == {"state": "highlight"} and "filter_hide" not in config
    saved = json.load(open(path))
    assert "filter_lists" not in saved and saved["filter_rules"] == config["filter_rules"]
    open(path, "w").write(json.dumps({"filter_hide": ["rares"], "filter_keep_quality": True}))
    config = ui.load_config(path)
    assert config["filter_rules"]["armour"] == {"state": "hide", "rarity": ["Rare"], "keep": ["quality", "sockets"]}
    assert config["filter_rules"]["jewellery"] == {"state": "hide", "rarity": ["Rare"]} and "filter_keep_quality" not in config
    cache = os.path.join(folder, "stats.json")
    open(cache, "w").write('{"result": [')
    data.request_json = lambda url: {"result": []}
    assert data.cached_json(cache, "x", 999) == {"result": []} == json.load(open(cache))

    app = ui.App(ROOT, folder)
    errors = []
    ui.log.error = lambda *a, **k: errors.append((a, k))
    ui.log.exception = lambda *a, **k: errors.append((a, k))
    calls = []

    def search(league, query, prices, count=10):
        calls.append(league)
        time.sleep(0.2)
        return ui.Result("id", 3, [ui.fetch_listings.__globals__["Listing"](n, "exalted", n, "", f"s{n}") for n in (5, 6, 7)])

    ui.search = search
    item = ui.parse_item(open(os.path.join(ROOT, "tests", "samples", "ring_advanced.txt"), encoding="utf-8").read())
    app.league, app.prices = "Old", prices()
    app._get_panel().show_price(item, [], place=False)
    app.league = app.prices = None  # the league changes while the search runs
    view = app.panel.price
    for _ in range(30):
        app.root.update()
        time.sleep(0.02)
    assert view.summary.cget("text") == "Searching…"
    app.league, app.prices = "New", prices()
    wait(app, lambda: view.summary.cget("text").startswith("≈ 6 ex"))
    app.league = app.prices = None  # a new item while the league loads
    app.panel.show_price(item, [], place=False)
    view = app.panel.price
    assert view.summary.cget("text").startswith("Loading")
    app.recent.clear()
    app.league, app.prices = "New", prices()
    wait(app, lambda: view.summary.cget("text").startswith("≈ 6 ex"))
    assert calls == ["Old", "New"], calls

    # Ctrl+C on nothing opens the search, the right Alt with C (a letter in the chat) does not
    opened = []
    app.open_search = lambda game=None: opened.append(game)
    for letter in (True, False):
        app._on_copy_key(1, ui.user32.GetClipboardSequenceNumber(), True, letter)
        for _ in range(30):
            app.root.update()
            time.sleep(0.02)
        assert len(opened) == (0 if letter else 1)
    assert not errors, errors
    app.root.destroy()

# 1.2.0 settings of the loot filter: its looks become changes to the preset "neversink", nobody gets another look than before
with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, "config.json")
    for old, preset, kept in (({"normal": {"size": 30}}, "neversink", {"neversink": dict.fromkeys(("normal", "magic", "quality"), {"size": 30})}),
                              ({}, "neversink", {}), (None, "nekoro", {})):
        json.dump({} if old is None else {"filter_looks": old}, open(path, "w"))
        for _ in range(2):  # also when read again
            config = ui.load_config(path)
            assert (config["filter_preset"], config["filter_presets"]) == (preset, kept) and "filter_looks" not in config
print("OK")
