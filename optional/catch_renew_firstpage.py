"""Check Chromium and WooCommerce FirstPage trials offline, including cart and body evidence."""

import hashlib
import json
from math import ceil
from statistics import mean, median

from . import catch_renew_firstpage_capture as capture
from . import catch_renew_firstpage_single as single

OUT = capture.ROOT / "results/catch-renew-firstpage.json"
PINS = {
    capture.OUT: "e5e7b801c424d85a4b29cd7a184a1100e019bd4fa146b45d98565e7bd2c595ce",
    single.OUT: "ec85f0a81cd0e5cf3c80cdb11d73c635f88d5189c4a31cc76ac6f689a4ab4e7f",
}
ARMS = capture.ARMS
LIMIT = 350
DEADLINES = (150, 250, 300, LIMIT, 400, 500, 700, 1000)
integer = capture.woo.integer


def need(condition):
    if not condition:
        raise ValueError("Inconsistent FirstPage measurement")


def size(data):
    return len(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())


def pages(row, arm):
    """Reconstruct the JS response lengths from the 101 generated public SKU updates."""
    if arm == "html":
        return [("html", len(row["batch"]["html"].encode()))]
    if arm == "json":
        return [("json", size({"price": 105000, "currency": "KRW"}))]
    items = [[f"OW-X{i:03}", 105000] for i in range(1, 101)]
    items.insert(row["rank"] - 1, ["OW-D", 105000])
    limit = 101 if arm == "compact" else 20
    out = []
    for offset in range(0, row["rank"], limit):
        url = "all" if arm == "compact" else f"page/{offset}"
        payload = {
            "snapshot": row["snapshot"],
            "offset": offset,
            "count": 101,
            "items": items[offset : offset + limit],
        }
        out.append((url, size(payload)))
        if arm == "first":
            break
    return out


def check_arm(row, arm):
    observed = row["arms"][arm]
    state = row["state"]
    need(isinstance(observed, dict))
    need(isinstance(observed.get("trace"), list))
    need(type(observed.get("pages")) is int and type(observed.get("bytes")) is int)
    if state == "off":
        need(observed == {"ms": None, "bytes": 0, "pages": 0, "trace": []})
        return
    trace = pages(row, arm)
    need(observed["pages"] == len(trace))
    keys = {"ms", "bytes", "pages", "trace", "reason"}
    incomplete = arm == "first" and row["rank"] > 20
    need(observed["reason"] == ("incomplete" if incomplete else "recheck"))
    duration = 0
    if not incomplete:
        keys.add("quote")
        need(isinstance(observed.get("quote"), dict))
        quote = observed["quote"]
        capture.woo.gate.verify("quote", quote)
        integer(quote["units"], 1, 1)
        amount = 105000 + row["batch"]["fee"] if state != "stock" else None
        need(
            quote
            == {
                "begin": quote["begin"],
                "end": quote["end"],
                "sku": "OW-D",
                "units": 1,
                "currency": "KRW",
                "status": 400 if state == "stock" else 201,
                "version": 0,
                "amount": amount,
            }
        )
        need(quote["begin"] >= row["batch"]["published"])
        trace.append(("cart", size(quote)))
        duration = quote["end"] - quote["begin"]
    need(len(trace) == len(observed["trace"]))
    previous = 0
    for (url, count), sample in zip(trace, observed["trace"], strict=True):
        need(len(sample) == 3 and sample[:2] == [url, count])
        delay = row["lag"] + (duration if url == "cart" else 0)
        previous = integer(sample[2], previous + delay, 60000)
    need(observed["bytes"] == sum(n for _, n in trace))
    if not incomplete and state == "ok":
        keys.add("text")
        need(observed.get("text") == f"{arm} · OW-D · 1개 · 110,000원")
        integer(observed["ms"], previous, 60000)
    else:
        need(observed["ms"] is None)
    need(set(observed) == keys)


def recording_sources(module):
    # The lab serialized each returned page immediately. The kit also isolates
    # nested arrays against mutation by direct, in-process callers.
    result = module.sources()
    name = "tools/offerwatch_renew_firstpage.js"
    kit = (capture.ROOT / name).read_bytes()
    line = b"items: copy.slice(offset, offset + size).map((row) => [...row]),"
    need(kit.count(line) == 1)
    measured = kit.replace(line, b"items: copy.slice(offset, offset + size),")
    result[name] = hashlib.sha256(measured).hexdigest()
    return result


def verify(doc, module):
    need(
        set(doc) == {"runtime", "sources", "rows"}
        and doc["sources"] in (recording_sources(module), module.sources())
    )
    need(
        doc["runtime"]
        == {"op": "ready", "browser": "153.0.8010.12", "node": "v24.19.0"}
    )
    design = [case for shop in (1, 2) for case in capture.design(shop)]
    need(len(doc["rows"]) == len(design) == 30)
    last = 0
    for case, row in zip(design, doc["rows"], strict=True):
        need(set(row) == set(case) | {"batch", "arms"})
        need(all(type(row[k]) is type(v) and row[k] == v for k, v in case.items()))
        need(row["limit"] == LIMIT)
        need(list(row["arms"]) == case["order"])
        b = row["batch"]
        need(set(b) == {"start", "saved", "published", "html", "price", "fee"})
        need(
            b["price"] == 105000
            and b["fee"] == (5001 if row["state"] == "fee" else 5000)
        )
        for key in ("start", "saved", "published"):
            last = integer(b[key], last, 10**14)
        capture.woo.gate.cold.verify(
            "read",
            {
                "begin": b["saved"],
                "end": b["published"],
                "html": b["html"],
                "amount": b["price"],
            },
        )
        for arm in ARMS:
            check_arm(row, arm)
        # Both setups serialize the merchant's cart. Only simultaneous fetches can reorder.
        quotes = [a["quote"] for a in row["arms"].values() if "quote" in a]
        if module is capture:
            quotes.sort(key=lambda q: q["begin"])
        for quote in quotes:
            need(quote["begin"] >= last)
            last = quote["end"]


def delay(row):
    return row["batch"]["published"] - row["batch"]["saved"]


def hit(row, arm, cutoff=LIMIT, *, from_save=False):
    ms = row["arms"][arm]["ms"]
    return ms is not None and ms + (delay(row) if from_save else 0) < cutoff


def hits(rows, arm, cutoff=LIMIT, *, from_save=False):
    return sum(hit(r, arm, cutoff, from_save=from_save) for r in rows)


def paired(rows, a, b):
    """Keep wins and losses separate when different trials cross the deadline."""
    pairs = [(hit(r, a), hit(r, b)) for r in rows]
    return {
        "both": pairs.count((True, True)),
        f"{a}_only": pairs.count((True, False)),
        f"{b}_only": pairs.count((False, True)),
        "neither": pairs.count((False, False)),
    }


def stats(values):
    times = sorted(values)
    return {
        "n": len(times),
        "mean": round(mean(times), 3),
        "median": median(times),
        "p95": times[ceil(0.95 * len(times)) - 1],
        "max": times[-1],
    }


def traffic(arms):
    return {
        "gets": sum(len(a["trace"]) for a in arms),
        "carts": sum("quote" in a for a in arms),
        "bytes": sum(a["bytes"] for a in arms),
        "displayed": sum(a["ms"] is not None for a in arms),
    }


def report_arm(rows, arm):
    observations = [r["arms"][arm] for r in rows]
    visible = [
        (a["ms"], delay(r))
        for r, a in zip(rows, observations, strict=True)
        if a["ms"] is not None
    ]
    fetch = [ms for ms, _ in visible]
    save = [ms + wait for ms, wait in visible]
    volume = traffic(observations)
    return volume | {
        "eligible": len(rows),
        "missing": len(rows) - len(visible),
        "late": sum(ms >= LIMIT for ms in fetch),
        "at_limit": fetch.count(LIMIT),
        "on_time": hits(rows, arm),
        "save_upper": hits(rows, arm, from_save=True),
        "mean_gets": round(volume["gets"] / len(rows), 3),
        "mean_bytes": round(volume["bytes"] / len(rows), 3),
        "fetch_to_display_ms": stats(fetch),
        "save_to_display_estimate_ms": stats(save),
        "cart_ms": stats(
            a["quote"]["end"] - a["quote"]["begin"]
            for a in observations
            if "quote" in a
        ),
        "deadline_hits": {str(d): hits(rows, arm, d) for d in DEADLINES},
        "deadline_save_upper": {
            str(d): hits(rows, arm, d, from_save=True) for d in DEADLINES
        },
    }


def group(rows):
    return {
        "eligible": len(rows),
        "mean_save_to_publication_ms": round(mean(delay(r) for r in rows), 3),
        "on_time": {k: hits(rows, k) for k in ARMS},
        "save_upper": {k: hits(rows, k, from_save=True) for k in ARMS},
    }


def summary(doc, module=capture):
    verify(doc, module)
    rows = doc["rows"]
    valid = [r for r in rows if r["state"] == "ok"]
    return {
        "cases": len(rows),
        "updates": 101 * len(rows),
        "trials": len(rows) * len(ARMS),
        "traffic_all": traffic([a for r in rows for a in r["arms"].values()]),
        "controls": {
            state: traffic(
                [a for r in rows if r["state"] == state for a in r["arms"].values()]
            )
            for state in ("off", "stock", "fee")
        },
        "eligible": len(valid),
        "batch_ms": stats(r["batch"]["published"] - r["batch"]["start"] for r in valid),
        "save_to_publication_ms": stats(delay(r) for r in valid),
        "wait_alone_at_or_over_limit": sum(delay(r) >= LIMIT for r in valid),
        "arms": {k: report_arm(valid, k) for k in ARMS},
        "paired_on_time": {
            f"{a}_{b}": paired(valid, a, b)
            for a, b in (("html", "json"), ("drain", "compact"), ("first", "compact"))
        },
        "breakdown": {
            field: {
                str(v): group([r for r in valid if r[field] == v])
                for v in sorted({r[field] for r in valid})
            }
            for field in ("lag", "rank", "shop")
        },
    }


def replay():
    report = {
        "cutoff_ms_exclusive": LIMIT,
        "save_upper_assumption": "Zero delay from completed batch to fetch start. Timing statistics for displayed cards only.",
    }
    for name, module in (("concurrent", capture), ("single", single)):
        raw = module.OUT.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        need(digest == PINS[module.OUT])
        report[name] = {"evidence": digest} | summary(json.loads(raw), module)
    return report


def frozen():
    result = replay()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
