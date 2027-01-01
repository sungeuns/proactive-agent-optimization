"""Measure native price/JSON-LD fragments and projected Woo Store API lists locally."""

import base64
import gzip
import inspect
import json
import select
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tools import offerwatch_catch_batch as reader

from . import catch_bridge_woo as bridge
from . import catch_gap_shop as lab

ROOT, need, exact, digest = lab.ROOT, lab.need, lab.exact, lab.digest
shop, w = lab.shop, reader.w
PHP = Path(__file__).with_suffix(".php")
HELPER = ROOT / "tools/offerwatch_catch_notice.php"
FILE = ROOT / "results/measured/catch-notice-shop.json"
PLAN = ROOT / "research/catch-notice-shop-plan.ko.md"
SKUS = [f"WX-{n}" for n in range(101, 201)]
SIZES = (1, 5, 10, 25, 50, 100)
MODES = {"A": "item", "B": "native", "C": "notice"}
ORDER = [
    (size, mode) for order in ("ABC", "BCA", "CAB") for size in SIZES for mode in order
]
PROBES = ("peer", "cookie", "auth", "native", "notice")


def worker():
    replace = lab.ledger.fixture.replace
    raw = replace(
        lab.worker(),
        rb"(!in_array($op,['catalog','outsiders','announce','withdraw','seed','tick','current','guest','negative','export','revise','late'],true) && !preg_match('/^window [1-6]$/D',$op))",
        rb"(!in_array($op,['build','change','refuse','native','notice','peer','cookie','auth'],true) && !preg_match('/^item [0-9]{3}$/D',$op))",
    )
    return replace(
        raw,
        b"$data = ow_gap_run($op);",
        b"require $lab.'/view.php'; $data = ow_notice_run($op);",
    )


class Store(lab.window.Store):
    def __init__(self, site, stack):
        shop.woo._check(site)
        for name, path in (
            ("gap.php", lab.FIXTURE),
            ("notice.php", HELPER),
            ("view.php", PHP),
        ):
            with (site.root / name).open("xb") as out:
                out.write(path.read_bytes())
        super().__init__(site, stack)

    def seed_products(self):
        def setup_wait(read, write, errors, timeout):
            return select.select(read, write, errors, max(timeout, 60))

        with patch.object(shop, "select", SimpleNamespace(select=setup_wait)):
            return self._call("build")

    def read(self, op, bodies):
        begin = time.monotonic_ns()
        result = self._call(op)
        path = self.lab / "view.json"
        raw = path.read_bytes()
        path.unlink()
        result["host_us"] = (time.monotonic_ns() - begin) // 1000
        need(0 < len(raw) <= 131072)
        key = digest(raw)
        zipped = gzip.compress(raw, compresslevel=6, mtime=0)
        bodies[key] = base64.b64encode(zipped).decode("ascii")
        return result | {"body": key, "bytes": len(raw), "gzip": len(zipped)}

    def listing(self, op, size, bodies):
        query = lab.query(SKUS[:size])
        if op != "native":
            query += b"%2Cextensions.offerwatch_notice"
        (self.lab / "current.query").write_bytes(query)
        return self.read(op, bodies)


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "worker.php"
        path.write_bytes(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            patch.object(shop, "COUNT", 1),
            shop.store() as site,
        ):
            yield site


def sources():
    files = (
        PLAN,
        PHP,
        HELPER,
        lab.FIXTURE,
        lab.window.FIXTURE,
        lab.ledger.PHP,
        Path(lab.catalog.__file__),
        Path(reader.__file__),
    )
    return {path.name: digest(path.read_bytes()) for path in files} | {
        "worker": digest(worker()),
        "runner": digest(
            "".join(
                inspect.getsource(fn) for fn in (Store, store, measure, lab.query)
            ).encode()
        ),
        "sequence": digest(lab.ledger.encode([SKUS, ORDER, PROBES])),
    }


def measure():
    pins, bodies, rows, probes = sources(), {}, [], {}
    with store() as site:
        seed = site.seed_products()
        approved = {identifier: sku for sku, identifier in seed["ids"].items()}
        approvals = site.lab / "approved.json"
        approvals.write_bytes(lab.ledger.encode(approved))
        for size, mode in ORDER:
            if mode == "A":
                calls = [site.read("item " + sku[3:], bodies) for sku in SKUS[:size]]
            else:
                calls = [site.listing(MODES[mode], size, bodies)]
            rows.append({"size": size, "mode": mode, "calls": calls})
            if size == 100:
                print(mode, totals(calls), flush=True)
        refused = site._call("refuse")
        for op in PROBES[:3]:
            probes[op] = site.listing(op, 1, bodies)
        changed = site._call("change")
        del approved[seed["ids"]["WX-102"]]
        approved[seed["ids"]["WX-103"]] = "WX-0"
        approvals.write_bytes(lab.ledger.encode(approved))
        for op in PROBES[3:]:
            probes[op] = site.listing(op, 12, bodies)
    return {
        "sources": pins,
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "seed": seed,
        "rows": rows,
        "bodies": bodies,
        "refused": refused,
        "changed": changed,
        "probes": probes,
    }


def totals(calls):
    return {
        k: sum(call[k] for call in calls)
        for k in ("bytes", "gzip", "elapsed_us", "cpu_us", "host_us")
    }


def body(doc, call):
    key = call["body"]
    zipped = base64.b64decode(doc["bodies"][key], validate=True)
    raw = gzip.decompress(zipped)
    need(
        digest(raw) == key and len(raw) == call["bytes"] and len(zipped) == call["gzip"]
    )
    return raw


def sample(size=5):
    doc = json.loads(FILE.read_bytes())
    row = next(r for r in doc["rows"] if r["size"] == size and r["mode"] == "C")
    return body(doc, row["calls"][0])


def dates(base, sku):
    i = SKUS.index(sku)
    return {"start": base - 600 - i, "end": base + 900 + i}


def price(sku):
    return 95000 - 100 * SKUS.index(sku)


def check_item(raw, sku, base):
    html, sep, script = raw.decode().partition("<script ")
    exact(bridge.html_price(html), (True, price(sku)))
    offer = reader.product(
        (sep + script).encode(),
        sku,
        "http://offerwatch.invalid/?product=notice-" + sku[3:],
    )
    terms = dates(base, sku)
    exact(
        offer,
        {
            "sku": sku,
            "unit": price(sku),
            "status": "timed",
            "start_ms": terms["start"] * 1000,
            "end_ms": terms["end"] * 1000,
        },
    )


def check_list(raw, names, seed, mode):
    products = w.read(raw)
    exact(
        {p["sku"]: p["id"] for p in products}, {sku: seed["ids"][sku] for sku in names}
    )
    exact(
        lab.catalog.normalize(raw, names),
        [{"sku": sku, "unit": price(sku), "on_sale": True} for sku in names],
    )
    if mode == "C":
        for p in products:
            exact(
                p.pop("extensions"),
                {"offerwatch_notice": dates(seed["base"], p["sku"])},
            )
    lab.check_raw(w.encode(products), names)


def check_probes(doc):
    exact(doc["refused"], {"none": False, "id": False, "duplicate": False})
    probes = doc["probes"]
    stamp = w.num(doc["changed"]["at"])
    need(probes["auth"]["stop"] // 1000 <= stamp <= probes["native"]["start"] // 1000)
    need(probes["notice"]["stop"] // 1000 < stamp + 120 < doc["seed"]["base"] + 900)
    base = doc["seed"]["base"]
    extras = {}
    for op in PROBES:
        rows = w.read(body(doc, probes[op]))
        actual = {p["sku"]: p for p in rows}
        ids = (
            [101]
            if op in PROBES[:3]
            else [101, 102, 103, 104, 105, 106, 107, 108, 110, 112]
        )
        exact(sorted(actual), [f"WX-{n}" for n in ids])
        need(len(rows) == len(ids))
        for sku, p in actual.items():
            exact(p["id"], doc["seed"]["ids"][sku])
            if op == "native":
                need("extensions" not in p)
                continue
            ext = p.pop("extensions")
            notice = ext.pop("offerwatch_notice")
            if op == "peer":
                exact(notice, dates(base, sku))
                need(ext in ({}, {"ow_public_example": {"label": "public"}}))
                extras = ext
                continue
            exact(ext, {})
            if op == "notice" and sku in ("WX-101", "WX-107"):
                expected = dates(base, sku)
                if sku == "WX-107":
                    expected["end"] = stamp + 120
                exact(notice, expected)
            else:
                need(notice in ([], {}))
        if op == "native":
            control = actual
        if op == "notice":
            exact(actual, control)
            need(actual["WX-104"]["is_in_stock"] is False)
            need(actual["WX-110"]["is_password_protected"] is True)
            for sku, p in actual.items():
                sale = sku not in ("WX-105", "WX-106", "WX-108")
                need(p["on_sale"] is sale)
                exact(p["prices"]["price"], str(price(sku) if sale else 120000))
    return sorted(extras)


def verify(doc):
    w.fields(
        doc,
        "sources",
        "versions",
        "before",
        "after",
        "seed",
        "rows",
        "bodies",
        "refused",
        "changed",
        "probes",
    )
    exact(doc["sources"], sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    seed = doc["seed"]
    w.fields(seed, "base", "ids")
    base = w.num(seed["base"])
    exact(sorted(seed["ids"]), SKUS)
    need(len(set(seed["ids"].values())) == 100)
    previous = base * 1000
    seen = set()

    def read(call):
        nonlocal previous
        w.fields(
            call,
            "start",
            "stop",
            "host_us",
            "cpu_us",
            "elapsed_us",
            "body",
            "bytes",
            "gzip",
        )
        start, stop = w.num(call["start"]), w.num(call["stop"])
        need(previous <= start <= stop < (base + 900) * 1000)
        previous = stop
        elapsed = w.num(call["elapsed_us"])
        need(
            abs(elapsed - (stop - start) * 1000) <= 2000
            and elapsed <= w.num(call["host_us"])
        )
        w.num(call["cpu_us"])
        seen.add(call["body"])
        return body(doc, call)

    stats = {n: {m: [] for m in MODES} for n in SIZES}
    for (size, mode), row in zip(ORDER, doc["rows"], strict=True):
        w.fields(row, "size", "mode", "calls")
        exact([size, mode], [row["size"], row["mode"]])
        calls = row["calls"]
        if mode == "A":
            for sku, call in zip(SKUS[:size], calls, strict=True):
                check_item(read(call), sku, base)
        else:
            need(len(calls) == 1)
            check_list(read(calls[0]), SKUS[:size], seed, mode)
        stats[size][mode].append(totals(calls))
    w.fields(doc["probes"], *PROBES)
    for op in PROBES:
        read(doc["probes"][op])
    need(set(doc["bodies"]) == seen)
    return {
        "peer_keys": check_probes(doc),
        "medians": {
            n: {
                mode: {k: median(v[k] for v in values) for k in values[0]}
                for mode, values in methods.items()
            }
            for n, methods in stats.items()
        },
    }


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        need(args == ["--replay"] or not FILE.exists())
        doc = measure()
        if args == ["--measure"]:
            with FILE.open("xb") as stream:
                stream.write(lab.ledger.encode(doc) + b"\n")
    else:
        doc = json.loads(FILE.read_bytes())
    print(verify(doc))


if __name__ == "__main__":
    main()
