"""Measure private WooCommerce Store API traffic for each frozen relay candidate."""

import hashlib
import json
import sys
from contextlib import ExitStack
from pathlib import Path

from . import catch_renew_cart_wire as cart
from . import catch_renew_relay_cost as public

ROOT = public.lab.ROOT
PLAN = ROOT / "research/catch-renew-cart-plan.ko.md"
OUT = public.OUTPUT.with_name("catch-renew-cart.json")
TEMP = ROOT / "artifacts/renew-cart/observations.json"
PLAN_SHA = "0aa86e73235d608103f20f18caa9b5d5018e65bdfa01537a0f55daf565884348"
PIN = "2e89409c61bf2b04cc8bf6b11992b69d64059c5b8eb87a008307291e941669f2"
need, exact = public.need, public.exact
COLUMNS = [
    "case",
    "step",
    "profile",
    "sku",
    "unit",
    "fee",
    "total",
    "hello_rx",
    "hello_tx",
    "http",
]
FIELDS = [
    "status",
    "request_head",
    "request_body",
    "response_head",
    "gzip_body",
    "tls_rx",
    "tls_tx",
]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    rt = cart.runtime
    files = [
        PLAN,
        public.OUTPUT,
        public.lab.OUTPUT,
        public.__file__,
        cart.__file__,
        cart.wire.__file__,
        cart.wire.lab.__file__,
        cart.wire.meter.__file__,
        cart.quote_http.__file__,
        rt.__file__,
        rt.HERE / "turns_batch.php",
        rt.HERE / "bootstrap.php",
        rt.HERE / "fixture.php",
    ]
    pins = {str(Path(f).relative_to(ROOT)): sha(Path(f).read_bytes()) for f in files}
    need(pins[str(PLAN.relative_to(ROOT))] == PLAN_SHA)
    return pins | rt.PACKAGES


def inputs():
    docs = json.loads(public.lab.OUTPUT.read_bytes())
    public.review.verify(docs)
    raw = json.loads(public.OUTPUT.read_bytes())
    totals = public.check(raw, docs)
    tasks = []
    for doc in docs:
        for step, (msg, sample) in enumerate(public.steps(doc)):
            amounts = {
                b["sku"]: [b[k] for k in ("unit", "fee", "total")]
                for b in doc["oracle" if step else "bills"]
            }
            for ix, watch in enumerate(public.profiles(doc["t"], 100)):
                decision = public.choices(msg, sample, watch, doc["t"])
                need(not decision["orders"] and not decision["sent"])
                for sku in decision["check"]:
                    tasks.append([doc["case"], step, ix, sku, *amounts[sku]])
    for n in public.SIZES:
        for row in raw["rows"]:
            if row["profiles"] == n:
                exact(
                    sum(t[0] == row["case"] and t[2] < n for t in tasks),
                    row["candidates"],
                )
    exact(len(tasks), 519)
    return tasks, totals, docs[0]["versions"]


def measure(selected=None):
    tasks, _, versions = inputs()
    if selected is not None:
        tasks = selected
    data = {
        "sources": sources(),
        "versions": versions,
        "columns": COLUMNS,
        "fields": FIELDS,
        "rows": [],
    }
    with cart.store() as (ask, ids, port, key, log), cart.wire.tls() as ctx:
        exact(ask("versions"), versions)
        data["before"] = ask("orders")["count"]
        seen = set()
        for case in public.run.CASES:
            with ExitStack() as stack:
                guests = {}
                for task in tasks:
                    name, step, profile, sku, *expected = task
                    if name != case:
                        continue
                    if case == "fare" and step == 1 and data["rows"][-1][1] == 0:
                        exact(
                            ask("terms", threshold=95000, cost=4000),
                            {"fee": 4000, "minimum": 95000, "before_coupon": False},
                        )
                    hello = [0, 0]
                    if profile not in guests:
                        guest = guests[profile] = cart.Session(stack, ctx, port, key)
                        hello = [guest.hello["rx"], guest.hello["tx"]]
                    amounts, trace = guests[profile].check(sku, ids[sku], seen)
                    exact(amounts, expected)
                    data["rows"].append(
                        [name, step, profile, sku, *amounts, *hello, trace]
                    )
                    if len(seen) % 50 == 0:
                        print(case, step, len(seen), flush=True)
                for profile, guest in guests.items():
                    group = [
                        r for r in data["rows"] if r[0] == case and r[2] == profile
                    ]
                    for direction, index in (("rx", 0), ("tx", 1)):
                        exact(
                            guest.stats[direction],
                            sum(
                                r[7 + index] + sum(t[5 + index] for t in r[-1])
                                for r in group
                            ),
                        )
        calls = [json.loads(s) for s in log.read_text().splitlines()]
        data.update(
            guests=len(seen),
            callbacks=sum(c[0] for c in calls),
            requests=len(calls),
            sessions=calls[-1][-1],
            after=ask("orders")["count"],
        )
    return data


def validate(data, expected):
    tasks, totals, versions = expected
    required = {
        "sources": sources(),
        "versions": versions,
        "columns": COLUMNS,
        "fields": FIELDS,
        "guests": len(tasks),
        "requests": 3 * len(tasks),
        "callbacks": 3 * len(tasks),
        "sessions": len(tasks),
        "before": 0,
        "after": 0,
    }
    exact({k: v for k, v in data.items() if k != "rows"}, required)
    opened = set()
    for task, row in zip(tasks, data["rows"], strict=True):
        exact(row[:7], task)
        need(len(row) == 10)
        key = (row[0], row[2])
        if key in opened:
            exact(row[7:9], [0, 0])
        else:
            need(all(type(v) is int and 0 < v < 65536 for v in row[7:9]))
            opened.add(key)
        for index, (call, status) in enumerate(
            zip(row[9], (200, 200, 201), strict=True)
        ):
            need(
                len(call) == 7 and all(type(v) is int and 0 <= v < 65536 for v in call)
            )
            exact(call[0], status)
            _, head, body, header, gzip, rx, tx = call
            need(head > 0 and header > 0 and gzip > 0 and (body == 0) == (index == 0))
            exact([rx, tx], [head + body + 22, header + gzip + 22])
    result = {}
    for n in public.SIZES:
        rows = [r for r in data["rows"] if r[2] < n]
        calls = [c for r in rows for c in r[9]]
        hello = sum(r[7] + r[8] for r in rows)
        steady = sum(c[5] + c[6] for c in calls)
        result[n] = {
            "carts": len(rows),
            "connections": sum(r[7] > 0 for r in rows),
            "handshake": hello,
            "http": sum(sum(c[1:5]) for c in calls),
            "tls_warm": steady,
            "tls": hello + steady,
            "combined": {
                method: [cold + hello + steady, warm + steady]
                for method, (cold, warm) in totals[n].items()
            },
        }
    return result


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return validate(json.loads(raw), inputs())


def keep(unit, cap, hint):
    """A missing or inapplicable regional shipping hint cannot exclude a cart."""
    return not (type(hint) is int and 0 <= hint < 10**11 and unit + hint > cap)


def screen():
    """Exploratory replay. Select with public prices before comparing private bills."""
    from tools import offerwatch_catch_fare as fare

    read()
    docs = json.loads(public.lab.OUTPUT.read_bytes())
    rows = json.loads(OUT.read_bytes())["rows"]
    measurements = iter(rows)
    hello = {(r[0], r[2]): r[7] + r[8] for r in rows if r[7]}
    result = {}
    for doc in docs:
        views = list(public.review.grade.read_views(doc).values())[3:]
        first = None
        for step, ((msg, sample), view) in enumerate(
            zip(public.steps(doc), views, strict=True)
        ):
            offers = fare.snapshot(doc["ids"], view.raw)
            if first is None:
                first = offers
            for profile, watch in enumerate(public.profiles(doc["t"], 100)):
                for sku in public.choices(msg, sample, watch, doc["t"])["check"]:
                    item = offers[sku]
                    need(item["status"] == "timed")
                    unit, cap = item["unit"], watch[sku][1]
                    decisions = {
                        "all": True,
                        "fresh": keep(unit, cap, item["fee"]),
                        "stale": keep(unit, cap, first[sku]["fee"]),
                    }
                    row = next(measurements)
                    exact(row[:5], [doc["case"], step, profile, sku, unit])
                    for mode, include in decisions.items():
                        r = result.setdefault(
                            mode,
                            {
                                "eligible": 0,
                                "checks": 0,
                                "missed": 0,
                                "lost_pairs": set(),
                                "active": set(),
                                "tls": 0,
                            },
                        )
                        valid = row[6] <= cap
                        r["eligible"] += int(valid)
                        r["checks"] += int(include)
                        pair = (row[0], profile, sku)
                        if include:
                            key = pair[:2]
                            if key not in r["active"]:
                                # A shifted first cart still needs one handshake.
                                r["tls"] += hello[key]
                            r["active"].add(key)
                            r["tls"] += sum(c[5] + c[6] for c in row[-1])
                        elif valid:
                            r["missed"] += 1
                            r["lost_pairs"].add(pair)
    need(next(measurements, None) is None)
    for r in result.values():
        for key in ("active", "lost_pairs"):
            r[key] = len(r[key])
    return result


def main(args):
    if args == ["--measure"]:
        need(not TEMP.exists())
        data = measure()
        with TEMP.open("xb") as f:
            f.write(public.run.w.encode(data).encode())
        report = validate(data, inputs())
    elif args == ["--assemble"]:
        raw = TEMP.read_bytes()
        need(sha(raw) == PIN)
        report = validate(json.loads(raw), inputs())
        with OUT.open("xb") as f:
            f.write(raw)
    elif args == ["--screen"]:
        report = screen()
    elif not args:
        report = read()
    else:
        raise ValueError("Use --measure, --assemble, --screen or no arguments")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
