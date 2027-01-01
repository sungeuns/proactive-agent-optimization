"""Reuse the 24 isolated screens. The 'visible' slot now reads a fresh batch response."""

import json
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_notice as notice

from . import catch_batch as batch
from . import catch_batch_review as audit

lab, w, need, exact = batch.lab, batch.w, batch.need, batch.exact
ROOT, SKUS = batch.ROOT, batch.SKUS
PLAN = ROOT / "research/catch-notice-plan.ko.md"
FILE = ROOT / "results/measured/catch-notice.json"
REPEAT = FILE.with_name("catch-notice-repeat.json")
FIXTURE = Path(__file__).with_suffix(".php")
HELPER = ROOT / "tools/offerwatch_catch_notice.php"


def worker():
    body = lab.ledger.fixture.replace(
        batch.worker(),
        b"'batchview','switchsale'",
        b"'notice','pins','batchview','switchsale'",
    )
    return lab.ledger.fixture.replace(
        body,
        b"$data = ow_batch_run($op);",
        b"require $lab.'/fresh.php'; $data = ow_fresh_list($op);",
    )


def sources():
    return {
        "worker": lab.digest(worker()),
        "files": [
            batch.prev.trial.digest(p)
            for p in (
                PLAN,
                __file__,
                FIXTURE,
                HELPER,
                notice.__file__,
                batch.__file__,
                batch.FIXTURE,
                audit.__file__,
            )
        ],
    }


def take():
    logs = []
    original = batch.outcome
    body = worker()
    pins = batch.pins()

    class Store(batch.Store):
        def __init__(self, site, stack):
            lab.shop.woo._check(site)
            for name, data in (
                ("fresh.php", FIXTURE.read_bytes()),
                ("notice-helper.php", HELPER.read_bytes()),
                ("notice.query", lab.query(SKUS) + b"%2Cextensions.offerwatch_notice"),
            ):
                with (site.root / name).open("xb") as stream:
                    stream.write(data)
            super().__init__(site, stack)

        def _call(self, op):
            view = super()._call(op)
            if op == "batchview":
                if not logs:
                    self.approved = super()._call("pins")
                since = lab.now()
                raw = super()._call("notice")
                logs.append(
                    {
                        "approved": self.approved,
                        "requested_ms": since,
                        "received_ms": lab.now(),
                        "raw": raw,
                    }
                )
            return view

    @contextmanager
    def trial():
        with (
            patch.object(lab, "worker", lambda: body),
            patch.object(lab, "Store", Store),
            lab.store() as site,
        ):
            yield site

    def choose(mode, entry, view):
        if mode != "visible":
            return original(mode, entry, view)
        need(len(logs) == 2)
        source = logs[-1]
        need(entry["bill"]["checked_ms"] <= source["requested_ms"])
        items = notice.snapshot(source["approved"], source["raw"].encode())
        return batch.reader.compare(items[entry["bill"]["sku"]], **entry)["status"]

    with (
        patch.object(batch, "store", trial),
        patch.object(batch, "outcome", choose),
        patch.object(batch, "pins", lambda: pins),
    ):
        doc = batch.take()
    doc.update(lists=logs, notice=sources())
    return doc


def example(doc):
    latest = doc["lists"][-1]
    return {
        "approved": latest["approved"],
        "products": w.read(latest["raw"].encode()),
        "requested_ms": latest["requested_ms"],
        "observed_ms": doc["stamp"],
        "now_ms": max(e["entry"]["now_ms"] for e in doc["decisions"].values()),
        "consent": True,
        "fresh": True,
        "entries": {
            sku: {k: v["entry"][k] for k in ("bill", "verified", "guard")}
            for sku, v in doc["decisions"].items()
        },
    }


def verify(doc):
    exact(doc["notice"], sources())
    first, last = doc["lists"]
    exact(first["approved"], last["approved"])
    exact(
        notice.path(first["approved"]),
        lab.catalog.path(SKUS) + "%2Cextensions.offerwatch_notice",
    )
    need(
        first["requested_ms"]
        <= first["received_ms"]
        < doc["t"]
        < doc["changed"]
        <= last["requested_ms"]
        <= last["received_ms"]
        <= doc["stamp"]
    )
    for info, views in ((first, doc["before_view"]), (last, doc["after_view"])):
        exact(
            notice.snapshot(info["approved"], info["raw"].encode()),
            {view["sku"]: batch.slot(view, "jsonld") for view in views},
        )
    # Require agreement with the on-page time AND Woo's native JSON-LD.
    report = batch.verify(doc)
    audit.crosscheck(doc)
    report["report"]["list"] = report["report"].pop("visible")
    data = example(doc)
    checks = notice.review(**data)
    for sku, result in checks.items():
        exact(result["status"], doc["decisions"][sku]["answers"]["visible"])
    early = notice.review(
        **(
            data
            | {
                "products": w.read(first["raw"].encode()),
                "requested_ms": first["requested_ms"],
            }
        )
    )
    need(all(e == {"status": "stale"} for e in early.values()))
    report["bytes"] = [len(row["raw"].encode()) for row in (first, last)]
    return report


def pair():
    docs = [json.loads(f.read_bytes()) for f in (FILE, REPEAT)]
    need(docs[0]["t"] + 11000 < docs[1]["t"])
    reports = list(map(verify, docs))
    exact(reports[0]["report"], reports[1]["report"])
    return reports


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--repeat"], ["--replay"]))
    if sys.argv[1:]:
        doc = take()
        print(verify(doc))
        if sys.argv[1] != "--replay":
            with (FILE if sys.argv[1] == "--measure" else REPEAT).open("x") as out:
                print(w.encode(doc), file=out)
    else:
        print(pair())
