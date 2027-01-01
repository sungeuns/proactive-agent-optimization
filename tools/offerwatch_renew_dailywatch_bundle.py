"""DailyWatch with an explicit public two-unit total for the first SKU."""

import json
import sys

from . import offerwatch_renew_dailywatch as unit

HEADER = unit.HEADER + ",two_minor"
require = unit.require


def parse(raw):
    require(type(raw) is bytes and len(raw) <= unit.LIMIT)
    lines = raw.decode("utf-8-sig").replace("\r\n", "\n").removesuffix("\n").split("\n")
    require(3 <= len(lines) <= 10001 and lines[0] == HEADER)
    trimmed = [unit.HEADER]
    rows = []
    for line in lines[1:]:
        require("\r" not in line)
        d, _shop, code, price, two = line.split(",")
        trimmed.append(line.rsplit(",", 1)[0])
        rows.append((d, code, price, two))
    data = unit.parse("\n".join(trimmed).encode())
    values = {}
    for d, code, price, two in rows:
        if code == data["skus"][0]:
            a = int(price)
            values[unit.day(d)] = unit.decimal(two, a + 1, 2 * a)
        else:
            require(two == "")
    data["two"] = values
    return data


def compare(parsed, cap, fee, period):
    unit.number(cap, 1, 4 * unit.MAX)
    unit.number(fee, 0, unit.MAX)
    require(type(period) is int and period in unit.PERIODS)
    out = dict.fromkeys(
        (
            "rows",
            "days",
            "runs",
            "affordable",
            "checks",
            "opportunities",
            "html",
            "history",
        ),
        0,
    )
    previous = None
    for k, a, b in parsed["days"]:
        out["rows"] += (a is not None) + (b is not None)
        if a is None or b is None:
            previous = None
            continue
        total = parsed["two"][k] + b + fee
        out["days"] += 1
        out["affordable"] += total <= cap
        if previous is None or previous[0] + 1 != k:
            out["runs"] += 1
            checked = k
            prior = peak = total
        else:
            out["opportunities"] += previous[1] > cap >= total
            if k == checked + period:
                out["checks"] += 1
                out["html"] += prior > cap >= total
                out["history"] += peak > cap >= total
                prior = peak = total
                checked = k
            else:
                peak = max(peak, total)
        previous = (k, total)
    out["recovered"] = out["history"] - out["html"]
    out["missed"] = out["opportunities"] - out["history"]
    return out


def feed(parsed):
    for event in unit.feed(parsed):
        yield {**event, "two_minor": parsed["two"][unit.day(event["day"])]}


class Monitor:
    """Process only confirmed daily quotes and keep the user's terms local."""

    def __init__(self, config):
        self.active = unit.book(config)
        self.scope = (config["shop"], config["skus"].copy())
        self.stamp = 0
        self.previous = None

    def step(self, message):
        if type(message) is dict and "cancel" in message:
            unit.fields(message, "cancel")
            name = unit.tag(message["cancel"])
            require(name in self.active)
            self.active[name] = None
            return {"state": "cancelled", "candidates": []}
        unit.fields(message, "day shop skus price_minor two_minor")
        k = unit.day(message["day"])
        require((message["shop"], message["skus"]) == self.scope)
        prices = message["price_minor"]
        require(type(prices) is list and len(prices) == 2)
        a, b = (unit.number(v, 1, unit.MAX) for v in prices)
        two = unit.number(message["two_minor"], a + 1, 2 * a)
        quote = (a, b, two)
        if k < self.stamp:
            return {"state": "older", "candidates": []}
        if k == self.stamp:
            if quote != self.previous:
                self.previous = None
                return {"state": "conflict", "candidates": []}
            return {"state": "duplicate", "candidates": []}
        checked = k == self.stamp + 1 and self.previous is not None
        pending = []
        if checked:
            before = self.previous[1] + self.previous[2]
            now = b + two
            if before > now:
                pending = [
                    {"id": name, "total": now + v[1]}
                    for name, v in self.active.items()
                    if v is not None and now <= v[0] < before
                ]
        self.previous = quote
        self.stamp = k
        return {"state": "checked" if checked else "baseline", "candidates": pending}


def main(args, reader):
    command, *params = args
    if command in ("compare", "feed", "follow"):
        yield from unit.main(args, reader)
    elif command == "watch":
        (path,) = params
        with open(path, "rb") as f:
            watcher = Monitor(unit.decode(f.read(65537)))
        while line := reader.readline(65537):
            yield watcher.step(unit.decode(line))
    else:
        require(command in ("bundle", "publish"))
        data = parse(reader.read(unit.LIMIT + 1))
        if command == "publish":
            require(not params)
            yield from feed(data)
        else:
            cap, fee, period = params
            yield compare(
                data,
                unit.decimal(cap, 1, 4 * unit.MAX),
                unit.decimal(fee, 0, unit.MAX),
                unit.decimal(period, 1, 14),
            )


def run():
    try:
        for msg in main(sys.argv[1:], sys.stdin.buffer):
            print(json.dumps(msg, separators=(",", ":")), flush=True)
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError, OSError):
        sys.exit("hold")


if __name__ == "__main__":
    run()
