"""Trade searches the way the trade site and the in-game Market build them: one query object (status, item name
and base, stat groups, filter groups), links that hold it, and saved searches.

The query has the trade site's own shape, so a link from the site loads into the program and back:
{"status": {"option": "securable"}, "name": "...", "type": "...",
 "stats": [{"type": "and", "filters": [{"id", "value": {"min", "max", "weight"}, "disabled"}],
            "value": {"min", "max"}, "disabled"}],
 "filters": {"type_filters": {"filters": {"category": {"option"}, "ilvl": {"min", "max"}}}, ...}}
"""
import base64
import copy
import gzip
import json
import urllib.parse

from .data import TRADE_SITE

INSTANT_BUYOUT = "securable"
# stat group types, named as on the trade site and in the game's Market
GROUP_TYPES = [("and", "And"), ("not", "Not"), ("if", "If"), ("count", "Count"), ("weight", "Weighted Sum"),
               ("weight2", "Weighted Sum v2")]
GROUP_NAMES = dict(GROUP_TYPES)
WEIGHTED = ("weight", "weight2")  # the trade site runs these only for logged-in searches: they open in the browser
GROUP_VALUE = ("count", "weight", "weight2")  # groups with their own Min / Max
# what each group type does, in plain words (community explanations; GGG has no official text)
GROUP_HELP = {
    "and": "The item must have every stat below (within its min and max).",
    "not": "The item must have none of the stats below.",
    "if": "Items without these stats are shown too; if an item has one, it must be within its min and max.",
    "count": "At least Min (and at most Max) of the stats below must match. Min 1 = any one of them.",
    "weight": "Each stat's value times its weight, added up; the sum must reach Min. Best sum first. "
              "Needs a logged-in search: opens in your browser.",
    "weight2": "Like Weighted Sum, but a stat below its min is left out of the sum instead of dropping the item. "
               "Opens in your browser.",
}


def blank_query():
    return {"status": {"option": INSTANT_BUYOUT}, "stats": [{"type": "and", "filters": []}], "filters": {}}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def normalize(query):
    """Any query (from a link, a preset, an older program version) in the shape the form edits: dicts where the
    trade site sends [] for "nothing", numbers checked, unknown parts kept as they are."""
    q = copy.deepcopy(query) if isinstance(query, dict) else {}
    if "query" in q and isinstance(q["query"], dict):  # a whole request {"query", "sort"}
        q = q["query"]
    status = q.get("status")
    q["status"] = {"option": status.get("option") or INSTANT_BUYOUT} if isinstance(status, dict) else \
        {"option": INSTANT_BUYOUT}
    for key in ("name", "type", "term"):
        if key in q and not isinstance(q[key], str):
            del q[key]
    groups = []
    for group in q.get("stats") or []:
        if not isinstance(group, dict):
            continue
        g = {"type": group.get("type") if group.get("type") in GROUP_NAMES else "and", "filters": []}
        value = group.get("value") if isinstance(group.get("value"), dict) else {}
        g["value"] = {k: _number(value.get(k)) for k in ("min", "max") if _number(value.get(k)) is not None}
        if group.get("disabled"):
            g["disabled"] = True
        for f in group.get("filters") or []:
            if not isinstance(f, dict) or not isinstance(f.get("id"), str):
                continue
            value = f.get("value") if isinstance(f.get("value"), dict) else {}
            entry = {"id": f["id"], "value": {k: _number(value.get(k)) for k in ("min", "max", "weight")
                                              if _number(value.get(k)) is not None}}
            if isinstance(value.get("option"), (str, int)):  # a few stats take an option instead of a number
                entry["value"]["option"] = value["option"]
            if f.get("disabled"):
                entry["disabled"] = True
            g["filters"].append(entry)
        groups.append(g)
    q["stats"] = groups or [{"type": "and", "filters": []}]
    filters = {}
    for group_id, group in (q.get("filters") or {}).items() if isinstance(q.get("filters"), dict) else []:
        inner = group.get("filters") if isinstance(group, dict) else None
        if not isinstance(inner, dict):
            continue
        kept = {}
        for fid, value in inner.items():
            if not isinstance(value, dict):
                continue
            v = {k: _number(value.get(k)) for k in ("min", "max") if _number(value.get(k)) is not None}
            if value.get("option") not in (None, ""):
                v["option"] = value["option"]
            if isinstance(value.get("input"), str) and value["input"].strip():
                v["input"] = value["input"].strip()
            if v:
                kept[fid] = v
        if kept:
            filters[group_id] = {"filters": kept}
    q["filters"] = filters
    return q


def clean(query):
    """The query as it is sent: without empty values, empty groups or the program's own extras."""
    q = normalize(query)
    for key in ("name", "type", "term"):
        if key in q and not q[key].strip():
            del q[key]
    q["stats"] = [g for g in q["stats"] if g["filters"]]
    for g in q["stats"]:
        if not g["value"]:
            del g["value"]
    if not q["stats"]:
        q["stats"] = [{"type": "and", "filters": []}]
    if not q["filters"]:
        del q["filters"]
    return q


def active_groups(query):
    return [g for g in query.get("stats", []) if not g.get("disabled") and any(not f.get("disabled")
                                                                                 for f in g.get("filters", []))]


def needs_login(query):
    """True when a weighted sum is part of the search: the trade site answers those only when logged in."""
    return any(g.get("type") in WEIGHTED for g in active_groups(query))


def request(query):
    """{"query", "sort"} for the trade API: cheapest first; a weighted sum sorts by its own sum."""
    q = clean(query)
    sort = {"price": "asc"}
    for i, g in enumerate(q["stats"]):
        if g.get("type") in WEIGHTED and not g.get("disabled"):
            sort = {f"statgroup.{i}": "desc"}
            break
    return {"query": q, "sort": sort}


def is_empty(query):
    q = clean(query)
    return not (q.get("name") or q.get("type") or q.get("term") or active_groups(q) or q.get("filters"))


# links -----------------------------------------------------------------------------------------------------
def encode_id(query):
    """The trade site's own search link id: the query as JSON, gzip, then base64url without "=" padding."""
    raw = gzip.compress(json.dumps(clean(query), separators=(",", ":")).encode("utf-8"), mtime=0)
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def link(league, query):
    return f"{TRADE_SITE}/{urllib.parse.quote(league)}/{encode_id(query)}"


def decode_id(search_id):
    padded = search_id + "=" * (-len(search_id) % 4)
    raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    return json.loads(gzip.decompress(raw).decode("utf-8"))


class LinkError(ValueError):
    pass


def read_link(text):
    """(league or None, query) from a trade site link (…/trade2/search/poe2/<league>/<id> or ?q=<json>) or from
    pasted query JSON. LinkError with a plain reason otherwise."""
    text = (text or "").strip()
    if not text:
        raise LinkError("Paste a trade site link first.")
    if text.startswith("{"):
        try:
            return None, normalize(json.loads(text))
        except ValueError:
            raise LinkError("That text is not a trade search.") from None
    url = urllib.parse.urlparse(text if "://" in text else "https://" + text)
    parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
    league = search_id = None
    if "search" in parts:
        rest = parts[parts.index("search") + 1:]
        if rest and rest[0] in ("poe2", "poe1"):
            rest = rest[1:]
        if rest:
            league = rest[0]
        if len(rest) > 1:
            search_id = rest[1]
    q = urllib.parse.parse_qs(url.query).get("q")
    if q:
        try:
            return league, normalize(json.loads(q[0]))
        except ValueError:
            raise LinkError("The search in this link could not be read.") from None
    if not search_id:
        raise LinkError("This is not a trade site search link.")
    try:
        return league, normalize(decode_id(search_id))
    except Exception:
        raise LinkError("This link has a short search id that only the trade site can read. Change anything in "
                        "that search on the site (the address then holds the whole search) and copy it again.") \
            from None


# saved searches ------------------------------------------------------------------------------------------------
def preset_query(preset):
    """The query of a saved search; presets of the first 1.1.0 test builds (mode and mods) are converted."""
    if isinstance(preset.get("query"), dict):
        return normalize(preset["query"])
    from .trade import build_mod_query  # older shape: {"category", "rarity", "mode", "count", "stats"}
    return normalize(build_mod_query(preset))


def describe(query, labels=None):
    """A short line about a search for the saved list: "Ring · 2 groups, 5 stats · Instant Buyout"."""
    labels = labels or {}
    q = clean(query)
    parts = []
    what = " ".join(x for x in (q.get("name"), q.get("type")) if x)
    if what:
        parts.append(what)
    category = q.get("filters", {}).get("type_filters", {}).get("filters", {}).get("category", {}).get("option")
    if category:
        parts.append(labels.get(category, category))
    groups = active_groups(q)
    stats = sum(1 for g in groups for f in g["filters"] if not f.get("disabled"))
    if stats:
        kinds = sorted({GROUP_NAMES[g["type"]] for g in groups})
        parts.append(f"{stats} stat{'s' if stats != 1 else ''} ({', '.join(kinds)})")
    status = q["status"]["option"]
    if status != INSTANT_BUYOUT:
        parts.append(labels.get("status:" + status, status))
    return " · ".join(parts) or "everything"
