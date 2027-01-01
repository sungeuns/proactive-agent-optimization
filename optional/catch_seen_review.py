"""Rebuild selections, quotes and display outcomes independently from a saved run."""

import base64
import tempfile
import zlib
from pathlib import Path

from . import catch_seen as run

seen, exact, need, echo = run.seen, run.exact, run.need, run.echo
SKUS, BASE, OK = run.SKUS, run.BASE, run.OK


def reconstruct(row, ids, t, records, tokens):
    now = row["now"]
    at = row["at"]
    need(at <= now < at + 1000)
    reads = []
    for tag, r in zip(("first", "last"), records, strict=True):
        exact([r["state"], r["route"], len(r["origin"])], ["DIRECT", "direct", 1])
        exact(run.study.wire(r, ids, tokens), (True, True))
        v = row[tag]
        exact((v["raw"], v["attempts"]), (r["raw"], 1))
        need(at <= v["start"] <= r["start"] <= r["end"] <= v["end"] <= now)
        item = echo.Read(
            run.study.STORE,
            tuple(sorted(ids.items())),
            v["start"],
            v["end"],
            1,
            v["raw"].encode(),
        )
        items = echo.fare.snapshot(ids, item.raw)
        exact(sorted(items), SKUS)
        for j, name in enumerate(SKUS):
            exact(
                items[name],
                {
                    "status": "timed",
                    "sku": name,
                    "unit": run.unit(name),
                    "fee": 4000,
                    "start_ms": t - 3000,
                    "end_ms": t + (32000 if j < 10 else 34000),
                },
            )
        reads.append(item)
    first, last = reads
    exact(sorted(row["entries"]), sorted(row["names"]))
    for name, b in zip(row["names"], row["bills"], strict=True):
        run.shop.receipt(
            b, name, run.unit(name), 96000, first.observed_ms, last.requested_ms
        )
        exact(
            row["entries"][name],
            {
                "bill": run.prev.quote(b),
                "verified": {
                    "sku": name,
                    "status": "verified",
                    "total": run.unit(name) + 4000,
                    "announced_end_ms": None,
                    "until_ms": at + 5901,
                },
                "guard": {"status": "current", "until_ms": at + 5901},
            },
        )
    exact(
        row["out"],
        seen.private.review_selected(
            last,
            store=run.study.STORE,
            entries=row["entries"],
            now_ms=now,
            consent=True,
            origin_current=True,
            kr_single=True,
        ),
    )
    for name, b in zip(SKUS, row["oracle"], strict=True):
        run.shop.receipt(b, name, run.unit(name), 96000, now, at + 3000)
    return first, last


def verify(doc):
    exact(doc["sources"], run.sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    n = doc["early"]
    t = run.w.num(doc["t"])
    ids = doc["ids"]
    exact(sorted(ids), SKUS)
    need(n in (9, 1) and len(doc["log"]) == 8)
    for key, edge in (("start_jobs", "start"), ("closed", "end")):
        for j, (r, name) in enumerate(zip(doc[key], SKUS, strict=True)):
            due = t - 3000 if edge == "start" else t + (32000 if j < 10 else 34000)
            exact(r, {"sku": name, "edge": edge, "due_ms": due, "at": r["at"]})
            need(
                t - 1800 <= r["at"] < t
                if edge == "start"
                else t + 34500 <= r["at"] < t + 40000
            )
    images = {img for name in SKUS for img in doc["templates"][name].values()}
    exact(
        run.lab.digest(run.w.encode(doc["templates"]).encode()),
        "a2cf6073d28995c0dad4a49395295c2d3c77dcdcaef8615fbe61c3b4c09e2665",
    )
    need(images == set(doc["images"]) and len(images) == 41)
    for digest, raw in doc["images"].items():
        exact(
            run.lab.digest(zlib.decompress(base64.b64decode(raw, validate=True))),
            digest,
        )
    totals = {}
    tokens = set()
    seen_first = set()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "watch.db"
        seen.open_watch(db, **run.options(ids, t), clock=lambda: t - 2000)
        for i, (mode, row) in enumerate(zip(run.order(n), doc["visits"], strict=True)):
            at = t + i * 7500
            exact((row["at"], row["mode"]), (at, mode))
            exact(sorted(row["withdraw"]), run.blocked(n) if not i else [])
            first, last = reconstruct(
                row, ids, t, doc["log"][i * 2 : i * 2 + 2], tokens
            )
            outcomes, gap = run.analyze(row)
            names = row["names"]
            if mode in ("first", "history"):
                result = seen.claim(
                    db,
                    first,
                    **OK,
                    limit=10 if i else 20,
                    clock=lambda first=first: first.observed_ms,
                )
                ticket = result.pop("ticket")
                exact(row["selection"], result)
                exact(names, result["check"])
                exact(sorted(names), run.blocked(n) if i else SKUS)
                exact(
                    row["out"],
                    seen.arm(
                        db,
                        last,
                        **OK,
                        ticket=ticket,
                        entries=row["entries"],
                        clock=lambda row=row: row["now"],
                    ),
                )
                completed = seen.finish(
                    db,
                    **BASE,
                    consent=True,
                    ticket=ticket,
                    outcomes=outcomes,
                    clock=lambda at=at: at + 5200,
                )
                exact(row["completed"], completed)
                exact(
                    completed,
                    {
                        "visible": 20 if i else 10,
                        "blocked": 0,
                        "pending": False,
                        "remaining": 0 if i else 10,
                    },
                )
                if not i:
                    exact(doc["reopen"], completed)
            else:
                exact(names, run.baseline(mode, first, first.observed_ms))
                exact(names, SKUS[:10][::-1] if mode == "deadline" else SKUS[10:][::-1])
            visible = {name for name, r in outcomes.items() if r["status"] == "visible"}
            need(len(visible) == 10)
            delays = [outcomes[s]["first_ms"] - at for s in visible]
            durations = [
                outcomes[s]["last_ms"] - outcomes[s]["first_ms"] for s in visible
            ]
            totals[mode] = {
                "carts": len(names),
                "first": len(visible - seen_first),
                "repeats": len(visible & seen_first),
                "cumulative": len(visible | seen_first),
                "gap_ms": gap,
                "first_ms": [min(delays), max(delays)],
                "visible_ms": [min(durations), max(durations)],
            }
            if not i:
                seen_first = visible
        exact(doc["cancel"], seen.cancel(db, **BASE))
    return totals
