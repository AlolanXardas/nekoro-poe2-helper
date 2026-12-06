"""Offline checks of watched market searches (nekoro/watch.py) and the limiter's room for them.
Run: python -I tests/test_watch.py"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nekoro.net import RateLimiter  # noqa: E402
from nekoro.watch import Watcher  # noqa: E402


def test_first_check_and_new():
    path = os.path.join(tempfile.mkdtemp(), "watch_seen.json")
    w = Watcher(path)
    assert w.update("ring", "q1", ["a", "b", "c"], now=100) == [], "the first check only notes"
    assert w.update("ring", "q1", ["a", "d", "b", "c"], now=200) == ["d"]
    assert w.update("ring", "q1", ["b", "c"], now=300) == [], "listings that left are not new"
    assert w.update("ring", "q1", ["a", "c"], now=400) == [], "seen before, back in the first page: not new"
    assert w.update("ring", "q2", ["x", "a"], now=500) == [], "a changed search starts over"
    again = Watcher(path)  # after a restart
    assert again.update("ring", "q2", ["x", "y"], now=600) == ["y"]


def test_due():
    w = Watcher(os.path.join(tempfile.mkdtemp(), "watch_seen.json"))
    assert w.due(["a", "b"], 1000, 600) == "a", "never checked comes first"
    w.checked("a", now=1000)
    assert w.due(["a", "b"], 1001, 600) == "b"
    w.checked("b", now=1100)
    assert w.due(["a", "b"], 1500, 600) is None, "both checked less than 10 min ago"
    assert w.due(["a", "b"], 1650, 600) == "a"
    assert w.due(["a", "b"], 1750, 600) == "a", "the one checked longest ago"


def test_headroom():
    lim = RateLimiter()
    now = time.time()
    assert lim.headroom("search")
    lim.sent["search"] = [now - 100, now - 200, now - 250]
    assert lim.headroom("search"), "3 of 10 in 300 s, nothing in the last minute"
    lim.sent["search"].append(now - 30)
    assert lim.headroom("search"), "1 in the last minute (cap 6), 4 in 300 s (cap 10)"
    lim.sent["search"].append(now - 31)
    assert not lim.headroom("search"), "5 of 10 in 300 s: the rest is for the user's own checks"
    lim.sent["search"] = [now - 5]
    assert not lim.headroom("search"), "a search in the last 10 s"
    lim.sent["search"] = []
    lim.blocked_until = now + 60
    assert not lim.headroom("search"), "blocked"


for name, fn in list(globals().items()):
    if name.startswith("test_"):
        fn()
        print("ok", name)
