"""Recorded and isolated checks of hidden fees, unavailable carts and guard notices."""

import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_dropgate_woo as fixture

OUT = fixture.ROOT / "results/measured/catch-renew-dropgate-woo.json"
PLAN = fixture.ROOT / "research/catch-renew-dropgate-woo-plan.ko.md"
PATH = [
    (120000, 1, 0, 0),
    (100000, 1, 0, 15),
    (100000, 1, 10000, 40),
    (100000, 1, 10001, 75),
    (100000, 1, 0, 15),
    (100000, 0, 0, 40),
    (100000, 1, 0, 75),
    (100000, 1, 0, 0),
    (100000, 0, 0, 15),
    (95000, 0, 25000, 40),
    (95000, 1, 25000, 75),
    (95000, 1, 0, 15),
    (95000, 1, 1, 40),
    (120000, 1, 0, 75),
]


def now():
    return time.time_ns() // 1000000


def run():
    data = {
        "sources": fixture.sources(),
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "steps": [],
    }
    with fixture.shop() as merchant, ThreadPoolExecutor(2) as pool:
        data["initial"] = merchant.read()
        for target in PATH:
            step = {}
            if target[-1]:
                future = pool.submit(merchant.edit, *target)
                note = merchant.notice(timeout=4)
                step["noticed"] = now()
                step["note"] = note
                if not note:
                    raise ValueError("note missing")
                step["before"] = merchant.quote()
                step["edit"] = future.result()
            else:
                step["edit"] = merchant.edit(*target)
            step["warm"] = merchant.quote()
            step["again"] = merchant.quote()
            step["cold"] = merchant.oracle()
            step["read"] = merchant.read()
            step["left"] = merchant.notice(timeout=0)
            print(
                target,
                step["edit"]["version"],
                step["warm"]["amount"],
                step["cold"]["amount"],
                file=sys.stderr,
                flush=True,
            )
            data["steps"].append(step)
    from . import catch_renew_dropgate_woo_race as race

    data["race"] = race.run()
    return data


PIN = "9fa0b7fd8cc6d57663e8dd6f38a82d4793b86194ee6f7304e5f11bebbc2f6ed8"
CAP = 110000
BASE = (120000, 1, 0)


def need(ok, detail):
    if not ok:
        raise ValueError("DropGate " + detail)


def same(actual, expected, why):
    need(
        json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True), why
    )


def clock(*stamps):
    need(
        all(type(x) is int and x > 0 for x in stamps)
        and list(stamps) == sorted(stamps),
        "clock",
    )


def frozen():
    from . import catch_renew_dropgate_woo_race as race

    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN, "archive drift")
    data = json.loads(raw)
    original = {k: v for k, v in data.items() if k != "race"}
    need(
        sha256(json.dumps(original, separators=(",", ":")).encode()).hexdigest()
        == race.ORIGINAL,
        "first capture drift",
    )
    return data


def total(state):
    return state[0] + state[2] if state[1] else None


def shown(amount):
    return amount is not None and amount <= CAP


def snapshot(item, version, state, lead=None):
    keys = {"version", "price", "stock", "fee", "html", "pending", "begin", "end"}
    need(set(item) == keys, "snapshot fields")
    if lead is None:
        fixture.verify("read", item)
        same(item["pending"], None, "no pending write")
    else:
        fixture.verify("save", item, [*state, lead])
    same(
        [item[k] for k in ("version", "price", "stock", "fee")],
        [version, *state],
        "seller version or terms",
    )


def cart(item, version, state):
    fixture.verify("quote", item)
    expected = {
        "begin": item["begin"],
        "end": item["end"],
        "version": version,
        "status": 201 if state[1] else 400,
        "amount": total(state),
    }
    same(item, expected, "cart result")


def concurrent(item, edit, prior, current):
    previous = edit["version"] - 1
    if item["version"] is None:
        fixture.verify("quote", item)
        need(
            item["begin"] <= edit["end"] and item["end"] >= edit["begin"],
            "unexplained unstable quote",
        )
        need(
            item["amount"] in (total(prior), total(current)),
            "unexpected price during edit",
        )
    elif item["version"] == previous:
        cart(item, previous, prior)
        need(item["begin"] <= edit["end"], "stale previous revision")
    else:
        cart(item, edit["version"], current)
        need(item["end"] >= edit["begin"], "premature revision")


def carry(steps):
    stats = {
        k: Counter(reused=0, wrong=0, wrong_alert=0, missed=0)
        for k in ("ttl_only", "same_html", "same_version")
    }
    for left, right in pairwise(steps):
        old = left["warm"]
        now = right["edit"]
        if old["status"] != 201 or not 0 <= now["end"] - old["end"] < 1000:
            continue
        true = right["cold"]["amount"]
        for mode, rule in {
            "ttl_only": True,
            "same_html": left["edit"]["html"] == now["html"],
            "same_version": old["version"] == now["version"],
        }.items():
            if rule:
                stats[mode].update(
                    reused=1,
                    wrong=int(old["amount"] != true),
                    wrong_alert=int(shown(old["amount"]) and not shown(true)),
                    missed=int(not shown(old["amount"]) and shown(true)),
                )
    return stats


def check_race(doc, previous):
    from . import catch_renew_dropgate_woo_race as race

    same(doc["plan"], sha256(race.PLAN.read_bytes()).hexdigest(), "second plan")
    snapshot(doc["baseline"], 1, race.BASE, 0)
    clock(previous, doc["baseline"]["begin"])
    previous = doc["baseline"]["end"]
    prior = race.BASE
    result = Counter()
    for i, (state, row) in enumerate(zip(race.PATH, doc["steps"], strict=True), 2):
        edit = row["edit"]
        snapshot(edit, i, state, 40)
        same(row["note"], {"pending": edit["pending"], "version": i}, "race notice")
        clock(previous, edit["pending"], row["received"])
        clock(edit["pending"], edit["begin"], edit["end"])
        previous = row["received"]
        need(0 < len(row["checks"]) <= 100, "race sample")
        for q in row["checks"]:
            clock(previous, q["begin"], q["end"])
            previous = q["end"]
            concurrent(q, edit, prior, state)
            overlap = q["begin"] < edit["end"] and q["end"] > edit["begin"]
            hold = q["version"] is None
            result.update(
                carts=1,
                overlap=int(overlap),
                unstable=int(hold),
                uncertain_wrong_at_end=int(hold and q["amount"] != total(state)),
                uncertain_false_at_end=int(
                    hold and shown(q["amount"]) and not shown(total(state))
                ),
                previous=int(q["version"] == i - 1),
                current=int(q["version"] == i),
            )
        final = row["oracle"]
        clock(max(previous, edit["end"]), final["begin"], final["end"])
        cart(final, i, state)
        previous = final["end"]
        prior = state
    return dict(result, edits=len(race.PATH))


def audit(data):
    same(data["sources"], fixture.sources(), "source drift")
    same(data["plan"], sha256(PLAN.read_bytes()).hexdigest(), "plan drift")
    snapshot(data["initial"], 0, BASE)
    prior = BASE
    last = data["initial"]["end"]
    leads = {15: [], 40: [], 75: []}
    before_count = 0
    for i, (params, step) in enumerate(zip(PATH, data["steps"], strict=True), 1):
        state = params[:3]
        lead = params[-1]
        e = step["edit"]
        snapshot(e, i, state, lead)
        clock(last, e["begin"], e["end"])
        if lead:
            same(step["note"], {"pending": e["pending"], "version": i}, "marker")
            q = step["before"]
            clock(last, e["pending"], step["noticed"], q["begin"], q["end"])
            leads[lead].append(e["begin"] - step["noticed"])
            concurrent(q, e, prior, state)
            before_count += int(q["end"] <= e["begin"])
            last = q["end"]
        else:
            need(
                not {"note", "before", "noticed"}.intersection(step),
                "unexpected notice",
            )
        last = max(last, e["end"])
        for key in ("warm", "again", "cold"):
            q = step[key]
            clock(last, q["begin"], q["end"])
            cart(q, i, state)
            last = q["end"]
        read = step["read"]
        snapshot(read, i, state)
        same(read["html"], e["html"], "price HTML")
        clock(last, read["begin"], read["end"])
        last = read["end"]
        same(step["left"], None, "duplicate notice")
        prior = state
    return {
        "saves": len(PATH),
        "warm": 2 * len(PATH),
        "independent": len(PATH),
        "stockout_revisions": sum(not x[1] for x in PATH),
        "lead_ms_seen": leads,
        "precheck_finished_before_edit": before_count,
        "replay": carry(data["steps"]),
        "race": check_race(data["race"], last),
    }
