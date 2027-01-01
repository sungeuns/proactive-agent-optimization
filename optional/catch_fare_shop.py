"""Reprice guest shipping on unchanged items in a private WooCommerce store."""

import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_fare as fare

from . import catch_notice_shop as big
from . import catch_pool as live

lab, batch, need, exact, w = live.lab, live.batch, live.need, live.exact, live.w
ROOT, SKUS = live.ROOT, big.SKUS
FILE = ROOT / "results/measured/catch-fare-shop.json"
PLAN = ROOT / "research/catch-fare-plan.ko.md"
PHP = Path(__file__).with_name("catch_fare.php")
HELPER = ROOT / "tools/offerwatch_catch_fare.php"
LEVELS = [96000, 96000, 95000, 96000, 94100, 96000, 85100, 96000]
replace = lab.ledger.fixture.replace


def worker():
    raw = replace(
        live.prior.worker(),
        b"'notice','pins'",
        b"'tune','farecookie','farelist','build','notice','pins'",
    )
    raw = replace(raw, b"^window [1-6]$", b"^window ([1-6]|1[0-9][0-9]|200)$")
    return replace(
        raw,
        b"$data = ow_fresh_list($op);",
        b"require $lab.'/fare.php'; $data = ow_fare_run($op);",
    )


def windows():
    raw = replace(
        lab.window.FIXTURE.read_bytes(),
        b"^window ([1-6])$",
        b"^window ([1-6]|1[0-9][0-9]|200)$",
    )
    return replace(
        raw,
        b"$fee===4000",
        b"""in_array($fee,[0,4000],true)
            && count($basket['shipping_rates'])===1 && count($basket['shipping_rates'][0]['shipping_rates'])===1
            && $basket['shipping_rates'][0]['shipping_rates'][0]['selected']===true
            && $basket['shipping_rates'][0]['shipping_rates'][0]['method_id']===($fee?'flat_rate':'free_shipping')""",
    )


class Store(live.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        for name, path in (
            ("fare-helper.php", HELPER),
            ("build.php", big.PHP),
            ("fare.php", PHP),
        ):
            with (site.root / name).open("xb") as out:
                out.write(path.read_bytes())
        with patch.object(lab.window, "FIXTURE", self.new_window(site)):
            super().__init__(site, stack)

    @staticmethod
    def new_window(site):
        path = site.root / "fare-window.php"
        with path.open("xb") as out:
            out.write(windows())
        return path

    def tune(self, minimum):
        (self.lab / "fare.limit").write_text(str(minimum))
        exact(self._call("tune"), minimum)

    def allow(self, ids):
        with (self.lab / "fare-approved.json").open("xb") as out:
            out.write(w.encode({str(i): s for s, i in ids.items()}).encode())
        (self.lab / "current.query").write_bytes(
            fare.path(ids).partition("?")[2].encode()
        )

    def listing(self, op="farelist"):
        start = lab.now()
        length = self._call(op)
        path = self.lab / "fare-body.json"
        raw = path.read_bytes()
        path.unlink()
        need(length == len(raw) <= 131072)
        return {"raw": raw.decode(), "start": start, "end": lab.now()}

    def cart(self, sku):
        need(sku in SKUS or sku in live.SKUS)
        return self._call("window " + sku[3:])


@contextmanager
def store():
    body = worker()
    with (
        patch.object(lab, "worker", lambda: body),
        patch.object(lab, "Store", Store),
        lab.store() as site,
    ):
        yield site


def pins():
    return {
        "base": live.pins(),
        "files": [
            batch.prev.trial.digest(p)
            for p in (PLAN, PHP, HELPER, __file__, big.PHP, fare.__file__)
        ],
        "worker": lab.digest(worker()),
        "windows": lab.digest(windows()),
    }


def amounts(bills):
    return {b["sku"]: {k: b[k] for k in ("unit", "fee")} for b in bills}


def changed(ids, view, bills):
    items = fare.snapshot(ids, view["raw"].encode())
    return [
        s
        for s, state in fare.changes(items, amounts(bills)).items()
        if state == "recheck"
    ]


def take():
    out = {"sources": pins(), "rounds": []}
    with store() as site:
        seed = big.Store.seed_products(site)
        ids = seed["ids"]
        out.update(seed=seed)
        site.allow(ids)
        site.tune(0)
        out["unsupported"] = site.listing()
        site.tune(96000)
        out["cookie"] = site.listing("farecookie")
        old = []
        for i, level in enumerate(LEVELS):
            site.tune(level)
            view = site.listing()
            chosen = changed(ids, view, old) if old else []
            row = {"level": level, "view": view}
            for key, skus in [("partial", chosen), ("full", SKUS)][
                :: 1 if i % 2 else -1
            ]:
                start = time.monotonic_ns()
                bills = list(site.jobs.map(site.cart, skus))
                row[key] = {"bills": bills, "us": (time.monotonic_ns() - start) // 1000}
            old = row["full"]["bills"]
            out["rounds"].append(row)
            print(
                level, len(chosen), row["partial"]["us"], row["full"]["us"], flush=True
            )
    out.update(before=site.before, after=site.after, versions=site.versions)
    return out


def receipt(bill, sku, unit, level, start, stop):
    a, b = w.num(bill["start"]), w.num(bill["end"])
    need(start <= a <= b <= stop)
    fee = 0 if unit >= level else 4000
    exact(
        bill,
        {
            "sku": sku,
            "unit": unit,
            "stored": unit,
            "regular": 120000,
            "fee": fee,
            "total": unit + fee,
            "qty": 1,
            "start": a,
            "end": b,
            "on_sale": True,
        },
    )


def alternatives(items):
    """Try every contiguous nontrivial interval and a 100 won grid of budgets.
    With this single threshold policy the cheapest total is one of two prices.
    """
    totals = {s: i["unit"] + i["fee"] for s, i in items.items()}
    # Count first checks over all 101 caps from 89,000 through 99,000.
    counts = {
        "groups": 0,
        "possible": 0,
        "cheap": 0,
        "ends": 0,
        "fee": 0,
        "known_policy": 0,
    }

    def passes(t):
        return max(0, min(101, 1 + (99000 - t) // 100))

    for a in range(len(SKUS) - 1):
        for b in range(a + 1, len(SKUS)):
            names = SKUS[a : b + 1]
            best = min(totals[s] for s in names)
            first = min(names, key=lambda s: items[s]["unit"] + items[s]["fee"])
            threshold = min(
                (items[s]["unit"] for s in names if items[s]["fee"] == 0), default=w.MAX
            )
            counts["groups"] += 101
            counts["possible"] += passes(best)
            counts["cheap"] += passes(totals[names[-1]])
            counts["ends"] += passes(min(totals[names[-1]], totals[names[0]]))
            counts["fee"] += passes(totals[first])
            counts["known_policy"] += passes(
                min(threshold, items[names[-1]]["unit"] + 4000)
            )
    return counts


def verify(doc):
    exact(doc["sources"], pins())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    ids = doc["seed"]["ids"]
    base = w.num(doc["seed"]["base"])
    exact(sorted(ids), SKUS)
    for key in ("cookie", "unsupported"):
        items = fare.snapshot(ids, doc[key]["raw"].encode())
        need(sorted(items) == SKUS and all(i["fee"] is None for i in items.values()))
    report = []
    old = []
    seen = {}
    for index, (row, level) in enumerate(zip(doc["rounds"], LEVELS, strict=True)):
        exact(row["level"], level)
        view = row["view"]
        data = view["raw"].encode()
        items = fare.snapshot(ids, data)
        exact(sorted(items), SKUS)
        html = fare.visible(items)
        exact(items, fare.read_visible(html, SKUS))
        need(base * 1000 <= view["start"] <= view["end"] < (base + 900) * 1000)
        if old:
            need(max(r["end"] for r in old) <= view["start"])
        diff = changed(ids, view, old) if old else []
        exact(len(diff), [0, 0, 1, 1, 10, 10, 100, 100][index])
        stop = (
            doc["rounds"][index + 1]["view"]["start"]
            if index + 1 < len(LEVELS)
            else (base + 900) * 1000
        )
        for key, names in (("partial", diff), ("full", SKUS)):
            need(w.num(row[key]["us"]) > 0)
            for name, b in zip(names, row[key]["bills"], strict=True):
                i = int(name[3:]) - 101
                unit = 95000 - 100 * i
                receipt(b, name, unit, level, view["end"], stop)
                exact(
                    items[name],
                    {
                        "sku": name,
                        "unit": unit,
                        "fee": b["fee"],
                        "status": "timed",
                        "start_ms": (base - 600 - i) * 1000,
                        "end_ms": (base + 900 + i) * 1000,
                    },
                )
        full = row["full"]["bills"]
        if old:
            exact(amounts(old) | amounts(row["partial"]["bills"]), amounts(full))
            exact(
                diff,
                [
                    b["sku"]
                    for b, p in zip(full, old, strict=True)
                    if b["total"] != p["total"]
                ],
            )
        old = full
        if level not in seen:
            seen[level] = alternatives(items)
        report.append(
            {
                "level": level,
                "count": len(diff),
                "full_us": row["full"]["us"],
                "partial_us": row["partial"]["us"],
                "list_ms": view["end"] - view["start"],
                "html": len(html),
                "raw": len(data),
            }
        )
    return {"rounds": report, "alternatives": {str(k): v for k, v in seen.items()}}


def main(args):
    need(args in ([], ["--measure"], ["--replay"]))
    if args == ["--measure"]:
        need(not FILE.exists())
        data = take()
        data["report"] = verify(data)
        with FILE.open("xb") as f:
            f.write((w.encode(data) + "\n").encode())
    data = json.loads(FILE.read_bytes())
    exact(data["report"], verify(data))
    print(w.encode(data["report"]))


if __name__ == "__main__":
    main(sys.argv[1:])
