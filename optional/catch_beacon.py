"""Replay measured Woo carts through the same on-disk decision adapter as the live study."""

import hashlib
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from tools import offerwatch_catch_beacon_flow as flow

from . import catch_ledger_woo as woo

b = flow.b
ROOT = woo.ROOT
need = b.need
PLAN = ROOT / "research/catch-beacon-plan.ko.md"
OUT = ROOT / "results/measured/catch-beacon.json"
BASE = 1800000000000
SCOPE = {"store": "demo", "sku": "OW-LEDGER-01", "channel": "web", "currency": "KRW"}
SCENES = {"current": 0, "late": 1, "two": 2, "five": 5, "shared": 1, "offline": 1}
COUNTS = (
    "hits",
    "extra",
    "miss",
    "cart",
    "head",
    "offer",
    "visits",
    "attempts",
    "blocked",
)


def sources():
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            PLAN,
            woo.FILE,
            Path(woo.__file__),
            Path(b.__file__),
            Path(b.ledger.__file__),
            Path(flow.__file__),
        )
    }


def policy(intent, qty, limit, until):
    return {
        **SCOPE,
        "qty": qty,
        "intent": intent,
        "step": qty * 1000 if intent == "saving" else 0,
        "cap": limit,
        "consent": True,
        "until_ms": until,
    }


def public(n, row, deadline):
    code = row["coupon"]
    item = {**SCOPE, "revision": n, "active": code["public"]}
    if item["active"]:
        item.update(unit=120000, stock=True, end_ms=deadline)
        item.update(
            {
                k: code[k]
                for k in (
                    "code",
                    "campaign",
                    "kind",
                    "amount",
                    "minimum",
                    "limit",
                    "fee",
                )
            }
        )
    b.validate(item)
    return item


def inputs():
    data = json.loads(woo.FILE.read_bytes())
    woo.verify(data)
    return data["rows"]


class Recorded:
    def __init__(self, sample, latest, old, row, shared, when):
        self.sample, self.latest, self.old = sample, latest, old
        self.row, self.shared, self.when = row, shared, when

    def head(self):
        self.sample["head"] += 1
        return b.head(self.old if self.shared else self.latest)

    def offer(self):
        self.sample["offer"] += 1
        return self.latest

    def cart(self, sku, qty, code):
        self.sample["cart"] += 1
        self.shared = False
        need(sku == SCOPE["sku"])
        bill = self.row["carts"][qty - 1]
        usable = bill["ok"] and bill["code"] == code
        return {
            "sku": sku,
            "qty": qty,
            "code": code,
            "total": bill["total"] if usable else bill["plain"],
            "applied": usable,
            "stock": True,
            "checked_ms": self.when,
        }


def profile(db, rows, series, mode, scene, intent, qty, cap):
    sample = Counter(dict.fromkeys(COUNTS, 0))
    targets = woo.labels(intent, qty, cap)
    got = set()
    time_ms = BASE - 100

    def clock():
        return time_ms

    b.device(db, "start", policy(intent, qty, cap, BASE + 500000), clock=clock)
    for i, row in enumerate(rows):
        if scene == "offline" and i % 2:
            continue
        sample["visits"] += 1
        time_ms = BASE + i * 10000
        cached = series[max(0, i - SCENES[scene])]
        vendor = Recorded(sample, series[i], cached, row, scene == "shared", time_ms)
        action = flow.check(db, vendor, cached, mode, clock=clock)
        sample["attempts"] += 1
        if action["status"] != "candidate":
            sample["blocked"] += int(
                action["status"]
                in ("outdated", "behind", "mismatch", "spent", "refresh")
            )
            continue
        need(action["card"]["campaign"] == row["coupon"]["campaign"])
        need(action["card"]["total"] == row["carts"][qty - 1]["total"])
        need(flow.begin(db, vendor, action["card"], clock=clock)["status"] == "ready")
        interval = (time_ms + 20, time_ms + 3220)
        time_ms += 3300
        done = flow.receipt(db, vendor, action["card"], interval, clock=clock)
        need(done["status"] == "confirmed")
        got.add(i)
    sample.update(
        hits=len(got & targets), extra=len(got - targets), miss=len(targets - got)
    )
    need(b.device(db, "status", clock=clock)["confirmed"] == len(got))
    return dict(sample)


def aggregate(data, scene, mode, intent):
    return Counter({k: sum(r[k] for r in data[scene][mode][intent]) for k in COUNTS})


def measure():
    rows = inputs()
    offers = [public(i + 1, row, BASE + 500000) for i, row in enumerate(rows)]
    evidence = {}
    with tempfile.TemporaryDirectory() as tmp:
        for scene in SCENES:
            evidence[scene] = {}
            for mode in flow.STRATEGIES:
                evidence[scene][mode] = {}
                for intent in woo.INTENTS:
                    evidence[scene][mode][intent] = [
                        profile(
                            Path(tmp) / f"{scene}-{mode}-{intent}-{q}-{cap}.db",
                            rows,
                            offers,
                            mode,
                            scene,
                            intent,
                            q,
                            q * cap,
                        )
                        for q in woo.QUANTITIES
                        for cap in woo.BUDGETS
                    ]
            print("Recorded", scene, flush=True)
    return {"sources": sources(), "data": evidence}


def verify(doc):
    need(doc["sources"] == sources())
    data = doc["data"]
    need(set(data) == set(SCENES))
    for scene, cell in data.items():
        need(set(cell) == set(flow.STRATEGIES))
        for mode, entry in cell.items():
            need(set(entry) == set(woo.INTENTS))
            for intent, profiles in entry.items():
                need(len(profiles) == 12)
                for i, profile_data in enumerate(profiles):
                    q = i // 3 + 1
                    target = woo.labels(intent, q, q * woo.BUDGETS[i % 3])
                    need(
                        set(profile_data) == set(COUNTS)
                        and all(
                            type(v) is int and 0 <= v <= 120
                            for v in profile_data.values()
                        )
                    )
                    s = profile_data
                    need(s["hits"] + s["miss"] == len(target))
                    need(
                        s["hits"] + s["extra"]
                        <= s["cart"]
                        <= s["attempts"]
                        == s["visits"]
                        == (15 if scene == "offline" else 30)
                    )
                    need(
                        s["head"]
                        == s["cart"]
                        + 2 * (s["hits"] + s["extra"])
                        + (s["visits"] if mode == "head" else 0)
                    )
                    if mode == "origin":
                        need(s["offer"] == s["visits"])
                    if (
                        mode == "origin"
                        or mode == "head"
                        and scene != "shared"
                        or scene == "current"
                    ) and scene != "offline":
                        need(s["hits"] == s["cart"] == len(target) and s["extra"] == 0)
    return data


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        measured = measure()
        verify(measured)
        if sys.argv[1] == "--measure":
            with OUT.open("x") as stream:
                print(b.ledger.encode(measured), file=stream)
        else:
            need(measured == json.loads(OUT.read_bytes()))
    data = verify(json.loads(OUT.read_bytes()))
    for scene in SCENES:
        for mode in flow.STRATEGIES:
            print(
                scene,
                mode,
                [
                    [a[k] for k in ("hits", "extra", "cart", "head", "offer")]
                    for intent in woo.INTENTS
                    if (a := aggregate(data, scene, mode, intent))
                ],
            )
