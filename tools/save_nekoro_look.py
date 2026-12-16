"""Makes the program's "Nekoro" loot filter preset (assets/nekoro_look.json) from the way it looks now in the program run
from this folder: the preset with the changes in config.json. Own sound files are left out: others do not have them.
Run: python tools/save_nekoro_look.py"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro import lootfilter  # noqa: E402
from nekoro.data import write_json  # noqa: E402

with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
    saved = json.load(f).get("filter_presets", {}).get("nekoro", {})
looks = lootfilter.preset_looks("nekoro", saved)
for key, look in looks.items():
    if isinstance(look.get("sound"), str) and look["sound"] != "none":
        print(f"{key}: own sound left out")
        del look["sound"]
write_json(lootfilter.NEKORO_LOOK, {key: look for key, look in looks.items() if look}, indent=1)
print(f"{len(lootfilter.changes('nekoro', saved))} changed groups left, {len(looks)} groups in the preset")
