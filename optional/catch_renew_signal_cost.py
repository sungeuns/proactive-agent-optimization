"""Archive-derived signal feed bodies and explicit hypothetical verification costs."""

import argparse
import gzip
import json
import zlib
from collections import Counter

from . import catch_renew_prompt as p

cal, h, check, encode = p.cal, p.h, p.check, p.encode
PLAN = cal.PLAN.with_name("catch-renew-signal-cost-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-signal-cost.json")
PIN = "69aba2fedd0ccf3fc4bc71e09372ded21a8cf7b9158faef109f4aeb2d43ccbfe"
RESULT = "0e38c70a05d287d99e94d7ce7a755b3a758916e5237cf9a9dd45c70c3eb872ca"
COSTS = (128, 1024, 4096, 16384, 65536)
SIZES = (1, 4, 16, 64, 256, 1024)
MODES = {
    "market": ("local", "gzip", 512),
    "no_overhead": ("local", "gzip", 0),
    "market_raw": ("local", "raw", 512),
    "global": ("all", "gzip", 512),
    "global_raw": ("all", "raw", 512),
}


def body(window, groups):
    left, right = window
    raw = json.dumps(
        [left, right, groups], separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    zipped = gzip.compress(raw, compresslevel=6, mtime=0)
    check(gzip.decompress(zipped) == raw)
    count = sum(len(rows) for _, rows in groups)
    return {
        "bodies": 1,
        "signals": count,
        "empty": int(count == 0),
        "raw": len(raw),
        "gzip": len(zipped),
    }


def feed(window, active, rows, index, windows):
    state, signals = p.emit(active, rows, index)
    groups = [[cc, []] for cc in cal.MARKETS]
    for key in sorted(signals):
        normal, stamp = active[key]
        check(stamp == signals[key] and 0 <= stamp < index and 0 < rows[key] < normal)
        groups[key % 8][1].append([str(key // 8), rows[key], normal, *windows[stamp]])
    count = {cc: body(window, [[cc, items]]) for cc, items in groups}
    count["all"] = body(window, groups)
    return state, count


def extract(lab):
    files = lab.metadata()
    windows = [(cal.stamp(f["start"]), cal.stamp(f["end"])) for f in files]
    audit = Counter(rows=0, invalid=0, repeated=0)
    panels = []
    state = {}
    for i, file in enumerate(files):
        rows = cal.read(file, audit, lab.DATA)
        state, sizes = feed(windows[i], state, rows, i, windows)
        panels.append(sizes)
    return {"audit": dict(audit), "feeds": cal.combine(panels)}


def replay():
    check(cal.digest(PLAN) == PIN)
    return {
        "plan": PIN,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "panels": {name: extract(lab) for name, lab in h.PANEL.items()},
    }


def estimate(eligible, step, periodic, triggered, feed_cost, unit, recheck=None):
    """Phase totals first. Round only the final minimum watch size."""
    check(all(type(n) is int and n > 0 for n in (eligible, step, feed_cost, unit)))
    check(all(type(n) is int and n >= 0 for n in (periodic, triggered)))
    denominator = step * eligible
    if recheck is None:
        recheck = unit
    check(type(recheck) is int and recheck > 0)
    saving = periodic * unit - triggered * recheck
    threshold = None
    if saving > 0:
        size = (feed_cost * denominator + saving - 1) // saving
        if size <= eligible:
            threshold = size
    margin = {
        str(n): n * saving - feed_cost * denominator for n in SIZES if n <= eligible
    }
    return {"first": threshold, "margin_numerator": margin, "denominator": denominator}


def cases(feeds, cc, watch, step, factor=1, recheck=None):
    prior = watch["cases"][str(step)]
    periodic = prior["base"]["periodic_checks"]
    events = prior["delays"]["p0"]["checks"]
    # periodic >= factor * (complete feed + triggered verifications)
    check(type(factor) is int and factor in (1, 10, 100))
    n = watch["stats"]["enrolled"]
    scenarios = {}
    for name, (scope, style, header) in MODES.items():
        feed = feeds[cc if scope == "local" else "all"]
        cost = feed[style] + header * feed["bodies"]
        scenarios[name] = {
            "feed": cost,
            "units": {
                str(unit): estimate(
                    n, step, periodic, events * factor, cost * factor, unit, recheck
                )
                for unit in COSTS
            },
        }
    return scenarios


def span(items):
    known = [v for v in items if v is not None]
    return {
        "possible": len(known),
        "min": min(known, default=None),
        "max": max(known, default=None),
    }


def summarize(markets):
    counts = {}
    for mode in MODES:
        costs = {}
        for unit in COSTS:
            scenarios = [m[mode]["units"][str(unit)] for m in markets]
            wins = {}
            for size in SIZES:
                margins = [
                    r["margin_numerator"][str(size)]
                    for r in scenarios
                    if str(size) in r["margin_numerator"]
                ]
                wins[str(size)] = [sum(v >= 0 for v in margins), len(margins)]
            costs[str(unit)] = {
                **span([r["first"] for r in scenarios]),
                "break_even": wins,
            }
        counts[mode] = costs
    return counts


def validate(feeds, ref, length):
    check(type(feeds) is dict and set(feeds) == {*cal.MARKETS, "all"})
    total = 0
    for cc, row in feeds.items():
        check(
            type(row) is dict
            and set(row) == {"signals", "empty", "raw", "gzip", "bodies"}
        )
        for value in row.values():
            h.integer(value, 0, 10**9)
        check(row["empty"] <= row["bodies"] == length)
        check(
            row["raw"] >= row["signals"] * 30 + length * 30
            and row["gzip"] >= length * 20
        )
        if cc != "all":
            check(row["signals"] == ref[cc]["catalogue_signals"])
            total += row["signals"]
    check(total == feeds["all"]["signals"])
    check(feeds["all"]["empty"] <= min(feeds[cc]["empty"] for cc in cal.MARKETS))
    check(
        max(feeds[cc]["raw"] for cc in cal.MARKETS)
        <= feeds["all"]["raw"]
        <= sum(feeds[cc]["raw"] for cc in cal.MARKETS)
    )


def report(doc, detail=False, factor=1, recheck=None):
    check(type(doc) is dict and set(doc) == {"plan", "zlib", "panels"})
    check(doc["plan"] == cal.digest(PLAN) == PIN)
    check(type(doc["zlib"]) is str and doc["zlib"])
    check(type(doc["panels"]) is dict and doc["panels"].keys() == h.PANEL.keys())
    p.verify()
    previous = json.loads(p.FILE.read_bytes())["panels"]
    per_market = {str(step): {} for step in p.STEPS}
    for season, lab in h.PANEL.items():
        old = previous[season]
        panel = doc["panels"][season]
        check(type(panel) is dict and set(panel) == {"audit", "feeds"})
        check(encode(panel["audit"]) == encode(old["audit"]))
        feeds = panel["feeds"]
        validate(feeds, old["regions"], len(lab.metadata()))
        for cc in cal.MARKETS:
            for step in p.STEPS:
                per_market[str(step)][season + "_" + cc] = cases(
                    feeds, cc, old["regions"][cc], step, factor, recheck
                )
    if detail:
        return per_market
    return {
        step: summarize(list(regions.values())) for step, regions in per_market.items()
    }


def verify(detail=False, factor=1, recheck=None):
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()), detail, factor, recheck)


def shop_sample():
    """Repack a batch of eight products as eight independent one-item bodies."""
    totals = Counter()

    def gz(raw):
        packed = gzip.compress(raw, compresslevel=6, mtime=0)
        check(gzip.decompress(packed) == raw)
        return len(packed)

    def compact(rows):
        return json.dumps(rows, separators=(",", ":")).encode("ascii")

    for case, digest in (
        ("alarm", "579ddd6d19d5545f8a3787084de8b898c739fa0c4d729b949ca584d95b1bd480"),
        ("overdue", "7207e4ddd124b36bcdaf913cb6df1f0fff010af19979e832ff69e12ce1da0f7c"),
    ):
        path = FILE.with_name("catch-renew-" + case + ".json")
        check(cal.digest(path) == digest)
        for doc in json.loads(path.read_bytes()):
            for reply in doc["log"]:
                raw = reply["raw"].encode("ascii")
                rows = json.loads(raw)
                check(
                    len(rows) == 8
                    and compact(rows) == raw
                    and reply["origin"][0]["bytes"] == len(raw)
                )
                totals["responses"] += 1
                totals["items"] += len(rows)
                totals["batch"] += gz(raw)
                totals["single"] += sum(gz(compact([r])) for r in rows)
    check(totals["items"] == 240 and totals["responses"] == 30)
    n = totals["items"]
    costs = {
        kind: (totals[kind] + 512 * totals[key] + n // 2) // n
        for kind, key in (("batch", "responses"), ("single", "items"))
    }
    feeds = verify(True)
    source = json.loads(p.FILE.read_bytes())["panels"]
    targets = {}
    for step, markets in feeds.items():
        trial = targets[step] = {}
        for name, group in markets.items():
            season, cc = name.split("_")
            record = source[season]["regions"][cc]
            observations = record["cases"][step]
            trial[name] = {
                str(factor): estimate(
                    record["stats"]["enrolled"],
                    int(step),
                    observations["base"]["periodic_checks"],
                    observations["delays"]["p0"]["checks"] * factor,
                    group["market"]["feed"] * factor,
                    costs["batch"],
                    costs["single"],
                )["first"]
                for factor in (1, 10, 100)
            }
    return {"gzip": dict(totals), "unit": costs, "targets": targets}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--detail", action="store_true")
    parser.add_argument(
        "--factor",
        type=int,
        choices=(1, 10, 100),
        default=1,
        help="Require periodic bytes to be at least this multiple of total signal bytes",
    )
    parser.add_argument("--recheck-bytes", type=int)
    parser.add_argument("--shop", action="store_true")
    args = parser.parse_args()
    if args.shop:
        if (
            args.recheck_bytes is not None
            or args.detail
            or args.factor != 1
            or args.replay
        ):
            parser.error("--shop is standalone")
        print(json.dumps(shop_sample(), sort_keys=True))
        raise SystemExit()
    result = verify(args.detail, args.factor, args.recheck_bytes)
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(result, sort_keys=True))
