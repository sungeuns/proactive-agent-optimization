"""Offline checks for the post-hold delivery, its full cart and the silent comparison."""

import base64
import tempfile
import zlib
from pathlib import Path

from . import catch_renew_requote as exp
from .catch_renew_delivery_review import original_sources

run, r, d, need, exact, SKU = exp.run, exp.r, exp.d, exp.need, exp.exact, exp.SKU
IMAGES = {
    "blank": "66e3bd7aa2a796d2f38a8241ced173341badb4ace80eb63ce2689bf59b6bf468",
    "exact": "db0b35f9825e47c3d9403e74673a79a77ee3ba4bf6376320590294d570a82d6b",
    "wrong": "5fd4afd6af53253004bf68ec14afe1521cb4cb5b1488bf25aff790074c10b1f1",
}


def screens(doc, *, report_unknown=False):
    t = doc["t"]
    exact(
        {
            key: r.lab.digest(zlib.decompress(base64.b64decode(data, validate=True)))
            for key, data in doc["images"].items()
        },
        IMAGES,
    )
    rows = doc["frames"]
    exact(sorted(rows), ["hold", "quick"])
    blank = r.screen.grade(rows["hold"], t, t + 10000)
    need(
        blank["covered"]
        and not any(blank[k] for k in ("wrong", "unknown", "shown", "sends"))
    )
    row = rows["quick"]
    result = r.screen.grade(row, t + 1200, t + 10000)
    need(
        result["timely"]
        and not result["wrong"]
        and (report_unknown or not result["unknown"])
        and result["first_ms"] < 1000
    )
    begin, _, end = row["sends"][0]
    need(doc["retry"]["armed"] <= begin <= end <= doc["retry"]["oracle"]["start"])
    return (
        result,
        begin,
        {
            "first_ms": row["first"],
            "last_ms": row["last"],
            "clear_ms": row["clear"],
            "total": 95000,
        },
    )


def reads(doc):
    ids = doc["ids"]
    exact(sorted(ids), run.SKUS)
    t = doc["t"]
    seen = set()
    records = [
        doc["initial"],
        doc["normal"],
        doc["first"]["first"],
        doc["first"]["last"],
        doc["retry"]["first"],
        doc["retry"]["last"],
        doc["late"]["first"],
    ]
    previous = 0
    out = []
    for i, (v, wire, off) in enumerate(
        zip(records, doc["log"], [-11000, -7000, 0, 0, 1200, 1200, 6500], strict=True)
    ):
        exact(
            (
                wire["raw"],
                v["attempts"],
                wire["state"],
                wire["route"],
                len(wire["origin"]),
            ),
            (v["raw"], 1, "DIRECT", "direct", 1),
        )
        exact(r.study.wire(wire, ids, seen), (True, True))
        need(
            max(t + off, previous)
            <= v["start"]
            <= wire["start"]
            <= wire["end"]
            <= v["end"]
            < t + off + 1000
        )
        previous = v["end"]
        read = run.echo.Read(
            r.STORE,
            tuple(sorted(ids.items())),
            v["start"],
            previous,
            1,
            v["raw"].encode(),
        )
        out.append(read)
        items = run.echo.fare.snapshot(ids, read.raw)
        exact(sorted(items), run.SKUS)
        if i == 1:
            exact(
                items[SKU],
                {"status": "no_discount", "unit": 120000, "fee": None, "sku": SKU},
            )
        else:
            exact(
                items[SKU],
                {
                    "status": "timed",
                    "unit": 95000,
                    "fee": 4000 if i < 3 else 0,
                    "sku": SKU,
                    "start_ms": t - (18000 if not i else 3000),
                    "end_ms": t + 10000,
                },
            )
    r.shop.receipt(doc["initial_cart"], SKU, 95000, 96000, out[0].observed_ms, t - 8300)
    bill = doc["normal_cart"]
    exact(
        bill,
        {
            "start": bill["start"],
            "end": bill["end"],
            "sku": SKU,
            "unit": 120000,
            "total": 120000,
            "regular": 120000,
            "qty": 1,
            "fee": 0,
            "stored": 120000,
            "on_sale": False,
        },
    )
    need(out[1].observed_ms <= bill["start"] <= bill["end"] < t - 2750)
    return out


def historical_sources(original):
    sources = exp.sources()
    if original:
        sources["base"] = original_sources()
    raw = Path(exp.__file__).read_bytes()
    patch = b'    receipts = run.evidence({SKU: {"packet": f}}, doc["retry"]["answers"][0], t + 1200)\n'
    before = b"""    need(r.screen.grade(f, t + 1200, t + 10000)["timely"])
    receipts = {
        SKU: {
            "total": 95000,
            "first_ms": f["first"],
            "last_ms": f["last"],
            "clear_ms": f["clear"],
        }
    }
"""
    need(raw.count(patch) == 1)
    exact(sources["files"][1], r.lab.digest(raw))
    older = r.lab.digest(raw.replace(patch, before))
    exact(older, "c9adf6281a38db5af6981be0d42b381939d339933abade3d3ddfe26f9c7726ed")
    sources["files"][1] = older
    return sources


def verify(
    doc, *, original=True, report_unknown=False, guarded=False, replay_guard=False
):
    sources = exp.sources() if guarded else historical_sources(original)
    exact(doc["sources"], sources)
    t = run.w.num(doc["t"])
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    for tag, edge, offset, begin, end in [
        ("activated", "start", -18000, -16800, -12000),
        ("closed", "end", 10000, 10500, 16000),
    ]:
        for n, event in zip(run.SKUS, doc[tag], strict=True):
            exact(
                event, {"sku": n, "edge": edge, "due_ms": t + offset, "at": event["at"]}
            )
            need(t + begin <= event["at"] < t + end)
    frames, begin, receipt = screens(doc, report_unknown=report_unknown)
    uncertain = bool(frames["unknown"])
    quarantine = (guarded or replay_guard) and uncertain
    records = reads(doc)

    def at(stamp):
        return run.BASE | {"clock": lambda: stamp}

    with tempfile.TemporaryDirectory() as root:
        quick, late = Path(root) / "one", Path(root) / "two"
        for path in (quick, late):
            d.open_watch(path, approved=doc["ids"], **exp.options(t), **at(t - 12000))
        for i, (tag, offset, paths) in enumerate(
            [
                ("first", 0, [quick, late]),
                ("retry", 1200, [quick]),
                ("late", 6500, [late]),
            ]
        ):
            row = doc[tag]
            exact(row["at"], t + offset)
            a = records[2 + i * 2]
            pkt = run.packet(records[:2] + [a])
            exact(row["packet"], pkt.decode())
            need(a.observed_ms <= row["claimed"] < row["at"] + 1000)
            claims = [
                d.claim(path, a, pkt, limit=1, **at(row["claimed"]), **run.TRUST)
                for path in paths
            ]
            if tag == "late":
                exact(claims, [{"check": [], "deferred": [], "ticket": None}])
                exact(row["checked"], [])
                need(
                    "bill" not in row
                    and "last" not in row
                    and doc["completed_ms"] < row["at"]
                )
                continue
            b = records[3 + i * 2]
            bill = row["bill"]
            r.shop.receipt(
                bill,
                SKU,
                95000,
                96000 if i == 0 else 95000,
                row["claimed"],
                b.requested_ms,
            )
            if not i:
                need(bill["end"] <= row["changed"] <= b.requested_ms)
            need(b.observed_ms <= row["armed"] < row["at"] + 1000)
            until = row["at"] + 5901
            exact(
                row["entries"],
                {
                    SKU: {
                        "bill": run.live.quote(bill),
                        "verified": {
                            "status": "verified",
                            "sku": SKU,
                            "total": bill["total"],
                            "until_ms": until,
                            "announced_end_ms": None,
                        },
                        "guard": {"status": "current", "until_ms": until},
                    }
                },
            )
            for path, claim, answer in zip(paths, claims, row["answers"], strict=True):
                exact(claim["check"], [SKU])
                token = claim["ticket"]
                result = d.arm(
                    path,
                    a,
                    pkt,
                    b,
                    run.packet(records[:2] + [b]),
                    entries=row["entries"],
                    ticket=token,
                    **at(row["armed"]),
                    **run.TRUST,
                )
                exact(result, answer)
                if not i:
                    exact(result, {SKU: {"status": "hold"}})
                    d.finish(
                        path,
                        ticket=token,
                        receipts={},
                        consent=True,
                        **at(row["armed"]),
                    )
                else:
                    need(
                        result[SKU]["status"] == "matched"
                        and result[SKU]["total"] == 95000
                    )
                    need(d.once(path, sku=SKU, ticket=token, consent=True, **at(begin)))
                    r.shop.receipt(row["oracle"], SKU, 95000, 95000, begin, t + 3000)
                    need(t + 6310 <= doc["completed_ms"] < t + 6500)
                    receipts = {SKU: receipt}
                    if guarded or replay_guard:
                        receipts = run.evidence(
                            {SKU: {"packet": doc["frames"]["quick"]}},
                            row["answers"][0],
                            t + 1200,
                        )
                        exact(receipts, {} if quarantine else {SKU: receipt})
                    done = d.finish(
                        path,
                        ticket=token,
                        receipts=receipts,
                        consent=True,
                        **at(doc["completed_ms"]),
                    )
                    if not replay_guard:
                        exact(done, doc["completed"])
                    exact(
                        done,
                        {
                            "pending": False,
                            "blocked": int(quarantine),
                            "confirmed": int(not quarantine),
                        },
                    )
    result = {
        "before": doc["first"]["bill"]["total"],
        "after": receipt["total"],
        "first_after_visit_ms": receipt["first_ms"] - t,
        "first_after_retry_ms": frames["first_ms"],
        "dwell_ms": frames["ms"],
        "removed_before_end_ms": t + 10000 - receipt["clear_ms"],
        "gap_ms": frames["gap_ms"],
        "late_carts": len(doc["late"]["checked"]),
    }
    if report_unknown:
        result.update(
            unconfirmed_frames=frames["unknown"], ledger=done, accepted=not uncertain
        )
    return result
