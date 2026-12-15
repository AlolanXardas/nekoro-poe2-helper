"""Builds the panel with every window kept hidden (never mapped, no focus change) and runs it through:
four copied items (one unique), the search view (also opened by Ctrl+C with nothing copied), a unique and a currency
picked by name, currency rates and the tool buttons. Uses 6 trade searches and poe.ninja. Run: python -I tests/hidden_ui_check.py"""
import os, sys, tkinter as tk
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import nekoro.ui as ui
sys.stdout.reconfigure(encoding="utf-8")

class HiddenToplevel(tk.Toplevel):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.withdraw()
    def deiconify(self): pass

ui.tk.Toplevel = HiddenToplevel
class Dummy:
    listening = True
    def __init__(self, *a, **k): pass
    def remove(self): pass
    def stop(self): pass
ui.TrayIcon = Dummy  # no second tray icon next to the running program
ui.CopyKeyWatcher = Dummy  # no keyboard hook
ui.App.toast = lambda self, text, ms=0: print("toast:", text.replace("\n", " | "))
ui.Panel.place_at_cursor = lambda self: None
ui.Panel.relayout = lambda self: None
ui.Panel.bring_to_front = lambda self: None
ui.App._poll_clipboard = lambda self: None  # do not react to the real clipboard
ui.App._poll_pointer = lambda self: None

app = ui.App(ROOT)
BUSY = ("Searching…", "Checking poe.ninja…", "Waiting")


def price_state():
    p = app.panel.price
    return p.summary.cget("text"), p.detail.cget("text"), p

def buttons():
    return {k: ("on" if t.enabled else "off") + ("*" if t.active else "") for k, t in app.panel.tools.items()}

def show_file(name):
    app._show_item(open(os.path.join(ROOT, "tests", "samples", name), encoding="utf-8").read(), 0)

def search_pick(text, want_kind):
    s = app.panel.search
    s.entry.delete(0, "end"); s.entry.insert(0, text); s._on_key()
    pick = next(i for i, e in enumerate(s.shown) if e[1] == want_kind)
    s.list.selection_clear(0, "end"); s.list.selection_set(pick)
    print("   picked", s.shown[pick])
    s.on_enter()

def copy_key_nothing_copied():
    app._on_copy_key(None, ui.user32.GetClipboardSequenceNumber())

steps = [
    ("item ring_advanced.txt", lambda: show_file("ring_advanced.txt"), "price"),
    ("item gloves_simple.txt", lambda: show_file("gloves_simple.txt"), "price"),
    ("item currency_exalted.txt", lambda: show_file("currency_exalted.txt"), "price"),
    ("item unique_gloves_advanced.txt", lambda: show_file("unique_gloves_advanced.txt"), "price"),
    ("rates button", lambda: app.panel._tool("rates"), "rates"),
    ("Ctrl+C with nothing copied", copy_key_nothing_copied, "search"),
    ("pick a unique", lambda: search_pick("raven", "unique"), "price"),
    ("search button", lambda: app.panel._tool("search"), "search"),
    ("pick a currency", lambda: search_pick("divine", "currency"), "price"),
    ("rare waystone", lambda: show_file("waystone_rare_1_0.txt"), "price"),
    ("chest with equal mods", lambda: show_file("chest_same_mods_1_0.txt"), "price"),
    ("lineage gem", lambda: app._show_item("Item Class: Support Gems\nRarity: Gem\nArjun's Medal\n--------\nSupport", 0), "price"),
    ("help button", lambda: app.panel._tool("help"), "help"),
]
state = {"i": 0, "waited": 0, "expect": None}


def step():
    if app.matcher is None:
        app.root.after(200, step); return
    expect = state["expect"]
    if expect == "price":
        s, d, p = price_state()
        if s.startswith(BUSY) and state["waited"] < 150:
            state["waited"] += 1; app.root.after(200, step); return
        print("   checked:", [(st.text[:30], st.min) for st, var, e in p.rows if var.get()], "note:", p.note)
        print(f"   rows {len(p.rows)} | {s} | {d} | warn {p.warn.cget('text')!r} | listings {len(p.listing_box.winfo_children())}")
        print("   view", type(app.panel.view).__name__, buttons())
    elif expect == "search":
        s = app.panel.search
        if (s is None or not s.names) and state["waited"] < 150:
            state["waited"] += 1; app.root.after(200, step); return
        print("   view", type(app.panel.view).__name__, "names", len(s.names), buttons())
    elif expect == "rates":
        r = app.panel.rates
        if r.shown_at is None and state["waited"] < 150:
            state["waited"] += 1; app.root.after(200, step); return
        lines = r.table.get("1.0", "end").strip().splitlines()
        print("   ", r.main.cget("text"), "|", r.result.cget("text"), "|", len(lines) - 1, "rows")
        print("   ", lines[:4])
        print("   view", type(app.panel.view).__name__, buttons())
    elif expect == "help":
        print("   help shown:", app.panel.view.help.winfo_manager() == "pack")
    if state["i"] >= len(steps):
        app.close_panel("test end"); app.quit(); return
    name, action, expect = steps[state["i"]]
    state["i"] += 1; state["waited"] = 0; state["expect"] = expect
    print("==", name)
    action()
    app.root.after(600 if expect == "search" else 200, step)

app.root.after(200, step)
app.run()
print("done")
