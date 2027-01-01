"""Reproduce each isolated store state, every add request and four private displays."""

import gzip
import json
import re
import sys
from collections import Counter, defaultdict
from statistics import median

from tools import offerwatch_renew_unitbell as wire

from . import catch_renew_twinbell_capture as capture
from .catch_renew_cartbell_score import score, spans
from .catch_renew_readycast import exact, need, old, stamps
from .catch_renew_unitbell import screens, verify_chain

PINS = {
    "grid": "84b18f5544df807e1f1dddf72b304395d366cf52a75d43b4222d8de5e2d2ee81",
    "mirror": "98c72605ddc31007b24ad8e717c339812380b40c0fda5e41954229c6724f20c2",
    "first": "1b3d5a5e99b9371c13015d31c7817a6dd10ceecf4212f240bb5c41a801841cc1",
    "repeat": "cbd07141c8caddcc00dd32be17ad4fd6bea7f3d0855521bb4c8c935cbed0379c",
}
OUT = capture.ROOT / "results/measured/catch-renew-twinbell.json"


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    decoded = gzip.decompress(raw)
    doc = json.loads(decoded, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == decoded)
    exact(doc["mode"], mode)
    return doc


def signature(r):
    (value,) = re.findall(r' data-product_variations="([^"]+)"', r["html"])
    return (value, *r["api"])


def public(r, ids, price):
    values = {}
    for key in ("html", "api"):
        limits = []
        for i, sku in enumerate(capture.SKUS):
            text = r[key] if key == "html" else r[key][i]
            row = capture.native.read(key, text, sku, 1)
            exact([row["id"], row["unit"]], [ids[sku], price])
            limits.append(row["max"])
        values[key] = limits
    return values


def validate_cart(b, order, price, reverse):
    qty = b["qty"]
    exact(qty, order)
    actual = [0, 0]
    indices = [i for i in ([1, 0] if reverse else [0, 1]) if qty[i]]
    need(1 <= len(b["steps"]) <= len(indices))
    for pos, step in enumerate(b["steps"]):
        i = indices[pos]
        exact(step["sku"], capture.SKUS[i])
        if step["status"] == 201 and step["error"] is None:
            actual[i] = qty[i]
        else:
            need(
                pos == len(b["steps"]) - 1
                and step["status"] in (400, 409)
                and step["error"]
            )
    exact(actual, b["actual"])
    valid = actual == qty and not b["errors"]
    exact(b["valid"], valid)
    total = sum(actual) * price + (4000 if sum(actual) else 0)
    exact([b["total"], b["cart"]], [total, total if valid else None])
    if sum(actual):
        exact(b["shipping"], 4000)
    return valid


def shop(doc):
    exact(doc["sources"], capture.sources())
    mode = doc["mode"]
    reverse = capture.reverse(mode)
    setup = doc["setup"]
    ids = setup["ids"]
    exact(
        [setup["ready"], setup["reverse"], setup["version"]["woocommerce"]],
        [True, reverse, "11.4.1"],
    )
    need((ids["OW-Q"] > ids["OW-S"]) == reverse and len(set(ids.values())) == 3)
    plan = capture.plan(mode)
    exact(doc["close"], {"closed": True, "counts": [0, 0, 0], "ticks": len(plan)})
    initial = doc["trial"]["stream"]["start"] if doc["trial"] else 0
    prev = initial
    result = []
    for index, ((step, req), row) in enumerate(zip(plan, doc["rows"], strict=True)):
        exact([row["step"], row["request"]], [step, req])
        n, h, pool, unit = req["stock"], req["hold"], req["pool"], req["unit"]
        r = row["store"]
        stamps(prev, row["ask"], r["before"], r["after"])
        if index:
            stamps(
                doc["rows"][index - 1]["store"]["after"] + step[2] * 1000, row["ask"]
            )
        for k in ("html", "api", "seller"):
            stamps(r["after"], r[k + "Start"], r[k + "End"])
        views = max(r[k + "End"] for k in ("html", "api", "seller"))
        parent = ids["OW-BED"]
        shared = pool == "shared"
        managers = [
            parent if shared else ids["OW-Q"],
            ids["OW-S"] if pool == "separate" else parent,
        ]
        held = [sum(h)] * 2 if shared else h
        available = [n - v for v in held]
        exact(
            [r["manager"], r["stock"], r["held"], r["free"], r["reservations"]],
            [managers, [n, n], held, available, sum(v > 0 for v in h)],
        )
        status = "shared" if shared else "separate"
        if r["seller"]["relation"] != "unknown":
            exact(
                r["seller"],
                {
                    "relation": status,
                    "items": [
                        {"sku": sku, "unit": unit, "left": min(4, count)}
                        for sku, count in zip(capture.SKUS, available, strict=True)
                    ],
                },
            )
        verdict = capture.twin.evaluate(r["seller"], 1, 1, 4000, 196000)
        exact(verdict["skus"], list(capture.SKUS))
        caps = public(r, ids, unit)
        actual = {}
        for idx, (b, order) in enumerate(zip(r["carts"], req["orders"], strict=True)):
            stamps(views, b["cartStart"], b["cartEnd"], row["received"])
            if idx >= capture.store.CARTS:
                stamps(r["carts"][idx - capture.store.CARTS]["cartEnd"], b["cartStart"])
            ok = validate_cart(b, order, unit, reverse)
            actual[tuple(order)] = ok
        prev = row["received"]
        result.append((req, r, caps, actual))
    if doc["trial"]:
        stamps(prev, doc["trial"]["stream"]["end"])
    return result


def summarize(entries):
    n = len(entries)
    truth = sum(e["cart"] for e in entries)
    totals = {}
    for method in entries[0]["methods"]:
        answers = [(e["methods"][method], e["cart"]) for e in entries]
        totals[method] = {
            "false": sum(pred is True and not ok for pred, ok in answers),
            "miss": sum(pred is not True and ok for pred, ok in answers),
            "unknown": sum(pred is None for pred, _ok in answers),
        }
    return {"orders": n, "eligible": truth, "methods": totals}


def ambiguity(groups):
    conflict = [counts for counts in groups.values() if len(counts) > 1]
    return {
        "groups": len(groups),
        "ambiguous": len(conflict),
        "cases": sum(c.total() for c in conflict),
        "minErrors": sum(min(c.values()) for c in conflict),
        "lostIfCautious": sum(c[True] for c in conflict),
        "falseIfAdmit": sum(c[False] for c in conflict),
    }


def classified(doc):
    need(doc["trial"] is doc["market"] is None)
    examples = []
    unique = defaultdict(Counter)
    plus = defaultdict(Counter)
    signal = defaultdict(Counter)
    partial = probes = success = 0
    for req, r, caps, actual in shop(doc):
        pool, n = req["pool"], req["stock"]
        key = signature(r)
        single = tuple(actual[q] for q in capture.SINGLE)
        amounts = tuple(c["cart"] for c in r["carts"][:4])
        partial += sum(bool(sum(c["actual"])) and not c["valid"] for c in r["carts"])
        success += sum(actual.values())
        probes += sum(len(c["steps"]) for c in r["carts"])
        stock = r["free"]
        for i, qty in enumerate(capture.SINGLE):
            exact(single[i], all(f >= q for f, q in zip(stock, qty, strict=True)))
        for x, y in capture.BOTH:
            ok = actual[x, y]
            api, html = caps["api"], caps["html"]

            def fits(limits, a=x, b=y):
                return limits[0] >= a and limits[1] >= b

            independent = actual[x, 0] and actual[0, y]
            a = capture.twin.evaluate(r["seller"], x, y, 4000, 150000000)
            exact(a["independent"], independent)
            exact(a["total"], (x + y) * req["unit"] + 4000)
            physical = (
                stock[0] >= x + y if r["manager"][0] == r["manager"][1] else fits(stock)
            )
            unique[key, x, y][ok] += 1
            plus[key, amounts, x, y][ok] += 1
            signal[tuple(stock), x, y][ok] += 1
            methods = {
                "html": fits(html),
                "api": fits(api),
                "singles": independent,
                "sameParent": min(api) >= x + y,
                "sameMax": api[0] >= x + y if api[0] == api[1] else fits(api),
                "sameFree": stock[0] >= x + y if stock[0] == stock[1] else fits(stock),
                "relationApi": api[0] >= x + y if pool == "shared" else fits(api),
                "seller": a["enough"],
                "physical": physical,
            }
            examples.append(
                {
                    "pool": pool,
                    "stock": n,
                    "hold": req["hold"],
                    "x": x,
                    "y": y,
                    "cart": ok,
                    "methods": methods,
                }
            )
    return examples, {
        "totals": summarize(examples),
        "steps": probes,
        "successfulCarts": success,
        "partial": partial,
        "byPool": {
            p: summarize([e for e in examples if e["pool"] == p]) for p in capture.POOLS
        },
        "byStock": {
            str(n): summarize([e for e in examples if e["stock"] == n])
            for n in capture.STOCKS
        },
        "beyondThree": summarize([e for e in examples if e["stock"] != 3]),
        "simultaneous": summarize([e for e in examples if all(e["hold"])]),
        "byOrder": {
            f"{a}+{b}": summarize([e for e in examples if (e["x"], e["y"]) == (a, b)])
            for a, b in capture.BOTH
        },
        "ambiguity": {
            "public": ambiguity(unique),
            "withIndividualCarts": ambiguity(plus),
            "exactCounts": ambiguity(signal),
        },
    }


def grid():
    a, total = classified(load("grid"))
    b, reverse = classified(load("mirror"))

    def order(e):
        return e["pool"], e["stock"], e["hold"], e["x"], e["y"]

    exact(sorted(a, key=order), sorted(b, key=order))
    varying = ("steps", "partial")
    exact(
        *[
            {k: v for k, v in summary.items() if k not in varying}
            for summary in (total, reverse)
        ]
    )
    return {
        "perInstallation": {k: v for k, v in total.items() if k not in varying},
        "byOrder": [{k: summary[k] for k in varying} for summary in (total, reverse)],
    }


def packets(doc, records):
    mode = doc["mode"]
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
            "block": "twin-flat",
            "codes": ["OW-Q-S"],
            "until": trial["until"],
        },
    )
    writers = [wire.Publisher(doc["market"], "json") for _ in order]
    book = [{} for _ in writers]
    q = [[] for _ in writers]
    for lane, b, c, size in stream["accepted"]:
        need(lane in order)
        stamps(stream["start"], b, c, stream["end"])
        if q[lane]:
            stamps(q[lane][-1][1], b)
        q[lane].append((b, c, size))
    for j, (row, (req, _r, caps, actual)) in enumerate(
        zip(doc["rows"], records, strict=True), 1
    ):
        delay = row["step"][1]
        exact([p["i"] for p in row["packets"]], order)
        exact(len({p["stamp"] for p in row["packets"]}), 1)
        for p in row["packets"]:
            i = p["i"]
            exact([p["source"], p["seq"]], [capture.CHANNELS[i], j])
            stamps(row["received"], p["ready"])
            if i <= 1:
                sufficient = min(caps[capture.CHANNELS[i]]) >= 1
            elif i == 2:
                sufficient = actual[1, 0] and actual[0, 1]
            else:
                sufficient = actual[1, 1]
            data = (
                ["pair", req["unit"], 4000, 2]
                if sufficient
                else ["limit", None, None, 0]
            )
            amount = 2 * req["unit"] + 4000 if sufficient else None
            state = "ready" if sufficient else "held"
            exact([p["delay"], p["body"]], [delay, data])
            exact(wire.resolve(2, data), (amount, state))
            stamp = p["stamp"]
            w = writers[i]
            packet = w.issue(j, stamp, *data, now=stamp)
            wall, seen = wire.decode(w.market, packet, w.fmt, j)
            exact([wall, list(seen)], [stamp, data])
            b, c, size = q[i][j - 1]
            exact([len(packet), size], [p["bytes"]] * 2)
            stamps(p["ready"] + delay * 1000, p["sent"], b, c)
            book[i][j] = (amount, b, stamp, state)
    exact(list(map(len, book)), [len(records)] * 4)
    exact(list(map(len, book)), list(map(len, q)))
    return book


def timeline(doc):
    records = shop(doc)
    book = packets(doc, records)
    calls, stops = verify_chain(doc, book)
    unknown = screens(doc, calls, stops)
    frames = doc["trial"]["stream"]["capture"]["frames"]
    views = list(zip(*frames, strict=True))
    rows = doc["rows"]
    cases = []
    for j in range(0, len(rows), 5):
        _base, low, turn, high, tail = rows[j : j + 5]
        name = low["step"][0]
        start = low["store"]["after"]
        until = tail["store"]["after"]
        allowed = [r for r in (low, turn) if r["store"]["carts"][2]["cart"] == 196000]
        window = None
        if allowed:
            first = allowed[0]
            last = turn if allowed[-1] is low else high
            begin = first["store"]["after"]
            stop, after = last["store"]["before"], last["store"]["after"]
            stamps(start, begin, stop, after, until)
            window = (stop - begin) // 1000
        lanes = []
        for i, view in enumerate(views):
            parts = [s for s in view if start <= s[0] and s[1] < until]
            exact_indices = [k for k, x in enumerate(parts) if x[2] == "exact"]
            events = [
                (source, calls[i, seq])
                for seq, source in ((j + 2, low), (j + 3, turn))
                if (i, seq) in calls
            ]
            exact(len(events), int(bool(exact_indices)))
            if events:
                trigger, at = events[0]
                need(parts[exact_indices[0]][1] >= at)
                need(any(x[2] == "blank" for x in parts[exact_indices[-1] + 1 :]))
            if not allowed:
                _, pieces = spans(parts, start, until)
                lanes.append({"false": bool(events), "wrongMs": sum(pieces) // 1000})
                continue
            need(events)
            early = trigger is not first
            if early:
                need(trigger is low and at < first["store"]["before"])
            else:
                stamps(begin, at, stop)
            _, bad = spans(parts, start, first["store"]["before"])
            scored = score(parts, begin, stop, after, until)
            lanes.append(
                {
                    "early": early,
                    "validMs": scored["valid"],
                    "beforeMs": sum(bad) // 1000,
                    "afterMs": scored["stale"],
                    "onsetUs": at - begin,
                }
            )
        cases.append(
            {
                "case": name,
                "mode": doc["mode"],
                "pool": low["request"]["pool"],
                "durationMs": window,
                "lanes": lanes,
            }
        )
    exact(
        len(calls),
        sum(
            4 if r["durationMs"] is not None else sum(x["false"] for x in r["lanes"])
            for r in cases
        ),
    )
    return cases, {
        "reviews": len(calls),
        "samples": 4 * len(frames),
        "unknown": unknown,
    }


def counts(cases):
    good = [r for r in cases if r["durationMs"] is not None]
    bad = [r for r in cases if r["durationMs"] is None]
    scores = []
    for i in range(4):
        live = [r["lanes"][i] for r in good]
        empty = [r["lanes"][i] for r in bad]
        scores.append(
            {
                "timely": {
                    str(t): sum(not x["early"] and x["validMs"] >= t for x in live)
                    for t in (250, 500, 750)
                },
                "early": sum(x["early"] for x in live),
                "false": sum(x["false"] for x in empty),
                "beforeMs": sum(x["beforeMs"] for x in live),
                "afterMs": sum(x["afterMs"] for x in live),
                "neverMs": sum(x["wrongMs"] for x in empty),
                "medianUs": median(x["onsetUs"] for x in live if not x["early"]),
            }
        )
    return {"eligible": len(good), "never": len(bad), "lanes": scores}


def report():
    a, one = timeline(load("first"))
    b, two = timeline(load("repeat"))
    return {
        "grid": grid(),
        "screens": counts(a + b),
        "sessions": [one, two],
        "cases": a + b,
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(data["grid"]["perInstallation"]["totals"])
    print(data["sessions"], data["screens"])
