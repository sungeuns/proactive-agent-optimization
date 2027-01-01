"""Free Devnet target-price mail creation in an isolated CLI store. No mail delivery."""

import argparse
import hashlib
import io
import json
import os
import secrets
import subprocess
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from pao.core import require

from . import runtime as rt

ARCHIVE = rt.LAB / "price-alerts.zip"
SHA = "502cdf4288d23f6dcf23dc900cd2d0ca5a48021ca73a7e71f66126237a4eb9f3"
URL = "https://downloads.wordpress.org/plugin/price-alerts.1.2.0.zip"
RESULT = rt.ROOT / "results/devnet.json"
VALUES = (95000, 95001, 99999, 100000, 100001, 109999, 110000, 110001)
COUNTRIES = ("KR", "JP")
TARGETS = (100000, 110000)
MAIN = {f"{k}{i}": price for k in "DS" for i, price in enumerate(VALUES)}
EXTRA = ("WAIT", "STOCK", "SHIP", "CHANGE", "LATE")
ALL = (*MAIN, *EXTRA)
DURATION = 45


@contextmanager
def store():
    require(os.getuid() != 0)
    raw = ARCHIVE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA)
    base, exe, php = rt.binaries()
    with tempfile.TemporaryDirectory(prefix="ow-wc-", dir="/tmp") as tmp:
        dest = Path(tmp)
        rt.unpack(dest)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            z.extractall(dest / "wordpress/wp-content/plugins")
        src = (rt.HERE / "bootstrap.php").read_text()
        mark = "if ($role==='dates')"
        require(src.count(mark) == 1)
        src = src.replace(
            mark, "if ($role==='devnet') require __DIR__.'/devnet.php';\n" + mark
        )
        root = str(rt.HERE).replace("\\", "\\\\").replace("'", "\\'")
        entry = dest / "bootstrap.php"
        entry.write_text(src.replace("__DIR__", "'" + root + "'"))
        env = rt.cli_env(dest, base)
        with rt.database(dest, base, exe, env) as secret:
            env = env | {
                "OW_DB_PASS": secret,
                "OW_LAB": tmp,
                "OW_SALT": secrets.token_hex(48),
            }
            args = [
                *php,
                "-d",
                "memory_limit=512M",
                "-d",
                "max_execution_time=45",
                "-d",
                "display_errors=stderr",
                "-d",
                "sendmail_path=/bin/false",
                "-d",
                "allow_url_fopen=0",
                "-d",
                "date.timezone=UTC",
            ]

            def call(role, **data):
                p = subprocess.run(
                    [*args, entry, role],
                    input=json.dumps(data).encode(),
                    stdout=subprocess.PIPE,
                    cwd=dest,
                    env=env,
                    timeout=60,
                    check=True,
                )
                return json.loads(p.stdout)

            call("install", zone="UTC")
            call("activate")
            yield call


def op(call, action, **record):
    out = call("devnet", op=action, **record)
    if out["unclassified"]:
        raise ValueError(
            f"Unreadable synthetic mail in {action}: {out['unclassified']}"
        )
    if action == "run":
        require(out["result"] == {"runs": 1})
        return sorted(out["messages"])
    require(not out["messages"])
    return out["result"]


def setup(call):
    version = op(call, "activate")
    ids = call(
        "seed", items=[{"sku": sku, "price": 150000} for sku in ALL], before_coupon=True
    )["ids"]
    require(call("zones", op="setup") == {"created": True})
    terms = {
        cc: call("zones", op="set", country=cc, before_coupon=cc == "KR")
        for cc in COUNTRIES
    }
    count = op(call, "register")["count"]
    require(count == 4 * len(ALL))
    return {k: ids[k] for k in ALL}, {
        "plugin": version,
        "terms": terms,
        "registrations": count,
        "versions": call("versions"),
        "sha256": SHA,
        "url": URL,
    }


def cart(call, ids, sku, cc):
    addr = (
        {} if cc == "KR" else {"country": "JP", "postcode": "1000001", "state": "JP13"}
    )
    return call("rest", id=ids[sku], coupon="save10", **addr)


def measure(edge=False):
    with store() as call:
        ids, data = setup(call)
        print("registered", data["registrations"], flush=True)
        snapshots = {}
        batches = {}
        quotes = {}
        start = time.monotonic_ns()

        def stamp():
            return (time.monotonic_ns() - start) // 1_000_000

        def inspect(key):
            snapshots[key] = op(call, "inspect")

        def quote(key, skus):
            pairs = [(s, c) for s in skus for c in COUNTRIES]
            with ThreadPoolExecutor(max_workers=3) as pool:
                rows = pool.map(lambda pair: cart(call, ids, *pair), pairs)
                quotes[key] = {
                    f"{s}-{c}": row for (s, c), row in zip(pairs, rows, strict=True)
                }

        def select(key, skus):
            row = {"skus": list(skus), "begin": stamp()}
            row.update(op(call, "notify", skus=list(skus)))
            row["selected_ms"] = stamp()
            batches[key] = row

        def run(key):
            row = batches[key]
            row["worker_ms"] = stamp()
            row["messages"] = op(call, "run")
            row["finish_ms"] = stamp()
            row["repeat"] = op(call, "run")
            print(key, row["selected"], row["queued"], len(row["messages"]), flush=True)

        inspect("baseline")
        select("regular", ALL)
        run("regular")
        direct = {s: v for s, v in MAIN.items() if s.startswith("D")}
        scheduled = {s: v for s, v in MAIN.items() if s.startswith("S")}
        op(call, "update", changes=direct)
        inspect("direct")
        select("direct", direct)
        run("direct")
        quote("direct", direct)
        inspect("direct_done")
        op(call, "update", changes={s: 100000 for s in EXTRA if s != "LATE"})
        select("shipping", ["SHIP"])
        run("shipping")
        quote("shipping", ["SHIP"])
        data["new_terms"] = call("zones", op="set", country="JP", before_coupon=True)
        quote("new_terms", ["SHIP"])
        inspect("new_terms")
        data["shipping_idle"] = op(call, "run")
        select("reselected", ["SHIP"])
        run("reselected")
        call("zones", op="set", country="JP", before_coupon=False)
        controls = ["WAIT", "STOCK", "CHANGE"]
        select("held", controls)
        op(
            call,
            "update",
            changes={"WAIT": 150000, "STOCK": 100000, "CHANGE": 95000},
            stock=False,
        )
        inspect("held")
        run("held")
        quote("held", controls)
        inspect("held_done")
        op(call, "update", changes={"WAIT": 100000, "STOCK": 100000}, stock=True)
        data["returned_idle"] = op(call, "run")
        select("returned", ["WAIT", "STOCK"])
        run("returned")
        inspect("returned")
        timing = op(
            call, "update", changes=scheduled | {"LATE": 100000}, duration=DURATION
        )
        inspect("planned")
        select("early", [*scheduled, "LATE"])
        run("early")
        require(time.time() < timing["start"])
        time.sleep(max(0, timing["start"] + (0.1 if edge else 1.1) - time.time()))
        window = {"duration": DURATION}

        def relative():
            return int((time.time() - timing["start"]) * 1000)

        window["tick"] = relative()
        call("window", tick=True)
        inspect("scheduled")
        select("scheduled", scheduled)
        run("scheduled")
        quote("scheduled", scheduled)
        window["quoted"] = relative()
        select("late", ["LATE"])
        window["selected"] = relative()
        require(window["selected"] < DURATION * 1000)
        time.sleep(max(0, timing["end"] + 1.1 - time.time()))
        window["end_tick"] = relative()
        call("window", tick=True)
        inspect("ended")
        run("late")
        inspect("late_done")
        op(call, "update", changes={"LATE": 100000})
        data["reopened_idle"] = op(call, "run")
        select("reopened", ["LATE"])
        run("reopened")
        inspect("final")
        return data | {
            "orders": call("orders")["count"],
            "window": window,
            "batches": batches,
            "snapshots": snapshots,
            "quotes": quotes,
        }


def labels(skus):
    return {
        f"{s}-{cc}-{target}" for s in skus for cc in COUNTRIES for target in TARGETS
    }


def predicted(price, terms):
    net = price - 10000
    basis = price if terms["before_coupon"] else net
    fee = terms["fee"] if basis < terms["minimum"] else 0
    return net + fee


def score(d):
    """The same 32 active products/regions under each target. Each arm uses its own signal."""
    events = {}
    for key in ("direct", "scheduled"):
        data = d["batches"][key]
        for product in data["skus"]:
            price, stock = d["snapshots"][key]["products"][product]
            for cc in COUNTRIES:
                label = product + "-" + cc
                quote = d["quotes"][key][label]
                arrivals = [
                    t for t in TARGETS if [f"{label}-{t}", price] in data["messages"]
                ]
                estimate = predicted(price, d["terms"][cc])
                events[label] = (
                    quote["status"] == "ready" and quote["total"] <= 100000,
                    arrivals,
                    stock and estimate <= 100000,
                )

    def count(items):
        good = sum(events[i][0] for i in items)
        return {
            "checks": len(items),
            "valid": good,
            "over": len(items) - good,
            "missed": sum(v[0] for v in events.values()) - good,
        }

    summary = {"all": count(events)}
    for t in TARGETS:
        signals = [i for i, v in events.items() if t in v[1]]
        summary[str(t)] = count(signals)
        summary[f"rule-{t}"] = count([i for i in signals if events[i][2]])
    return summary


def verify_setup(d):
    require(d["registrations"] == 84 and d["orders"] == 0)
    require(
        d["sha256"] == SHA and d["url"] == URL and d["plugin"] == {"version": "1.2.0"}
    )
    require(
        d["versions"]["wordpress"] == "7.2"
        and d["versions"]["woocommerce"] == "11.4.1"
        and d["versions"]["timezone"] == "UTC"
    )
    require(
        d["terms"]
        == {
            c: {"before_coupon": c == "KR", "minimum": 100000, "fee": 15000}
            for c in COUNTRIES
        }
    )


def verify(d, edge=False):
    verify_setup(d)
    require(d["new_terms"] == d["terms"]["KR"])
    require(d["shipping_idle"] == d["reopened_idle"] == d["returned_idle"] == [])
    window = d["window"]
    require(
        window["duration"] == DURATION
        and 0
        <= window["tick"]
        <= window["quoted"]
        <= window["selected"]
        < DURATION * 1000
        and window["end_tick"] >= (DURATION + 1) * 1000
        and (window["tick"] < 1000) == edge
    )
    snapshots = d["snapshots"]
    require(
        set(snapshots)
        == {
            "baseline",
            "direct",
            "direct_done",
            "new_terms",
            "held",
            "held_done",
            "returned",
            "planned",
            "scheduled",
            "ended",
            "late_done",
            "final",
        }
    )
    for snap in snapshots.values():
        require(
            set(snap["products"]) == set(ALL) and set(snap["statuses"]) == labels(ALL)
        )
    require(set(snapshots["baseline"]["statuses"].values()) == {"assigned"})
    require(snapshots["baseline"]["products"] == {k: [150000, True] for k in ALL})
    direct = {s: v for s, v in MAIN.items() if s.startswith("D")}
    scheduled = {s: v for s, v in MAIN.items() if s.startswith("S")}
    for k in ("direct", "direct_done"):
        require(
            snapshots[k]["products"]
            == snapshots["baseline"]["products"]
            | {s: [v, True] for s, v in direct.items()}
        )
    for k, values in [
        ("planned", {s: 150000 for s in (*scheduled, "LATE")}),
        ("scheduled", scheduled | {"LATE": 100000}),
        ("ended", {s: 150000 for s in (*scheduled, "LATE")}),
    ]:
        require(
            all(
                snapshots[k]["products"][s] == [price, True]
                for s, price in values.items()
            )
        )
    require(snapshots["held"]["products"]["WAIT"] == [150000, True])
    require(snapshots["held"]["products"]["STOCK"] == [100000, False])
    require(snapshots["held"]["products"]["CHANGE"] == [95000, True])
    require(snapshots["new_terms"]["products"]["SHIP"] == [100000, True])
    require(snapshots["final"]["products"]["LATE"] == [100000, True])
    require(
        all(
            snapshots["returned"]["products"][s] == [100000, True]
            for s in ["WAIT", "STOCK"]
        )
    )

    groups = {
        "regular": ALL,
        "direct": direct,
        "shipping": ["SHIP"],
        "reselected": ["SHIP"],
        "held": ["WAIT", "STOCK", "CHANGE"],
        "returned": ["WAIT", "STOCK"],
        "early": [*scheduled, "LATE"],
        "scheduled": scheduled,
        "late": ["LATE"],
        "reopened": ["LATE"],
    }
    require(set(d["batches"]) == set(groups))
    previous = 0
    for mode, skus in groups.items():
        b = d["batches"][mode]
        require(
            previous
            <= b["begin"]
            <= b["selected_ms"]
            <= b["worker_ms"]
            <= b["finish_ms"]
        )
        previous = b["finish_ms"]
        require(b["skus"] == list(skus) and b["selected"] == 4 * len(skus))
        entries = labels(skus)
        require(0 <= len(b["messages"]) <= b["queued"] <= b["selected"])
        require(b["repeat"] == [])
        recipients = set()
        for row, price in b["messages"]:
            require(
                row in entries
                and row not in recipients
                and 0 < price <= int(row.rsplit("-", 1)[1])
            )
            recipients.add(row)
        if mode in ("direct", "scheduled"):
            prices = direct if mode == "direct" else scheduled
            expected = sorted(
                [entry, prices[entry.split("-")[0]]]
                for entry in entries
                if prices[entry.split("-")[0]] <= int(entry.split("-")[-1])
            )
            if mode == "scheduled" and edge:
                require(b["queued"] == 0)
            else:
                require(b["messages"] == expected and b["queued"] == len(expected))
            ready = {i for i in entries if snapshots[mode]["statuses"][i] == "pending"}
            require(ready == ({e for e, _ in expected} if mode == "direct" else set()))
        elif mode in ("regular", "early"):
            require(b["queued"] == 0)
        elif mode == "late":
            require(b["queued"] == (0 if edge else 4) and b["messages"] == [])
        elif mode == "held":
            require(b["queued"] == 12)
            require(
                b["messages"]
                == sorted(
                    [e, 95000 if e.startswith("CHANGE-") else 100000]
                    for e in entries
                    if not e.startswith("WAIT-")
                )
            )
        else:
            require(b["queued"] == len(entries))
            require(b["messages"] == sorted([e, 100000] for e in entries))
    carts = {
        "direct": direct,
        "scheduled": scheduled,
        "shipping": {"SHIP": 100000},
        "new_terms": {"SHIP": 100000},
        "held": {"WAIT": 150000, "STOCK": 100000, "CHANGE": 95000},
    }
    require(set(d["quotes"]) == set(carts))
    for group, items in carts.items():
        require(
            set(d["quotes"][group]) == {s + "-" + c for s in items for c in COUNTRIES}
        )
        for sku, price in items.items():
            for cc in COUNTRIES:
                record = d["quotes"][group][sku + "-" + cc]
                if sku == "STOCK":
                    require(
                        record["status"] == "unavailable"
                        and record["count"] == 0
                        and record["coupon_applied"] is False
                        and all(
                            v is None
                            for k, v in record.items()
                            if k not in {"status", "count", "coupon_applied"}
                        )
                    )
                    continue
                terms = (
                    d["new_terms"]
                    if group == "new_terms" and cc == "JP"
                    else d["terms"][cc]
                )
                total = predicted(price, terms)
                require(
                    record
                    == {
                        "status": "ready",
                        "sku": sku,
                        "currency": "KRW",
                        "decimals": 0,
                        "count": 1,
                        "coupon_applied": True,
                        "shipping": total - price + 10000,
                        "discount": 10000,
                        "tax": 0,
                        "total": total,
                    }
                )


EDGE = RESULT.with_name("devnet-edge.json")
CLOCK = RESULT.with_name("devnet-clock.json")


def measure_clock():
    with store() as call:
        ids, d = setup(call)
        w = op(call, "boundary")
        t = w.pop("start")
        d["boundary"] = w
        rows = {}

        def ms():
            return int((time.time() - t) * 1000)

        def stamp(k):
            rows[k] = {"ms": ms(), "prices": op(call, "compare")}
            print(k, rows[k]["ms"], flush=True)

        def queue(k, skus):
            rows[k]["request"] = op(call, "notify", skus=skus)
            rows[k]["queued_ms"] = ms()

        def work(k):
            rows[k]["worker_ms"] = ms()
            rows[k]["messages"] = op(call, "run")
            rows[k]["done"] = ms()

        def checkout(k, a, b):
            rows[k]["carts"] = {s: cart(call, ids, s, "KR") for s in (a, b)}
            rows[k]["cart_ms"] = ms()

        stamp("early")
        queue("early", [f"D{i}" for i in range(8)])
        work("early")
        checkout("early", "D0", "D4")
        call("window", tick=True)
        stamp("recovered")
        queue("recovered", [f"D{i}" for i in range(4, 8)])
        work("recovered")
        stamp("selected")
        queue("selected", [f"S{i}" for i in range(8)])
        require(ms() < 60000)
        time.sleep(max(0, t + 60.1 - time.time()))
        require(op(call, "close") == {"events": 4})
        stamp("expired")
        work("expired")
        checkout("expired", "S0", "S4")
        call("window", tick=True)
        stamp("corrected")
        d["events"] = rows
        d["orders"] = call("orders")["count"]
        return d


def verify_clock(d):
    verify_setup(d)
    w = d["boundary"]
    require(len(w["specific"]) == 4)
    timings = [w["before"], w["after"], *w["specific"]]
    require(timings == sorted(timings) and timings[0] >= 0 and timings[-1] < 1000)
    rows = d["events"]
    require(set(rows) == {"early", "recovered", "selected", "expired", "corrected"})
    early, recovered, selected, expired, corrected = (
        rows[k] for k in ["early", "recovered", "selected", "expired", "corrected"]
    )
    require(
        timings[-1]
        <= early["ms"]
        <= early["queued_ms"]
        <= early["worker_ms"]
        <= early["done"]
        <= early["cart_ms"]
        <= recovered["ms"]
        <= recovered["queued_ms"]
        <= recovered["worker_ms"]
        <= recovered["done"]
        <= selected["ms"]
        <= selected["queued_ms"]
        < 60000
        <= expired["ms"]
        <= expired["worker_ms"]
        <= expired["done"]
        <= expired["cart_ms"]
        <= corrected["ms"]
    )
    for sku in MAIN:
        full = [150000] * 3
        low = [100000] * 3
        require(
            early["prices"][sku]
            == (
                low
                if sku.startswith("D") and int(sku[1]) < 4
                else [100000, 150000, 150000]
            )
        )
        require(recovered["prices"][sku] == selected["prices"][sku] == low)
        require(
            expired["prices"][sku]
            == (
                full
                if sku.startswith("S") and int(sku[1]) >= 4
                else [150000, 100000, 100000]
            )
        )
        require(corrected["prices"][sku] == full)
    require(early["request"] == {"selected": 32, "queued": 16})
    require(recovered["request"] == {"selected": 16, "queued": 16})
    require(selected["request"] == {"selected": 32, "queued": 32})
    for k, group in (
        (early, ["D0", "D1", "D2", "D3"]),
        (recovered, ["D4", "D5", "D6", "D7"]),
        (expired, ["S0", "S1", "S2", "S3"]),
    ):
        require(k["messages"] == sorted([label, 100000] for label in labels(group)))
    for k, skus, total in (
        (early, ("D0", "D4"), 90000),
        (expired, ("S0", "S4"), 140000),
    ):
        require(set(k["carts"]) == set(skus))
        for sku in skus:
            require(
                k["carts"][sku]
                == {
                    "count": 1,
                    "coupon_applied": True,
                    "currency": "KRW",
                    "decimals": 0,
                    "discount": 10000,
                    "shipping": 0,
                    "sku": sku,
                    "status": "ready",
                    "tax": 0,
                    "total": total,
                }
            )


def canonical(d):
    return (json.dumps(d, sort_keys=True, indent=2) + "\n").encode()


def load_checked(path):
    raw = path.read_bytes()
    d = json.loads(raw)
    require(canonical(d) == raw)
    if path == CLOCK:
        verify_clock(d)
    else:
        verify(d, edge=path == EDGE)
    return d


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", choices=["edge", "later", "clock"])
    args = parser.parse_args()
    files = {"edge": EDGE, "later": RESULT, "clock": CLOCK}
    if args.measure:
        target = files[args.measure]
        require(not target.exists())
        sample = measure_clock() if target == CLOCK else measure(edge=target == EDGE)
        if target == CLOCK:
            verify_clock(sample)
        else:
            verify(sample, edge=target == EDGE)
        with target.open("xb") as f:
            f.write(canonical(sample))
    for name, path in files.items():
        if not args.measure or args.measure == name:
            observed = load_checked(path)
            if path == CLOCK:
                print(
                    name,
                    {
                        k: len(v["messages"])
                        for k, v in observed["events"].items()
                        if "messages" in v
                    },
                )
            else:
                print(name, score(observed))
