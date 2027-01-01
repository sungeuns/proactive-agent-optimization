"""Offline audit from each store write through independent guest carts and pixels."""

import json
import sys
from statistics import median

from tools.offerwatch_renew_cartbell import Publisher
from tools.offerwatch_renew_cartbell_timing import schedule

from . import catch_renew_cartbell_capture as capture
from . import catch_renew_cartbell_directed as directed
from . import catch_renew_cartbell_duration as duration
from . import catch_renew_cartbell_score as score
from .catch_renew_readycast import OPS, exact, need, old, stamps

OUT = capture.ROOT / "results/measured/catch-renew-cartbell.json"
PINS = {
    duration: {
        "first": "233aa2571e6221b0390130d55e3859a9429118068c7306b7db1915607eec1c8e",
        "repeat": "88484c61246b3a057a2d67dbcdea9a999f2d23e90d973bfe3e2f53b8869a2a38",
    },
    capture: {
        "first": "2dfa322de170ff6cc2f08afd4f73c4cd31bcacf9494fdea69a743885628aedb9",
        "repeat": "d2e65da7a340a16864e1b41d2783e9774a006d44c3fb6a0348a17ed6ed221d7f",
    },
    directed: {
        "first": "0a4764ac915dd799a2becb809b22ed05585ec6386269a3c0bdbceba6e897c429",
        "repeat": "9fa1ec4685c003cf16e27ab512e57f079d8d0817a22042d52b2c2c52f28f1855",
    },
}


def load(module, mode):
    raw = module.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[module][mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    return doc


def shop(doc, module):
    reverse = doc["mode"] == "repeat"
    rows = doc["rows"]
    setup = doc["setup"]
    exact(setup["reverse"], reverse)
    need(setup["ready"] and setup["initial"]["refresh"])
    exact([setup["initial"][k] for k in ("full", "select")], [101000] * 2)
    exact(doc["close"], {"closed": True, "counts": [0, 0, 0], "ticks": len(rows)})
    exact([r["step"] for r in rows], module.plan(doc["mode"]))
    prev = doc["trial"]["stream"]["start"]
    unit, rate, fee, held = 97000, 4000, 0, False
    for n, row in enumerate(rows):
        r = row["store"]
        c = row["basket"]
        _name, op, delay, _lag, _pause, _lost = row["step"]
        exact(r["op"], op)
        before = (unit, rate, fee, held)
        if op in ("queenHigh", "queenLow"):
            unit = 97000 if op == "queenHigh" else 96000
        if op in ("freightOn", "freightOff"):
            rate = 4000 + int(op == "freightOn")
        if op in ("feeOn", "feeOff"):
            fee = int(op == "feeOn")
        if op in ("silentHold", "silentRelease"):
            held = op == "silentHold"
        expected = None if held else unit + rate + fee
        exact([r["full"], r["select"], c["cart"]], [expected] * 3)
        exact(r["refresh"], before != (unit, rate, fee, held))
        exact(r["native"], op not in ("idle", "silentRelease", "silentHold"))
        exact(r["hooks"] > 0, r["native"])
        if held:
            exact(
                [c["status"], c["error"]],
                [400, "woocommerce_rest_product_partially_out_of_stock"],
            )
        else:
            exact(
                [c["status"], c["unit"], c["shipping"], c["fee"]],
                [201, unit, rate, fee],
            )
        order = ("select", "full") if reverse ^ bool(n % 2) else ("full", "select")
        stamps(prev, row["ask"], r["before"], r["after"])
        t = r["after"]
        for k in order:
            a, b = r[k + "Start"], r[k + "End"]
            stamps(t, a, b)
            exact(r[k + "Us"], b - a)
            need(r[k + "Queries"] > 0)
            t = b
        stamps(t, row["received"])
        stamps(t, c["cartStart"], c["cartEnd"])
        if n:
            target = rows[n - 1]["store"]["after"] + delay * 1000
            stamps(target, row["ask"])
        if module is not capture:
            stamps(prev, row["target"], row["ask"])
            if n:
                stamps(target, row["target"])
        prev = c["cartEnd"]
    stamps(prev, doc["trial"]["stream"]["end"])


def packets(doc, module):
    reverse = doc["mode"] == "repeat"
    trial = doc["trial"]
    stream = trial["stream"]
    accepted = iter(stream["accepted"])
    exact(
        doc["market"],
        {
            "shop": "shop",
            "zone": "04524",
            "block": "queen-one",
            "codes": ["OW-Q"],
            "until": trial["until"],
        },
    )
    writers = [Publisher(**doc["market"]) for _ in range(4)]
    book = [{} for _ in writers]
    prev = stream["start"]
    for n, row in enumerate(doc["rows"]):
        store = row["store"]
        _name, _op, _delay, lag, pause, lost = row["step"]
        expected = ([3] if pause else []) + [
            i
            for i in (range(3, -1, -1) if reverse else range(4))
            if i or not n or store["native"] and not lost
        ]
        exact([p["i"] for p in row["packets"]], expected)
        for j, p in enumerate(row["packets"]):
            i = p["i"]
            w = writers[i]
            rev, stamp = p["seq"], p["stamp"]
            hold = p.get("hold", 0)
            if pause and j == 0:
                exact([p["action"], p["data"]], ["withdraw", []])
                stamps(p["ready"], row["ask"])
                amount = None
                if module is not capture:
                    due = schedule("increase", row["target"] + 120000, lag, 40)
                    need(0 <= hold <= 80000)
                    stamps(min(row["target"], due), p["ready"])
                    stamps(due, p["ready"] + hold)
            else:
                amount = store["full" if i < 2 else "select"]
                exact([p["action"], p["data"], hold], ["check", [amount], 0])
                stamps(row["received"], p["ready"])
            packet = w.issue(rev, stamp, p["action"], p["data"], now=stamp)
            a, b, c, size = next(accepted)
            exact([a, size], [i, p["bytes"]])
            # Header compression can differ by zlib version. Deltas are identical.
            if rev > 1:
                exact(len(packet), size)
            else:
                need(abs(len(packet) - size) < 16)
            stamps(p["sent"], b, c)
            stamps(prev, b)
            stamps(p["ready"] + lag * 1000 + hold, p["sent"])
            prev = c
            book[i][rev] = (amount, b, stamp)
    need(next(accepted, None) is None)
    return book


def verify_chain(doc, book):
    trial = doc["trial"]
    exact(
        [
            trial[k]
            for k in ("interfaces", "mode", "model_calls", "sessions", "sent", "tools")
        ],
        [["lo"], doc["mode"], 0, 4, 0, 0],
    )
    need(len(trial["templates"]) == 4)
    for x in trial["templates"]:
        exact(sorted(x.values()), ["blank", "exact", "wrong"])
    stream = trial["stream"]
    wakes, stops = {}, {}
    for i, rev, at, got, off, on in stream["batches"]:
        stamps(book[i][rev][1], at, got)
        if on:
            exact([off, on], [[], [[0, rev]]])
            need((i, rev) not in wakes)
            wakes[i, rev] = got
        else:
            exact(len(off), 1)
            slot, entry = off[0]
            need(slot == 0 and (i, entry) not in stops)
            stops[i, entry] = (rev, got)
    for i, channel in enumerate(book):
        amount = entry = None
        expected = 0
        for rev, (price, _us, _wall) in channel.items():
            if entry is not None and price != amount:
                exact(stops[i, entry][0], rev)
                entry = None
            if amount is not None and amount > 100000 and price == 100000:
                need((i, rev) in wakes)
                entry = rev
                expected += 1
            amount = price
        exact(len([k for k, _ in wakes if k == i]), expected)
        n, checks, last, cpu = stream["stats"][i]
        exact([n, checks, last], [len(channel), expected * 3, len(channel)])
        need(cpu > 0)
    exact(sorted(wakes), sorted(stops))
    calls = {}
    for r in stream["reviews"]:
        i, e = r["id"] - 1, r["entry"]
        need((i, e) not in calls and r["state"] == "won")
        t, rev, total, wall, expiry = r["callback"]
        exact([e, total], [rev, 100000])
        price, accepted, at = book[i][rev]
        exact(price, total)
        stamps(accepted, wakes[i, e], r["begin"])
        prev = r["begin"]
        for (op, a, b, out), status in zip(r["events"], OPS, strict=True):
            exact([op, out], list(status))
            stamps(prev, a, b)
            prev = b
        stamps(prev, t, r["end"])
        need(at <= wall < expiry == min(at + 3000, trial["until"]))
        calls[i, e] = t
    exact(sorted(calls), sorted(wakes))
    return calls, stops


def screens(doc, calls, stops):
    stream = doc["trial"]["stream"]
    capture = stream["capture"]
    visible = {}
    off = set()
    for kind, amount, entry, called, start, end, ref in capture["events"]:
        stamps(stream["start"], called, start, end, stream["end"])
        if kind == "close":
            key = (amount - 1, entry)
            need(key not in off)
            stamps(stops[key][1], called)
            exact(ref, visible[key][0])
            visible[key].append(end)
            off.add(key)
        else:
            key = (kind - 1, entry)
            need(key not in visible and ref > 0)
            exact([amount, called], [100000, calls[key]])
            visible[key] = [ref, start]
    exact(sorted(calls), sorted(visible))
    exact(sorted(calls), sorted(off))
    previous = stream["start"]
    unknown = 0
    frames = capture["frames"]
    need(frames)
    for frame in frames:
        need(len(frame) == 4)
        for i, (a, b, label) in enumerate(frame):
            stamps(previous, a, b, stream["end"])
            previous = b
            need(label in ("blank", "exact", "unknown"))
            if label == "exact":
                need(
                    any(
                        k == i and start <= b and a <= end + 100000
                        for (k, _), (_, start, end) in visible.items()
                    )
                )
            unknown += label == "unknown"
    need(all(t[2] == "blank" for t in frames[-1]))
    return unknown


def inspect(doc, module):
    exact(doc["sources"], module.sources())
    shop(doc, module)
    book = packets(doc, module)
    if module is duration:
        book = book[2:] * 2
    calls, stops = verify_chain(doc, book)
    unknown = screens(doc, calls, stops)
    rows = score.cases(doc, 1 if doc["mode"] == "first" else 2)
    if module is not capture:
        for r in rows:
            r["name"] = r["name"].replace("변경 오경보", "변경 제외")
    return rows, unknown


def compare(module):
    docs = [load(module, m) for m in ("first", "repeat")]
    observed = []
    unknown = 0
    for d in docs:
        rows, count = inspect(d, module)
        observed += rows
        unknown += count
    updates = [r for d in docs for r in d["rows"]]
    writes = [r for r in updates if r["step"][1] != "idle"]
    planned = [
        r
        for r in observed
        if r["cause"] != "전량 선점" and not r["name"].startswith("인상 신호 유실")
    ]
    work = [r["store"] for r in updates]
    return {
        "observed": observed,
        "totals": score.totals(observed),
        "announced": score.totals(planned),
        "plannedCount": len(planned),
        "longEnough": sum(r["duration"] >= 500 for r in observed),
        "unknown": unknown,
        "samples": sum(
            len(d["trial"]["stream"]["capture"]["frames"]) * 4 for d in docs
        ),
        "baskets": len(updates),
        "denied": sum(r["basket"]["cart"] is None for r in updates),
        "refreshes": sum(r["refresh"] for r in work),
        "apiCalls": sum(len(d["trial"]["stream"]["reviews"]) * 3 for d in docs),
        "medianUs": {
            "launch": median(r["store"]["before"] - r["ask"] for r in writes),
            "write": median(r["store"]["after"] - r["store"]["before"] for r in writes),
            "bothReads": median(r["received"] - r["store"]["after"] for r in writes),
        },
        "totalsByWorker": {
            k: sum(r[k] for r in work)
            for k in ("fullUs", "selectUs", "fullQueries", "selectQueries")
        },
        "bytes": [
            sum(p["bytes"] for r in updates for p in r["packets"] if p["i"] == i)
            for i in range(4)
        ],
    }


def report():
    return {"baseline": compare(capture), "directed": compare(directed)}


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    for k, v in data.items():
        print(k, {x: y for x, y in v.items() if x != "observed"})
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
