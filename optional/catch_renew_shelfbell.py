"""Replay availability evidence from the store, transport, private ledger and pixels."""

import json
import sys
from statistics import median

from tools import offerwatch_renew_unitbell as wire

from . import catch_renew_shelfbell_capture as capture
from .catch_renew_cartbell_score import score, spans
from .catch_renew_readycast import exact, need, old, stamps
from .catch_renew_unitbell import screens, summarize, verify_chain

PINS = {
    "first": "ad8b0f88c836ef85a6be5cd4f08445d602154e6a9d33b485822b2f5483175bff",
    "repeat": "77753ef2ad5d503911c065225410474c9a89eadf9941317a31cb6587f6603b40",
    "fast": "223cbd675d94224e1963e8bd78e42a5e8fa848daa6a0d887aedcacf9500b1034",
    "back": "351d931a8ce026735455f5ce74b23d3fb8b31463844e581948b9beb52f7bfc93",
}
OUT = capture.ROOT / "results/measured/catch-renew-shelfbell.json"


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
        if op in capture.store.unit.UNITS:
            units = held = capture.store.unit.UNITS[op]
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
        for key in ("html", "api", "seller"):
            stamps(w["after"], r[key + "Start"], r[key + "End"], row["received"])
        prev = max(b["cartEnd"] for b in row["baskets"])
        stamps(row["received"], row["parsed"], row["cartReady"])
        stamps(prev, row["cartReady"])
        prev = row["cartReady"]
        check_inputs(r)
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
    writers = [wire.Publisher(doc["market"], "json") for _ in order]
    book = [{} for _ in writers]
    q = [[] for _ in writers]
    for lane, b, c, size in stream["accepted"]:
        need(lane in order)
        stamps(stream["start"], b, c, stream["end"])
        if q[lane]:
            stamps(q[lane][-1][1], b)
        q[lane].append((b, c, size))
    for row in doc["rows"]:
        _, _op, _, lag = row["step"]
        r = row["store"]
        expected = [i for i in order if i != 2] + [2] if rapid else order
        exact([p["i"] for p in row["packets"]], expected)
        clocks = {}
        for p in row["packets"]:
            i = p["i"]
            src = capture.CHANNELS[i]
            exact(p["source"], src)
            batch = rapid and i != 2
            if batch:
                stamps(row["parsed"], p["ready"], row["cartReady"])
            else:
                stamps(row["cartReady"], p["ready"])
            count = [3, (3, 1, 2, 3)[r["free"]], r["free"], r["free"]][i]
            data = ["pair", r["unit"], 4000, min(2, count)]
            if i == 2 and count == 0:
                data = ["limit", None, None, 0]
            delay = lag
            exact([p["delay"], p["body"]], [delay, data])
            w = writers[i]
            rev, stamp = p["seq"], p["stamp"]
            exact(clocks.setdefault(batch, stamp), stamp)
            packet = w.issue(rev, stamp, *data, now=stamp)
            wall, seen = wire.decode(w.market, packet, w.fmt, rev)
            exact([wall, list(seen)], [stamp, data])
            b, c, size = q[i][rev - 1]
            exact([len(packet), size], [p["bytes"]] * 2)
            stamps(p["ready"] + delay * 1000, p["sent"], b, c)
            amount = 2 * r["unit"] + 4000 if count >= 2 else None
            state = "held" if amount is None else "ready"
            exact(wire.resolve(2, data), (amount, state))
            book[i][rev] = (amount, b, stamp, state)
    exact(list(map(len, book)), [len(doc["rows"])] * 4)
    exact(list(map(len, book)), list(map(len, q)))
    return book


def check_inputs(r):
    html, api, seller = capture.inputs(r)
    exact([r["htmlBytes"], r["apiBytes"]], [len(t.encode()) for t in (html, api)])
    a, b, c = (
        capture.compare.read(key, t, "OW-Q", 2)
        for key, t in zip(("html", "api", "seller"), (html, api, seller), strict=True)
    )
    exact([a["unit"], b["unit"], c["unit"]], [r["unit"]] * 3)
    exact(a["id"], b["id"])
    exact(
        [a["max"], b["max"], c["max"]], [3, (3, 1, 2, 3)[r["free"]], min(2, r["free"])]
    )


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
        allowed = [row for row in (low, turn) if row["baskets"][1]["cart"] == 196000]
        info = {
            "mode": doc["mode"],
            "case": low["step"][0],
            "free": [r["store"]["free"] for r in (low, turn)],
            "lanes": [],
        }
        out.append(info)
        if allowed:
            opening = allowed[0]
            closing = high if allowed[-1] is turn else turn
            begin = opening["store"]["after"]
            stop = closing["store"]["before"]
            after = closing["store"]["after"]
            stamps(start, begin, stop, after, until)
            info["duration"] = (stop - begin) // 1000
        end = high["store"]["before"]
        for i, view in enumerate(views):
            visible = [(x, y, k) for x, y, k in view if x >= start and y < until]
            match = [k for k, f in enumerate(visible) if f[2] == "exact"]
            actual = [
                (row, calls[i, n])
                for row, n in ((low, j + 1), (turn, j + 2))
                if (i, n) in calls
            ]
            exact(len(actual), int(bool(match)))
            if match:
                trigger, t = actual[0]
                need(any(k == "blank" for _, _, k in visible[match[-1] + 1 :]))
                need(visible[match[0]][1] >= t)
            if not allowed:
                _, pieces = spans(visible, start, end)
                info["lanes"].append(
                    {"false": bool(actual), "wrongMs": sum(pieces) // 1000}
                )
                continue
            need(actual)
            early = trigger is not opening
            a = score(view, begin, stop, after, until)
            prior_bad = 0
            if opening is turn:
                _, pieces = spans(visible, start, opening["store"]["before"])
                prior_bad = sum(pieces) // 1000
            if early:
                need(t < opening["store"]["before"])
            else:
                need(t >= begin)
            info["lanes"].append(
                {
                    "premature": early,
                    "beforeMs": prior_bad,
                    "afterMs": a["stale"],
                    "validMs": a["valid"],
                    "timely": not early and a["valid"] >= 500,
                    "seenInTime": a["valid"] >= 500,
                    "delayUs": t - begin,
                    "validCall": begin <= t < stop,
                }
            )
    exact(
        len(calls),
        sum(
            4 if "duration" in item else sum(b["false"] for b in item["lanes"])
            for item in out
        ),
    )
    return out


def inspect(doc):
    # The original program is preserved byte for byte. The maintained copy
    # orders imports and binds publish() arguments at each loop iteration.
    filename = "optional/catch_renew_shelfbell_capture.py"
    snapshot = OUT.with_name("catch-renew-shelfbell-capture.py.txt").read_bytes()
    current = capture.sources()
    archived = doc["sources"].copy()
    exact(archived.pop(filename), old.lab.digest(snapshot))
    exact(
        current.pop(filename),
        "38a69c4f3db90cde4c9a412e9d68436590627fffa3a7d4b2e8548849a3c4c08e",
    )
    exact(archived, current)
    shop(doc)
    book = packets(doc)
    calls, stops = verify_chain(doc, book)
    unknown = screens(doc, calls, stops)
    views = list(zip(*doc["trial"]["stream"]["capture"]["frames"], strict=True))
    return price_cases(doc, views, calls), unknown


def signature(r):
    # Input ID in the HTML outside the variation attribute is per-render noise.
    import re

    (value,) = re.findall(r' data-product_variations="([^"]+)"', r["html"])
    return value, r["api"]


def collision(doc):
    seen = {}
    for row in doc["rows"]:
        r = row["store"]
        key = (r["unit"], r["free"])
        exact(seen.setdefault(key, signature(r)), signature(r))
    for price in (96000, 97000):
        exact(seen[price, 0], seen[price, 3])
        exact(len({seen[price, n][0] for n in range(4)}), 1)
        exact(len({seen[price, n][1] for n in range(4)}), 3)
    return True


def policy(docs, rule):
    # Retrospective 2-unit classification ONLY on discounted observations.
    # Checking a cart here reuses the archived answer and adds no measured delay.
    checks = missed = false = ticks = 0
    for doc in docs:
        last = None
        decision = None
        for row in doc["rows"]:
            r = row["store"]
            if r["unit"] != 96000:
                last = None
                decision = None
                continue
            ticks += 1
            current = signature(r)
            enough = row["baskets"][1]["cart"] == 196000
            maximum = json.loads(r["api"])["add_to_cart"]["maximum"]
            if (
                rule == "each"
                or (rule == "change" and last != current)
                or (rule == "ifThree" and maximum == 3)
            ):
                checks += 1
                decision = enough
            elif rule == "html":
                decision = capture.compare.variation(r["html"], "OW-Q")["max_qty"] >= 2
            elif rule in ("api", "ifThree"):
                decision = maximum >= 2
            elif rule == "seller":
                decision = r["seller"]["left"] >= 2
            else:
                need(rule == "change" and last == current and decision is not None)
            last = current
            missed += enough and not decision
            false += decision and not enough
    return {"ticks": ticks, "checks": checks, "missed": missed, "false": false}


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
    changes = [r for d in docs for r in d["rows"]]
    real = [r for r in rows if "duration" in r]
    empty = [r for r in rows if "duration" not in r]
    exact([len(real), len(empty)], [12 * len(modes), 2 * len(modes)])
    lanes = summarize(real, False)["lanes"]
    for i, lane in enumerate(lanes):
        lane["false"] = sum(r["lanes"][i]["false"] for r in empty)
        lane["wrongMs"] = sum(r["lanes"][i]["wrongMs"] for r in empty)
        lane["validCalls"] = sum(r["lanes"][i]["validCall"] for r in real)
        lane["onsetUs"] = median(
            r["lanes"][i]["delayUs"] for r in real if r["lanes"][i]["validCall"]
        )
    return {
        "observed": rows,
        "totals": {"eligible": len(real), "never": len(empty), "lanes": lanes},
        "samples": sum(
            4 * len(d["trial"]["stream"]["capture"]["frames"]) for d in docs
        ),
        "unknown": unknown,
        "carts": len(changes) * 2,
        "reviews": sum(len(d["trial"]["stream"]["reviews"]) for d in docs),
        "bytes": [
            sum(p["bytes"] for r in changes for p in r["packets"] if p["i"] == i)
            for i in range(4)
        ],
        "rawBytes": {
            k: sum(len(value.encode()) for value in values)
            for k, values in zip(
                ("html", "api", "seller"),
                zip(*(capture.inputs(r["store"]) for r in changes), strict=True),
                strict=True,
            )
        },
        "medianUs": {
            "read": median(r["received"] - r["store"]["after"] for r in changes),
            "parse": median(r["parsed"] - r["received"] for r in changes),
            "extraCart": median(r["cartReady"] - r["parsed"] for r in changes),
        },
        "collisions": sum(collision(d) for d in docs),
        "byRule": {
            k: policy(docs, k)
            for k in ("html", "api", "change", "ifThree", "each", "seller")
        },
    }


def report():
    return {"sync": compare(("first", "repeat")), "async": compare(("fast", "back"))}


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
            {a: b for a, b in v.items() if a not in ("observed",)},
        )
