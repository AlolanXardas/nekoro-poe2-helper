"""End-to-end check without the popup: parse -> match -> query -> search -> estimate.
Uses 2 trade searches and poe.ninja. Run: python -I tests/live_search_check.py"""
import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from nekoro.data import Prices, load_stats, resolve_league, site_url, cached_json, TRADE_API
from nekoro.item import parse_item
from nekoro.matcher import StatMatcher, apply_defaults
from nekoro.trade import Options, build_query, search, estimate, age

cache = os.path.join(ROOT, "cache")
matcher = StatMatcher(load_stats(cache))
league = resolve_league(cache, "auto")
prices = Prices(league); prices.refresh()
print("league", league, "| ex per div", prices.exalted_per_divine)

def check(text, label):
    item = parse_item(text)
    stats = matcher.match_item(item)
    apply_defaults(item, stats, 85)
    if item.is_currency_like:
        prices.refresh(everything=True)
        v = prices.by_name.get(item.base or item.name)
        each = v * prices.exalted_per_divine if v else None
        print(f"== {label}: {item.name} each {prices.format_exalted(each)}, stack {item.stack_size}")
        return
    q = build_query(item, stats, Options())
    r = search(league, q, prices, 10)
    cheap, typical = estimate(r.listings)
    print(f"== {label}: {item.name} total {r.total} typical {prices.format_exalted(typical)} "
          f"cheapest {prices.format_exalted(cheap)}")
    print("   ", [f"{l.amount:g} {l.currency} ({age(l.indexed)})" for l in r.listings[:5]])
    print("   ", site_url(league, r.search_id))

for name in ("ring_advanced.txt", "currency_exalted.txt"):
    check(open(os.path.join(ROOT, "tests", "samples", name), encoding="utf-8").read(), name)

items = cached_json(os.path.join(cache, "items.json"), f"{TRADE_API}/data/items", 86400)
uniq = next(e for g in items["result"] if g["id"] == "accessory" for e in g["entries"] if e.get("name"))
text = (f"Item Class: Rings\nRarity: Unique\n{uniq['name']}\n{uniq['type']}\n--------\n"
        f"Item Level: 80\n--------\n+10 to maximum Life\n")
check(text, "unique " + uniq["name"])
