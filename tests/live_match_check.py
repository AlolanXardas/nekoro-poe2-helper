"""Checks the matcher against real listings: every mod description must map to the stat the
trade site reports for it. Uses a few trade searches. Run: python -I tests/live_match_check.py"""
import json, os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro.data import TRADE_API, search_url, resolve_league
from nekoro.item import clean_line, CATEGORIES
from nekoro.matcher import StatMatcher
from nekoro.net import request_json

matcher = StatMatcher(json.load(open(os.path.join(ROOT, "cache", "stats.json"), encoding="utf-8")))
league = resolve_league(os.path.join(ROOT, "cache"), "auto")
cats = sys.argv[1:] or ["accessory.ring", "armour.chest", "weapon.wand", "weapon.warstaff", "jewel"]
ok = bad = 0
for cat in cats:
    q = {"query": {"status": {"option": "securable"}, "filters": {"type_filters": {"filters": {
        "category": {"option": cat}, "rarity": {"option": "rare"}}}}}, "sort": {"price": "desc"}}
    found = request_json(search_url(league), data=q, limiter_key="search")
    ids = found["result"][:10]
    data = request_json(f"{TRADE_API}/fetch/{','.join(ids)}?query={found['id']}", limiter_key="fetch")
    local = cat.startswith(("weapon", "armour"))
    for r in data["result"]:
        item = r["item"]
        for key, kind in (("explicitMods", "explicit"), ("implicitMods", "implicit"), ("runeMods", "rune"),
                          ("desecratedMods", "desecrated"), ("fracturedMods", "fractured")):
            for m in item.get(key, []):
                desc = m["description"] if isinstance(m, dict) else m
                expected = (m.get("hash") or "").replace("stat.", "") if isinstance(m, dict) else None
                lines = [clean_line(x)[0] for x in desc.split("\n")]
                sid, _ = matcher.match_line("\n".join(lines), kind, local)
                if sid is None and len(lines) == 1:
                    pass
                good = sid is not None and (expected is None or sid.split(".")[1] == expected.split(".")[1])
                ok += good; bad += not good
                if not good:
                    print(f"  MISS [{cat} {kind}] {lines} -> {sid} expected {expected}")
print(f"league {league}: matched {ok}, missed {bad}")
