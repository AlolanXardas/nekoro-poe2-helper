"""Offline checks of the parser and matcher. Run: python -I tests/test_parser.py"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro.item import parse_item
from nekoro.matcher import StatMatcher, apply_defaults

stats_path = os.path.join(ROOT, "cache", "stats.json")
matcher = StatMatcher(json.load(open(stats_path, encoding="utf-8")))
for name in sorted(os.listdir(os.path.join(ROOT, "tests", "samples"))):
    text = open(os.path.join(ROOT, "tests", "samples", name), encoding="utf-8").read()
    item = parse_item(text)
    stats = matcher.match_item(item)
    apply_defaults(item, stats, 85)
    print(f"== {name}: {item.rarity} | {item.name} | {item.base} | {item.category} | ilvl {item.item_level} | corrupted {item.corrupted} | tiers {item.has_tiers}")
    for s in stats:
        roll = f" roll={s.low:g}-{s.high:g} ({s.roll:.0%})" if s.roll is not None else ""
        print(f"  [{'x' if s.checked else ' '}] {s.tag:10} {s.text:45} {s.stat_id} v={s.value} min={s.min}{roll}")
