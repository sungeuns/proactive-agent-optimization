"""Replay actual Woo cart responses, MCP records and Dunst screen observations."""

import json
import subprocess
import sys
from collections import Counter
from itertools import pairwise

from . import catch_renew_dispatch as d
from . import catch_renew_evidence_sampling as sampling
from . import catch_renew_phase_factor as factor
from . import catch_renew_phase_overlap as overlap
from . import catch_renew_phase_run as lab
from .catch_renew_dispatch import ROOT, SKUS, compact, need, sha, stamps, take

OUT = ROOT / "results/measured/catch-renew-phase.json"
PINS = {
    "time": "ffbe8e5cd59a093ce66bc1be084ab93b19df38703099a0e857c01d58fb746e43",
    "terms": "9e9d9b87b9afe016ad3379ea6c4f6847dc870e3e4951b230e487a5db9d1d9a87",
    "overlap": "1b4cb1f988940ce774f0a7ed8c484e4eeb9d563e227c101a7de69569de3033e5",
    "swap": "abf55ecefebe31416d7ed8699b1dd712ebda35e21265c348c87602b539921f53",
    "factor": "9ca84fe87324cda0f20f3d1f33b7f02a04f5b307f6044353401964be4717cd64",
}
TERMS = ("terms", "factor")


def source(mode):
    path = OUT.with_name(f"catch-renew-phase-{mode}.json")
    need(sha(path.read_bytes()) == PINS[mode])
    doc = json.loads(path.read_bytes())
    need(doc["mode"] == mode)
    return doc


def verify_cart(work, step, log, case, ticket, due, free):
    slot = ticket["rev"]
    sku = ticket["sku"]
    req = work["ask"]
    q = work["quote"]
    b = q["bill"]
    need(req["rev"] == slot and req["sku"] == sku and ticket == step["ticket"])
    need(all(type(b[k]) is int for k in ("rev", "quantity", "until", "status")))
    need(
        (
            b["sku"],
            b["series"],
            b["rev"],
            b["zone"],
            b["currency"],
            b["quantity"],
            b["until"],
        )
        == (sku, ticket["series"], slot, "63122", "KRW", 1, due)
    )
    need(step["quote"] == sha(compact(b).encode()))
    stamps(
        ticket["asked"],
        req["asked"],
        take(log, "ask", slot),
        q["begin"],
        b["started"],
        b["finished"],
        q["end"],
        take(log, "quote", slot, step["quote"]),
        step["received"],
        step["decision"],
        step["done"],
    )
    if case.startswith("slow"):
        need(q["end"] - b["finished"] >= 699)
    need(("revoked" in work) == (case == "withdraw"))
    if case == "reserved" and sku == "OW-C":
        need(b["status"] == 400 and "total" not in b)
        result = "reject"
    else:
        extra = int(case == "fee" and sku == "OW-A")
        need(b["status"] == 201 and b["shipping"] == 4000 and b["fee"] == extra)
        need(type(b["total"]) is int and b["total"] == b["unit"] + 4000 + extra)
        if b["unit"] == 120000:
            need(b["started"] >= due)
        else:
            need(b["unit"] == ticket["unit"])
        if case == "withdraw":
            stamps(req["asked"], work["revoked"], q["begin"])
            result = "off"
        elif b["unit"] != ticket["unit"] or extra:
            result = "reject"
        elif step["decision"] + 1400 >= due:
            result = "late"
        elif step["decision"] < free:
            result = "occupied"
        elif "deferred" in step:
            stamps(step["decision"], step["deferred"], step["done"])
            need(step["deferred"] + 1400 >= due)
            result = "late"
        else:
            result = "sent"
    need(step["status"] == result)
    if result == "sent":
        stamps(step["decision"], step["submit"], step["done"])
        need(step["submit"] >= free)
        need(
            step["ttl"] == 1170
            and step["submit"] + 1400 < due
            and type(step["notification"]) is int
            and step["notification"] > 0
        )
    else:
        need(not {"submit", "ttl", "notification"}.intersection(step))
    return result


def read_lane(event, idx, lane, mode, log):
    case = event["case"]
    orig = event["slate"]["base"] * 1000
    origin = orig + 160
    catalog = event["slate"]["catalog"]
    i = lane
    split = mode in overlap.MODES or mode == "factor"
    kind, exact = lab.LANES["terms" if mode in TERMS else "time"][i]
    rev = idx + 1
    series = f"board{rev}"
    h = event["reports"][i]
    work = event["work"][i]
    frames = event["frames"][i]
    need(
        len(frames) == 369
        and all(
            type(t) is int
            and t >= 0
            and abs(t - 20 * j) < 100
            and v in {*SKUS, "blank", "unknown"}
            for j, (t, v) in enumerate(frames)
        )
    )
    need(all(u[0] > t[0] for t, u in pairwise(frames)))
    stamps(event["sent"], take(log, "send", rev), h["at"], h["loaded"])
    d.proof(h, log, (kind, exact), series, rev, catalog, list(SKUS))
    delay = (
        840
        if mode not in TERMS and i % 2 == int(mode == "swap")
        else 40 + 40 * (idx % 4)
    )
    need(h["delay"] == delay and len(h["steps"]) == len(work) <= 3)
    earliest = max(h["at"] + delay, h["loaded"])
    choices = {}
    free = 0
    schedule_lags = []

    def options(at):
        available = [s for s in SKUS if s not in choices]
        if exact:
            available = sorted(
                (s for s in available if catalog[s]["until"] > at + 1400),
                key=lambda s: catalog[s]["until"],
            )
        return available

    for j, (step, data) in enumerate(zip(h["steps"], work, strict=True)):
        asked = step["ticket"]["asked"]
        stamps(earliest, asked)
        schedule_lags.append(asked - earliest)
        candidates = options(asked)
        need(candidates)
        sku = candidates[0]
        due = catalog[sku]["until"]
        ticket = {
            "rev": idx * 3 + j + 1,
            "series": series,
            "sku": sku,
            "unit": d.lab.PRICES[sku],
            "shipping": 4000,
            "due": due if exact else None,
            "asked": asked,
        }
        result = verify_cart(data, step, log, case, ticket, due, free)
        if result == "sent":
            free = step["submit"] + 1400
        choices[sku] = (result, step, data)
        earliest = max(asked + 2000, step["done"], 0 if split else free)
    if case == "withdraw":
        need(h["status"] == "off" and len(work) == 1)
    elif len(work) == 3:
        need(h["status"] == "limit")
    else:
        need(h["status"] == "empty" and not options(h["halt"]))
        stamps(earliest, h["halt"], h["done"])
    stamps(
        h["steps"][-1]["done"] if work else h["loaded"],
        h["done"],
        orig + d.lab.DURATION,
    )
    units = []
    tests = []
    revoked = work[0]["revoked"] - origin if case == "withdraw" else None
    for sku in SKUS:
        result, step, data = choices.get(sku, ("none", {}, {}))
        due = catalog[sku]["until"]
        expected = d.lab.PRICES[sku] + 4000
        card = d.pixels(frames, sku, due - orig)
        offset, _ = sampling.checked(frames, sampling.runs(frames), sku, due - orig)
        if card["first"] is not None:
            need(result == "sent" and card["first"] + orig >= step["submit"])
            need(card["last"] + orig <= step["submit"] + step["ttl"] + 150)
        cart = None
        if step:
            bill = data["quote"]["bill"]
            cart = (
                [step["received"] - origin, bill["total"], "DEVICE"]
                if bill["status"] == 201
                else False
            )
        test_id = "ITEM000" + sku[-1]
        store = [test_id, "A", due - origin, revoked, expected]
        projection = [
            [t - 160, None if v == "unknown" else expected if v == sku else 0]
            for t, v in frames
        ]
        obs = [test_id, cart, 0, projection, []]
        tests.append([[1, "PHASE001", [store]], [1, "PHASE001", [obs]]])
        units.append(
            {
                "sku": sku,
                "due": due - orig,
                "total": expected,
                "status": result,
                "ask": step["ticket"]["asked"] - orig if step else None,
                "reply": step["received"] - orig if step else None,
                "cartTotal": cart[1] if cart else None,
                "submit": step["submit"] - orig if "submit" in step else None,
                "first": card["first"],
                "last": card["last"],
                "span": card["span"],
                "clearMargin": offset,
                "stale": card["stale"],
            }
        )
    return {
        "case": case,
        "lane": i,
        "format": kind,
        "exact": exact,
        "bytes": h["bytes"],
        "sent": event["sent"] - orig,
        "event": h["at"] - orig,
        "delay": delay,
        "unreadable": sum(k == "unknown" for _, k in frames),
        "scheduleLags": schedule_lags,
        "checkoutGaps": [
            b["quote"]["bill"]["started"] - a["quote"]["bill"]["started"]
            for a, b in pairwise(work)
        ],
        "units": units,
    }, tests


def audit(doc):
    mode = doc["mode"]
    data = doc["data"]
    need(
        doc["sources"]
        == (
            factor.sources()
            if mode == "factor"
            else overlap.sources(mode)
            if mode in overlap.MODES
            else lab.sources()
        )
    )
    lanes = lab.LANES["terms" if mode in TERMS else "time"]
    need(
        data["shop"]["woocommerce"] == "11.4.1"
        and data["shop"]["wordpress"] == "7.2"
        and data["environment"]["openclaw"] == "2026.12.12"
    )
    need(data["lanes"] == list(map(list, lanes)))
    d.check_rendering(data)
    events = data["events"]
    need(
        [e["case"] for e in events] == lab.ORDER + (lab.EXTRA if mode in TERMS else [])
    )
    last = 0
    logs = []
    ids = set()
    for lane, info in zip(lanes, data["logs"], strict=True):
        log = iter(info["activity"])
        t, op, pid = next(log)
        need(op == "start" and type(pid) is int and pid not in ids)
        ids.add(pid)
        init = info["initial"]
        need(init["status"] == "enrolled")
        stamps(t, init["at"])
        d.proof(init, log, lane, "start", 0, {}, [])
        last = max(last, init["done"])
        logs.append(log)
    groups = []
    tests = []
    for idx, event in enumerate(events):
        need(all(len(event[k]) == 4 for k in ("reports", "work", "frames")))
        start = d.check_prices(event["slate"], event["case"])
        stamps(last, event["slate"]["state"]["at"])
        need(160 <= event["sent"] - start < 260)
        last = start + d.lab.DURATION
        for i, log in enumerate(logs):
            group, cases = read_lane(event, idx, i, mode, log)
            groups.append(group)
            tests.extend(cases)
    for log in logs:
        need(next(log, None) is None)
    # One-unit reports retain the first failure of each item. Never treat
    # the four simultaneous screens as independently randomized cohorts.
    script = """const proof=require('./tools/offerwatch_renew_evidence.js');
    const data=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(data.map(([store,ev])=>proof.audit(store,ev).A)))"""
    reports = json.loads(
        subprocess.check_output(
            ["node", "-e", script], input=compact(tests).encode(), cwd=ROOT, timeout=20
        )
    )
    for item, r in zip((x for g in groups for x in g["units"]), reports, strict=True):
        need(r["n"] == 1)
        item["reason"] = next(k for k, v in r["reasons"].items() if v)
        item["score"] = "shown" if r["s"] else "unknown" if r["u"] else "miss"
        if r["s"]:
            need(
                item["status"] == "sent"
                and item["clearMargin"] >= 0
                and item["stale"] == 0
            )
    return groups


def counts(groups):
    items = [item for g in groups for item in g["units"]]
    totals = Counter(item["score"] for item in items)
    return {
        "eligible": len(items),
        "checks": sum(x["ask"] is not None for x in items),
        "submitted": sum(x["submit"] is not None for x in items),
        "shown": totals["shown"],
        "miss": totals["miss"],
        "unknown": totals["unknown"],
        "visible": sum(x["clearMargin"] >= 0 for x in items),
        "staleFrames": sum(x["stale"] for x in items),
        "reasons": dict(Counter(x["reason"] for x in items)),
        "outcomes": dict(Counter(x["status"] for x in items)),
    }


def comparison(left, right):
    need(left["eligible"] == right["eligible"])
    return {
        "gainLow": left["miss"] - right["miss"] - right["unknown"],
        "gainHigh": left["miss"] + left["unknown"] - right["miss"],
        "tenfold": left["miss"] > 0
        and left["miss"] >= 10 * (right["miss"] + right["unknown"]),
    }


def summary(mode, groups):
    totals = []
    for i in range(4):
        subset = [g for g in groups if g["lane"] == i]
        main = subset[:12]
        totals.append(
            {
                "format": main[0]["format"],
                "exact": main[0]["exact"],
                "early": main[0]["delay"] < 840,
                "primary": counts(main),
                "normal": counts([g for g in main if not g["case"].startswith("slow")]),
                "slow": counts([g for g in main if g["case"].startswith("slow")]),
                "safety": counts(subset[12:]),
            }
        )
    if mode == "swap":
        totals = [totals[i] for i in (1, 0, 3, 2)]
    contrasts = {
        k: comparison(totals[i]["primary"], totals[i + 1]["primary"])
        for i, k in ((0, "html"), (2, "json"))
    }
    intervals = [t for g in groups for t in g["checkoutGaps"]]
    return {
        "arms": totals,
        "compare": contrasts,
        "timing": {
            "maxDecisionLag": max(t for g in groups for t in g["scheduleLags"]),
            "checkoutGaps": len(intervals),
            "underTwoSeconds": sum(t < 2000 for t in intervals),
            "minimumGap": min(intervals),
        },
    }


def payload():
    return {m: audit(source(m)) for m in PINS}


def run():
    return {m: summary(m, groups) for m, groups in payload().items()}


def main():
    result = run()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    need(json.loads(OUT.read_bytes()) == result)
    for mode, r in result.items():
        print(
            mode,
            [
                tuple(
                    arm["primary"][k]
                    for k in ("checks", "shown", "miss", "unknown", "visible")
                )
                for arm in r["arms"]
            ],
            r["compare"],
        )


if __name__ == "__main__":
    main()
