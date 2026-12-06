"""Offline checks of the market search logic (nekoro/market.py): links both ways, the trade site's [] for empty
values, presets of the first test builds, weighted sums. Run: python -I tests/test_market.py"""
import base64
import gzip
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nekoro import market  # noqa: E402

LIFE, RES = "pseudo.pseudo_total_life", "pseudo.pseudo_total_elemental_resistance"


def test_link_round_trip():
    q = market.blank_query()
    q["type"] = "Sapphire Ring"
    q["stats"][0]["filters"] = [{"id": LIFE, "value": {"min": 80}}, {"id": RES, "value": {"min": 60}, "disabled": True}]
    q["filters"] = {"trade_filters": {"filters": {"price": {"max": 5, "option": "divine"}}}}
    url = market.link("Conquerors of Wraeclast", q)
    assert "/Conquerors%20of%20Wraeclast/" in url and "?" not in url and "=" not in url.rsplit("/", 1)[1]
    league, back = market.read_link(url)
    assert league == "Conquerors of Wraeclast", league
    assert market.clean(back) == market.clean(q), (back, q)


def test_site_style_id():
    """What the trade site itself makes: empty parts as [], no status padding changes."""
    site = {"status": {"option": "securable"}, "stats": [{"type": "and", "filters": [], "value": []}],
            "filters": {"type_filters": {"filters": {"category": {"option": "accessory.ring"}}, "disabled": False},
                        "misc_filters": {"filters": []}}}
    sid = base64.urlsafe_b64encode(gzip.compress(json.dumps(site).encode())).decode().rstrip("=")
    league, q = market.read_link(f"https://www.pathofexile.com/trade2/search/poe2/Standard/{sid}")
    assert league == "Standard"
    assert q["stats"] == [{"type": "and", "filters": [], "value": {}}], q["stats"]
    assert q["filters"] == {"type_filters": {"filters": {"category": {"option": "accessory.ring"}}}}, q["filters"]


def test_q_link_and_errors():
    body = {"query": {"status": {"option": "any"}, "name": "The Raven's Flock", "type": "Plate Belt"},
            "sort": {"price": "asc"}}
    url = ("https://www.pathofexile.com/trade2/search/poe2/Standard?q="
           + urllib.parse.quote(json.dumps(body)))
    league, q = market.read_link(url)
    assert q["name"] == "The Raven's Flock" and q["status"]["option"] == "any"
    for bad in ("", "https://www.pathofexile.com/trade2/search/poe2/Standard/Ab3dEfGh", "hello"):
        try:
            market.read_link(bad)
        except market.LinkError as err:
            assert str(err)
        else:
            raise AssertionError(f"{bad!r} was read")


def test_old_preset():
    old = {"name": "res ring", "category": "accessory.ring", "rarity": "nonunique", "mode": "count", "count": 2,
           "stats": [{"id": RES, "min": 30}, {"id": LIFE, "min": 50}, {"id": "x", "min": None}]}
    q = market.preset_query(old)
    assert q["stats"][0]["type"] == "count" and q["stats"][0]["value"] == {"min": 2}
    assert q["filters"]["type_filters"]["filters"]["category"] == {"option": "accessory.ring"}


def test_weighted_and_request():
    q = market.blank_query()
    q["stats"].append({"type": "weight", "filters": [{"id": LIFE, "value": {"weight": 1}}], "value": {"min": 100}})
    assert market.needs_login(q)
    assert market.request(q)["sort"] == {"statgroup.0": "desc"}, "the empty first group is left out"
    q["stats"][1]["disabled"] = True
    assert not market.needs_login(q)
    assert market.request(q)["sort"] == {"price": "asc"}


def test_empty_and_describe():
    q = market.blank_query()
    assert market.is_empty(q)
    q["stats"][0]["filters"].append({"id": LIFE, "value": {"min": 70}})
    q["filters"] = {"type_filters": {"filters": {"category": {"option": "accessory.ring"}}}}
    assert not market.is_empty(q)
    text = market.describe(q, {"accessory.ring": "Ring"})
    assert text == "Ring · 1 stat (And)", text


for name, fn in list(globals().items()):
    if name.startswith("test_"):
        fn()
        print("ok", name)
