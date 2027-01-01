"""Compare a verified cart with post-checkout evidence from live WooCommerce products."""

import base64
import json
import sys
import tempfile
import zlib
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_catch_batch as reader

from . import catch_bridge_woo as bridge
from . import catch_gap_live as prev

lab, screen, w, need, exact = prev.lab, prev.screen, prev.w, prev.need, prev.exact
ROOT, SKUS = lab.ROOT, lab.SKUS
PLAN = ROOT / "research/catch-batch-plan.ko.md"
FILE = ROOT / "results/measured/catch-batch.json"
FIXTURE = Path(__file__).with_suffix(".php")
LANES = ("before", "price", "visible", "jsonld")
KNOWN = (1, 3, 4, 5)


def worker():
    raw = lab.ledger.fixture.replace(
        lab.worker(),
        b"'catalog','outsiders'",
        b"'batchview','switchsale','catalog','outsiders'",
    )
    return lab.ledger.fixture.replace(
        raw,
        b"$data = ow_gap_run($op);",
        b"require $lab.'/batch.php'; $data = ow_batch_run($op);",
    )


class Store(lab.Store):
    def __init__(self, site, stack):
        lab.shop.woo._check(site)
        with (site.root / "batch.php").open("xb") as f:
            f.write(FIXTURE.read_bytes())
        super().__init__(site, stack)


@contextmanager
def store():
    body = worker()
    with (
        patch.object(lab, "worker", lambda: body),
        patch.object(lab, "Store", Store),
        lab.store() as site,
    ):
        yield site


def seed(site):
    anchor = (lab.now() // 1000 + 10) * 1000
    t = anchor // 1000
    rows = site.seed([(t - 3, t + 10)] * 6)
    exact(rows, site.export())
    prev.prior.wait(anchor - 1800)
    jobs = site.tick()
    return anchor, rows, jobs


def pins():
    return {
        "base": prev.sources(),
        "worker": lab.digest(worker()),
        "sources": [
            prev.trial.digest(p)
            for p in (PLAN, __file__, FIXTURE, reader.__file__, bridge.__file__)
        ],
    }


def visible(row):
    """A time printed beside the server template. Do not obtain it from JSON-LD."""
    data = []
    if row["sale"] and row["start"] and row["end"]:
        data = [
            {
                "sku": row["sku"],
                "start_ms": row["start"] * 1000,
                "end_ms": row["end"] * 1000,
            }
        ]
    return w.visible(data).encode()


def slot(row, mode):
    sku = row["sku"]
    if mode == "jsonld":
        return reader.product(
            row["script"].encode(),
            sku,
            "http://offerwatch.invalid/?product=sample-" + sku[-1],
        )
    sale, unit = bridge.html_price(row["html"])
    item = {"sku": sku, "unit": unit, "status": "no_discount"}
    if not sale:
        return item
    if mode == "price":
        return item | {"status": "no_time"}
    rows = w.from_html(visible(row))
    need(len(rows) == 1 and rows[0]["sku"] == sku)
    return item | rows[0] | {"status": "timed"}


def outcome(mode, entry, view):
    checked = entry["verified"]
    known = checked["announced_end_ms"]
    if mode == "before":
        return "matched" if known else "no_time"
    fresh = slot(view, mode)
    if mode == "price" and fresh["status"] == "no_time":
        if fresh["unit"] != entry["bill"]["unit"]:
            return "price_changed"
        if known:
            fresh.update(status="timed", start_ms=None, end_ms=known)
    return reader.compare(fresh, **entry)["status"]


def take():
    result = {"sources": pins(), "templates": {}}
    with ExitStack() as stack:
        db = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "check.db"
        boards = {}
        for sku in SKUS:
            board = stack.enter_context(screen.Screens(LANES))
            board.images = prev.calibrate(board.screens[LANES[0]], sku)
            result["templates"][sku] = {
                k: lab.digest(v) for k, v in board.images.items()
            }
            boards[sku] = board
        site = stack.enter_context(store())
        t, rows, jobs = seed(site)
        pack = prev.config([r for n, r in enumerate(rows, 1) if n in KNOWN], [t])
        pack["policy"]["visits"] = 1

        def invoke(op, data=None):
            return prev.device.device(db, op, data)

        need(invoke("start", pack)["times_ms"] == [t])
        result.update(t=t, rows=rows, jobs=jobs, before_view=site._call("batchview"))
        for board in boards.values():
            board.start()
        prev.prior.wait(t)
        auth = invoke("take")
        need(auth["status"] == "catalog" and auth["path"] == lab.catalog.path(SKUS))
        ticket = {"ticket": auth["ticket"]}
        raw = site.raw()
        observed = lab.now()
        selected = invoke(
            "scan", ticket | {"products": w.read(raw), "checked_ms": observed}
        )
        exact(selected, {"status": "checkouts", "skus": list(SKUS)})
        bills = list(site.jobs.map(site.cart, SKUS))
        checks = [invoke("quote", ticket | prev.quote(b)) for b in bills]
        need(all(v["status"] == "verified" for v in checks))
        changed = site._call("switchsale")
        after = site._call("batchview")
        stamp = lab.now()
        decisions = {}
        for i, sku in enumerate(SKUS):
            entry = {
                "bill": prev.quote(bills[i]),
                "verified": checks[i],
                "guard": invoke("guard", ticket),
                "observed_ms": stamp,
                "now_ms": lab.now(),
            }
            decisions[sku] = {"entry": entry, "answers": {}}
            for mode in LANES:
                status = outcome(mode, entry, after[i])
                decisions[sku]["answers"][mode] = status
                if status == "matched":
                    need(invoke("guard", ticket)["status"] == "current")
                    start = lab.now()
                    need(
                        start <= entry["bill"]["checked_ms"] + 1000 and start < t + 1000
                    )
                    board = boards[sku]
                    ref = prev.notify(board.screens[mode], sku, bills[i]["total"])
                    board.sends[mode].append([start, ref, lab.now()])
        control = list(site.jobs.map(site.cart, SKUS))
        need(lab.now() < t + 1800)
        prev.prior.wait(t + 5180)
        evidence = {s: b.finish() for s, b in boards.items()}
        result.update(
            raw=raw.decode(),
            observed=observed,
            bills=bills,
            changed=changed,
            after_view=after,
            control=control,
            stamp=stamp,
            decisions=decisions,
            frames=base64.b64encode(
                zlib.compress(w.encode(evidence).encode())
            ).decode(),
        )
        need(
            invoke("cancel")["status"] == "cancelled"
            and invoke("guard", ticket)["status"] == "cancelled"
        )
        result["short_jobs"] = site.tick()
        result["closed"] = site.cart("WX-4")
        prev.prior.wait(t + 10500)
        result["end_jobs"] = site.tick()
    result.update(before=site.before, after=site.after, versions=site.versions)
    return result


def verify(doc):
    exact(doc["sources"], pins())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    t = w.num(doc["t"])
    observed, changed, stamp = doc["observed"], doc["changed"], doc["stamp"]
    need(t <= observed < changed <= stamp < t + 1000)
    rows = [{"sku": sku, "start_ms": t - 3000, "end_ms": t + 10000} for sku in SKUS]
    exact(doc["rows"], rows)
    exact(
        lab.catalog.normalize(doc["raw"].encode(), SKUS),
        [{"sku": sku, "on_sale": True, "unit": prev.price(sku) - 4000} for sku in SKUS],
    )
    for name, keys, edge, due, a, z in [
        ("jobs", SKUS, "start", t - 3000, t - 1800, t),
        ("short_jobs", ["WX-4"], "end", t + 2000, t + 5180, t + 10000),
        (
            "end_jobs",
            [s for s in SKUS if s not in ("WX-3", "WX-4")],
            "end",
            t + 10000,
            t + 10500,
            t + 13000,
        ),
    ]:
        jobs = doc[name]
        exact([r["sku"] for r in jobs], list(keys))
        for job in jobs:
            need(job["edge"] == edge and job["due_ms"] == due and a <= job["at"] < z)
    need(
        set(doc["templates"]) == set(SKUS)
        and len({s for obj in doc["templates"].values() for s in obj.values()}) == 13
    )
    for obj in doc["templates"].values():
        need(
            set(obj) == {"blank", "exact", "wrong"}
            and all(len(bytes.fromhex(s)) == 32 for s in obj.values())
        )
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    need(set(frames) == set(doc["decisions"]) == set(SKUS))
    true = []
    report = {k: {"good": [], "bad": []} for k in LANES}
    durations, first, gaps = [], [], []

    def receipt(v, sku, sale, unit, begin, end):
        a, b = v["start"], v["end"]
        need(begin <= a <= b < end)
        exact(
            v,
            {
                "sku": sku,
                "qty": 1,
                "regular": 120000,
                "stored": unit,
                "unit": unit,
                "on_sale": sale,
                "fee": 4000,
                "total": unit + 4000,
                "start": a,
                "end": b,
            },
        )

    receipt(doc["closed"], "WX-4", False, 120000, t + 5180, t + 10000)
    for i, (sku, b0, b1, initial, final) in enumerate(
        zip(
            SKUS,
            doc["bills"],
            doc["control"],
            doc["before_view"],
            doc["after_view"],
            strict=True,
        ),
        1,
    ):
        prior = prev.price(sku) - 4000
        current = {3: 120000, 5: 89000}.get(i, prior)
        end = {3: None, 4: t + 2000}.get(i, t + 10000)
        receipt(b0, sku, True, prior, observed, changed)
        receipt(b1, sku, i != 3, current, stamp, t + 1800)
        for view, unit, deadline in (
            (initial, prior, t + 10000),
            (final, current, end),
        ):
            concrete = {
                "sku": sku,
                "stock": True,
                "unit": unit,
                "sale": deadline is not None,
                "start": (t - 3000) // 1000 if deadline else None,
                "end": deadline // 1000 if deadline else None,
            }
            exact(view, concrete | {"html": view["html"], "script": view["script"]})
            a, b = slot(view, "visible"), slot(view, "jsonld")
            exact(a, b)
            expected = {"sku": sku, "unit": unit, "status": "no_discount"}
            if deadline:
                expected.update(status="timed", start_ms=t - 3000, end_ms=deadline)
            exact(a, expected)
        row = doc["decisions"][sku]
        entry = row["entry"]
        now = entry["now_ms"]
        need(stamp <= now < t + 1000)
        expected_quote = {
            "status": "verified",
            "sku": sku,
            "total": prior + 4000,
            "until_ms": t + 5501,
            "announced_end_ms": t + 10000 if i in KNOWN else None,
        }
        exact(
            entry,
            {
                "bill": prev.quote(b0),
                "observed_ms": stamp,
                "now_ms": now,
                "verified": expected_quote,
                "guard": {"status": "current", "until_ms": t + 5501},
            },
        )
        exact(row["answers"], {k: outcome(k, entry, final) for k in LANES})
        available = bool(
            b1["on_sale"] and b1["total"] == b0["total"] and end and end > t + 3000
        )
        if available:
            true.append(sku)
        need(set(frames[sku]) == set(LANES))
        for k, sample in frames[sku].items():
            proof = screen.grade(sample, t, t + 5000)
            need(proof["covered"] and not proof["wrong"] and not proof["unknown"])
            gaps.append(proof["gap_ms"])
            if row["answers"][k] == "matched":
                need(
                    proof["timely"]
                    and proof["runs"] == 1
                    and now <= sample["sends"][0][0] < t + 1000
                )
                success = bool(available and sample["clear"] < end)
                report[k]["good" if success else "bad"].append(sku)
                durations.append(proof["ms"])
                first.append(proof["first_ms"])
            else:
                need(not proof["shown"] and not proof["sends"])
    return {
        "eligible": true,
        "report": report,
        "first": [min(first), max(first)],
        "ms": [min(durations), max(durations)],
        "max_gap": max(gaps),
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        result = take()
        print(verify(result))
        if sys.argv[1] == "--measure":
            with FILE.open("x") as f:
                print(w.encode(result), file=f)
    print(verify(json.loads(FILE.read_bytes())))
