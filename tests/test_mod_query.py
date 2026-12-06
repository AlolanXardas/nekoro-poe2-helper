"""Offline check of saved searches of the first 1.1.0 test builds (all / at least N / weighted), which
market.preset_query converts into trade queries."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nekoro.trade import build_mod_query  # noqa: E402

STATS = [{"id": "explicit.stat_3299347043", "min": 60, "weight": 1},
         {"id": "explicit.stat_3372524247", "min": None, "weight": 1.5}]


def main():
    q = build_mod_query({"category": "accessory.ring", "rarity": "nonunique", "mode": "and", "stats": STATS})
    group = q["query"]["stats"][0]
    assert group == {"type": "and", "filters": [{"id": STATS[0]["id"], "value": {"min": 60}},
                                                {"id": STATS[1]["id"], "value": {}}]}, group
    assert q["sort"] == {"price": "asc"} and q["query"]["status"] == {"option": "securable"}
    assert q["query"]["filters"]["type_filters"]["filters"]["category"] == {"option": "accessory.ring"}

    q = build_mod_query({"mode": "count", "count": 5, "stats": STATS})
    assert q["query"]["stats"][0]["value"] == {"min": 2}, "count is limited to the number of mods"
    assert "filters" not in q["query"], "no category or rarity: no type filters"

    q = build_mod_query({"mode": "weight", "weight_min": 100, "stats": STATS})
    group = q["query"]["stats"][0]
    assert group["type"] == "weight" and group["value"] == {"min": 100}
    assert group["filters"][1]["value"] == {"weight": 1.5}
    assert q["sort"] == {"statgroup.0": "desc"}

    print("OK")


if __name__ == "__main__":
    main()
