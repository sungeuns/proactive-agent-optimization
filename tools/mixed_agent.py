"""Offline when-1 reader. The host supplies authenticated bytes, consent and time."""

import hashlib
import json
import re
import sys
from array import array
from bisect import bisect_left
from itertools import accumulate, combinations, pairwise

LIMIT = 512 * 1024
MONTH = 30 * 86400
MARKETS = {"KR": "KRW", "JP": "JPY", "US": "USD", "MY": "MYR", "DE": "EUR"}
CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,49}")


def _check(ok):
    if not ok:
        raise ValueError("Invalid when-1 notice, grant, clock or checkpoint")


def _tick(value):
    return type(value) is int and 0 <= value < 2**53


def _code(item):
    return type(item) is str and CODE.fullmatch(item) is not None


def _encode(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False)


def _distinct(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs))
    return obj


def _reject(_):
    raise ValueError("Expected integer JSON numbers")


def _decode(text):
    try:
        return json.loads(
            text,
            object_pairs_hook=_distinct,
            parse_constant=_reject,
            parse_float=_reject,
        )
    except (RecursionError, ValueError):
        raise ValueError("Invalid local JSON") from None


def _read(text, settings):
    _check(type(settings) is dict and settings.get("approved") is True)
    _check(type(text) is str and 0 < len(text) <= LIMIT and text.isascii())
    scope = settings.get("scope")
    fields = ("store", "country", "currency", "edition")
    _check(type(scope) is dict and set(scope) == set(fields))
    _check(_code(scope["store"]) and _code(scope["edition"]))
    country = scope["country"]
    _check(
        type(country) is str
        and country in MARKETS
        and scope["currency"] == MARKETS[country]
    )
    created = settings.get("created")
    _check(_tick(created) and 946684800 <= created < 4102444800)
    data = _decode(text)
    _check(type(data) is dict)
    rows = data.get("windows")
    _check(type(rows) is list and 0 < len(rows) <= 2000)
    seen = set()
    for row in rows:
        _check(type(row) is list and len(row) == 3)
        item, start, end = row
        _check(_code(item) and item.lower() not in seen)
        seen.add(item.lower())
        _check(_tick(start) and _tick(end) and created < start <= created + MONTH)
        _check(start < end <= created + 2 * MONTH)
    # Rebuild the precise byte order used by When.publish, even for nonmatches.
    expected = {
        "v": "when-1",
        "scope": {key: scope[key] for key in fields},
        "created": created,
        "windows": rows,
    }
    _check(_encode(expected) == text)

    items = settings.get("items")
    _check(type(items) is list and 0 < len(items) <= 2000 and all(map(_code, items)))
    _check(len({sku.lower() for sku in items}) == len(items))
    start = settings.get("registeredAt")
    end = settings.get("until")
    _check(_tick(start) and _tick(end) and start < end <= created + 2 * MONTH)
    slots = settings.get("slots")
    reserve = settings.get("reserve")
    budget = settings.get("budget")
    _check(type(slots) is list and 0 < len(slots) <= 1024)
    _check(
        _tick(reserve)
        and reserve > 0
        and _tick(budget)
        and budget <= min(32, len(slots))
    )
    _check(type(settings.get("preferStarts", False)) is bool)
    previous = max(start, created) - 1
    for t in slots:
        _check(_tick(t) and previous < t < end - reserve)
        previous = t
    own = set(items)
    return [row for row in rows if row[0] in own]


def _choose(slots, spans, openings, budget):
    """Exact interval coverage with Monge divide-and-conquer row maxima."""
    size = len(slots)
    # At candidate i, prefix[i][j] counts active intervals already covering j.
    # Each interval is first counted at the first selected position inside it.
    starts = [0] * (size + 1)
    expired = [[] for _ in range(size + 2)]
    for _, left, right in spans:
        starts[left] += 1
        expired[right + 1].append(left)
    prefix = [None]
    for i in range(1, size + 1):
        for left in expired[i]:
            starts[left] -= 1
        prefix.append(array("H", accumulate(starts[: i + 1])))

    # One opening outranks all possible gap savings. One more covered SKU
    # outranks every possible opening and gap tie-break combined.
    opening_weight = (size + 1) ** 2 + 1
    weight = (len(spans) + 1) * opening_weight
    prior = [0]
    paths = []

    def fill(left, right, lo, hi):
        if left > right:
            return
        i = (left + right) // 2
        already = prefix[i]
        best = None
        for j in range(lo, min(hi + 1, i)):
            rank = prior[j] - already[j] * weight - (i - j) ** 2
            if best is None or rank > best:
                best, parent[i] = rank, j
        scores[i] = best + already[i] * weight + openings[i] * opening_weight
        # For previous positions a < b < i, the advantage of a over b is
        # nonincreasing as i advances. Intervals beginning in (a,b] expire,
        # and the extra squared distance of a grows. First maximizers therefore
        # move only right, including under ties.
        fill(left, i - 1, lo, parent[i])
        fill(i + 1, right, parent[i], hi)

    for depth in range(1, budget + 1):
        scores = [0] * (size + 1)
        parent = [0] * (size + 1)
        fill(depth, size, depth - 1, len(prior) - 1)
        paths.append(parent)
        prior = scores
    at = max(range(budget, len(prior)), key=lambda j: prior[j] - (size + 1 - j) ** 2)
    positions = []
    for parent in reversed(paths):
        positions.append(at)
        at = parent[at]
    positions.reverse()
    return positions


def _plan(settings, windows):
    slots = settings["slots"]
    reserve = settings["reserve"]
    spans = []
    openings = [0] * (len(slots) + 1)
    for sku, start, end in windows:
        first = bisect_left(slots, start) + 1
        last = bisect_left(slots, end - reserve)
        if first <= last:
            spans.append((sku, first, last))
            if settings.get("preferStarts", False) and slots[first - 1] == start:
                openings[first] += 1
    positions = _choose(slots, spans, openings, settings["budget"])
    path = [0, *positions, len(slots) + 1]
    return {
        "times": [slots[i - 1] for i in positions],
        "covered": [sku for sku, a, b in spans if any(a <= t <= b for t in positions)],
        "gap": sum((path[i] - path[i - 1]) ** 2 for i in range(1, len(path))),
        "reachable": len(spans),
        "withoutNotice": len(settings["items"]) - len(windows),
    }


def review(text, settings):
    """Return the local plan. A covered SKU has only a forecast, never a quote."""
    return _plan(settings, _read(text, settings))


def _compare(rows, settings):
    slots = settings["slots"]
    budget = settings["budget"]
    _check(len(slots) == 14 and budget in (1, 2))
    _check(all(b - a == 86400 for a, b in pairwise(slots)))

    # Each day stores a bit per local SKU. Day zero is deliberately empty:
    # the late scenario shifts only the already clipped candidate intervals.
    active = [0] * 15
    openings = [0] * 15
    for bit, (_, start, end) in enumerate(rows):
        left = bisect_left(slots, start) + 1
        right = bisect_left(slots, end - settings["reserve"])
        if left <= right:
            openings[left] += 1
            for day in range(left, right + 1):
                active[day] |= 1 << bit

    winners = {}
    plans = {}
    for days in combinations(range(1, 15), budget):
        on_time = late = first = late_first = 0
        for day in days:
            on_time |= active[day]
            late |= active[day - 1]
            first += openings[day]
            late_first += openings[day - 1]
        hits = on_time.bit_count()
        delayed = late.bit_count()
        gap = sum((b - a) ** 2 for a, b in pairwise((0, *days, 15)))
        ranks = {
            "spread": (hits, first),
            "hold": (hits, delayed, first + late_first),
            "buffer": (hits + delayed, first + late_first),
        }
        for method, score in ranks.items():
            rank = (*score, -gap, -days[-1], -days[0])
            if method not in winners or rank > winners[method]:
                winners[method] = rank
                plans[method] = {
                    "times": [slots[d - 1] for d in days],
                    "onTime": hits,
                    "late": delayed,
                    "starts": first,
                    "lateStarts": late_first,
                }
    return plans


def compare(text, settings):
    """Compare fixed 14-day schedules under on-time and one-day-late sales."""
    return _compare(_read(text, settings), settings)


class _Timer:
    def __init__(self, text, settings, saved):
        rows = _read(text, settings)
        slack = settings.get("slack")
        owner = settings.get("localId")
        strategy = settings.get("strategy")
        _check(type(owner) is str and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", owner))
        _check(strategy in ("announced", "spread", "hold", "buffer"))
        _check(_tick(slack) and slack < settings["reserve"])
        slots = settings["slots"]
        _check(all(t > slots[i] + slack for i, t in enumerate(slots[1:])))
        if strategy in ("hold", "buffer"):
            selected = _compare(rows, settings)[strategy]
        else:
            selected = _plan(settings, rows if strategy == "announced" else [])
        self._times = tuple(selected["times"])
        self._slack = slack
        self._deadline = settings["until"] - settings["reserve"]
        self._now = max(settings["registeredAt"], settings["created"])
        self._cursor = 0
        self._closed = False
        # Preserve the host's scope key order here, as in when_agent.cjs.
        config = [
            "when-1",
            owner,
            text,
            settings["scope"],
            settings["created"],
            settings["items"],
            settings["registeredAt"],
            settings["until"],
            settings["budget"],
            settings["reserve"],
            slots,
            slack,
            strategy,
            settings.get("preferStarts", False),
            self._times,
        ]
        self._base = hashlib.sha256(_encode(config).encode("ascii"))
        if saved is not None:
            _check(type(saved) is dict and set(saved) == {"state", "binding"})
            state = saved["state"]
            _check(type(state) is list and len(state) == 3)
            cursor, clock, closed = state
            _check(_tick(cursor) and cursor <= len(self._times))
            _check(_tick(clock) and clock >= self._now and type(closed) is bool)
            _check(cursor == 0 or self._times[cursor - 1] <= clock)
            _check(saved["binding"] == self._bind(state))
            self._cursor, self._now, self._closed = state

    @property
    def times(self):
        return self._times

    def _bind(self, state):
        digest = self._base.copy()
        digest.update(_encode(state).encode("ascii"))
        return digest.hexdigest()

    def checkpoint(self):
        state = [self._cursor, self._now, self._closed]
        return {"state": state, "binding": self._bind(state)}

    def stop(self):
        self._closed = True

    def advance(self, at):
        """Debit before returning a read. Host persists the checkpoint before use."""
        _check(_tick(at) and at >= self._now)
        self._now = at
        if not self._closed and at < self._deadline:
            while self._cursor < len(self._times):
                due = self._times[self._cursor]
                if at < due:
                    return {"state": "wait", "due": due}
                self._cursor += 1
                if at <= due + self._slack:
                    following = self._times[self._cursor :]
                    return {
                        "state": "read",
                        "due": due,
                        "next": following[0] if following else None,
                    }
        self.stop()
        return {"state": "closed"}


def timer(text, settings, saved=None):
    """Resume only from the latest exclusively held checkpoint for this grant."""
    return _Timer(text, settings, saved)


def _demo():
    scope = {"store": "demo", "country": "KR", "currency": "KRW", "edition": "one"}
    now = 1800000000
    periods = [(1, 3), (2, 6), (4, 9), (4, 10), (8, 11)]
    rows = [[f"A{i}", now + a * 60, now + b * 60] for i, (a, b) in enumerate(periods)]
    text = _encode({"v": "when-1", "scope": scope, "created": now, "windows": rows})
    grant = {
        "scope": scope,
        "created": now,
        "approved": True,
        "items": [row[0] for row in rows],
        "registeredAt": now - 60,
        "until": now + 660,
        "budget": 2,
        "reserve": 15,
        "slack": 2,
        "slots": [now + 60 * i for i in range(1, 11)],
        "localId": "demo",
        "strategy": "announced",
    }
    watch = timer(text, grant)
    first = watch.advance(now + 120)
    other = timer(text, grant, watch.checkpoint())
    return {
        "times": watch.times,
        "first": first,
        "resumed": other.advance(now + 120),
        "second": other.advance(now + 480),
        "covered": len(review(text, grant)["covered"]),
    }


def main():
    if sys.argv[1:] == ["demo"]:
        return _demo()
    _check(sys.argv[1:] == ["review"])
    raw = sys.stdin.buffer.read(3 * LIMIT + 1)
    _check(len(raw) <= 3 * LIMIT)
    obj = _decode(raw.decode("utf-8"))
    _check(type(obj) is dict and set(obj) == {"text", "settings"})
    return review(obj["text"], obj["settings"])


if __name__ == "__main__":
    try:
        print(_encode(main()))
    except (ValueError, OSError):
        print(
            "Check the local input. Use python3 tools/mixed_agent.py demo or python3 tools/mixed_agent.py review < input.json",
            file=sys.stderr,
        )
        sys.exit(1)
