"""HTTP helpers and a rate limiter that follows the limits the trade site reports."""
import json
import logging
import threading
import time
import urllib.error
import urllib.request

USER_AGENT = "NekoroPoE2Helper/1.0"
log = logging.getLogger("nekoro")

# Waits longer than this are reported to the user instead of blocking the search.
MAX_SILENT_WAIT = 20
# Share of each short limit (up to 10 min) the program uses; the trade site also blocks below its stated
# limits (2026-11-26: a 600 s block at 6 of 60 s and 13 of 300 s), so the rest is kept free.
SHARE = 0.75
CAREFUL_SHARE = 0.5  # ...after a block, for CAREFUL_S
CAREFUL_S = 600


class RateLimitError(Exception):
    def __init__(self, wait):
        super().__init__(f"Trade site limit reached, try again in {wait} s")
        self.wait = wait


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
        self.seen_rules = {}  # key -> last logged limit headers
        self.on_wait = None  # on_wait(seconds) is called from the waiting thread while a request waits

    def load(self, path):
        """Remembers a trade site block across restarts, so a restart does not send more requests."""
        self.state_file = path
        try:
            with open(path, encoding="utf-8") as f:
                self.blocked_until = float(f.read().strip() or 0)
            self.careful_until = self.blocked_until + CAREFUL_S
        except (OSError, ValueError):
            pass

    def _allowed(self, max_hits, period, now):
        """How many requests of a rule the program lets itself use."""
        if period > 600:  # long windows (hours): the count includes old requests, keep the old small reserve
            return max(1, max_hits - 2)
        share = CAREFUL_SHARE if now < self.careful_until else SHARE
        return max(1, int(max_hits * share))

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
                wait = 0.0
                state = self.state.get(key)
                for i, (max_hits, period) in enumerate(self.rules.get(key, [])):
                    inside = [t for t in sent if now - t < period]
                    used = len(inside)
                    if state and i < len(state[0]) and now - state[1] < period:
                        used = max(used, state[0][i] + sum(1 for t in sent if t > state[1]))
                    # the browser on this IP uses the same limits, and the site blocks early: leave room
                    if used >= self._allowed(max_hits, period, now):
                        wait = max(wait, (inside[0] + period - now) if inside else period)
                if wait <= 0:
                    sent.append(now)
                    return
                if wait > MAX_SILENT_WAIT:
                    raise RateLimitError(int(wait) + 1)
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
                self.state[key] = ([int(p[0]) for p in parts], time.time())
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
            raise RateLimitError(int(err.headers.get("Retry-After") or 60)) from None
        detail = err.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"HTTP {err.code}: {detail}") from None
