"""Replay availability evidence from the store, transport, private ledger and pixels."""

import json
import sys
from statistics import median

from tools import offerwatch_renew_stockbell as wire

from . import catch_renew_stockbell_capture as capture
from .catch_renew_cartbell import screens
from .catch_renew_cartbell_score import score, totals
from .catch_renew_readycast import OPS, exact, need, old, stamps

PINS = {
    "first": "600be46f45b7a00eca34be9274338447a242ca7551e2fb0cc955989343daceab",
    "repeat": "7811e2757e5933f936d602d9c300331bb20ff973becb6875622dcd2a6e7ab59b",
    "fast": "27cee604ba2f514890c1ef16c62aeecc8f4169b307f1400bdb8e233183ddf5fd",
    "back": "07d1853be9d774d90ffe6a21abbcab096bacfd0371198c4d75cec17a858df4be",
}
OUT = capture.ROOT / "results/measured/catch-renew-stockbell.json"


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["mode"], mode)
    return doc


def shop(doc, module):
    reverse = module.reverse(doc["mode"])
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
        op, delay, _lag, _missing, _lost = row["step"]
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
        pulse = row["pulse"]
        state = {"silentHold": "held", "silentRelease": "free"}.get(op, "none")
        exact([pulse["state"], pulse["op"], r["held"]], [state, op, held])
        if state == "none":
            exact(pulse["at"], r["after"])
        stamps(r["before"], pulse["at"], r["after"], r["heldStart"], r["heldEnd"])
        stamps(pulse["at"], row["heard"], row["received"])
        exact(r["heldUs"], r["heldEnd"] - r["heldStart"])
        exact(r["heldQueries"], 1)
        t = r["heldEnd"]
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
        prev = c["cartEnd"]
    stamps(prev, doc["trial"]["stream"]["end"])


def packets(doc):
    mode = doc["mode"]
    rapid = capture.rapid(mode)
    order = list(range(4))
    if capture.reverse(mode):
        order.reverse()
    trial = doc["trial"]
    stream = trial["stream"]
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
    writers = [
        wire.Publisher(doc["market"], "json" if rapid or i == 3 else "html")
        for i in range(4)
    ]
    book = [{} for _ in writers]
    q = [[] for _ in writers]
    for lane, b, c, size in stream["accepted"]:
        need(lane in order)
        stamps(stream["start"], b, c, stream["end"])
        if q[lane]:
            stamps(q[lane][-1][1], b)
        q[lane].append((b, c, size))
    for row in doc["rows"]:
        op, _, lag, missing, lost = row["step"]
        stock = row["store"]
        urgent = (
            [i for i in order if i % 2]
            if rapid and op == "silentHold" and not lost
            else []
        )
        exact([p["i"] for p in row["packets"]], urgent + order)
        clocks = {}
        for j, p in enumerate(row["packets"]):
            i = p["i"]
            w = writers[i]
            early = j < len(urgent)
            state = "ready"
            if stock["held"]:
                state = "held" if rapid or i >= 2 else "unknown"
            if missing:
                state = "unknown"
            amount = stock["select"] if state == "ready" else None
            delay = lag + (240 if rapid and i >= 2 and not early else 0)
            exact(
                [p["urgent"], p["action"], p["total"], p["delay"]],
                [early, state, amount, delay],
            )
            if early:
                stamps(row["heard"], p["ready"], row["received"])
            else:
                stamps(row["received"], p["ready"])
            rev, stamp = p["seq"], p["stamp"]
            exact(clocks.setdefault(early, stamp), stamp)
            packet = w.issue(rev, stamp, amount, state, now=stamp)
            quote, decoded = wire.decode(w.market, packet, w.fmt, rev)
            exact([quote.at, quote.totals[0], decoded], [stamp, amount, state])
            b, c, size = q[i][rev - 1]
            exact([len(packet), size], [p["bytes"]] * 2)
            stamps(p["ready"] + delay * 1000, p["sent"], b, c)
            book[i][rev] = (amount, b, stamp, state)
    exact(list(map(len, book)), list(map(len, q)))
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
    wakes, stops, reasons = {}, {}, {}
    for i, rev, at, got, off, on in stream["batches"]:
        stamps(book[i][rev][1], at, got)
        if on:
            reasons[i, rev] = on[0][2]
            exact([off, on], [[], [[0, rev, reasons[i, rev]]]])
            need((i, rev) not in wakes)
            wakes[i, rev] = got
        else:
            exact(len(off), 1)
            slot, entry = off[0]
            need(slot == 0 and (i, entry) not in stops)
            stops[i, entry] = (rev, got)
    for i, channel in enumerate(book):
        amount = entry = prior = None
        expected = 0
        for rev, (price, _us, _wall, state) in channel.items():
            if entry is not None and price != amount:
                exact(stops[i, entry][0], rev)
                entry = None
            reason = None
            if price == 100000:
                if amount == 101000:
                    reason = "price"
                elif prior == "held":
                    reason = "return"
                elif prior == "unknown" and i == 1 and not capture.rapid(doc["mode"]):
                    reason = "unverified"
            prior = state
            if reason:
                exact(reasons[i, rev], reason)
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
        price, accepted, at, _ = book[i][rev]
        exact(r["reason"], reasons[i, e])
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


def inspect(doc):
    exact(doc["sources"], capture.sources())
    shop(doc, capture)
    book = packets(doc)
    calls, stops = verify_chain(doc, book)
    unread = screens(doc, calls, stops)
    lab = doc["trial"]["stream"]
    views = list(zip(*lab["capture"]["frames"], strict=True))
    out = []
    records = doc["rows"]
    for n in range(1, len(records) - 2, 2):
        prev, begin, end = records[n - 1 : n + 2]
        kind = (
            "unknown"
            if prev["step"][3]
            else "held"
            if prev["store"]["held"]
            else "price"
        )
        start = begin["pulse"]["at"]
        stop = end["store"]["before"]
        after = end["pulse"]["at"]
        until = (
            records[n + 2]["pulse"]["at"] if n + 2 < len(records) - 1 else lab["end"]
        )
        stamps(start, stop, after, until)
        exact(begin["basket"]["cart"], 100000)
        lanes = []
        for i, view in enumerate(views):
            result = score(view, start, stop, after, until)
            blanks = [
                b
                for a, b, label in view
                if label == "blank" and a >= after and b < until
            ]
            need(blanks)
            # A genuinely new display must be separated by a blank sample.
            need(
                not any(
                    label == "exact" and a >= blanks[0] and b < until
                    for a, b, label in view
                )
            )
            packet = next(p for p in begin["packets"] if p["i"] == i)
            rev = packet["seq"]
            shown = (i, rev) in calls
            need(shown or result["first"] is None)
            result["issued"] = shown
            if shown:
                r, got = stops[i, rev]
                first = next(p for p in end["packets"] if p["i"] == i)
                exact(r, first["seq"])
                endpoint = max(
                    (
                        a
                        for a, b, k in view
                        if k == "exact" and after <= a and b < until
                    ),
                    default=after,
                )
                result.update(
                    arriveUs=book[i][r][1] - after,
                    stopUs=got - after,
                    lastUs=endpoint - after,
                    blankUs=blanks[0] - after,
                    outerUs=blanks[0] - stop,
                )
            lanes.append(result)
        out.append(
            {
                "mode": doc["mode"],
                "id": (n + 1) // 2,
                "kind": kind,
                "duration": (stop - start) // 1000,
                "interruption": end["step"][0],
                "lag": end["step"][2],
                "lost": end["step"][4],
                "heardUs": end["heard"] - after,
                "checkUs": end["store"]["heldEnd"] - after,
                "ordinaryUs": end["received"] - after,
                "lanes": lanes,
            }
        )
    return out, unread


def withdrawal(rows):
    def mid(k):
        return median(r[k] for r in rows)

    lanes = []
    for items in zip(*(r["lanes"] for r in rows), strict=True):
        need(all(x["issued"] and x["first"] is not None for x in items))
        lanes.append(
            {
                "totals": {
                    k: sum(x[k] for x in items)
                    for k in ("lastUs", "blankUs", "outerUs")
                },
                "median": {
                    k: median(x[k] for x in items)
                    for k in ("arriveUs", "stopUs", "lastUs", "blankUs", "outerUs")
                },
                "blankBy100ms": sum(x["blankUs"] <= 100000 for x in items),
                "worstUs": max(x["blankUs"] for x in items),
            }
        )
    return {
        "count": len(rows),
        "heardUs": mid("heardUs"),
        "checkUs": mid("checkUs"),
        "ordinaryUs": mid("ordinaryUs"),
        "lanes": lanes,
    }


def compare(modes):
    docs = [load(m) for m in modes]
    rows = []
    unread = 0
    for doc in docs:
        cases, count = inspect(doc)
        rows += cases
        unread += count
    updates = [r for doc in docs for r in doc["rows"]]
    samples = sum(4 * len(d["trial"]["stream"]["capture"]["frames"]) for d in docs)
    eligible = [r for r in rows if r["kind"] != "unknown"]
    result = {
        "observed": rows,
        "opportunities": len(eligible),
        "returns": sum(r["kind"] == "held" for r in eligible),
        "longEnough": sum(r["duration"] >= 500 for r in eligible),
        "totals": totals(eligible),
        "unsupported": [
            sum(r["kind"] == "unknown" and r["lanes"][i]["issued"] for r in rows)
            for i in range(4)
        ],
        "unread": unread,
        "samples": samples,
        "carts": len(updates),
        "denied": sum(r["basket"]["cart"] is None for r in updates),
        "reviews": sum(len(d["trial"]["stream"]["reviews"]) for d in docs),
        "bytes": [
            sum(p["bytes"] for r in updates for p in r["packets"] if p["i"] == i)
            for i in range(4)
        ],
    }
    if capture.rapid(modes[0]):
        holds = [r for r in rows if r["interruption"] == "silentHold"]
        result["withdrawal"] = {
            "all": withdrawal(holds),
            "lost": withdrawal([r for r in holds if r["lost"]]),
            "received": withdrawal([r for r in holds if not r["lost"]]),
            "local": withdrawal([r for r in holds if not r["lag"] and not r["lost"]]),
        }
    return result


def report():
    return {"returns": compare(("first", "repeat")), "speed": compare(("fast", "back"))}


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    for k, v in data.items():
        print(k, {a: b for a, b in v.items() if a not in ("observed", "withdrawal")})
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
