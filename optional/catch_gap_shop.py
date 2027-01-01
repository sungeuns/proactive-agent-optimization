"""Current Store API products alongside an independently disclosed subset of windows."""

import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import offerwatch_catch_gap_catalog as catalog

from . import catch_window_woo as window

ROOT, need, digest, exact = window.ROOT, window.need, window.digest, window.exact
FIXTURE = Path(__file__).with_suffix(".php")
PLAN = ROOT / "research/catch-gap-shop-plan.ko.md"
FILE = ROOT / "results/measured/catch-gap-shop.json"
shop = window.shop
SKUS = window.SKUS
OTHERS = ("WX-7", "WX-8", "WX-9", "WX-11", "WX-13")
now = window.now
ledger = window.ledger


def worker():
    raw = ledger.fixture.replace(
        window.worker(),
        b"'seed','tick'",
        b"'catalog','outsiders','announce','withdraw','seed','tick'",
    )
    return ledger.fixture.replace(
        raw,
        b"$data = ow_w_run($op);",
        b"require $lab.'/gap.php'; $data = ow_gap_run($op);",
    )


class Store(window.Store):
    def __init__(self, site, stack):
        shop.woo._check(site)
        for name, raw in (
            ("gap.php", FIXTURE.read_bytes()),
            ("current.query", query(SKUS)),
            ("test.query", query(OTHERS)),
        ):
            with (site.root / name).open("xb") as stream:
                stream.write(raw)
        super().__init__(site, stack)

    def raw(self):
        return self._call("catalog").encode("utf8")

    def current(self):
        return catalog.normalize(self.raw(), SKUS)


def query(skus):
    return catalog.path(skus).partition("?")[2].encode("ascii")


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
        "fixture": digest(FIXTURE.read_bytes()),
        "catalog": digest(Path(catalog.__file__).read_bytes()),
        "worker": digest(worker()),
        "plan": digest(PLAN.read_bytes()),
        "window": window.sources(),
    }


def sample():
    return json.loads(FILE.read_bytes())["rows"][2]["raw"].encode("utf8")


RANGES = ((6, 12), (6, 12), (0, 5), (6, 12), (14, 19), (100, 112))
TIMES = (
    (-2500, 0),
    (1000, 5000),
    (7000, 12000),
    (12200, 13000),
    (13200, 14000),
    (15000, 19000),
    (20000, 60000),
)
PRODUCTS = ((), (3,), (1, 4), (), (), (5,), ())
MODES = ("calendar", "all", "stale", "late")


def measure():
    identity = sources()
    with store() as site:
        base = now() // 1000 + 11
        seed = site.seed([(base + a, base + b) for a, b in RANGES])
        announced = site._call("announce")
        removed = site._call("withdraw")
        site._call("negative")
        restricted = site._call("outsiders")
        rows = []
        for delay, _hi in TIMES:
            goal = base * 1000 + delay
            time.sleep(max(0, goal - now()) / 1000)
            begin = now()
            jobs = site.tick()
            raw = site.raw()
            observed = now()
            carts = list(site.jobs.map(site.cart, SKUS))
            rows.append(
                {
                    "begin": begin,
                    "jobs": jobs,
                    "observed": observed,
                    "raw": raw.decode("utf8"),
                    "end": now(),
                    "carts": carts,
                }
            )
    return {
        "sources": identity,
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "t": base * 1000,
        "seed": seed,
        "announced": announced,
        "withdrawn": removed,
        "restricted": restricted,
        "rows": rows,
    }


def metrics(records, announced):
    scores = {
        k: {"hits": 0, "miss": 0, "false": 0, "carts": 0, "reads": 0, "bytes": 0}
        for k in MODES
    }
    previous = []
    for i, row in enumerate(records):
        raw = row["raw"].encode("utf8")
        current = catalog.normalize(raw, SKUS)
        truth = {
            c["sku"]: c["unit"]
            for c in row["carts"]
            if c["on_sale"] and c["total"] <= 100000
        }
        for mode, s in scores.items():
            items = current
            if mode == "stale" and i:
                items = previous
            if mode == "late" and i == 1:
                items = []
            if mode == "calendar":
                items = [v for v in current if v["sku"] in announced]
            if not (mode == "late" and i == 1):
                s["reads"] += 1
                s["bytes"] += (
                    len(records[i - 1]["raw"].encode("utf8"))
                    if mode == "stale" and i
                    else len(raw)
                )
            attempts = {
                v["sku"]: v["unit"]
                for v in items
                if v["on_sale"] and v["unit"] <= 100000
            }
            matched = len(attempts.items() & truth.items())
            s["hits"] += matched
            s["false"] += len(attempts) - matched
            s["miss"] += len(truth) - matched
            s["carts"] += len(attempts)
        previous = current
    return scores


def check_raw(raw, expected):
    parsed = json.loads(raw)
    exact(sorted(r["sku"] for r in parsed), sorted(expected))
    for p in parsed:
        need(set(p) == set(catalog.FIELDS.split(",")))
        need(
            set(p["prices"])
            == {
                "price",
                "regular_price",
                "sale_price",
                "price_range",
                "currency_code",
                "currency_symbol",
                "currency_minor_unit",
                "currency_decimal_separator",
                "currency_thousand_separator",
                "currency_prefix",
                "currency_suffix",
            }
        )
        price = p["prices"]["price"]
        exact(
            p["prices"],
            {
                "price": price,
                "regular_price": "120000",
                "sale_price": price,
                "price_range": None,
                "currency_code": "KRW",
                "currency_symbol": "₩",
                "currency_minor_unit": 0,
                "currency_decimal_separator": ".",
                "currency_thousand_separator": ",",
                "currency_prefix": "",
                "currency_suffix": "₩",
            },
        )
    return parsed


def verify(doc):
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    t = doc["t"]
    need(type(t) is int and t > 0 and t % 1000 == 0)
    expected = [
        {"sku": s, "start_ms": t + a * 1000, "end_ms": t + b * 1000}
        for s, (a, b) in zip(SKUS, RANGES, strict=True)
    ]
    exact(doc["seed"], expected)
    exact(doc["announced"], expected[:2])
    need(
        type(doc["withdrawn"]) is int
        and t - 11000 <= doc["withdrawn"] < doc["rows"][0]["begin"]
    )
    restricted = check_raw(doc["restricted"], ("WX-9", "WX-11", "WX-13"))
    keyed = {r["sku"]: r for r in restricted}
    need(
        keyed["WX-11"]["is_password_protected"] is True
        and keyed["WX-9"]["is_in_stock"] is False
    )
    exact(
        catalog.normalize(doc["restricted"].encode("utf8"), OTHERS),
        [{"sku": "WX-13", "unit": 120000, "on_sale": False}],
    )
    old = set()
    ids = None
    for row, (lo, hi), nums in zip(doc["rows"], TIMES, PRODUCTS, strict=True):
        begin, stamp, end = row["begin"], row["observed"], row["end"]
        need(
            type(begin) is type(stamp) is type(end) is int
            and t + lo <= begin <= stamp <= end < t + hi
        )
        keys = {f"WX-{n}" for n in nums}
        jobs = row["jobs"]
        exact([j["sku"] for j in jobs], sorted(old ^ keys))
        for job in jobs:
            sku = job["sku"]
            edge = "start" if sku in keys else "end"
            due = expected[SKUS.index(sku)][edge + "_ms"]
            at = job["at"]
            need(type(at) is int and due <= begin <= at <= stamp)
            exact(job, {"at": at, "edge": edge, "sku": sku, "due_ms": due})
        old = keys
        rows = check_raw(row["raw"], SKUS)
        live = {p["sku"]: p["id"] for p in rows}
        if ids is None:
            ids = live
        exact(live, ids)
        # Probe the inclusive Woo view second independently of the experiment deadline.
        visible = {"WX-1", "WX-4"} if lo == 12200 else keys
        products = catalog.normalize(row["raw"].encode("utf8"), SKUS)
        exact(
            products,
            [
                {"sku": s, "unit": window.unit(s, visible), "on_sale": s in visible}
                for s in SKUS
            ],
        )
        for sku, bill in zip(SKUS, row["carts"], strict=True):
            price = window.unit(sku, visible)
            a, b = bill["start"], bill["end"]
            need(type(a) is type(b) is int and stamp <= a <= b <= end)
            exact(
                bill,
                {
                    "sku": sku,
                    "qty": 1,
                    "start": a,
                    "end": b,
                    "regular": 120000,
                    "stored": window.unit(sku, keys),
                    "unit": price,
                    "on_sale": sku in visible,
                    "fee": 4000,
                    "total": price + 4000,
                },
            )
    scores = metrics(
        doc["rows"][:3] + doc["rows"][4:], {r["sku"] for r in doc["announced"]}
    )
    for mode, hits, errors in zip(MODES, (1, 4, 0, 3), (0, 0, 4, 0), strict=True):
        need(scores[mode]["hits"] == hits and scores[mode]["false"] == errors)
    return {
        "announced": 2,
        "eligible": 4,
        "unannounced": 3,
        "carts": 42,
        "expired_discounts_still_visible": 2,
        "scores": scores,
    }


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        doc = measure()
        doc["summary"] = verify(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as out:
                out.write(ledger.encode(doc) + b"\n")
        else:
            prev = json.loads(FILE.read_bytes())
            exact(doc["versions"], prev["versions"])
            exact(doc["summary"], verify(prev))
    saved = json.loads(FILE.read_bytes())
    exact(saved["summary"], verify(saved))
    print(saved["summary"])


if __name__ == "__main__":
    main()
