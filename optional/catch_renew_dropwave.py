"""Replay both timed guest-price trials and validate each delivered quote."""

import json
import sys
from collections import Counter
from statistics import median

from . import catch_renew_dropwave_live as live
from . import catch_renew_dropwave_stream_live as stream

ROOT = live.ROOT
MAIN = ROOT / "results/measured/catch-renew-dropwave.json"
STREAM = MAIN.with_name("catch-renew-dropwave-stream.json")
PINS = (
    "59b5ee16a93e5098777eed3e16aa63220519c585fe76c9362d03f872730fc4dd",
    "9a1ed428d4c9ac8bfe66b91df0196dbd438205b6d72c6f61dda831a103ff5f8c",
)


def need(condition):
    if not condition:
        raise ValueError("Conflicting guest quote observations")


def frozen(h2=False):
    raw = (STREAM if h2 else MAIN).read_bytes()
    need(live.sha256(raw).hexdigest() == PINS[int(h2)])
    return json.loads(raw)


def store(frame, amount, op="save"):
    fields = (
        ("amount", "begin", "end")
        if op == "quote"
        else ("amount", "begin", "end", "html")
    )
    live.warm.cold.verify(op, {k: frame[k] for k in fields}, amount)
    need(frame["amount"] == amount)
    if "start" in frame:
        need(frame["start"] <= frame["begin"] <= frame["end"] <= frame["returned"])


def observe(x, prev, h2):
    price, rev, mode = x["price"], x["rev"], x["mode"]
    saved, closed = x["saved"], x["closed"]
    store(saved, price)
    store(closed, 120000)
    start, stop = x["open"], x["until"]
    need(
        prev
        <= saved["start"]
        <= saved["returned"]
        <= start
        <= x["sent"]
        < stop
        <= closed["start"]
    )
    need(stop - start == x["duration"])
    readers = x["readers"]
    need(x["connections"] == len(readers) == 100)
    need({r["connection"] for r in readers} == set(range(100)))
    quotes = {}
    previous = start
    for j, q in enumerate(x["quotes"], 1):
        store(q, price, "quote")
        need(q["id"] == j and q["rev"] == rev and q["terms"] == live.TERMS)
        need(start <= q["asked"] < stop and q["asked"] <= q["start"])
        need(previous <= q["start"] <= q["returned"] <= closed["start"])
        quotes[j] = q
        previous = q["returned"]
    if mode == "attach":
        need(quotes[1]["returned"] <= x["sent"])
    push = x.get("issued")
    if mode == "wave" and quotes:
        need(quotes[1]["returned"] <= push < stop)
    else:
        need(push is None)
    charges = {z["connection"]: z for z in x["charges"]}
    need(len(charges) == len(x["charges"]))
    observed = Counter()
    for i, r in enumerate(readers):
        need(r["id"] == i and r["cap"] == 95000 + i % 25 * 1000)
        delay = (
            (i * 37 + x["case"] * 11) % 100 * (1300 if x["case"] == 8 else 300) // 99
        )
        need(r["wait"] == delay)
        woke, done = r["woke"], r["done"]
        need(x["sent"] <= r["received"] <= woke <= done)
        need(woke - r["received"] >= delay - 1)
        need(all(type(r[k]) is int and r[k] > 0 for k in ("rx", "tx")))
        eligible = r["cap"] >= price
        if h2:
            need(done <= r["finished"])
            if push is not None:
                need(push <= r["pushAt"] <= r["finished"])
            else:
                need(r["pushAt"] is None)
        key = r["quote"]
        q = quotes[key] if key is not None else None
        c = charges.pop(r["connection"], None)
        need((c is None) == (r["asked"] is None))
        if c:
            need(eligible and woke < stop)
            need(
                woke <= r["asked"] <= c["at"] <= c["atReply"] <= done
                and c["quote"] == key
            )
            if q:
                need(q["returned"] <= c["atReply"])
                observed[key] += 1
                if mode == "own":
                    need(c["at"] <= q["asked"])
                if mode == "attach":
                    need(woke - quotes[1]["end"] >= 1000)
                if mode == "wave" and r["pushAt"] < woke:
                    need(woke - quotes[1]["end"] >= 1000)
                if mode in ("keep100", "keep1000", "attach", "wave"):
                    need(c["at"] - q["end"] < (100 if mode == "keep100" else 1000))
                if mode == "merge":
                    need(
                        c["at"]
                        <= min(z["atReply"] for z in x["charges"] if z["quote"] == key)
                    )
            else:
                need(done >= stop)
        elif eligible and woke < stop:
            need(key == 1 and mode in ("attach", "wave"))
            if mode == "wave":
                need(push is not None and r["pushAt"] <= woke)
        elif not eligible:
            need(key is None)
        if q:
            need(q["returned"] <= done)
        expected = (
            "high"
            if not eligible
            else "late"
            if done >= stop
            else "expired"
            if q and done - q["end"] >= 1000
            else "ok"
        )
        if expected == "ok":
            need(q is not None and start <= q["end"] <= done < stop)
        need(r["status"] == expected)
    need(not charges)
    need(set(quotes) == set(observed) | ({1} if mode == "attach" else set()))
    if mode == "own":
        need(all(n == 1 for n in observed.values()))
    return max(closed["returned"], max(r.get("finished", r["done"]) for r in readers))


def audit(doc, h2=False):
    study = stream if h2 else live
    need(doc["sources"] == study.sources() and len(doc["boot"]) == 2)
    prev = 0
    runs = iter(doc["runs"])
    for n, b in enumerate(doc["boot"], 1):
        store(b["initial"], 120000)
        need(prev <= b["before"] <= b["ready"] <= b["initial"]["begin"])
        prev = b["initial"]["end"]
        for design in study.schedule(n):
            x = next(runs, None)
            need(x and all(x[k] == v for k, v in design.items()))
            prev = observe(x, prev, h2)
    need(next(runs, None) is None)


def metrics(rows):
    readers = [r for x in rows for r in x["readers"]]
    hits = [(x, r) for x in rows for r in x["readers"] if r["status"] == "ok"]
    waits = [r["done"] - r["woke"] for x, r in hits]
    times = [r["done"] - x["open"] for x, r in hits]
    ages = [r["done"] - x["quotes"][r["quote"] - 1]["end"] for x, r in hits]
    return {
        "eligible": sum(r["status"] != "high" for r in readers),
        "hits": len(hits),
        "late": sum(r["status"] == "late" for r in readers),
        "expired": sum(r["status"] == "expired" for r in readers),
        "requests": sum(r["asked"] is not None for r in readers),
        "carts": sum(len(x["quotes"]) for x in rows),
        "pushed": sum(r.get("pushAt") is not None for r in readers),
        "bytes": sum(r["rx"] + r["tx"] for r in readers),
        "wait": median(waits) if waits else None,
        "elapsed": median(times) if times else None,
        "age": median(ages) if ages else None,
    }


def report(doc, h2=False):
    audit(doc, h2)
    return {
        m: metrics([x for x in doc["runs"] if x["mode"] == m])
        for m in (stream if h2 else live).MODES
    }


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    for h2 in (False, True):
        print(json.dumps(report(frozen(h2), h2)))
