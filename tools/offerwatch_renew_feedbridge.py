"""Schedule local rechecks using an approved projection of merchant promotion fields.

No credential, network access, automatic scheduling or delivery. An arrival is a hint,
never authority to display a price. Withdrawal is a seller-side extension.
"""

import re
import sys
from datetime import datetime, timedelta, timezone

from .offerwatch_renew_dailywatch import decode, fields, require, tag
from .offerwatch_renew_offercheck import encode
from .offerwatch_renew_quotepulse import BAD, timestamp

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
TIME = re.compile(
    r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](?:\.[0-9]{1,3})?(?:Z|[+-](?:0[0-9]|1[0-3]):[0-5][0-9]|[+-]14:00)"
)


def ms(v):
    require(isinstance(v, str) and TIME.fullmatch(v) and not v.endswith("-00:00"))
    v = re.sub(
        r"\.([0-9]{1,2})(?=[Z+-])", lambda m: "." + m[1].ljust(3, "0"), v
    ).replace("Z", "+00:00")
    return timestamp((datetime.fromisoformat(v) - EPOCH) // timedelta(milliseconds=1))


def period(v):
    fields(v, "startTime endTime")
    a, b = ms(v["startTime"]), ms(v["endTime"])
    require(a < b)
    return a, b


def parse(row):
    require(isinstance(row, dict))
    removed = "withdraw" in row
    fields(
        row, "promotionId versionNumber " + ("withdraw" if removed else "attributes")
    )
    key = tag(row["promotionId"])
    n = row["versionNumber"]
    require(type(n) is str and re.fullmatch("[1-9][0-9]{0,18}", n) and int(n) < 2**63)
    if removed:
        require(row["withdraw"] is True)
        return key, int(n), None
    attrs = row["attributes"]
    require(isinstance(attrs, dict))
    display = "promotionDisplayTimePeriod" in attrs
    fields(
        attrs,
        "itemIdInclusion promotionEffectiveTimePeriod"
        + (" promotionDisplayTimePeriod" if display else ""),
    )
    items = attrs["itemIdInclusion"]
    require(type(items) is list and len(items) == 1)
    sku = tag(items[0])
    start, end = period(attrs["promotionEffectiveTimePeriod"])
    if display:
        a, b = period(attrs["promotionDisplayTimePeriod"])
        start, end = max(a, start), min(b, end)
    return key, int(n), (sku, start, end)


class Schedule:
    """Replay a single owner's approved event log. Lose the whole plan on ambiguity."""

    def __init__(self, sku):
        self.sku = tag(sku)
        self.rows = {}
        self.now = 0
        self.failed = False

    def apply(self, now, updates):
        try:
            require(not self.failed)
            require(
                timestamp(now) >= self.now
                and type(updates) is list
                and len(updates) <= 256
            )
            old = self.live(self.now)
            changed = set()
            for update in updates:
                key, n, span = parse(update)
                prior = self.rows.get(key)
                if prior and prior[0] > n:
                    continue
                raw = encode(update)
                if prior and prior[0] == n:
                    require(prior[1] == raw)
                    continue
                self.rows[key] = (n, raw, span)
                require(len(self.rows) <= 1024)
                changed.add(key)
            self.now = now
            active = self.live(now)
            due = old != active or bool(changed & active)
            pending = [
                t
                for _, _, span in self.rows.values()
                if span and span[0] == self.sku and span[1] < span[2]
                for t in span[1:]
                if t > now
            ]
            return {
                "recheck": due,
                "next": min(pending, default=None),
                "active": len(active),
            }
        except BAD:
            self.rows.clear()
            self.failed = True
            raise ValueError("hold") from None

    def live(self, t):
        return {
            k
            for k, (_, _, s) in self.rows.items()
            if s and s[0] == self.sku and s[1] <= t < s[2]
        }


def replay(sku, reader):
    schedule = Schedule(sku)
    total = count = 0
    while raw := reader.readline(65537):
        count += 1
        total += len(raw)
        require(total <= 8 * 1024 * 1024 and count <= 50000)
        row = decode(raw)
        fields(row, "now updates")
        yield encode(schedule.apply(row["now"], row["updates"]))
    require(count > 0)


def run():
    try:
        require(len(sys.argv) == 2)
        for line in replay(sys.argv[1], sys.stdin.buffer):
            sys.stdout.buffer.write(line + b"\n")
            sys.stdout.buffer.flush()
    except (*BAD, OSError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
