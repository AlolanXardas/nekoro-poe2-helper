"""Builds trade searches limited to instant buyout listings and summarises their prices."""
import statistics
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .data import TRADE_API, search_url
from .net import request_json


@dataclass
class Options:
    same_base: bool = False
    min_item_level: bool = False


@dataclass
class Listing:
    amount: float
    currency: str
    exalted: float = None
    indexed: str = ""
    seller: str = "?"
    item: str = ""  # "Name, Base" of the listed item (shown in the market search)


@dataclass
class Result:
    search_id: str
    total: int
    listings: list = field(default_factory=list)


def build_query(item, stats, options):
    query = {"status": {"option": "securable"}}
    type_filters = {}
    misc_filters = {}
    if item.rarity == "Unique":
        if item.name and item.base and item.name != item.base:
            query["name"] = item.name
        if item.base:
            query["type"] = item.base
        type_filters["rarity"] = {"option": "unique"}
    elif item.rarity == "Gem" or item.is_currency_like:
        query["type"] = item.base or item.name
        if item.gem_level:
            misc_filters["gem_level"] = {"min": item.gem_level}
    else:
        if item.category:
            type_filters["category"] = {"option": item.category}
        if item.rarity in ("Normal", "Magic", "Rare"):
            own = item.category == "map.waystone"  # a normal waystone costs less than a rare one of its tier
            type_filters["rarity"] = {"option": item.rarity.lower() if own else "nonunique"}
        if item.base and (options.same_base or not item.category):  # no category: at least the same base
            query["type"] = item.base
    if options.min_item_level and item.item_level:
        type_filters["ilvl"] = {"min": item.item_level}

    filters = {}
    if type_filters:
        filters["type_filters"] = {"filters": type_filters}
    if misc_filters:
        filters["misc_filters"] = {"filters": misc_filters}
    if item.waystone_tier:
        tier = {"min": item.waystone_tier, "max": item.waystone_tier}
        filters["map_filters"] = {"filters": {"map_tier": tier}}
    if filters:
        query["filters"] = filters

    stat_filters = []
    for s in stats:
        if s.checked and s.stat_id:
            value = {"min": s.min} if s.min is not None else {}
            stat_filters.append({"id": s.stat_id, "value": value})
    query["stats"] = [{"type": "and", "filters": stat_filters}]
    return {"query": query, "sort": {"price": "asc"}}


def search_ids(league, query):
    """The search alone: {"id", "total", "result": [listing ids, cheapest first, up to 100]}."""
    return request_json(search_url(league), data=query, limiter_key="search")


def fetch_listings(ids, search_id, prices):
    """Price, seller and item of the given listing ids (at most 10 per request, as the trade site allows)."""
    listings = []
    if not ids:
        return listings
    url = f"{TRADE_API}/fetch/{','.join(ids[:10])}?query={search_id}"
    fetched = request_json(url, limiter_key="fetch")
    for entry in fetched.get("result", []):
        if not entry:
            continue
        listing = entry.get("listing", {})
        price = listing.get("price") or {}
        if "amount" not in price:
            continue
        amount, currency = price["amount"], price.get("currency", "")
        account = listing.get("account") or {}
        seller = account.get("name") or account.get("lastCharacterName") or "?"
        info = entry.get("item") or {}
        base = info.get("typeLine") or info.get("baseType") or ""
        name = ", ".join(x for x in (info.get("name"), base) if x)
        listings.append(
            Listing(amount, currency, prices.to_exalted(amount, currency), listing.get("indexed", ""), seller, name)
        )
    return listings


def search(league, query, prices, count=10):
    found = search_ids(league, query)
    result = Result(found["id"], found.get("total", 0))
    result.listings = fetch_listings(found.get("result", [])[:count], found["id"], prices)
    return result


TYPICAL_OF = 5  # typical price = median of this many cheapest listings


def estimate(listings):
    """Returns (cheapest, typical) in exalted orbs.

    Instant buyout listings can really be bought, so the cheapest few set the price;
    a median over more listings jumps up when there are only a few cheap ones.
    """
    values = sorted(l.exalted for l in listings if l.exalted is not None)
    if not values:
        return None, None
    return values[0], statistics.median(values[:TYPICAL_OF])


JUMP = 3  # a listing this many times cheaper than the next one counts as a price jump
SELL_BELOW = 0.95  # suggested quick-sale price relative to the cheapest normal listing
SELLER_REPEAT = 3  # one seller with this many listings gets a warning


@dataclass
class Analysis:
    cheapest: float
    typical: float
    sell: float
    worth: bool
    warnings: list


def analyze(listings, total, min_worth_ex, fmt):
    """Typical price, a quick-sale price and warnings about listings worth a second look."""
    priced = sorted((l for l in listings if l.exalted is not None), key=lambda l: l.exalted)
    if not priced:
        return None
    values = [l.exalted for l in priced]
    cheapest, typical = estimate(priced)
    warnings = []

    # cheap listings far below the rest sell soon; price against the first normal one
    normal = 0
    for i in range(min(2, len(values) - 1)):
        if values[i + 1] >= values[i] * JUMP:
            normal = i + 1
    if normal:
        warnings.append(f"Price jump: {fmt(values[normal - 1])} → {fmt(values[normal])}. "
                        f"The {'cheapest' if normal == 1 else f'{normal} cheapest'} may sell soon.")

    first = Counter(l.seller for l in priced[:TYPICAL_OF])
    for seller, n in first.items():
        if n >= SELLER_REPEAT:
            warnings.append(f"{seller} has {n} of the {min(TYPICAL_OF, len(priced))} cheapest.")
    for seller, n in Counter(l.seller for l in priced).items():
        if n >= SELLER_REPEAT and first[seller] < SELLER_REPEAT:
            warnings.append(f"{seller} has {n} of these listings.")
    if total < 3:
        warnings.append(f"Only {total} listing{'s' if total != 1 else ''}, the price is a guess.")

    sell = values[normal] * SELL_BELOW
    worth = typical >= min_worth_ex
    return Analysis(cheapest, typical, sell, worth, warnings)


def age(indexed):
    try:
        then = datetime.fromisoformat(indexed.replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):  # no or odd date from the trade site
        return ""
    hours = (datetime.now(timezone.utc) - then).total_seconds() / 3600
    if hours < 1:
        return "<1 h"
    if hours < 48:
        return f"{hours:.0f} h"
    return f"{hours / 24:.0f} d"


MOD_MODES = ("and", "count", "weight")


def build_mod_query(preset):
    """Trade query of a saved search in the shape of the first 1.1.0 test builds (market.preset_query converts
    those): {"category", "rarity", "mode" ("and": every mod, "count": at least "count" of them, "weight": weighted
    sum of at least "weight_min", best first), "stats": [{"id", "min", "weight"}]}."""
    mode = preset.get("mode") if preset.get("mode") in MOD_MODES else "and"
    filters = []
    for stat in preset.get("stats", []):
        value = {}
        if stat.get("min") is not None:
            value["min"] = stat["min"]
        if mode == "weight":
            value["weight"] = stat.get("weight") if stat.get("weight") is not None else 1
        filters.append({"id": stat["id"], "value": value})
    group = {"type": mode, "filters": filters}
    if mode == "count":
        group["value"] = {"min": max(1, min(len(filters), int(preset.get("count") or 1)))}
    elif mode == "weight" and preset.get("weight_min") is not None:
        group["value"] = {"min": preset["weight_min"]}
    query = {"status": {"option": "securable"}, "stats": [group]}
    type_filters = {}
    if preset.get("category"):
        type_filters["category"] = {"option": preset["category"]}
    if preset.get("rarity"):
        type_filters["rarity"] = {"option": preset["rarity"]}
    if type_filters:
        query["filters"] = {"type_filters": {"filters": type_filters}}
    return {"query": query, "sort": {"statgroup.0": "desc"} if mode == "weight" else {"price": "asc"}}
