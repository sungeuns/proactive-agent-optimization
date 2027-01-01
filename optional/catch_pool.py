"""Late arrivals in one common Store API read, with isolated Woo and 24 screens."""

import asyncio
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_pool as pool

from . import catch_notice as prior

lab, batch, w, need, exact = prior.lab, prior.batch, prior.w, prior.need, prior.exact
ROOT, SKUS = prior.ROOT, prior.SKUS
FILE = ROOT / "results/measured/catch-pool.json"
REPEAT = FILE.with_name("catch-pool-repeat.json")
PLAN = ROOT / "research/catch-pool-plan.ko.md"
SHOP = "woo-lab"
original = batch.outcome


class Store(batch.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        for name, data in (
            ("fresh.php", prior.FIXTURE.read_bytes()),
            ("notice-helper.php", prior.HELPER.read_bytes()),
            ("notice.query", lab.query(SKUS) + b"%2Cextensions.offerwatch_notice"),
        ):
            with (site.root / name).open("xb") as stream:
                stream.write(data)
        super().__init__(site, stack)


@contextmanager
def store(cls=Store):
    body = prior.worker()
    with (
        patch.object(lab, "worker", lambda: body),
        patch.object(lab, "Store", cls),
        lab.store() as site,
    ):
        yield site


def pins():
    return {
        "lab": prior.sources(),
        "files": [
            batch.prev.trial.digest(f) for f in (Path(__file__), PLAN, pool.__file__)
        ],
    }


async def overlap(invoke, ids, proof):
    samples = []
    sealed, release = asyncio.Event(), asyncio.Event()

    async def read(path):
        exact(path, prior.notice.path(ids))
        raw = invoke("notice")
        sample = {"path": path, "raw": raw, "origin_ms": lab.now()}
        samples.append(sample)
        if len(samples) == 1:
            sealed.set()
            await release.wait()
        return pool.Origin(SHOP, path, raw.encode(), True, 200)

    group = pool.PublicGroup(SHOP, ids, read)

    async def one():
        return await group.read(store=SHOP, consent=True)

    leader = asyncio.create_task(one())
    await asyncio.wait_for(sealed.wait(), 2)
    changed = invoke("switchsale")
    late = [asyncio.create_task(one()) for _ in SKUS]
    await asyncio.sleep(0)
    need(all(not f.done() for f in late) and not leader.done())
    proof["released_ms"] = lab.now()
    release.set()
    first, *others = await asyncio.gather(leader, *late)
    need(len(samples) == 2 and all(group.current(p) for p in [first, *others]))
    for sample, receipts in zip(samples, ([first], others), strict=True):
        sample.update(
            joined_ms=[p.joined_ms for p in receipts],
            requested_ms=receipts[0].requested_ms,
            observed_ms=receipts[0].observed_ms,
        )
        need(
            all(
                p.requested_ms == receipts[0].requested_ms
                and p.observed_ms == receipts[0].observed_ms
                and p._items is receipts[0]._items
                for p in receipts
            )
        )
    proof.update(approved=ids, samples=samples)
    return changed, group, first, dict(zip(SKUS, others, strict=True))


def take():
    proof = {}
    collected = {}

    class Late(Store):
        def _call(self, op):
            run = super()._call
            if op != "switchsale":
                return run(op)
            changed, group, first, others = runner.run(overlap(run, run("pins"), proof))
            collected.update(group=group, first=first, others=others)
            return changed

    def choose(lane, entry, view):
        sku = entry["bill"]["sku"]
        if lane == "before":
            # Counterfactual only: reusing the initial response from the
            # other client. This version even postdates all the quotes.
            return batch.reader.compare(collected["first"]._items[sku], **entry)[
                "status"
            ]
        if lane == "visible":
            return pool.compare(
                collected["group"],
                collected["others"][sku],
                store=SHOP,
                product_id=proof["approved"][sku],
                consent=True,
                **{k: v for k, v in entry.items() if k != "observed_ms"},
            )["status"]
        return original(lane, entry, view)

    with (
        asyncio.Runner() as runner,
        patch.object(batch, "store", lambda: store(Late)),
        patch.object(batch, "outcome", choose),
    ):
        doc = batch.take()
        runner.run(collected["group"].close())
    doc.update(pool_proof=proof, pool_sources=pins())
    return doc


def verify(doc):
    exact(doc["pool_sources"], pins())
    evidence = doc["pool_proof"]
    w.fields(evidence, "approved", "samples", "released_ms")
    ids = evidence["approved"]
    exact(sorted(ids), list(SKUS))
    first, late = evidence["samples"]
    need(max(b["end"] for b in doc["bills"]) <= first["joined_ms"][0])
    need(
        first["origin_ms"]
        < doc["changed"]
        <= min(late["joined_ms"])
        <= max(late["joined_ms"])
        <= evidence["released_ms"]
        <= first["observed_ms"]
        <= late["requested_ms"]
    )
    items = []
    for sample, views, n in (
        (first, doc["before_view"], 1),
        (late, doc["after_view"], 6),
    ):
        w.fields(
            sample,
            "path",
            "raw",
            "origin_ms",
            "joined_ms",
            "requested_ms",
            "observed_ms",
        )
        exact(sample["path"], prior.notice.path(ids))
        need(
            len(sample["joined_ms"]) == n
            and max(sample["joined_ms"])
            <= sample["requested_ms"]
            <= sample["origin_ms"]
            <= sample["observed_ms"]
            <= doc["stamp"]
        )
        rows = prior.notice.snapshot(ids, sample["raw"].encode())
        exact(rows, {v["sku"]: batch.slot(v, "jsonld") for v in views})
        items.append(rows)

    def choose(lane, entry, view):
        sku = entry["bill"]["sku"]
        if lane in ("before", "visible"):
            i = int(lane == "visible")
            origin = (first, late)[i]
            need(entry["bill"]["checked_ms"] <= origin["requested_ms"])
            return batch.reader.compare(
                items[i][sku], **(entry | {"observed_ms": origin["observed_ms"]})
            )["status"]
        return original(lane, entry, view)

    with patch.object(batch, "outcome", choose):
        report = batch.verify(doc)
    prior.audit.crosscheck(doc)
    methods = report["report"]
    methods["join_running"] = methods.pop("before")
    methods["new_group"] = methods.pop("visible")
    report["first_delay_ms"] = first["observed_ms"] - first["origin_ms"]
    report["fresh_read_ms"] = late["observed_ms"] - late["requested_ms"]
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
