"""Offline experiment for an already authorized alert on a trusted publication stream.

One original and at most one successor. Times are integer UTC milliseconds on
a common clock. Publication checks do not prove stock or guarantee a price.
Run with demo or pipe a JSON replay into compare. Does not display notifications.
"""

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta

MAX = 4102444800000
MODES = ("end", "arrival", "advancing", "html", "json")
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
TIME = re.compile(
    r'<time datetime="([0-9T:.\-]+Z)" data-rev="([12])" data-cuts="([0-9,\[\]]+)"></time>'
)


def need(ok):
    if not ok:
        raise ValueError("invalid evidence")


def integer(n, low=1, high=MAX):
    need(type(n) is int and low <= n <= high)
    return n


def pack(value):
    return json.dumps(value, separators=(",", ":"))


def validate(rev, checked, cuts):
    integer(rev, 1, 2)
    integer(checked)
    need(type(cuts) is list and len(cuts) <= 1000 and (rev == 2 or not cuts))
    last = 0
    for row in cuts:
        need(type(row) is list and len(row) == 2)
        last = integer(row[0], last + 1, 2147483647)
        integer(row[1], 0, MAX // 1000)
    return rev, checked, cuts


def encode(kind, rev, checked, cuts):
    validate(rev, checked, cuts)
    if kind == "html":
        stamp = (
            (EPOCH + timedelta(milliseconds=checked))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        return f'<time datetime="{stamp}" data-rev="{rev}" data-cuts="{pack(cuts)}"></time>'
    need(kind == "json")
    return pack([rev, checked, cuts])


def decode(kind, raw):
    need(type(raw) is str and len(raw) <= 65536)
    if kind == "html":
        match = TIME.fullmatch(raw)
        need(match is not None)
        stamp, rev, cuts = match.groups()
        delta = datetime.fromisoformat(stamp) - EPOCH
        fields = [int(rev), delta // timedelta(milliseconds=1), json.loads(cuts)]
    else:
        fields = json.loads(raw)
    need(type(fields) is list and len(fields) == 3)
    need(encode(kind, *fields) == raw)
    return fields


class Display:
    """A local timer must also close the display at until, even when no frame arrives."""

    def __init__(self, mode, item, confirmed_ms, end_ms, ttl_ms):
        need(mode in MODES)
        self.mode = mode
        self.item = integer(item, 1, 2147483647)
        self.now = integer(confirmed_ms)
        self.end = integer(end_ms, self.now + 1)
        self.ttl = integer(ttl_ms, 1, 86400000)
        self.until = self.end if mode == "end" else min(self.end, self.now + self.ttl)
        self.last = 0
        self.rev = 1
        self.cuts = []

    def read(self, now, raw):
        now = integer(now, self.now)
        self.now = now
        if now >= self.until:
            return self.until
        rev, stamp, cuts = decode("html" if self.mode == "html" else "json", raw)
        need(self.last <= stamp <= now and rev >= self.rev)
        if rev == self.rev:
            need(cuts == self.cuts)
        else:
            need(stamp > self.last)
        target = dict(cuts).get(self.item)
        if target is not None:
            self.end = min(self.end, target * 1000)
        if self.mode == "arrival" or (self.mode == "advancing" and stamp > self.last):
            self.until = now + self.ttl
        elif self.mode in ("json", "html"):
            self.until = stamp + self.ttl
        self.last, self.rev, self.cuts = stamp, rev, cuts
        self.until = max(now, min(self.until, self.end))
        return self.until


def compare(item, confirmed_ms, end_ms, ttl_ms, events):
    values = {k: Display(k, item, confirmed_ms, end_ms, ttl_ms) for k in MODES}
    need(type(events) is list and len(events) <= 10000)
    previous = confirmed_ms
    prior, stamp, changes = 1, 0, []
    for entry in events:
        need(type(entry) is list and len(entry) == 4)
        seen, rev, checked, cuts = entry
        previous = integer(seen, previous)
        need(integer(checked) <= seen)
        validate(rev, checked, cuts)
        need(prior <= rev and stamp <= checked)
        need(cuts == changes if prior == rev else stamp < checked)
        prior, stamp, changes = rev, checked, cuts
        for kind, d in values.items():
            d.read(
                seen, encode("html" if kind == "html" else "json", rev, checked, cuts)
            )
    return {k: d.until for k, d in values.items()}


def unique(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs))
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("compare", "demo"))
    args = parser.parse_args()
    try:
        if args.mode == "demo":
            common = [10, 1000, 3000, 450]
            obj = {
                k: compare(
                    *common, [[1100 + i * 250, 1, s, []] for i, s in enumerate(stamps)]
                )
                for k, stamps in {
                    "repeated": [1100] * 5,
                    "queued": [1100, 1200, 1300, 1400, 1500],
                    "current": [1100, 1350, 1600, 1850, 2100],
                }.items()
            }
        else:
            raw = sys.stdin.buffer.read(1048577)
            need(len(raw) <= 1048576)
            doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
            need(type(doc) is dict)
            obj = compare(**doc)
    except (TypeError, ValueError, OverflowError, RecursionError, OSError):
        print(pack({"decision": "close", "error": "invalid_input"}))
        return 2
    print(pack(obj))
    return 0


if __name__ == "__main__":
    sys.exit(main())
