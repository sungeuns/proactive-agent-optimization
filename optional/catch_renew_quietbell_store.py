"""Validate real store writes, SQL accounting, timed wake-ups and all four cart outcomes."""

import argparse
import json
import re
from collections import Counter
from hashlib import sha256
from itertools import pairwise, product
from statistics import median

from . import catch_renew_quietbell_store_capture as capture
from . import catch_renew_quietbell_store_cases as lab
from . import catch_renew_quietbell_store_pair as pair
from . import catch_renew_quietbell_store_select as selective
from . import catch_renew_quietbell_store_warm as warm

PIN = "dc348b7b0219a188db4409d34bd7470dd1b0978cf864a51266125ffcb511263d"
MS = 1000000
STOCK = [
    "woocommerce_updated_product_stock",
    "woocommerce_variation_set_stock_status",
    "woocommerce_update_product_variation",
    "woocommerce_variation_set_stock",
]
FLAGS = {
    "feeOn": ["fee"],
    "feeOff": ["fee"],
    "freightOn": ["shipping"],
    "freightOff": ["shipping"],
    "empty": STOCK,
    "refill": STOCK,
    "rename": ["woocommerce_update_product"] * 6,
    "silentHold": [],
    "silentRelease": [],
    "silentExtend": [],
    "hold": [],
}
LIGHT = {
    "journal": ("revision",),
    "probe": ("revision", "held"),
    "fields": ("held", "fields"),
}
PAIRS = list(product(lab.ZONES, lab.CODES))


def need(ok, what):
    if not ok:
        raise ValueError(what)


def same(value, expected, what):
    def wire(v):
        return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False)

    need(wire(value) == wire(expected), what)


def op(row, after):
    need(
        set(row) == {"start", "end", "data"}
        and type(row["start"]) is int
        and type(row["end"]) is int
        and after <= row["start"] < row["end"],
        "request chronology",
    )
    return row["data"]


def metered(row):
    need(
        set(row) == {"queries", "ns", "value"}
        and type(row["queries"]) is int
        and row["queries"] >= 0
        and type(row["ns"]) is int
        and row["ns"] > 0,
        "meter",
    )
    return row["value"]


def verify_change(i, job, min_time):
    if i not in lab.OPS:
        same(job, None, "unexpected write")
        return None
    data = op(job, min_time)
    need(job["start"] <= data["start"] < data["end"] <= job["end"], "writer clock")
    action = lab.OPS[i]
    signals = FLAGS.get(action, ["woocommerce_update_product_variation"])
    wake = bool(signals) or action == "hold"
    written = wake and i not in lab.LOSE_ALL
    delivered = written and i not in lab.LOSE_SIGNAL
    same(metered(data["marker"]), written, "stored revision flag")
    same(
        data,
        {
            "start": data["start"],
            "end": data["end"],
            "events": signals,
            "direct": action == "hold",
            "native": delivered and bool(signals),
            "wake": delivered,
            "marker": data["marker"],
        },
        "hook or loss",
    )
    return data


def prices(i):
    queen = 97000 if 6 <= i < 58 else 96000
    if i >= 22:
        single = 96000
    elif 11 <= i < 16 or i == 17:
        single = 96001
    else:
        single = 95999
    return {"OW-Q": queen, "OW-S": single}


def guest(job, after, i, zone, sku, ids, held):
    receipt = op(job, after)
    times = {k: receipt[k] for k in ("started", "finished")}
    need(0 < times["started"] <= times["finished"], "cart clock")
    queen = sku == "OW-Q"
    if (queen and held) or (not queen and i == 7):
        error = "woocommerce_rest_product_" + (
            "partially_out_of_stock" if queen else "out_of_stock"
        )
        same(receipt, {**times, "status": 400, "error": error}, "stock denial")
        return None
    shipping = 4001 if zone == "63122" or i == 9 else 4000
    fee = int(queen and i == 3)
    unit = prices(i)[sku]
    total = shipping + unit + fee
    same(
        receipt,
        {
            **times,
            "status": 201,
            "id": ids[sku],
            "sku": sku,
            "fee": fee,
            "unit": unit,
            "shipping": shipping,
            "total": total,
            "variation": [
                {
                    "raw_attribute": "attribute_size",
                    "attribute": "size",
                    "value": "queen" if queen else "single",
                }
            ],
        },
        "guest total or option",
    )
    return receipt["total"]


def verify_scan(records, i, stamp, revision):
    run = records[i]
    data = op(run["probe"], stamp)
    need(run["probe"]["end"] <= run["decision"], "decision preceded signal")
    need(set(data) == {"revision", "held", "fields"}, "probe")
    same(metered(data["revision"]), revision, "missed seller revision")
    held = metered(data["held"])
    need(held in ([0, 0], [1, 0]), "bad private count")
    if i not in (53, 54, 55):
        same(held, [int(i == 1 or 5 <= i <= 52), 0], "unexpected expiry")
    if 53 <= i <= 55:
        need(
            held <= records[i - 1]["probe"]["data"]["held"]["value"],
            "hold grew without a writer",
        )
    fields = metered(data["fields"])
    need(re.fullmatch("[0-9a-f]{64}", fields), "light field fingerprint")
    if i:
        prev = records[i - 1]["probe"]["data"]["fields"]["value"]
        same(
            fields != prev,
            i in (3, 4, 6, 7, 8, 9, 10, 11, 16, 17, 18, 22, 58),
            "field drift",
        )
    return held[0]


def should_check(mode, records, i, due):
    if i == 0 or mode == "full":
        return True
    row = records[i]
    notice = row["change"]["data"] if row["change"] else {}
    native = notice.get("native", False)
    if mode == "hooks":
        return native
    if mode == "guard":
        return native or i % 5 == 0
    if mode == "timer":
        return notice.get("wake", False) or (due is not None and row["decision"] >= due)
    current = row["probe"]["data"]
    prev = records[i - 1]["probe"]["data"]
    different = any(current[key]["value"] != prev[key]["value"] for key in LIGHT[mode])
    if mode == "journal" and due is not None and row["decision"] >= due:
        return True
    return different or (mode == "probe" and i % 5 == 0)


def add_cost(c, row):
    c["queries"] += row["queries"]
    c["workNs"] += row["ns"]


def publication(row, mode, output, version, cart, held, cost):
    job = row["checked"][mode]
    result = op(job, row["decision"])
    need(set(result) == {"quote", "timer"} and job["end"] <= row["end"], "quote")
    actual = metered(result["quote"])
    add_cost(cost, result["quote"])
    same(actual, cart, "quote versus cart")
    cost["fullReads"] += 1
    cost["workerNs"] += job["end"] - job["start"]
    deadline = None
    if mode in ("timer", "journal"):
        timer = result["timer"]
        wait = metered(timer)
        add_cost(cost, timer)
        if held:
            need(type(wait) is int and 0 < wait <= 60, "unexpected timer")
            deadline = job["end"] + wait * 1000 * MS
        else:
            same(wait, None, "stray timer")
    else:
        same(result["timer"], None, "extra timer")
    if actual == output:
        need(mode not in row["posts"], "duplicate public revision")
    else:
        version += 1
        same(
            row["posts"].get(mode),
            {"revision": version, "totals": cart},
            "public payload",
        )
        need(job["end"] <= row["published"][mode] <= row["end"], "publication clock")
    return actual, version, deadline


def verify(doc):
    same(doc["sources"], capture.sources(), "source drift")
    session = doc["session"]
    v = session["version"]
    same(
        [v["wordpress"], v["woocommerce"], v["db_schema"]],
        ["7.2", "11.4.1", "11.4.1"],
        "versions",
    )
    ids = op(session["setup"], 0)
    need(
        set(ids) == {"OW-BED", *lab.CODES} and len(set(ids.values())) == 3,
        "variable IDs",
    )
    same(op(session["init"], session["setup"]["end"])["counts"], [1, 1, 0], "fixture")
    same(op(session["reservation"], session["init"]["end"]), ["1"], "one minute")
    epoch = session["epoch"]
    prev = session["reservation"]["end"]
    need(epoch >= prev, "epoch")
    counter = 0
    truth = []
    traces = {k: [] for k in lab.MODES}
    last = {k: (None, 0, None) for k in lab.MODES}
    timers = {k: [] for k in ("timer", "journal")}
    costs = {k: Counter() for k in lab.MODES}
    records = session["records"]
    hooks = Counter()
    for i, row in zip(range(lab.COUNT), records, strict=True):
        same(row["i"], i, "tick")
        at = epoch + i * lab.STEP * MS
        change = verify_change(i, row["change"], max(prev, at))
        if change:
            prev = row["change"]["end"]
            hooks.update(change["events"])
            counter += int(change["marker"]["value"])
        flag = verify_scan(records, i, max(at + 700 * MS, prev), counter)
        same(
            settled := sorted(row["carts"]),
            sorted(z + "-" + s for z, s in PAIRS),
            "cart set",
        )
        cart = [
            guest(row["carts"][z + "-" + s], row["decision"], i, z, s, ids, flag)
            for z, s in PAIRS
        ]
        truth.append(cart)
        need(all(row["carts"][k]["end"] <= row["end"] for k in settled), "late cart")
        same(sorted(row["posts"]), sorted(row["published"]), "publication")
        need(
            set(row["posts"]) <= set(row["checked"]) <= set(lab.MODES),
            "stray publisher",
        )
        for mode, (output, version, due) in last.items():
            cost = costs[mode]
            if mode in LIGHT:
                for key in LIGHT[mode]:
                    add_cost(cost, row["probe"]["data"][key])
                cost["lightReads"] += 1
                cost["workerNs"] += row["probe"]["end"] - row["probe"]["start"]
                if mode in ("journal", "probe") and change:
                    add_cost(cost, change["marker"])
                    cost["revisionWrites"] += int(change["marker"]["value"])
            active = should_check(mode, records, i, due)
            same(mode in row["checked"], active, "inconsistent wake")
            if active:
                if due is not None and row["decision"] >= due:
                    timers[mode].append(i)
                last[mode] = publication(row, mode, output, version, cart, flag, cost)
            traces[mode].append(last[mode][0])
        prev = row["end"]
    same(op(session["end"], prev), [0, 0, 0], "checkout cleanup")
    return truth, traces, costs, timers, hooks


def segments(records, truth, trace, mode):
    changes = [i for i in range(1, len(truth)) if truth[i] != truth[i - 1]]
    delayed = []
    lost = []
    for i, stop in pairwise([*changes, len(truth)]):
        sent = next((j for j in range(i, stop) if mode in records[j]["posts"]), None)
        if sent is None:
            lost.append(i)
        elif sent > i:
            source = records[i]["change"]
            start = source["end"] if source else records[i]["probe"]["end"]
            elapsed = (records[sent]["published"][mode] - start) // MS
            delayed.append([i, sent, elapsed])
    bad = Counter()
    matching = 0
    for offered, wanted in zip(trace, truth, strict=True):
        matching += int(offered == wanted)
        for item, actual in zip(offered, wanted, strict=True):
            if item != actual:
                bad[
                    "unavailable"
                    if actual is None
                    else "absent"
                    if item is None
                    else "amount"
                ] += 1
    return {
        "changed": len(changes),
        "onTime": len(changes) - len(lost) - len(delayed),
        "late": delayed,
        "lost": lost,
        "matching": matching,
        "errors": dict(bad),
    }


def audit(doc):
    truth, traces, costs, timers, hooks = verify(doc)
    records = doc["session"]["records"]
    result = {}
    for mode, trace in traces.items():
        stats = segments(records, truth, trace, mode)
        cost = costs[mode]
        posted = [r["i"] for r in records if mode in r["posts"]]
        result[mode] = {
            **stats,
            "fullReads": cost["fullReads"],
            "noop": cost["fullReads"] - len(posted),
            "lightReads": cost["lightReads"],
            "revisionWrites": cost["revisionWrites"],
            "queries": cost["queries"],
            "workMs": round(cost["workNs"] / MS, 2),
            "workerMs": round(cost["workerNs"] / MS, 2),
            "posts": posted,
            "timers": timers.get(mode, []),
        }
    carts = [j for r in records for j in r["carts"].values()]
    alerts = [(r["decision"] - r["probe"]["start"]) // MS for r in records]
    return {
        "modes": result,
        "carts": len(carts),
        "stockRejected": sum(j["data"]["status"] == 400 for j in carts),
        "cartWorkerMs": sum(j["end"] - j["start"] for j in carts) // MS,
        "probeMedianMs": median(alerts),
        "hooks": dict(hooks),
        "expired": next(
            r["i"]
            for r in records
            if r["i"] > 24 and r["probe"]["data"]["held"]["value"] == [0, 0]
        ),
        "overruns": sum(
            r["end"] > doc["session"]["epoch"] + (r["i"] + 1) * lab.STEP * MS
            for r in records
        ),
    }


def read():
    raw = capture.OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN, "receipt")
    return json.loads(raw)


WARM = "5f99c97fbf349b888cdfbc529d4ee584db9cd01abc5d9555271bdda9673e70da"
PAIR = "8440232ef61d5f368e7a62169785641114ecaa85b7f7ccb22f9d5c4926445444"


def evidence(path, digest):
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == digest, "supplement digest")
    return json.loads(raw)


def elapsed(job):
    return job["end"] - job["start"]


def validate_write(change, i, prev):
    if i not in warm.WRITES:
        same(change, None, "unexpected warm change")
        return prev
    write = op(change, prev)
    same(
        write["events"],
        FLAGS.get(warm.WRITES[i], ["woocommerce_update_product_variation"]),
        "warm write",
    )
    return change["end"]


def audit_warm(doc):
    same(doc["sources"], warm.sources(), "warm sources")
    d = doc["session"]
    ids = op(d["setup"], 0)
    same(op(d["init"], d["setup"]["end"])["counts"], [1, 1, 0], "initial store")
    clock = d["init"]["end"]
    work = Counter()
    for mode in warm.LANES:
        a, b = d["boot"][mode]
        need(clock < a < b, "worker startup")
        clock = b
        work[mode] += b - a
        same(op(d["finished"][mode], a), [mode, warm.N], "worker finish")
    stale = {k: [] for k in warm.LANES}
    truth = []
    selections = []
    prior = None
    estimate = 0
    head = None
    for i, row in zip(range(warm.N), d["rows"], strict=True):
        same(row["i"], i, "warm ordering")
        clock = validate_write(row["write"], i, clock)
        for mode in warm.LANES:
            job = row["warm"][mode]
            op(job, clock)
            clock = job["end"]
            work[mode] += elapsed(job)
        held = int(i == 1 or 5 <= i < 23)
        # The supplementary last stage restores the base queen price sooner.
        k = i if i < 24 else 58
        carts = [
            guest(row["cart"][sku], clock, k, "04524", sku, ids, held)
            for sku in lab.CODES
        ]
        totals = carts + [None if v is None else v + int(i != 9) for v in carts]
        truth.append(totals)
        official = metered(op(row["fresh"], clock)["quote"])
        same(official, totals, "new process vs independent carts")
        check = op(row["probe"], clock)
        signature = [metered(check["fields"]), metered(check["held"])]
        same(signature[1], [held, 0], "supplement reservation")
        work["fresh"] += elapsed(row["fresh"])
        work["probe"] += elapsed(row["probe"])
        for name in warm.LANES:
            value = metered(row["warm"][name]["data"])
            target = signature if name == "fields" else official
            if target != value:
                stale[name].append(i)
        if prior != signature:
            selections.append(i)
            estimate += elapsed(row["fresh"])
            head = official
        same(head, official, "supplement field detection")
        prior = signature
        clock = max(
            row["probe"]["end"],
            row["fresh"]["end"],
            *(job["end"] for job in row["cart"].values()),
        )
    same(op(d["end"], clock), [0, 0, 0], "warm cleanup")
    return {
        "wrong": stale,
        "reads": selections,
        "activeMs": {k: round(v / MS, 2) for k, v in work.items()},
        "estimateMs": round((estimate + work["fields"]) / MS, 2),
    }, truth


SELECT = "3e088f10bd87f7f1ce4429bc016a93678e7143dd3138f76d32277cb4486d8c6c"


def audit_pair(doc, truth, reads=None):
    same(
        doc["sources"],
        pair.sources() if reads is None else selective.sources(),
        "pair sources",
    )
    comparisons = []
    need(len(doc["sessions"]) == 2, "paired runs")
    for repeat, d in enumerate(doc["sessions"]):
        ids = op(d["setup"], 0)
        need((ids["OW-Q"] > ids["OW-S"]) == bool(repeat), "option order")
        same(op(d["init"], d["setup"]["end"])["counts"], [1, 1, 0], "pair setup")
        a, clock = d["boot"]
        need(d["init"]["end"] < a < clock, "boot")
        startup = clock - a
        costs = Counter(flush=startup)
        queries = Counter()
        for i, row in zip(range(warm.N), d["rows"], strict=True):
            clock = validate_write(row["write"], i, clock)
            order = ("fresh", "flush") if i % 2 == repeat else ("flush", "fresh")
            for mode in order:
                job = row[mode]
                data = op(job, clock)
                measure = data["quote"] if mode == "fresh" else data
                target = truth[i]
                if mode == "flush" and reads is not None:
                    target = {"refresh": i in reads, "totals": truth[i]}
                same(metered(measure), target, "paired totals")
                costs[mode] += elapsed(job)
                queries[mode] += measure["queries"]
                clock = job["end"]
        same(op(d["finished"], a), ["flush", warm.N], "paired worker")
        same(op(d["end"], clock), [0, 0, 0], "paired cleanup")
        comparisons.append(
            {
                "freshMs": round(costs["fresh"] / MS, 2),
                "flushMs": round(costs["flush"] / MS, 2),
                "bootMs": round(startup / MS, 2),
                "ratio": round(costs["fresh"] / costs["flush"], 2),
                "queries": dict(queries),
            }
        )
    return comparisons


def report(doc, wd, pd, sd):
    result = audit(doc)
    extension, truth = audit_warm(wd)
    result["warm"] = extension
    result["pair"] = audit_pair(pd, truth)
    result["select"] = audit_pair(sd, truth, extension["reads"])
    return result


def compute():
    return report(
        read(),
        evidence(warm.OUT, WARM),
        evidence(pair.OUT, PAIR),
        evidence(selective.OUT, SELECT),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="new disposable shop, saved evidence remains unchanged",
    )
    args = parser.parse_args()
    print(
        json.dumps(
            report(
                capture.measure(), warm.measure(), pair.measure(), selective.measure()
            )
            if args.replay
            else compute(),
            separators=(",", ":"),
        )
    )


if __name__ == "__main__":
    main()
