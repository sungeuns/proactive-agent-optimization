"""Offline comparison of timed checks, independent carts and visible decisions."""

import base64
import json
import sys
import zlib
from collections import Counter

from . import catch_renew_rechecktime_capture as capture
from . import catch_renew_rechecktime_cases as d
from . import catch_renew_resume as prior
from .catch_renew_crossing_woo import HELD, check, digest, same, validate_install
from .catch_renew_wave import MS

PINS = {
    "first": "c2cbe8924a5d9b701be7b24d4c1175e5a54bf88fcfe9236eef39e407bfa81801",
    "repeat": "d19882416e1abdacf183457e393c145012f586aae407326f476faf4153ceef1e",
}
OUT = capture.path("first").with_name("catch-renew-rechecktime.json")
DUE = {k: 60 + 4 * i for i, k in enumerate(d.SKUS)}
END = {k: v + (5 if k == "OW-B" else 3) for k, v in DUE.items()}


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "trial hash")
    data = json.loads(raw)
    same(data["mode"], mode, "mode")
    same(data["sources"], capture.sources(), "experiment files")
    return data["shop"]


def inspect(shop):
    validate_install(shop)
    pixels = {
        k: zlib.decompress(base64.b64decode(v, validate=True))
        for k, v in shop["images"].items()
    }
    same(sorted(pixels), sorted(["blank", *d.SKUS]), "labels")
    check(
        len(set(pixels.values())) == 9
        and all(len(b) == 620 * 170 * 4 for b in pixels.values()),
        "pixels",
    )
    same(
        shop["templates"],
        {digest(b): k for k, b in pixels.items()},
        "screen identifiers",
    )


def action(record, k, t, release, origin):
    at = origin + 1000 * t
    check(at + 50 <= record["start"] <= record["end"] < at + 1000, "actuation")
    same(
        [record[x] for x in ("sku", "held", "until")],
        [k, int(not release), 0 if release else at + 60000],
        "stock change",
    )


def in_stock(k, t):
    if k == "OW-C":
        return False
    if k == "OW-E":
        return 48 <= t < 51
    if k == "OW-B":
        return 64 <= t < 66
    return t >= DUE[k]


def quote(req, k, t, stats, meter):
    body = prior.request(req, stats, "cart", [k], meter)
    unit = 97000 if t < 0 else 96000
    fee = int(k == "OW-F" and t >= 0)
    opened = t < 0 or in_stock(k, t)
    bill = (
        {
            "status": 201,
            "unit": unit,
            "shipping": 4000,
            "fee": fee,
            "total": unit + 4000 + fee,
        }
        if opened
        else {"status": 400, "error": HELD}
    )
    same(
        body,
        {"zone": "04524", "currency": "KRW", "sku": k, "quantity": 1, **bill},
        "independent cart",
    )
    return body.get("total")


def board(q, keys, t, stats, meter):
    body = prior.request(q, stats, "full", keys, meter)
    check(q["start"] // MS <= body["at"] <= q["end"] // MS, "seller timestamp")
    rows = {
        k: [
            97000 if t < 0 else 96000,
            4000,
            int(t >= 0 and k == "OW-F"),
            1,
            int(t >= 0 and not in_stock(k, t)),
        ]
        for k in keys
    }
    same(
        body,
        {
            "rows": rows,
            "at": body["at"],
            "quantity": 1,
            "zone": "04524",
            "currency": "KRW",
        },
        "seller observation",
    )


def probe(shop, stats, meter, begin):
    origin = shop["origin"]
    source = shop["sale"]
    setup = shop["setup"]
    same(setup["counts"], [8, 8, 0], "guest-only setup")
    initial = shop["initial"]
    check(setup["at"] * MS <= initial["start"] < initial["end"], "initial")
    board(initial, list(d.SKUS), -1, stats, meter["board"])
    prev = initial["end"]
    for k, q in zip(d.SKUS, shop["verify"], strict=True):
        check(prev <= q["start"] < q["end"] < origin * MS, "baseline cart")
        quote(q, k, -1, stats, meter["cart"])
        prev = q["end"]
    for i, (k, rec) in enumerate(zip(d.SKUS, shop["holds"], strict=True)):
        action(rec, k, i * 4, False, origin)
        check(prev <= rec["start"] * MS, "ordered")
        prev = rec["end"] * MS
    check(prev <= source["ready"] * MS, "sale after stock reservations")
    same(list(source["catalog"]), list(d.SKUS), "catalog")
    for k, v in source["catalog"].items():
        same(
            [v["unit"], v["held"], v["due"], v["until"]],
            [96000, 1, origin + DUE[k] * 1000, origin + END[k] * 1000],
            "terms",
        )
    prev = source["ready"] * MS
    for k, q in zip(d.SKUS, shop["blocked"], strict=True):
        check(
            prev <= q["start"] < q["end"] < (origin + begin * 1000) * MS, "initial held"
        )
        quote(q, k, begin, stats, meter["cart"])
        prev = q["end"]
    expected = {}
    for mode, step in (("fine", 1), ("coarse", 5)):
        expected[mode] = {}
        for k in d.SKUS:
            slot = begin + ((DUE[k] - begin + step - 1) // step) * step
            expected[mode][k] = {
                "reviewAt": origin + slot * 1000 if slot + 1 < END[k] else None
            }
    same(shop["board"], expected, "public hints")


OPEN = {"OW-A": 60, "OW-B": 64, "OW-D": 72, "OW-E": 48, "OW-H": 88}
STOP = {**{k: END[k] for k in OPEN}, "OW-E": 51, "OW-B": 66}
CHANGE = {
    48: ("OW-E", True),
    51: ("OW-E", False),
    54: ("OW-C", False),
    66: ("OW-B", False),
}
PROOF = {**{v: k for k, v in DUE.items()}, 48: "OW-E", 51: "OW-E", 66: "OW-B"}


def readings(shop, lanes, begin):
    origin = shop["origin"]
    prior_end = shop["verify"][-1]["end"]
    first = (origin + begin * 1000) * MS
    last = first
    for lane in lanes:
        fmt = lane["format"]
        line, ends, size = d.prices.read(shop["sale"], fmt, True)
        same(
            line["items"],
            [{"sku": k, "price": 100000, "available": True} for k in DUE],
            "offered total",
        )
        same(ends, {k: origin + 1000 * t for k, t in END.items()}, "offer deadlines")
        same(size, lane["size"], "offer bytes")
        check(
            prior_end <= lane["joined"] <= lane["revoked"] < origin * MS,
            "local opt in and revoke",
        )
        check(last <= lane["opened"] < first + 1000 * MS, "initial scan")
        prior_end = lane["revoked"]
        last = lane["opened"]
    return last


def selected(m, t, k, b, signal):
    if k == "OW-G" or t >= END[k] - 1:
        return False
    return (
        m == "second"
        or m == "five"
        and (t - b) % 5 == 0
        or m == "last"
        and t == END[k] - 2
        or m in ("fine", "both")
        and t == DUE[k]
        or m in ("signal", "both")
        and k == signal
        or m == "coarse"
        and DUE[k] <= t < DUE[k] + 5
        and (t - b) % 5 == 0
    )


def screens(shop, issued):
    origin = shop["origin"]
    begin = shop["begin"]
    frames = shop["frames"]
    same(len(frames), 40 * (93 - begin) + 1, "frames")
    results = []
    for times, samples in zip(issued, zip(*frames, strict=True), strict=True):
        last = 0
        old = None
        longest = Counter()
        wrong = set()
        unknown = 0
        late = 0
        gap = 0
        for i, (ns, k) in enumerate(samples):
            minimum = (origin + begin * 1000 + 25 * i) * MS
            check(minimum <= ns and ns > last, "frame time")
            gap = max(gap, ns - last if last else 0)
            late = max(late, ns - minimum)
            if k != old or ns - last > 100 * MS:
                start = ns
            old, last = k, ns
            if k == "blank":
                continue
            if k == "unknown":
                unknown += 1
                continue
            check(k in DUE, "unknown template")
            if (
                k not in times
                or ns < times[k]
                or not (OPEN[k] * 1000 <= ns // MS - origin < STOP[k] * 1000)
            ):
                wrong.add(k)
                start = ns
                continue
            longest[k] = max(longest[k], (ns - start) // MS)
        results.append(
            {
                "longestMs": dict(longest),
                "valid": sum(n >= 500 for n in longest.values()),
                "bad": len(wrong),
                "unknown": unknown,
                "maxGapMs": gap // MS,
                "maxLagMs": late // MS,
            }
        )
    return results


def audit(shop, rep):
    inspect(shop)
    origin = shop["origin"]
    b = 38 if rep else 36
    same(shop["begin"], b, "start")
    meter = {"cart": Counter(), "board": Counter()}
    stats = iter(shop["metrics"])
    probe(shop, stats, meter, b)
    lanes = shop["lanes"]
    same(
        [(x["format"], x["method"]) for x in lanes],
        d.LANES[:: -1 if rep else 1],
        "arms",
    )
    last = readings(shop, lanes, b)
    events = [iter(x["events"]) for x in lanes]
    used = [set() for _ in lanes]
    issued = [{} for _ in lanes]
    costs = [
        Counter(items=0, slots=0, carts=0, issued=0, targets=len(OPEN)) for _ in lanes
    ]
    for t, row in zip(range(b + 1, 91), shop["ticks"], strict=True):
        same(row["t"], t, "slot")
        at = (origin + 1000 * t) * MS
        if t in CHANGE:
            signal, release = CHANGE[t]
            action(row["signal"], signal, t, release, origin)
            check(last <= row["signal"]["start"] * MS, "change order")
            last = row["signal"]["end"] * MS
        else:
            signal = None
            same(row["signal"], None, "timer without signal")
        q = row["shared"]
        check(max(last, at + 110 * MS) <= q["start"] < q["end"], "query order")
        board(q, [k for k in DUE if t < END[k]], t, stats, meter["board"])
        last = q["end"]
        asks = [
            [k for k in DUE if k not in u and selected(x["method"], t, k, b, signal)]
            for u, x in zip(used, lanes, strict=True)
        ]
        checks = {k for group in asks for k in group if in_stock(k, t)}
        if t in PROOF:
            checks.add(PROOF[t])
        same(list(row["carts"]), sorted(checks), "independent sample")
        totals = {}
        for k, c in row["carts"].items():
            check(last <= c["start"] < c["end"], "cart timing")
            totals[k] = quote(c, k, t, stats, meter["cart"])
            last = c["end"]
        for i, keys in enumerate(asks):
            if not keys:
                continue
            record = next(events[i])
            same([record["slot"], record["keys"]], [t, keys], "due list")
            check(record["at"] >= last, "after cart")
            last = record["at"]
            candidates = [k for k in keys if in_stock(k, t)]
            costs[i].update(items=len(keys), slots=1, carts=len(candidates))
            for k, a in zip(candidates, record["decisions"], strict=True):
                used[i].add(k)
                ok = totals[k] <= 100000
                same([a["sku"], a["ok"], "issue" in a], [k, ok, ok], "device decision")
                check(last <= a["at"], "decision order")
                last = a["at"]
                if ok:
                    before, after, tag = a["issue"]
                    check(
                        last <= before <= after < (origin + 1000 * (END[k] - 1)) * MS
                        and tag > 0,
                        "issue time",
                    )
                    check(k in OPEN and OPEN[k] <= t < STOP[k], "eligibility")
                    issued[i][k] = before
                    costs[i].update(issued=1)
                    last = after
        check(last <= row["finish"] < at + 1000 * MS, "within second")
        last = row["finish"]
    check(all(not list(it) for it in events) and not list(stats), "excess events")
    shown = screens(shop, issued)
    return {
        "http": meter,
        "frames": len(shop["frames"]) * len(lanes),
        "lanes": [
            dict(
                format=x["format"], method=x["method"], size=x["size"], **cost, **screen
            )
            for x, cost, screen in zip(lanes, costs, shown, strict=True)
        ],
    }


def replay(shop, method, width=1, phase=0, lag=0, delay=0):
    """Post-hoc availability at whole seconds. Never substitute this for display."""
    done = set()
    hits = items = slots = 0
    for r in shop["ticks"]:
        t = r["t"]
        group = []
        for k, v in r["shared"]["result"]["rows"].items():
            if k == "OW-G" or k in done or t + 1 >= END[k]:
                continue
            pulse = CHANGE.get(t - lag, (None,))[0] == k
            target = DUE[k] + (phase - DUE[k]) % width + delay
            due = {
                "periodic": (t - phase) % width == 0,
                "lead": END[k] - width == t,
                "timer": target == t,
                "hybrid": pulse or target == t,
                "guard": pulse or min(target, END[k] - 2) == t,
            }[method]
            if due:
                group.append(k)
                if v[3] > v[4]:
                    done.add(k)
                    hits += int(sum(v[:3]) <= 100000)
        items += len(group)
        slots += int(bool(group))
    return Counter(hits=hits, items=items, slots=slots, targets=len(OPEN))


def stress(shops):
    def pooled(*args, **kwargs):
        result = Counter(hits=0, items=0, slots=0, targets=0)
        for s in shops:
            result.update(replay(s, *args, **kwargs))
        return result

    def summary(method, width):
        trials = [pooled(method, width, i) for i in range(width)]
        hits = [a["hits"] for a in trials]
        best = max(hits)
        return {
            "worst": min(hits),
            "best": best,
            "completePhases": hits.count(10),
            "bestItems": min(a["items"] for a in trials if a["hits"] == best),
            "sumHits": sum(hits),
            "trials": width,
            "sumItems": sum(a["items"] for a in trials),
        }

    return {
        "phases": {
            m: [summary(m, n) for n in range(1, 31)]
            for m in ("periodic", "timer", "hybrid", "guard")
        },
        "lead": [dict(lead=i, **pooled("lead", i)) for i in range(2, 32)],
        "lag": [
            dict(signal=i, clock=j, **pooled("hybrid", lag=i, delay=j))
            for i in range(6)
            for j in range(6)
        ],
    }


def compute():
    shops = [load(k) for k in PINS]
    records = [audit(s, i == 1) for i, s in enumerate(shops)]
    costs = {
        m: Counter(
            valid=0, items=0, slots=0, carts=0, issued=0, targets=0, bad=0, unknown=0
        )
        for m in d.METHODS
    }
    for record in records:
        for lane in record["lanes"]:
            out = costs[lane["method"]]
            out.update({k: lane[k] for k in out})
    return {"pins": PINS, "records": records, "totals": costs, "posthoc": stress(shops)}


def main():
    result = compute()
    check(sys.argv[1:] in ([], ["--write"]), "arguments")
    if sys.argv[1:]:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "report")
    print(OUT.name, digest(OUT.read_bytes()))


if __name__ == "__main__":
    main()
