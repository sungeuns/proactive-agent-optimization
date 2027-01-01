"""Rebuild all six comparisons from Woo responses, archive receipts and desktop frames."""

import base64
import json
import sys
import tempfile
import zlib
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_delivery_review as g
from . import catch_renew_repair as lab

run, seller, need, exact = lab.run, lab.seller, lab.need, lab.exact
d, r = run.delivery, run.r


def archive(doc, views):
    exact(doc["pilot"], lab.sources())
    case, t = doc["case"], doc["t"]
    log = doc["repair"]
    reads = list(views.values())
    intact = [lab.frame(v) for v in reads]
    copies = [lab.corrupt(case, i, b) for i, b in enumerate(intact)]
    slots = [
        [v.requested_ms, v.observed_ms, seller.digest(b)]
        for v, b in zip(reads, intact, strict=True)
    ]
    early, late = g.phases(case)
    other = min(set(run.SKUS) - set(early + late))
    issues = [[], [early[0], late[0]], [other, early[1]], []]
    trade = []
    for i, (a, b) in enumerate(zip(intact, copies, strict=True)):
        left = {x[0]: x[1:] for x in seller.decode(a)[2]}
        right = {x[0]: x[1:] for x in seller.decode(b)[2]}
        exact(
            sorted(k for k in left if left[k] != right.get(k)),
            issues[i] if i < 4 else [],
        )
        for k, row in right.items():
            if row != left[k]:
                exact(row, [120000, 120000, True])
                need(left[k][2] and left[k][1] < 120000)
        exact(sorted(set(left) - set(right)), [early[0]] if i == 1 else [])
        trade.append(
            seller.frame(
                *slots[i][:2], [[k, x, y, y < x] for k, (x, y, _) in right.items()]
            )
        )
    first = lab.manifest(t, slots[:4])
    damaged, before = seller.resolve(first, copies[:4], None)
    fixed, after = seller.resolve(first, copies[:4], lambda i: intact[i])
    money, _ = seller.resolve(
        lab.manifest(t, [[x, y, None] for x, y, _ in slots[:4]]), trade[:4], None
    )
    exact(
        [log["damaged"], log["before"], log["after"], log["money"]],
        [damaged.decode(), before, after, money.decode()],
    )
    deadlines = [
        min(row["start"] for row in doc[tag + "_bills"])
        for tag in ("initial", "early", "late")
    ]
    deadlines.extend([doc["claimed"], doc["now"], doc["restart_ms"]])
    for v, start, stop in zip(reads, log["written"], deadlines, strict=True):
        need(v.observed_ms <= run.w.num(start) <= stop)
    last = log["written"][3]
    for j, (i, begin, finish, size) in zip((1, 2), log["fetch"], strict=True):
        need(
            j == i
            and size == len(intact[i])
            and last <= begin <= finish <= doc["claimed"]
        )
        last = finish
    for i, (when, raw), end in zip(
        (4, 5, 6),
        log["checks"],
        (doc["claimed"], doc["armed_ms"], doc["restart_ms"]),
        strict=True,
    ):
        need(max(last, log["written"][i - 1]) <= when <= end)
        actual, state = seller.resolve(lab.manifest(t, slots[:i]), intact[:i], None)
        need(all(x[1] == "ok" for x in state))
        exact(raw, actual.decode())
        need((i != 4 or actual == fixed) and not json.loads(raw)[2])
        need(seller.read(actual, since=t - 12000, review=t)[1] == run.packet(reads[:i]))
        last = when
    choices, body = lab.choices(doc, views["first"], damaged, fixed, money)
    exact(body, doc["visible"])
    exact(
        choices,
        {
            "html": g.names(108, 107, 106, 105),
            "amount": sorted([early[1], other, *late], reverse=True),
            "strict": [late[1]],
            "witness": late[::-1],
            "markup": sorted(early + late, reverse=True),
        },
    )
    exact(doc["selected"], choices | {"packet": choices["markup"]})
    partial = {}
    for keep in ((), (1,), (2,), (1, 2)):
        candidate, _ = seller.resolve(
            first, copies[:4], lambda i, kept=keep: intact[i] if i in kept else None
        )
        key = "".join(map(str, keep)) or "none"
        partial[key] = {}
        for name in ("strict", "witness"):
            decision, _ = seller.read(
                candidate, since=t - 12000, review=t, strict=name == "strict"
            )
            partial[key][name] = decision
            check = set(decision["check"])
            need(check <= set(early + late))
            if name == "strict":
                need(not check.intersection(decision["uncertain"]))
    return partial


def decisions(doc, views, *, report_unknown):
    t = doc["t"]
    truth = sorted(n for batch in g.phases(doc["case"]) for n in batch)
    need(t - 2750 <= doc["html_ms"][0] <= doc["html_ms"][1] < t)
    a, b, c = (views[k] for k in ("first", "last", "reopen"))
    need(
        a.observed_ms
        <= doc["claimed"]
        <= b.requested_ms
        <= b.observed_ms
        <= doc["now"]
        <= doc["armed_ms"]
        < t + 1000
    )
    g.prior.check_items(doc, None, "bills", run.SKUS, doc["claimed"], b.requested_ms)
    shock = doc["case"] == "fare"
    if shock:
        need(max(x["end"] for x in doc["bills"]) <= doc["change_ms"] <= b.requested_ms)
    else:
        need("change_ms" not in doc)
    for name, bill, receipt in zip(run.SKUS, doc["bills"], doc["oracle"], strict=True):
        exact(
            doc["entries"][name],
            {
                "bill": run.live.quote(bill),
                "verified": {
                    "status": "verified",
                    "sku": name,
                    "total": bill["total"],
                    "until_ms": t + 5901,
                    "announced_end_ms": None,
                },
                "guard": {"status": "current", "until_ms": t + 5901},
            },
        )
        r.shop.receipt(
            receipt,
            name,
            r.prev.unit(name),
            95000 if shock else 96000,
            doc["armed_ms"],
            t + 3000,
        )
    exact(
        doc["common"],
        r.renew.private.review_selected(
            b, store=r.STORE, entries=doc["entries"], now_ms=doc["now"], **run.TRUST
        ),
    )
    packets = [run.packet(list(views.values())[:3] + [x]) for x in (a, b, c)]
    exact([doc["packet"], doc["packet2"]], [p.decode() for p in packets[:2]])
    frames = json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))
    screens = g.grade(doc, frames, truth, report_unknown=report_unknown)
    with tempfile.TemporaryDirectory() as root:
        db = Path(root) / "watch.sqlite"

        def at(stamp):
            return run.BASE | {"clock": lambda: stamp}

        exact(
            d.open_watch(
                db,
                approved=doc["ids"],
                watches=r.settings(t)["watches"],
                until_ms=t + 10000,
                consent=True,
                kr_single=True,
                **at(t - 12000),
            ),
            doc["opened"],
        )
        claim = d.claim(db, a, packets[0], limit=4, **run.TRUST, **at(doc["claimed"]))
        token = claim.pop("ticket")
        exact(claim, {"check": truth[::-1], "deferred": []})
        armed = d.arm(
            db,
            a,
            packets[0],
            b,
            packets[1],
            ticket=token,
            entries={n: doc["entries"][n] for n in truth},
            **run.TRUST,
            **at(doc["armed_ms"]),
        )
        exact(armed, doc["armed"])
        sends = sorted(
            (send[0], n) for n in truth for send in frames[n]["packet"]["sends"]
        )
        for stamp, n in sends:
            need(d.once(db, sku=n, ticket=token, consent=True, **at(stamp)))
        receipts = run.evidence(frames, armed, t)
        exact(receipts, doc["receipts"])
        need(
            t + 5160
            <= doc["completed_ms"]
            <= c.requested_ms
            <= c.observed_ms
            <= doc["restart_ms"]
            < t + 6000
        )
        exact(
            d.finish(
                db,
                ticket=token,
                receipts=receipts,
                consent=True,
                **at(doc["completed_ms"]),
            ),
            doc["completed"],
        )
        exact(
            doc["completed"],
            {
                "pending": False,
                "confirmed": len(receipts),
                "blocked": len(sends) - len(receipts),
            },
        )
        replay = d.claim(
            db, c, packets[2], limit=4, **run.TRUST, **at(doc["restart_ms"])
        )
        replay.pop("ticket")
        exact(replay, doc["restart"])
        exact(replay["check"], ["WX-101"] if shock else [])
        exact(d.cancel(db, **at(doc["restart_ms"])), doc["cancel"])
    return {"screens": screens, "partial": archive(doc, views)}


def verify(rows):
    with patch.object(g, "decisions", decisions), patch.object(run, "MODES", lab.MODES):
        return g.verify(rows, original=False, report_unknown=True)


def main(args):
    if args == ["--assemble"]:
        rows = [
            json.loads((lab.FOLDER / f"renew-repair-{case}.json").read_bytes())
            for case in run.CASES
        ]
        verify(rows)
        with lab.OUTPUT.open("xb") as f:
            f.write(run.w.encode(rows).encode())
    else:
        need(not args)
    print(json.dumps(verify(json.loads(lab.OUTPUT.read_bytes())), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
