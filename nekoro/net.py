"""HTTP helpers and a rate limiter that follows the limits the trade site reports."""
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.request

from . import __version__

USER_AGENT = f"NekoroPoE2Helper/{__version__}"
log = logging.getLogger("nekoro")

# Waits longer than this are reported to the user instead of blocking the search.
MAX_SILENT_WAIT = 20
# Share of each short limit (up to 10 min) the program uses of the limits the site states.
SHARE = 0.75
CAREFUL_SHARE = 0.5  # ...after a block, for CAREFUL_S
CAREFUL_S = 600
# The trade site also blocks searches for 600 s far below its stated limits: a 429 without a limit state,
# answered at once (2026-11-26: the 14th search in 300 s, 2026-12-05: the 16th in 113 s, both with 13-15
# searches in the last 300 s). So the program keeps its own, stricter caps: (max requests, seconds).
# They count the site's own numbers too (the browser on this IP), and requests from before a restart.
SAFE_RULES = {"search": [(3, 10), (8, 60), (10, 300)]}
CAREFUL_SAFE_RULES = {"search": [(2, 10), (4, 60), (6, 300)]}  # for CAREFUL_S after a block
KEEP_SENT_S = 900  # request times kept in the state file
# Search pace (Settings > Price check): "safe" adds SAFE_RULES; "fast" uses the stated limits less FAST_RESERVE, like
# other price checkers (which the site did pause for 10 minutes now and then). After a block both use the careful caps.
PACES = ("safe", "fast")
FAST_RESERVE = 1  # left for the browser on the same IP


class RateLimitError(Exception):
    def __init__(self, wait, own=False):
        # own: the program's own spacing of searches (no block from the site)
        super().__init__(f"{'Searches spaced out' if own else 'Trade site limit reached'}, try again in {wait} s")
        self.wait = wait
        self.own = own


class RateLimiter:
    """Keeps requests under the limits from the X-Rate-Limit-* headers.

    The server state also counts requests from other programs on this IP
    (for example the trade site open in a browser), so it is used too.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.rules = {}  # key -> [(max_hits, period_s)]
        self.state = {}  # key -> ([hits per rule], time of response)
        self.sent = {}  # key -> [request times]
        self.blocked_until = 0.0
        self.careful_until = 0.0  # after a block: use only CAREFUL_SHARE of the limits
        self.state_file = None
        self.sent_file = None
        self.seen_rules = {}  # key -> last logged limit headers
        self.on_wait = None  # on_wait(seconds) is called from the waiting thread while a request waits
        self.pace = "safe"  # set from config search_pace

    def load(self, path, sent_path=None):
        """Remembers a trade site block and the last requests across restarts, so a restart does not send more."""
        self.state_file = path
        try:
            with open(path, encoding="utf-8") as f:
                self.blocked_until = float(f.read().strip() or 0)
            self.careful_until = self.blocked_until + CAREFUL_S
        except (OSError, ValueError):
            pass
        self.sent_file = sent_path
        if sent_path:
            try:
                with open(sent_path, encoding="utf-8") as f:
                    saved = json.load(f)
                now = time.time()
                self.sent = {k: [float(t) for t in v if now - float(t) < KEEP_SENT_S] for k, v in saved.items()}
            except (OSError, ValueError, AttributeError, TypeError):
                pass

    def _save_sent(self):
        if not self.sent_file:
            return
        now = time.time()
        keep = {k: [t for t in v if now - t < KEEP_SENT_S] for k, v in self.sent.items()}
        try:
            with open(self.sent_file, "w", encoding="utf-8") as f:
                json.dump(keep, f)
        except OSError:
            pass

    def _caps(self, key, now):
        """(allowed requests, period, own) for every rule: the stated ones (a share of them) and the own ones."""
        careful = now < self.careful_until
        caps = {}
        for max_hits, period in self.rules.get(key, []):
            if period > 600:  # long windows (hours): the count includes old requests, keep the old small reserve
                allowed = max(1, max_hits - 2)
            elif careful:
                allowed = max(1, int(max_hits * CAREFUL_SHARE))
            elif self.pace == "fast":
                allowed = max(1, max_hits - FAST_RESERVE)
            else:
                allowed = max(1, int(max_hits * SHARE))
            caps[period] = (allowed, False)
        own_rules = CAREFUL_SAFE_RULES if careful else ({} if self.pace == "fast" else SAFE_RULES)
        for allowed, period in own_rules.get(key, []):
            if period not in caps or allowed < caps[period][0]:
                caps[period] = (allowed, True)
        return [(allowed, period, own) for period, (allowed, own) in sorted(caps.items())]

    def _times(self, key, period, sent, now):
        """Times of the requests in the last period seconds, oldest first: the program's own, plus the ones the
        site counted that the program did not send (the browser on this IP). Those are put at the time of the
        site's answer (the latest they can be), so each leaves the window by itself, not all at once at the end."""
        inside = [t for t in sent if now - t < period]
        state = self.state.get(key)
        if state and now - state[1] < period and period in state[2]:
            counted = state[0][state[2].index(period)]
            known = sum(1 for t in sent if state[1] - period < t <= state[1])
            if counted > known:
                inside = sorted(inside + [state[1]] * (counted - known))
        return inside

    def wait_time(self, key):
        """Seconds until a request may go out now (0: at once); the block, if any, included."""
        with self.lock:
            now = time.time()
            if now < self.blocked_until:
                return self.blocked_until - now
            return self._wait(key, self.sent.get(key, []), now)[0]

    def _wait(self, key, sent, now):
        wait, own = 0.0, False
        for allowed, period, rule_own in self._caps(key, now):
            inside = self._times(key, period, sent, now)
            if len(inside) >= allowed:
                # the request that must leave the window before one more fits
                this = max(inside[len(inside) - allowed] + period - now, 1.0)
                if this > wait:
                    wait, own = this, rule_own
        return wait, own

    def headroom(self, key):
        """True when at most half of every limit is in use (and no block): background checks (watched market
        searches) go out only then, so the user's own price checks always find room."""
        with self.lock:
            now = time.time()
            if now < self.blocked_until:
                return False
            sent = [t for t in self.sent.get(key, []) if now - t < 21600]
            return all(len(self._times(key, period, sent, now)) < allowed // 2 for allowed, period, _ in
                       self._caps(key, now))

    def note(self, key):
        """A request made outside the program on this IP (the search opened in the browser) uses the limit too."""
        with self.lock:
            self.sent.setdefault(key, []).append(time.time())
            self._save_sent()

    def _block(self, until):
        if until <= self.blocked_until:
            return
        self.blocked_until = until
        self.careful_until = until + CAREFUL_S
        log.warning("Trade site blocked requests for %.0f s", until - time.time())
        if self.state_file:
            try:
                with open(self.state_file, "w", encoding="utf-8") as f:
                    f.write(str(until))
            except OSError:
                pass

    def before(self, key):
        while True:
            with self.lock:
                now = time.time()
                if now < self.blocked_until:
                    raise RateLimitError(int(self.blocked_until - now) + 1)
                sent = [t for t in self.sent.get(key, []) if now - t < 21600]
                self.sent[key] = sent
                # the browser on this IP uses the same limits, and the site blocks early: leave room
                wait, own = self._wait(key, sent, now)
                if wait <= 0:
                    sent.append(now)
                    self._save_sent()
                    return
                if wait > MAX_SILENT_WAIT:
                    raise RateLimitError(math.ceil(wait), own)
            log.info("Waiting %.1f s for the %s limit", wait, key)
            if self.on_wait:
                self.on_wait(wait)
            time.sleep(min(wait, 1.0))

    def after(self, key, headers, status=200):
        if headers is None:
            return
        with self.lock:
            rules = headers.get("X-Rate-Limit-Ip")
            state = headers.get("X-Rate-Limit-Ip-State")
            described = (headers.get("X-Rate-Limit-Policy"), headers.get("X-Rate-Limit-Rules"), rules)
            if any(described) and self.seen_rules.get(key) != described:
                self.seen_rules[key] = described
                log.info("Trade limits for %s: policy %s, rules %s, ip %s", key, *described)
            if status == 429:
                log.warning("429 headers: %s", dict(headers.items()))
            if rules:
                self.rules[key] = [
                    (int(p[0]), int(p[1])) for p in (r.split(":") for r in rules.split(","))
                ]
            if state:
                parts = [s.split(":") for s in state.split(",")]
                self.state[key] = ([int(p[0]) for p in parts], time.time(), [int(p[1]) for p in parts])
                restricted = max(int(p[2]) for p in parts)
                if restricted > 0:
                    self._block(time.time() + restricted)
            if status == 429:
                self._block(time.time() + int(headers.get("Retry-After") or 60))


LIMITER = RateLimiter()


def request_json(url, data=None, limiter_key=None, timeout=15):
    trade_site = "pathofexile.com" in url  # a block covers every request there, also stats and leagues
    if limiter_key:
        LIMITER.before(limiter_key)
    elif trade_site and time.time() < LIMITER.blocked_until:
        raise RateLimitError(int(LIMITER.blocked_until - time.time()) + 1)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    started = time.time()
    short = url.split("?")[0][-70:]
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if limiter_key:
                LIMITER.after(limiter_key, resp.headers)
            log.info("%s %s -> %s in %.1f s, limit state %s", req.method, short, resp.status,
                     time.time() - started, resp.headers.get("X-Rate-Limit-Ip-State"))
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        log.warning("%s %s -> HTTP %s, limit state %s, retry after %s", req.method, short, err.code,
                    err.headers.get("X-Rate-Limit-Ip-State"), err.headers.get("Retry-After"))
        if limiter_key or trade_site:
            LIMITER.after(limiter_key or "data", err.headers, err.code)
        if err.code == 429:
            try:
                log.warning("429 body: %s", err.read().decode("utf-8", "replace")[:300])
            except OSError:
                pass
            raise RateLimitError(int(err.headers.get("Retry-After") or 60)) from None
        detail = err.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {err.code}: {detail}") from None
