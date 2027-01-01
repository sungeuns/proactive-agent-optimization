"""Replay only. Never orders, reserves, broadcasts or displays an offer."""

import json
import re
import sys
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_topics as core

need = core.need
CSV_LIMIT = 8 * 1024 * 1024
PUBLIC_LIMIT = 24 * 1024 * 1024
MAX = 999999999999
ITEM = re.compile(r"[A-Z][A-Z0-9_]{0,31}")
DIGIT = re.compile(r"0|[1-9][0-9]{0,11}")
CAT = "item,low_krw,high_krw"
CHANGES = "item,rev,at_ms,total_krw,in_stock"
WATCH = "item,limit_krw,revoke_ms"
OFF = {"sent": False, "scheduled": False, "may_display": False}
TAGS = [
    "BOOK",
    "PEN",
    "MUG",
    "BAG",
    "RUG",
    "TEA",
    "INK",
    "HAT",
    "LAMP",
    "CUP",
    "CASE",
    "BOWL",
]


def number(v, low=1, high=MAX):
    need(type(v) is int and low <= v <= high)
    return v


def decimal(s, low=1, high=MAX):
    need(DIGIT.fullmatch(s) is not None)
    return number(int(s), low, high)


def table(raw, header, count):
    need(type(raw) is bytes and len(raw) <= CSV_LIMIT)
    body = raw.decode("utf-8-sig").replace("\r\n", "\n")
    need(body.isascii() and "\r" not in body)
    lines = body.removesuffix("\n").split("\n")
    need(2 <= len(lines) <= count + 1 and lines[0] == header)
    for line in lines[1:]:
        need(0 < len(line) <= 96)
        fields = line.split(",")
        need(
            len(fields) == header.count(",") + 1
            and ITEM.fullmatch(fields[0]) is not None
        )
        yield fields


def catalog(raw):
    entries = {}
    for item, low, high in table(raw, CAT, 100):
        lo = decimal(low)
        need(item not in entries)
        entries[item] = (lo, decimal(high, lo))
    return entries


def parse_edits(raw, items):
    pos = {k: i for i, k in enumerate(items)}
    last = {}
    result = []
    for item, revision, stamp, price, stock in table(raw, CHANGES, 150000):
        need(item in pos and stock == "1")
        ver = decimal(revision)
        t = decimal(stamp, 0, core.WEEK)
        value = decimal(price)
        if item in last:
            prior, when, before = last[item]
            need(prior + 1 == ver and when < t and value != before)
            result.append((t, pos[item], before, value))
        else:
            need(t == 0 and ver == 1)
        last[item] = (ver, t, value)
    need(len(last) == len(items))
    return sorted(result)


def private(watch_raw, items):
    ((item, cap, withdraw),) = table(watch_raw, WATCH, 1)
    need(item in items)
    cap = decimal(cap)
    low, high = items[item]
    need(low <= cap <= high)
    return item, cap, decimal(withdraw, 0, core.WEEK) if withdraw else core.WEEK


def index(items, width):
    return dict(zip(items, core.groups(len(items), width), strict=True))


def dump(value):
    body = (
        json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
        + "\n"
    ).encode("ascii")
    need(len(body) <= PUBLIC_LIMIT)
    return body


def publish(items, edits, width):
    names = list(items)
    mapping = index(items, width)
    rows = []
    for at, offers in core.publications(edits, list(items.values())):
        rows.append(
            [
                at,
                [
                    [names[i], amount, firm, ranges]
                    for i, amount, firm, ranges, _ in offers
                ],
            ]
        )
    return {
        "format": "OfferWatch-Topics-preview-1",
        "width": width,
        "scope": None,
        "bounds": [[k, *items[k]] for k in mapping],
        "packets": rows,
        **OFF,
    }


def unique(pairs):
    data = dict(pairs)
    need(len(data) == len(pairs))
    return data


def load(raw, items):
    """Verify shape, scope, order and timing, not seller truth or completeness."""
    need(len(raw) <= PUBLIC_LIMIT)
    doc = json.loads(raw.decode("ascii"), object_pairs_hook=unique)
    need(
        type(doc) is dict
        and set(doc) == {"format", "width", "scope", "bounds", "packets", *OFF}
    )
    need(
        doc["format"] == "OfferWatch-Topics-preview-1"
        and all(doc[k] is False for k in OFF)
    )
    width = number(doc["width"])
    mapping = index(items, width)
    scope = doc["scope"]
    if scope is not None:
        number(scope, 0, max(mapping.values()))
    need(dump(doc["bounds"]) == dump([[k, *v] for k, v in items.items()]))
    names = list(items)
    need(type(doc["packets"]) is list and len(doc["packets"]) <= 225)
    prev = -1
    for row in doc["packets"]:
        need(type(row) is list and len(row) == 2)
        at, block = row
        number(at, core.LAG + 1, core.WEEK)
        need(at > prev and (prev < 0 or at == core.WEEK or at > prev + core.WAIT))
        need(
            at >= core.WAIT + core.LAG + 1
            and type(block) is list
            and 1 <= len(block) <= len(items)
        )
        last = -1
        first = max(at - core.WAIT, prev + 1)
        for offer in block:
            need(type(offer) is list and len(offer) == 4)
            item, price, firm, segments = offer
            need(type(item) is str and item in items and names.index(item) > last)
            last = names.index(item)
            need(scope is None or scope == mapping[item])
            number(price)
            number(firm, min(core.WEEK, at + 1), min(core.WEEK, at + core.LAG))
            low, high = items[item]
            need(type(segments) is list)
            lower = max(price, low)
            latest = at + 1
            for part in segments:
                need(type(part) is list and len(part) == 3)
                left, right, entry = part
                number(left, lower, lower)
                number(right, lower, high)
                number(entry, first, latest - 1)
                lower = right + 1
                latest = entry
        prev = at
    return doc


def subscribe(items, width, watch):
    item, _, _ = private(watch, items)
    return index(items, width)[item]


def route(doc, items, scope):
    need(doc["scope"] is None)
    mapping = index(items, doc["width"])
    number(scope, 0, max(mapping.values()))
    packets = []
    for at, block in doc["packets"]:
        selected = [offer for offer in block if mapping[offer[0]] == scope]
        if selected:
            packets.append([at, selected])
    return doc | {"scope": scope, "packets": packets}


def check(doc, items, watch, delay):
    number(delay, 0, core.WEEK)
    item, cap, stop = private(watch, items)
    mapping = index(items, doc["width"])
    need(doc["scope"] == mapping[item])
    out = {
        "status": "simulation",
        "packets": len(doc["packets"]),
        "group_size": sum(g == mapping[item] for g in mapping.values()),
        "other_only": 0,
        "no_entry": 0,
        "withdrawn": 0,
        "needs_fresh": 0,
        "ready": 0,
        **OFF,
    }
    for at, block in doc["packets"]:
        offer = next((v for v in block if v[0] == item), None)
        if not offer:
            out["other_only"] += 1
            continue
        entry = core.match(offer[3], cap)
        if entry is None:
            out["no_entry"] += 1
        elif stop < core.WEEK and at + delay + core.REMAIN >= stop:
            out["withdrawn"] += 1
        elif (
            at + delay + core.REMAIN >= offer[2]
            or at + delay + 500 > entry - core.LAG + 3 * core.HOUR
        ):
            out["needs_fresh"] += 1
        else:
            out["ready"] += 1
    return out


def costs(items, edits):
    bounds = list(items.values())
    packets = list(core.publications(edits, bounds))
    public = [(stamp, i) for stamp, i, b, a in edits if core.crossing(b, a, bounds[i])]
    n = len(items)
    rows = {}
    for width in core.MINIMUMS:
        group = core.groups(n, width)
        sizes = {k: group.count(k) for k in set(group)}
        deliveries = sum(
            sum(sizes[k] for k in {group[r[0]] for r in offers})
            for _, offers in packets
        )
        # The first 168 queries end at :30; the remaining interval is included in the close.
        buckets = {
            ((stamp + core.HOUR // 2 - 1) // core.HOUR, group[i]) for stamp, i in public
        }
        filtered = sum(sizes[k] for slot, k in buckets if slot < 168)
        rows[str(width)] = {
            "smallest": min(sizes.values()),
            "largest": max(sizes.values()),
            "deliveries": deliveries,
            "filtered": filtered,
            "full": 1 + n + len(packets) + deliveries,
            "selective": 169 + n + filtered,
        }
    return {
        "items": n,
        "publications": len(packets),
        "hourly": 169 * (n + 1),
        "three": 57 * (n + 1),
        "widths": rows,
        **OFF,
    }


def example():
    bounds = (CAT + "\n" + "".join(f"{k},97000,101000\n" for k in TAGS)).encode()
    samples = [(k, 1, 0, 99000 if not i else 102000, 1) for i, k in enumerate(TAGS)]
    for item, points in {
        "BOOK": [
            (1000, 102000),
            (2000, 99000),
            (3000, 100001),
            (4000, 99000),
            (4000000, 102000),
            (4001000, 99000),
            (4002000, 103000),
        ],
        "MUG": [(5500000, 98000), (7300000, 102000), (8500000, 99500)],
        "LAMP": [(9000000, 97000)],
    }.items():
        samples.extend((item, j, t, v, 1) for j, (t, v) in enumerate(points, 2))
    edits = (
        CHANGES + "\n" + "".join(",".join(map(str, row)) + "\n" for row in samples)
    ).encode()
    return {
        "catalog.csv": bounds,
        "requests.csv": edits,
        "private.csv": (WATCH + "\nBOOK,100000,\n").encode(),
        "lower.csv": (WATCH + "\nBOOK,98000,\n").encode(),
        "revoked.csv": (WATCH + "\nBOOK,100000,2500000\n").encode(),
    }


def read(name):
    path = Path(name)
    need(path.is_file() and 0 < path.stat().st_size <= CSV_LIMIT)
    with path.open("rb") as f:
        return f.read(CSV_LIMIT + 1)


def demo():
    files = example()
    items = catalog(files["catalog.csv"])
    w = files["private.csv"]
    edits = parse_edits(files["requests.csv"], items)
    result = {}
    for width in core.MINIMUMS:
        shop = load(dump(publish(items, edits, width)), items)
        topic = subscribe(items, width, w)
        feed = load(dump(route(shop, items, topic)), items)
        result[str(width)] = {str(d): check(feed, items, w, d) for d in (500, 870)}
    return result


def run(argv):
    if argv == ["demo"]:
        return demo()
    cmd, filename, *args = argv
    items = catalog(read(filename))
    if cmd == "cost":
        (changes,) = args
        return costs(items, parse_edits(read(changes), items))
    if cmd == "publish":
        changes, width = args
        return publish(items, parse_edits(read(changes), items), decimal(width))
    if cmd == "subscribe":
        watch, width = args
        return {"scope": subscribe(items, decimal(width), read(watch))}
    need(cmd in ("route", "check"))
    doc = load(sys.stdin.buffer.read(PUBLIC_LIMIT + 1), items)
    if cmd == "route":
        (key,) = args
        return route(doc, items, decimal(key, 0))
    watch, delay = args
    return check(doc, items, read(watch), decimal(delay, 0))


def main():
    if sys.argv[1:] == ["--help"]:
        print(
            "demo | cost catalog.csv requests.csv | publish catalog.csv requests.csv WIDTH | subscribe catalog.csv private.csv WIDTH | route catalog.csv GROUP < public.json | check catalog.csv private.csv DELAY_MS < group.json"
        )
        return
    try:
        out = dump(run(sys.argv[1:]))
    except (ValueError, TypeError, OverflowError, RecursionError, OSError, KeyError):
        print('{"status":"hold","sent":false,"scheduled":false,"may_display":false}')
        raise SystemExit(2) from None
    sys.stdout.buffer.write(out)


if __name__ == "__main__":
    main()
