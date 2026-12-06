"""Offline check of the trade rate limiter with a fake clock.

Replays the searches of 2026-12-05 that ended in a 600 s block (16 searches in 113 s) and checks that the
program's own caps would have spaced them out: never more than SAFE_RULES allow, and nothing sent too early.
Also checks that request times survive a restart (state file).
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from nekoro import net  # noqa: E402

# seconds after the first search, from logs/activity.log (2026-12-05 23:44:54 ...)
DEC_5 = [0, 6, 8, 29, 35, 40, 51, 61, 65, 73, 74, 77, 88, 98, 105, 113]
STATED = "5:10:60,15:60:300,30:300:1800,600:21600:3600"


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


def replay(limiter, clock, wanted):
    """Each search is asked for at its time; waits up to MAX_SILENT_WAIT are slept, longer ones retried later
    (as the panel does). Returns the times the searches were really sent."""
    start, sent = clock.now, []
    queue = list(wanted)
    while queue:
        clock.now = max(clock.now, start + queue[0])
        try:
            limiter.before("search")
        except net.RateLimitError as err:
            assert err.own, "only the program's own spacing is expected here"
            clock.now += err.wait + 3  # the panel searches again by itself after the wait
            limiter.before("search")
        sent.append(clock.now - start)
        limiter.after("search", {"X-Rate-Limit-Ip": STATED})
        queue.pop(0)
    return sent


def check_caps(sent, rules):
    for allowed, period in rules:
        for i, t in enumerate(sent):
            inside = [u for u in sent[: i + 1] if t - u < period]
            assert len(inside) <= allowed, f"{len(inside)} searches within {period} s at {t:.0f} s"


def main():
    clock = Clock()
    net.time.time = clock.time
    net.time.sleep = clock.sleep
    with tempfile.TemporaryDirectory() as tmp:
        limiter = net.RateLimiter()
        limiter.load(os.path.join(tmp, "blocked.txt"), os.path.join(tmp, "sent.json"))
        sent = replay(limiter, clock, DEC_5)
        check_caps(sent, net.SAFE_RULES["search"])
        print("Dec 5 replay, sent at:", " ".join(f"{t:.0f}" for t in sent))
        print(f"  all 16 searched within {sent[-1]:.0f} s (the site blocked at the 16th after 113 s)")

        # a restart right after: the new limiter knows the last requests
        again = net.RateLimiter()
        again.load(os.path.join(tmp, "blocked.txt"), os.path.join(tmp, "sent.json"))
        wait = again.wait_time("search")
        assert wait > 0, "a restart must not reset the count"
        print(f"  after a restart the next search waits {wait:.0f} s")

        # the site's own count (browser on this IP) is used when it is higher
        clock.now += 3600
        other = net.RateLimiter()
        other.after("search", {"X-Rate-Limit-Ip": STATED, "X-Rate-Limit-Ip-State": "1:10:0,4:60:0,10:300:0,10:21600:0"})
        assert other.wait_time("search") > 0, "10 searches in 300 s by the browser: the program must wait"
        print("  the browser's searches on this IP are counted: OK")
    print("OK")


if __name__ == "__main__":
    main()
