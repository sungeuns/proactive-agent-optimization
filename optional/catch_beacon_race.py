"""Reprice adjacent real cart snapshots using bounded refresh on a local adapter."""

import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from tools import offerwatch_catch_beacon_retry as retry

from . import catch_beacon as replay

b, woo, need, flow = replay.b, replay.woo, replay.need, replay.flow
PLAN = replay.ROOT / "research/catch-beacon-race-plan.ko.md"
FILE = replay.ROOT / "results/measured/catch-beacon-race.json"
MODES = ("once", "positive", "all")
SCENES = ("stable", "change", "again")


def sources():
    return {
        "code": woo.digest(Path(__file__).read_bytes()),
        "plan": woo.digest(PLAN.read_bytes()),
        "retry": woo.digest(Path(retry.__file__).read_bytes()),
        "base": replay.sources(),
    }


class Advance:
    def __init__(self, series, rows, i, scene, counts):
        self.series, self.rows, self.index, self.scene, self.counts = (
            series,
            rows,
            i,
            scene,
            counts,
        )

    def current(self):
        j = self.index
        return replay.Recorded(
            self.counts, self.series[j], None, self.rows[j], False, replay.BASE
        )

    def offer(self):
        prev = self.current().offer()
        if (
            self.scene == "again"
            or self.scene == "change"
            and self.counts["offer"] == 1
        ):
            self.index += 1
        return prev

    def head(self):
        return self.current().head()

    def cart(self, *args):
        return self.current().cart(*args)


def trial(tmp, rows, series, scene, mode):
    summary = Counter(
        dict.fromkeys(
            (
                "trials",
                "hits",
                "miss",
                "eligible",
                "offer",
                "head",
                "cart",
                "second",
                "max_cart",
                "wrong",
            ),
            0,
        )
    )

    def clock():
        return replay.BASE

    for i in range(len(series) - (2 if scene == "again" else 1)):
        for qty in woo.QUANTITIES:
            for budget in woo.BUDGETS:
                cap = qty * budget
                summary["trials"] += 1
                db = Path(tmp) / f"{scene}-{mode}-{i}-{qty}-{cap}.db"
                b.device(
                    db,
                    "start",
                    replay.policy("campaign", qty, cap, replay.BASE + 50000),
                    clock=clock,
                )
                counts = Counter()
                vendor = Advance(series, rows, i, scene, counts)
                if mode == "once":
                    action = flow.check(db, vendor, mode="origin", clock=clock)
                else:
                    action = retry.check(
                        db, vendor, recheck_negative=mode == "all", clock=clock
                    )
                need(1 <= counts["offer"] <= 2 and counts["cart"] <= counts["offer"])
                summary.update(counts)
                summary["max_cart"] = max(summary["max_cart"], counts["cart"])
                summary["second"] += int(counts["offer"] == 2)
                latest = vendor.index
                bill = rows[latest]["carts"][qty - 1]
                target = bill["ok"] and bill["total"] <= cap
                summary["eligible"] += int(target)
                if action["status"] == "candidate":
                    card = action["card"]
                    need(
                        target
                        and card["revision"] == latest + 1
                        and card["total"] == bill["total"]
                        and card["campaign"] == rows[latest]["coupon"]["campaign"]
                    )
                    summary["hits"] += 1
                elif target:
                    summary["miss"] += 1
    return dict(summary)


def measure():
    rows = replay.inputs()
    series = [
        replay.public(i + 1, row, replay.BASE + 50000) for i, row in enumerate(rows)
    ]
    with tempfile.TemporaryDirectory() as tmp:
        return {
            "sources": sources(),
            "data": {
                scene: {mode: trial(tmp, rows, series, scene, mode) for mode in MODES}
                for scene in SCENES
            },
        }


def verify(doc):
    need(doc["sources"] == sources())
    data = doc["data"]
    need(set(data) == set(SCENES))
    for scene, cell in data.items():
        need(set(cell) == set(MODES))
        for mode, r in cell.items():
            b.fields(
                r,
                (
                    "trials",
                    "eligible",
                    "hits",
                    "miss",
                    "second",
                    "offer",
                    "cart",
                    "head",
                    "max_cart",
                    "wrong",
                ),
            )
            need(all(type(n) is int and n >= 0 for n in r.values()))
            need(r["trials"] == (336 if scene == "again" else 348))
            initial = cell["once"]["cart"]
            need(
                r["head"] == r["cart"] + (r["trials"] - initial if mode == "all" else 0)
            )
            if scene != "stable":
                need(
                    r["second"]
                    == {"once": 0, "positive": initial, "all": r["trials"]}[mode]
                )
            if scene == "change":
                need(r["hits"] == r["cart"] - initial)
            need(
                r["offer"] == r["second"] + r["trials"]
                and r["cart"] <= r["offer"] <= 2 * r["trials"]
            )
            need(
                r["max_cart"] <= 2
                and r["hits"] + r["miss"] == r["eligible"] <= r["trials"]
                and not r["wrong"]
            )
            if scene == "stable" or mode == "once":
                need(not r["second"] and r["max_cart"] == 1)
            if scene == "stable":
                need(not r["miss"])
            if scene == "again":
                need(not r["hits"])
        if scene == "change":
            need(len({r["eligible"] for r in cell.values()}) == 1)
            need(
                cell["once"]["hits"] < cell["positive"]["hits"] < cell["all"]["hits"]
                and not cell["all"]["miss"]
            )
    return data


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        measured = measure()
        verify(measured)
        if sys.argv[1] == "--measure":
            with FILE.open("x") as stream:
                print(b.ledger.encode(measured), file=stream)
        else:
            need(measured == json.loads(FILE.read_bytes()))
    print(verify(json.loads(FILE.read_bytes())))
