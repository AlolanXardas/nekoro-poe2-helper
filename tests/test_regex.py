"""Offline checks of the stash search regex builder. Run: python -I tests/test_regex.py"""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro.regex import PRESETS, at_least, build, matches

# 1. number patterns: "x%" matches exactly when x >= n
bad = [(n, x) for n in range(0, 1000) for x in range(0, 1000)
       if bool(re.search(at_least(n) + "%", f"{x}%")) != (x >= n)]
print("at_least wrong cases:", len(bad), bad[:5])

# 2. every preset is a real mod text (the trade site writes them without the leading "+")
stats = json.load(open(os.path.join(ROOT, "cache", "stats.json"), encoding="utf-8"))
texts = {e["text"] for g in stats["result"] for e in g["entries"]}
missing = [t for _, _, t in PRESETS if t not in texts and t.lstrip("+") not in texts]
print("presets not on the trade site:", missing)

# 3. real item texts
item = open(os.path.join(ROOT, "tests", "samples", "ring_advanced.txt"), encoding="utf-8").read()
item = re.sub(r"\(-?\d+(\.\d+)?--?\d+(\.\d+)?\)", "", item)  # the game's search does not see roll ranges
life = "+# to maximum Life"
for chosen, need_all, want in [
    ([(life, 70)], False, True),
    ([(life, 80)], False, False),
    ([(life, 80), ("+#% to Fire Resistance", 30)], False, True),
    ([(life, 80), ("+#% to Fire Resistance", 30)], True, False),
    ([(life, None), ("#% increased Movement Speed", None)], True, False),
    ([(life, 78), ("+#% to Lightning Resistance", 40)], True, True),
]:
    search = build(chosen, need_all)
    got = matches(search, item)
    print("ok " if got == want else "BAD", f"{len(search):3} chars  {search}")
everything = build([(t, 50) for _, _, t in PRESETS])
print("all presets with a minimum:", len(everything), "chars")
