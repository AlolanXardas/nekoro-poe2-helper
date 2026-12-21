"""Offline checks of where the settings live and of taking them over from an older version.
Run: python -I tests/test_userdata.py"""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro.userdata import data_folder, take_over


def write(*path, text="{}"):
    path = os.path.join(*path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def read(*path):
    with open(os.path.join(*path), encoding="utf-8") as f:
        return f.read()


with tempfile.TemporaryDirectory() as tmp:
    os.environ["LOCALAPPDATA"] = os.path.join(tmp, "local")
    source, new, old = (os.path.join(tmp, name) for name in ("source", "new", "stary folder ąę"))
    os.makedirs(source)
    write(new, "runtime", "pythonw.exe")
    assert data_folder(source) == source and os.listdir(source) == []
    data = data_folder(new)
    assert data == os.path.join(tmp, "local", "Nekoro PoE2 Helper") and os.path.isdir(data)

    assert take_over(data, [new, "", os.path.join(tmp, "missing")]) is None and os.listdir(data) == []

    config = json.dumps({"filter_preset": "nekoro", "filter_presets": {"nekoro": {"currency": {"size": 40}}}})
    write(old, "config.json", text=config)
    write(old, "presets.json", text='{"mods": []}')
    write(old, "cache", "trade_blocked_until.txt", text="5")
    assert take_over(data, [new, old]) == old
    assert read(data, "config.json") == config == read(old, "config.json")
    assert read(data, "presets.json") == '{"mods": []}' and read(data, "cache", "trade_blocked_until.txt") == "5"
    assert not [name for name in os.listdir(data) if name.endswith(".part")]

    write(old, "config.json", text='{"older": 1}')  # settings already there are never replaced
    assert take_over(data, [old]) is None and read(data, "config.json") == config
print("ok")
