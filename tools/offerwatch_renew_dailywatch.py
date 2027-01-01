"""Local DailyWatch. Private budgets, fixed shipping and daily public prices. No delivery."""

import json
import re
import sys
from bisect import bisect_left
from datetime import date

MAX = 1_000_000_000
LIMIT = 1048576
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
HEADER = "day,shop,sku,price_minor"
PERIODS = (1, 2, 3, 7, 14)


def require(ok):
    if not ok:
        raise ValueError("hold")


def number(v, low, high):
    require(type(v) is int and low <= v <= high)
    return v


def decimal(v, low, high):
    require(type(v) is str and re.fullmatch(r"0|[1-9][0-9]{0,9}", v))
    return number(int(v), low, high)


def tag(v):
    require(type(v) is str and TAG.fullmatch(v))
    return v


def day(s):
    require(type(s) is str and re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", s))
    return date.fromisoformat(s).toordinal()


def parse(raw):
    require(type(raw) is bytes and len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n")
    lines = text.split("\n")
    require(3 <= len(lines) <= 10001 and lines[0] == HEADER)
    values = {}
    store = None
    skus = []
    for line in lines[1:]:
        d, shop, code, price = line.split(",")
        k = day(d)
        tag(shop)
        tag(code)
        if store is None:
            store = shop
        require(shop == store)
        if code not in skus:
            require(len(skus) < 2)
            skus.append(code)
        record = values.setdefault(k, [None, None])
        pos = skus.index(code)
        require(record[pos] is None)
        record[pos] = decimal(price, 1, MAX)
    require(len(skus) == 2)
    return {
        "shop": store,
        "skus": skus,
        "days": [(k, *values[k]) for k in sorted(values)],
    }


def compare(parsed, cap, fee, period):
    number(cap, 1, MAX * 4)
    number(fee, 0, MAX)
    require(type(period) is int and period in PERIODS)
    result = dict.fromkeys(
        (
            "rows",
            "days",
            "runs",
            "affordable",
            "checks",
            "opportunities",
            "html",
            "history",
            "recovered",
            "missed",
        ),
        0,
    )
    prev = None
    checkpoint = 0
    high = 0
    for ordinal, a, b in parsed["days"]:
        result["rows"] += (a is not None) + (b is not None)
        if a is None or b is None:
            prev = None
            continue
        total = a * 2 + b + fee
        result["days"] += 1
        result["affordable"] += total <= cap
        if prev is None or ordinal != prev[0] + 1:
            result["runs"] += 1
            checkpoint = ordinal
            high = before = total
        else:
            result["opportunities"] += prev[1] > cap >= total
            if ordinal - checkpoint == period:
                result["checks"] += 1
                result["html"] += before > cap >= total
                result["history"] += high > cap >= total
                high = before = total
                checkpoint = ordinal
            else:
                high = max(high, total)
        prev = (ordinal, total)
    result["recovered"] = result["history"] - result["html"]
    result["missed"] = result["opportunities"] - result["history"]
    return result


class Index:
    """Trusted, private pair of ordered SKUs. Entries are (budget net of shipping, ID)."""

    def __init__(self, entries):
        self.rows = sorted(entries)
        self.caps = [v for v, _ in self.rows]

    def lower(self, prior, current):
        # Equal lower endpoint is eligible, equal upper endpoint already was.
        if current >= prior:
            return []
        i = bisect_left(self.caps, current)
        j = bisect_left(self.caps, prior, i)
        return [self.rows[k][1] for k in range(i, j)]


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def invalid(_):
    raise ValueError("hold")


def decode(raw):
    require(type(raw) is bytes and 0 < len(raw) <= 65536)
    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique,
        parse_float=invalid,
        parse_constant=invalid,
    )


def fields(obj, names):
    require(type(obj) is dict and set(obj) == set(names.split()))


def book(config):
    fields(config, "shop skus watches")
    tag(config["shop"])
    codes = config["skus"]
    require(type(codes) is list and len(codes) == 2 and tag(codes[0]) != tag(codes[1]))
    watches = config["watches"]
    require(type(watches) is list and 1 <= len(watches) <= 256)
    out = {}
    for w in watches:
        fields(w, "id cap fee repeat")
        name = tag(w["id"])
        require(name not in out and w["repeat"] is True)
        cap = number(w["cap"], 1, 4 * MAX)
        fee = number(w["fee"], 0, MAX)
        out[name] = (cap - fee, fee)
    return out


class Monitor:
    """Hold one current row in memory. The first confirmed day after a gap is a baseline."""

    def __init__(self, config):
        self.users = book(config)
        self.scope = (config["shop"], tuple(config["skus"]))
        self.revoked = set()
        self.stamp = 0
        self.last = None
        self.index = self.build()

    def build(self):
        return Index(
            (v[0], name) for name, v in self.users.items() if name not in self.revoked
        )

    def step(self, message):
        if type(message) is dict and "cancel" in message:
            fields(message, "cancel")
            name = tag(message["cancel"])
            require(name in self.users)
            self.revoked.add(name)
            self.index = self.build()
            return {"state": "cancelled", "candidates": []}
        fields(message, "day shop skus price_minor")
        k = day(message["day"])
        require(
            type(message["skus"]) is list
            and (message["shop"], tuple(message["skus"])) == self.scope
        )
        prices = message["price_minor"]
        require(type(prices) is list and len(prices) == 2)
        pair = tuple(number(x, 1, MAX) for x in prices)
        if k < self.stamp:
            return {"state": "older", "candidates": []}
        if k == self.stamp:
            if pair != self.last:
                self.last = None
                return {"state": "conflict", "candidates": []}
            return {"state": "duplicate", "candidates": []}
        result = []
        checked = self.stamp + 1 == k and self.last is not None
        if checked:
            total = 2 * pair[0] + pair[1]
            for name in self.index.lower(2 * self.last[0] + self.last[1], total):
                result.append({"id": name, "total": total + self.users[name][1]})
        self.last = pair
        self.stamp = k
        return {"state": "checked" if checked else "baseline", "candidates": result}


def feed(parsed):
    for ordinal, a, b in parsed["days"]:
        if a is not None and b is not None:
            yield {
                "day": date.fromordinal(ordinal).isoformat(),
                "shop": parsed["shop"],
                "skus": parsed["skus"],
                "price_minor": [a, b],
            }


def main(args, reader):
    command, *params = args
    if command == "follow":
        (path,) = params
        with open(path, "rb") as f:
            watcher = Monitor(decode(f.read(65537)))
        while line := reader.readline(65537):
            yield watcher.step(decode(line))
        return
    series = parse(reader.read(LIMIT + 1))
    if command == "feed":
        require(not params)
        yield from feed(series)
        return
    require(command == "compare")
    cap, fee, period = params
    yield compare(
        series, decimal(cap, 1, 4 * MAX), decimal(fee, 0, MAX), decimal(period, 1, 14)
    )


if __name__ == "__main__":
    try:
        for msg in main(sys.argv[1:], sys.stdin.buffer):
            print(json.dumps(msg, separators=(",", ":")), flush=True)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, OSError):
        sys.exit("hold")
