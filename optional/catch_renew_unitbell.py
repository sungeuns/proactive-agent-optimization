"""Replay availability evidence from the store, transport, private ledger and pixels."""

import json
import sys
from statistics import median

from tools import offerwatch_renew_unitbell as wire

from . import catch_renew_unitbell_capture as capture
from .catch_renew_cartbell_score import score, spans
from .catch_renew_readycast import OPS, exact, need, old, stamps

PINS = {
    "first": "e7da65ec04cdae4e1a090756f93d126f40c5568af39a04d42dc19e7f9dd704d5",
    "repeat": "8e11ec2a22eeb27dc3cfd8e2bf17fc133752c0134df8680472cdeb8ddfc43c0f",
    "fast": "f7f84a322d9fadae3dbfb246d2d854c6251c84f23eddd8b4438da9ff1b1f8893",
    "back": "9265467f7c9dda73c5677b67651468782bc2667d584c661c785f60a7c1eacd91",
}
OUT = capture.ROOT / "results/measured/catch-renew-unitbell.json"


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["mode"], mode)
    return doc


def shop(doc):
    rows = doc["rows"]
    setup = doc["setup"]
    exact(setup["reverse"], capture.reverse(doc["mode"]))
    need(setup["ready"] and setup["initial"]["totals"] == [101000, 198000])
    exact(doc["close"], {"closed": True, "counts": [0, 0, 0], "ticks": len(rows)})
    exact([r["step"] for r in rows], capture.plan(doc["mode"]))
    prev = doc["trial"]["stream"]["start"]
    unit, held = 97000, 0
    for j, row in enumerate(rows):
        _, op, delay, *_ = row["step"]
        r, w, p = row["store"], row["witness"], row["pulse"]
        state, units = "none", None
        if op in ("queenHigh", "queenLow"):
            unit = 97000 if op == "queenHigh" else 96000
        if op in capture.store.UNITS:
            units = held = capture.store.UNITS[op]
            state = "held" if units else "free"
        exact(r["op"], op)
        exact(p, {"op": op, "state": state, "units": units, "at": r["after"]})
        stamps(
            prev,
            row["ask"],
            r["before"],
            r["after"],
            w["before"],
            w["after"],
            r["quoteStart"],
            r["quoteEnd"],
            row["received"],
        )
        stamps(p["at"], row["heard"], row["proved"], row["received"])
        stamps(w["after"], row["proved"])
        if j:
            stamps(rows[j - 1]["store"]["after"] + delay * 1000, row["ask"])
        for v in (r, w):
            exact([v["stock"], v["held"], v["free"]], [3, held, 3 - held])
        exact(w["queries"], 1)
        need(r["queries"] > 1)
        exact([r["unit"], r["shipping"]], [unit, 4000])
        expected = [unit * q + 4000 if 3 - held >= q else None for q in (1, 2)]
        exact(r["totals"], expected)
        exact([b["cart"] for b in row["baskets"]], expected)
        for qty, b in enumerate(row["baskets"], 1):
            stamps(r["quoteEnd"], b["cartStart"], b["cartEnd"])
            exact(b["quantity"], qty)
            if b["cart"] is None:
                exact(
                    [b["status"], b["error"]],
                    [400, "woocommerce_rest_product_partially_out_of_stock"],
                )
            else:
                exact(
                    [b["status"], b["unit"], b["shipping"], b["fee"], b["error"]],
                    [201, unit, 4000, 0, None],
                )
        prev = max(b["cartEnd"] for b in row["baskets"])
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
            "block": "queen-flat",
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
        _, op, _, lag, queue, lost = row["step"]
        r = row["store"]
        expected = []
        if rapid and op.startswith("hold"):
            if lost not in ("pulse", "both"):
                expected.extend((i, "pulse") for i in order if i in (1, 3))
            if lost not in ("witness", "both"):
                expected.extend((i, "witness") for i in order if i in (2, 3))
        expected.extend((i, "quote") for i in order)
        exact([(p["i"], p["source"]) for p in row["packets"]], expected)
        clocks = {}
        for p in row["packets"]:
            i, src = p["i"], p["source"]
            delay = lag
            if src == "quote":
                stamps(row["received"], p["ready"])
                delay += queue
                kind = "count" if rapid or i >= 2 else ("flag" if not i else "pair")
                data = [
                    kind,
                    r["unit"],
                    4000,
                    min(r["free"], {"flag": 1, "pair": 2, "count": 3}[kind]),
                ]
            else:
                if src == "pulse":
                    stamps(row["heard"], p["ready"], row["proved"])
                else:
                    stamps(row["proved"], p["ready"], row["received"])
                data = ["limit", None, None, r["free"]]
            exact([p["delay"], p["body"]], [delay, data])
            w = writers[i]
            rev, stamp = p["seq"], p["stamp"]
            exact(clocks.setdefault(src, stamp), stamp)
            packet = w.issue(rev, stamp, *data, now=stamp)
            wall, seen = wire.decode(w.market, packet, w.fmt, rev)
            exact([wall, list(seen)], [stamp, data])
            b, c, size = q[i][rev - 1]
            exact([len(packet), size], [p["bytes"]] * 2)
            stamps(p["ready"] + delay * 1000, p["sent"], b, c)
            # Cross-check the local rule against the independently verified stock.
            required = 1 if not i and not rapid else 2
            amount = 2 * r["unit"] + 4000 if r["free"] >= required else None
            state = "held" if amount is None else "ready"
            exact(wire.resolve(2, data, not i and not rapid), (amount, state))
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
                end = stops[i, entry][0]
                need(
                    rev <= end
                    and all(channel[v][0] == price for v in range(rev, end + 1))
                )
                entry = None
            reason = None
            if price == 196000:
                if amount == 198000:
                    reason = "price"
                elif prior == "held":
                    reason = "return"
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
        exact([e, total], [rev, 196000])
        price, accepted, at, _ = book[i][rev]
        exact([r["reason"], r["qty"]], [reasons[i, e], 2])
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
            exact([amount, called], [196000, calls[key]])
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


def packet(row, i, src="quote"):
    return next(p for p in row["packets"] if p["i"] == i and p["source"] == src)


def price_cases(doc, views, calls):
    rows = doc["rows"]
    lows = [j for j, r in enumerate(rows) if r["step"][1] == "queenLow"]
    out = []
    for num, j in enumerate(lows):
        low, turn, high = rows[j : j + 3]
        start = low["store"]["after"]
        until = (
            rows[lows[num + 1]]["store"]["before"]
            if num + 1 < len(lows)
            else doc["trial"]["stream"]["end"]
        )
        need(high["step"][1] == "queenHigh")
        opening = low if low["baskets"][1]["cart"] == 196000 else turn
        closing = turn if turn["baskets"][1]["cart"] != 196000 else high
        begin = opening["store"]["after"]
        stop = closing["store"]["before"]
        after = closing["store"]["after"]
        exact(opening["baskets"][1]["cart"], 196000)
        stamps(start, begin, stop, after, until)
        lanes = []
        for i, view in enumerate(views):
            trigger = low if (not i and low["store"]["free"]) else opening
            t = calls[i, packet(trigger, i)["seq"]]
            early = trigger is not opening
            a = score(view, begin, stop, after, until)
            visible = [(x, y, k) for x, y, k in view if x >= start and y < until]
            match = [k for k, f in enumerate(visible) if f[2] == "exact"]
            need(match and any(k == "blank" for _, _, k in visible[match[-1] + 1 :]))
            need(visible[match[0]][1] >= t)
            prior_bad = 0
            if opening is turn:
                _, pieces = spans(visible, start, opening["store"]["before"])
                prior_bad = sum(pieces) // 1000
            if early:
                need(t < opening["store"]["before"])
            else:
                need(t >= begin)
            lanes.append(
                {
                    "premature": early,
                    "beforeMs": prior_bad,
                    "afterMs": a["stale"],
                    "validMs": a["valid"],
                    "timely": not early and a["valid"] >= 500,
                    "seenInTime": a["valid"] >= 500,
                    "delayUs": t - begin,
                }
            )
        out.append(
            {
                "mode": doc["mode"],
                "case": low["step"][0],
                "duration": (stop - begin) // 1000,
                "free": [r["store"]["free"] for r in (low, turn)],
                "lanes": lanes,
            }
        )
    exact(len(calls), len(out) * 4)
    return out


def speed_cases(doc, views, book, stops):
    rows = doc["rows"]
    out = []
    for j, row in enumerate(rows):
        if row["step"][0] != "stop":
            continue
        before, after = row["store"]["before"], row["store"]["after"]
        start = rows[j - 1]["store"]["after"]
        end = rows[j + 1]["store"]["before"]
        _, _, _, lag, queue, lost = row["step"]
        lanes = []
        for i, view in enumerate(views):
            frames = [(a, b, v) for a, b, v in view if start <= a and b < end]
            labels = [k for k, x in enumerate(frames) if x[2] == "exact"]
            need(labels)
            head, tail = labels[0], labels[-1]
            need(frames[head][1] < before)
            need(all(x[2] == "exact" for x in frames[head : tail + 1]))
            # A transitional bitmap proves neither continued visibility nor removal.
            # Keep it outside the lower bound and wait for a measured blank.
            blank = next((x for x in frames[tail + 1 :] if x[2] == "blank"), None)
            need(blank is not None and blank[1] - frames[tail][0] <= 100000)
            stamps(after, blank[0], blank[1], end)
            need(
                all(
                    frames[k][1] - frames[k - 1][0] <= 100000
                    for k in range(head + 1, tail + 2)
                )
            )
            last = max(0, frames[tail][0] - after)
            arrival = next(p for p in row["packets"] if p["i"] == i)
            rev, got = stops[i, packet(rows[j - 1], i)["seq"]]
            need(any(p["i"] == i and p["seq"] == rev for p in row["packets"]))
            a = score(frames, start, before, after, end)
            lanes.append(
                {
                    "first": arrival["source"],
                    "arriveUs": book[i][arrival["seq"]][1] - after,
                    "stopUs": got - after,
                    "blankUs": blank[1] - after,
                    "lastUs": last,
                    "outerUs": blank[1] - before,
                    "validMs": a["valid"],
                }
            )
        out.append(
            {
                "mode": doc["mode"],
                "lag": lag,
                "queue": queue,
                "lost": lost,
                "held": row["store"]["held"],
                "pulseUs": row["heard"] - after,
                "witnessUs": row["proved"] - after,
                "quoteUs": row["received"] - after,
                "lanes": lanes,
            }
        )
    return out


def inspect(doc):
    exact(doc["sources"], capture.sources())
    shop(doc)
    book = packets(doc)
    calls, stops = verify_chain(doc, book)
    unknown = screens(doc, calls, stops)
    views = list(zip(*doc["trial"]["stream"]["capture"]["frames"], strict=True))
    if capture.rapid(doc["mode"]):
        return speed_cases(doc, views, book, stops), unknown
    return price_cases(doc, views, calls), unknown


def summarize(rows, rapid):
    need(rows)
    groups = []
    for lane in zip(*(r["lanes"] for r in rows), strict=True):
        common = {
            "timely": sum(x["validMs"] >= 500 and not x.get("premature") for x in lane),
            "validMs": sum(x["validMs"] for x in lane),
        }
        if rapid:
            common.update(
                median={
                    k: median(x[k] for x in lane)
                    for k in ("blankUs", "stopUs", "arriveUs")
                },
                totals={
                    k: sum(x[k] for x in lane) for k in ("blankUs", "lastUs", "outerUs")
                },
                blankBy100ms=sum(x["blankUs"] <= 100000 for x in lane),
                worstUs=max(x["blankUs"] for x in lane),
            )
        else:
            common.update(
                {
                    k: sum(x[k] for x in lane)
                    for k in ("premature", "beforeMs", "afterMs", "seenInTime")
                }
            )
        groups.append(common)
    return {"count": len(rows), "lanes": groups}


def compare(modes):
    rows = []
    docs = []
    unknown = 0
    for mode in modes:
        doc = load(mode)
        docs.append(doc)
        cases, unread = inspect(doc)
        rows += cases
        unknown += unread
    rapid = capture.rapid(modes[0])
    changes = [r for d in docs for r in d["rows"]]
    out = {
        "observed": rows,
        "totals": summarize(rows, rapid),
        "samples": sum(
            4 * len(d["trial"]["stream"]["capture"]["frames"]) for d in docs
        ),
        "unknown": unknown,
        "carts": len(changes) * 2,
        "disagree": sum(r["store"]["free"] == 1 for r in changes),
        "reviews": sum(len(d["trial"]["stream"]["reviews"]) for d in docs),
        "bytes": [
            sum(p["bytes"] for r in changes for p in r["packets"] if p["i"] == i)
            for i in range(4)
        ],
        "messages": [
            sum(p["i"] == i for r in changes for p in r["packets"]) for i in range(4)
        ],
    }
    if rapid:
        out["byQueue"] = {
            str(q): summarize([r for r in rows if r["queue"] == q], True)
            for q in (0, 240)
        }
        out["byLoss"] = {
            k: summarize([r for r in rows if r["lost"] == k], True)
            for k in capture.LOSSES
        }
        out["storeMedian"] = {
            k: median(r[k] for r in rows) for k in ("pulseUs", "witnessUs", "quoteUs")
        }
    return out


def report():
    return {"size": compare(("first", "repeat")), "backup": compare(("fast", "back"))}


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for key, v in data.items():
        print(
            key,
            {a: b for a, b in v.items() if a not in ("observed", "byQueue", "byLoss")},
        )
