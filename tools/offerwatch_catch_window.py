"""OfferWatch offline check windows. No browser, network access or checkout authority."""

import bisect
import itertools
import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

MAX = 4102444800000
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def need(value):
    if not value:
        raise ValueError("Invalid check window input")


def num(value, lo=1, hi=MAX):
    need(type(value) is int and lo <= value <= hi)
    return value


def fields(item, *names):
    need(type(item) is dict and set(item) == set(names))


def sku(value):
    need(type(value) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value))
    return value


def sequence(value, limit, check, empty=False):
    need(type(value) is list and (0 if empty else 1) <= len(value) <= limit)
    for v in value:
        check(v)
    need(value == sorted(set(value)))


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def read(raw):
    def pairs(items):
        out = dict(items)
        need(len(out) == len(items))
        return out

    def reject(_):
        raise ValueError("Integers required")

    need(type(raw) is bytes and len(raw) <= 131072)
    return json.loads(
        raw.decode("utf8"),
        object_pairs_hook=pairs,
        parse_float=reject,
        parse_constant=reject,
    )


def validate(rows):
    need(type(rows) is list and len(rows) <= 256)
    ids = []
    for row in rows:
        fields(row, "sku", "start_ms", "end_ms")
        ids.append(sku(row["sku"]))
        need(num(row["start_ms"]) < num(row["end_ms"]))
    sequence(ids, 256, sku, True)
    return rows


def policy(p):
    fields(
        p,
        "consent",
        "until_ms",
        "skus",
        "slots_ms",
        "visits",
        "settle_ms",
        "reserve_ms",
        "grace_ms",
    )
    need(p["consent"] is True)
    sequence(p["skus"], 256, sku)
    slots = p["slots_ms"]
    sequence(slots, 192, num)
    num(p["visits"], 1, min(len(slots), 16))
    num(p["settle_ms"], 0, 86400000)
    num(p["reserve_ms"], 3000, 86400000)
    grace = num(p["grace_ms"], 0, 3600000)
    need(all(y - x > grace + p["reserve_ms"] for x, y in itertools.pairwise(slots)))
    need(num(p["until_ms"]) > slots[-1])
    return p


def points(masks, k):
    """Each bit must occur on a single contiguous range of allowed slots."""
    choices = [j for j, m in enumerate(masks) if m]
    if k <= 0 or not choices:
        return ()
    # State is the best schedule of exactly r visits ending at j. An interval
    # active here and at any earlier chosen visit must also cover the last one.
    states = {j: (-masks[j].bit_count(), (j,)) for j in choices}
    best = min((c, 1, path) for c, path in states.values())
    for r in range(2, min(k, len(choices)) + 1):
        nxt = {}
        for j in choices[r - 1 :]:
            boundary = (0, ())
            for previous, (cost, path) in states.items():
                if previous >= j:
                    break
                gain = (masks[j] & ~masks[previous]).bit_count()
                candidate = (cost - gain, path)
                boundary = min(boundary, candidate)
            value, prior = boundary
            nxt[j] = (value, prior + (j,))
            best = min(best, (value, r, nxt[j][1]))
        states = nxt
    return best[2]


def plan(rows, p, *, after_ms=0, visits=None):
    validate(rows)
    policy(p)
    num(after_ms, 0)
    budget = p["visits"] if visits is None else num(visits, 0, p["visits"])
    slots = p["slots_ms"]
    names = p["skus"]
    mapping = {key: i for i, key in enumerate(names)}
    masks = [0] * len(slots)
    for row in rows:
        if row["sku"] not in mapping:
            continue
        first = max(after_ms, row["start_ms"] + p["settle_ms"])
        limit = min(row["end_ms"], p["until_ms"]) - p["reserve_ms"] - p["grace_ms"]
        for t in range(
            bisect.bisect_left(slots, first), bisect.bisect_left(slots, limit)
        ):
            masks[t] |= 1 << mapping[row["sku"]]
    selected = points(masks, budget)
    out = []
    seen = 0
    for i in selected:
        gain = masks[i] & ~seen
        out.append(
            {
                "at_ms": slots[i],
                "skus": [s for n, s in enumerate(names) if gain & (1 << n)],
            }
        )
        seen |= gain
    return {"covered": seen.bit_count(), "schedule": out, "watched": len(names)}


def iso(t):
    return (
        (EPOCH + timedelta(milliseconds=num(t)))
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def stamp(s):
    need(
        re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", s
        )
    )
    return (datetime.fromisoformat(s) - EPOCH) // timedelta(milliseconds=1)


def visible(rows):
    lines = []
    for row in validate(rows):
        a, z = iso(row["start_ms"]), iso(row["end_ms"])
        lines.append(
            f'<article><code>{row["sku"]}</code> <time datetime="{a}">{a}</time> / <time datetime="{z}">{z}</time></article>'
        )
    return (
        "<!doctype html><meta charset=utf-8><title>OfferWatch UTC</title><main>\n"
        + "\n".join(lines)
        + "\n</main>\n"
    )


class VisibleText(HTMLParser):
    """Read only the visible tokens in the closed demonstration format."""

    def __init__(self):
        super().__init__()
        self.active = False
        self.tokens = []

    def handle_starttag(self, tag, attrs):
        if tag == "article":
            self.active = True

    def handle_endtag(self, tag):
        if tag == "article":
            self.active = False

    def handle_data(self, token):
        if self.active:
            self.tokens.extend(token.split())


def from_html(raw):
    need(type(raw) is bytes and len(raw) <= 131072)
    html = raw.decode("utf8")
    p = VisibleText()
    p.feed(html)
    p.close()
    need(len(p.tokens) % 4 == 0)
    rows = []
    for i in range(0, len(p.tokens), 4):
        key, start, divider, end = p.tokens[i : i + 4]
        need(divider == "/")
        rows.append({"sku": key, "start_ms": stamp(start), "end_ms": stamp(end)})
    need(visible(rows) == html)
    return rows
