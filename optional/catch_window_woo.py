"""Check sales windows against real WooCommerce getters, scheduled jobs and anonymous carts."""

import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_ledger_woo as ledger

ROOT, need, digest, exact = ledger.ROOT, ledger.need, ledger.digest, ledger.exact
HELPER = ROOT / "tools/offerwatch_catch_window_woo.php"
FIXTURE = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/catch-window-woo-plan.ko.md"
FILE = ROOT / "results/measured/catch-window-woo.json"
shop = ledger.shop
SKUS = tuple(f"WX-{n}" for n in range(1, 7))


def now():
    return time.time_ns() // 1000000


def worker():
    raw = ledger.fixture.replace(
        ledger.worker(),
        rb"(!in_array($op,['edit','read'],true) && !preg_match('/^cart [1-4] ow-ledger-[a-z]$/D',$op))",
        rb"(!in_array($op,['seed','tick','current','guest','negative','export','revise','late'],true) && !preg_match('/^window [1-6]$/D',$op))",
    )
    return ledger.fixture.replace(
        raw,
        b"$data = ow_l_run($op);",
        b"require $lab.'/lab.php'; $data = ow_w_run($op);",
    )


class Store(ledger.Store):
    def __init__(self, site, stack):
        shop.woo._check(site)
        for name, source in (("windows.php", HELPER), ("lab.php", FIXTURE)):
            path = site.root / name
            with path.open("xb") as stream:
                stream.write(source.read_bytes())
            need(path.read_bytes() == source.read_bytes())
        super().__init__(site, stack)

    def seed(self, pairs):
        first = now() // 1000
        need(
            len(pairs) == len(SKUS)
            and all(
                type(a) is type(b) is int and first + 3 <= a < b <= first + 1800
                for a, b in pairs
            )
        )
        with (self.lab / "dates.json").open("xb") as out:
            out.write(ledger.encode(pairs))
        return self._call("seed")

    def export(self):
        return self._call("export")

    def current(self):
        return self._call("current")

    def tick(self):
        return self._call("tick")

    def cart(self, sku):
        need(sku in SKUS)
        return self._call("window " + sku[-1])


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "worker.php"
        path.write_bytes(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            patch.object(shop, "COUNT", 3),
            shop.store() as site,
        ):
            yield site


def sources():
    return {
        "runner": digest(Path(__file__).read_bytes()),
        "helper": digest(HELPER.read_bytes()),
        "fixture": digest(FIXTURE.read_bytes()),
        "plan": digest(PLAN.read_bytes()),
        "worker": digest(worker()),
        "ledger": ledger.sources(),
    }


OFFSETS = (0, 2, 4, 20, 22, 24)
PHASES = ((4500, 13000), (17250, 20000), (24500, 27000), (27500, 34000), (42500, 60000))
DENIALS = (
    "unapproved",
    "mismatch",
    "duplicate",
    "hidden",
    "private",
    "stock",
    "open",
    "password",
    "job",
)


def snap(site):
    begin = now()
    prices = site.current()
    carts = list(site.jobs.map(site.cart, SKUS))
    return {"start": begin, "stop": now(), "prices": prices, "carts": carts}


def measure():
    identity = sources()
    with store() as site:
        t = now() // 1000 + 8
        saved = site.seed([(t + n, t + n + 14) for n in OFFSETS])
        denials = site._call("negative")
        guest = site._call("guest")
        initial = site.export()
        hold, revised = site._call("revise")
        first = snap(site)
        rows = []
        for delay, _ in PHASES:
            time.sleep(max(0, t + (delay - now()) / 1000))
            before = snap(site)
            jobs = site.tick()
            after = snap(site)
            rows.append({"before": before, "jobs": jobs, "after": after})
        late = site._call("late")
    return {
        "sources": identity,
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "t": t * 1000,
        "saved": saved,
        "initial": initial,
        "denials": denials,
        "guest": guest,
        "held": hold,
        "revised": revised,
        "first": first,
        "rows": rows,
        "late": late,
    }


def windows(t):
    return [
        {"sku": sku, "start_ms": t + n * 1000, "end_ms": t + (n + 14) * 1000}
        for sku, n in zip(SKUS, OFFSETS, strict=True)
    ]


def scheduled(t):
    plans = windows(t)
    plans.pop(2)
    for key in ("start_ms", "end_ms"):
        plans[-1][key] += 3000
    return plans


def active(plans, t):
    return {row["sku"] for row in plans if row["start_ms"] <= t < row["end_ms"]}


def unit(sku, present):
    return 96000 - 1000 * int(sku[-1]) if sku in present else 120000


def check_snapshot(snapshot, lo, hi, plans, stored):
    a, z = snapshot["start"], snapshot["stop"]
    need(type(a) is type(z) is int and lo <= a < z < hi)
    expected = active(plans, a)
    exact(expected == active(plans, z), True)
    need(set(snapshot) == {"start", "stop", "prices", "carts"})
    exact(
        snapshot["prices"],
        [
            {"sku": sku, "unit": unit(sku, expected), "on_sale": sku in expected}
            for sku in SKUS
        ],
    )
    for sku, bill in zip(SKUS, snapshot["carts"], strict=True):
        price = unit(sku, expected)
        need(
            type(bill["start"]) is type(bill["end"]) is int
            and a <= bill["start"] <= bill["end"] <= z
        )
        exact(
            bill,
            {
                "start": bill["start"],
                "end": bill["end"],
                "qty": 1,
                "sku": sku,
                "unit": price,
                "stored": unit(sku, stored),
                "on_sale": sku in expected,
                "regular": 120000,
                "fee": 4000,
                "total": price + 4000,
            },
        )
    return expected


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    t = doc["t"]
    need(type(t) is int and t > 0 and t % 1000 == 0)
    current = scheduled(t)
    for k in ("initial", "saved"):
        exact(doc[k], windows(t))
    exact(doc["revised"], current)
    exact(doc["denials"], dict.fromkeys(DENIALS, True))
    exact(doc["guest"], [True])
    exact(doc["held"], True)
    exact(doc["late"], [True])
    stored = set()
    need(not check_snapshot(doc["first"], t - 8000, t, current, stored))
    drift = jobs = 0
    fresh = []
    for row, (lo, hi) in zip(doc["rows"], PHASES, strict=True):
        before, after = row["before"], row["after"]
        seen = check_snapshot(before, t + lo, t + hi, current, stored)
        drift += len(stored ^ seen)
        fresh.append(sorted(seen))
        stamp = before["stop"]
        expected = sorted(stored ^ seen)
        exact([job["sku"] for job in row["jobs"]], expected)
        for job in row["jobs"]:
            at = job["at"]
            need(type(at) is int and stamp <= at < after["start"] + 1)
            stamp = at
            sku = job["sku"]
            edge = "start" if sku in seen else "end"
            due = next(p[edge + "_ms"] for p in current if p["sku"] == sku)
            need(due <= at)
            exact(job, {"sku": sku, "at": at, "edge": edge, "due_ms": due})
            jobs += 1
        stored = seen
        exact(check_snapshot(after, stamp, t + hi, current, stored) == seen, True)
    need(not stored and drift == jobs == 10)
    return {
        "announced": 6,
        "revised": 5,
        "scheduled_jobs": jobs,
        "carts": (2 * len(PHASES) + 1) * len(SKUS),
        "manager_price_disagreements": drift,
        "eligible": fresh,
        "holds": len(DENIALS) + 3,
    }


def main():
    args = sys.argv[1:]
    need(args in ([], ["--replay"], ["--measure"]))
    if args:
        doc = measure()
        doc["summary"] = verify(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as stream:
                stream.write(ledger.encode(doc) + b"\n")
        else:
            old = json.loads(FILE.read_bytes())
            exact(doc["versions"], old["versions"])
            exact(doc["summary"], verify(old))
    doc = json.loads(FILE.read_bytes())
    exact(doc["summary"], verify(doc))
    print(json.dumps(doc["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
