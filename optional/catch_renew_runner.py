"""Audit live store state, raw transport, independent carts and display durations."""

import itertools
import json
import re

from . import catch_renew_capture as capture_lab
from . import catch_renew_runner_cases as plan
from . import catch_renew_show as prior

agent = plan.agent
need, sha, ROOT = agent.need, prior.sha, prior.ROOT
PIN = "20ad2adfc8c712382e1b23fd8fa81cbc5318639fd9e1aebc156e0592f23a7fca"
OUT = prior.OUT.with_name("catch-renew-runner.json")


def sources():
    files = [
        *plan.FILES,
        "tools/offerwatch_renew_runner_host.py",
        "optional/catch_renew_runner_live.py",
        "optional/catch_renew_runner_run.sh",
        "optional/catch_renew_runner_cases.py",
        "research/catch-renew-runner-plan.ko.md",
    ]
    return {
        **capture_lab.sources(),
        **prior.sources(),
        **{f: sha((ROOT / f).read_bytes()) for f in files},
    }


def capture(folders):
    trials = []
    for folder in folders:
        d = json.loads((folder / "trial.json").read_bytes())
        for row in d["cases"]:
            need(row == json.loads((folder / f"{row['index']}.json").read_bytes()))
        trials.append(d)
    return {"inputs": sources(), "main": trials}


def cart(g, state, z):
    u, x, y, held = state
    total = u + state[z + 1]
    need(g["begin"] <= g["start"] <= g["finish"])
    need(g["counts"] == [1, 1, held] and g["public"] == [u, True, True])
    need(g["cart"] == ([400] if held else [201, u, (x, y)[z], total]))
    return None if held else total


def states(trial, i, offset):
    _, steps = plan.CASES[i]
    need(trial["index"] == i and len(trial["steps"]) == len(steps))
    evidence = [[], []]
    totals = [[], []]
    last = 0
    for k, (step, state) in enumerate(zip(trial["steps"], steps, strict=True), 1):
        edit, row = step["edit"], step["capture"]
        u, f, h, held = state
        t = row["t"]
        need(step["revision"] == offset + k and edit["counts"] == [1, 1, held])
        need(
            last < edit["at"] <= t <= row["end"] < t + 1001
            and row["until"] == t + 30000
        )
        need(
            row["unit"] == u and row["fees"] == [f, h] and row["available"] == 1 - held
        )
        need(row["events"] and "refresh" not in row["events"])
        need(row["recheck"] is bool(held))
        last = row["end"]
        need(len(step["carts"]) == 2)
        for z, g in enumerate(step["carts"]):
            need(last <= g["begin"] <= g["finish"] < row["until"])
            totals[z].append(cart(g, state, z))
            last = g["finish"]
            if k <= 4:
                evidence[z].append(
                    [offset + k, t, u, state[z + 1], not held, row["until"]]
                )
    for z, zone in enumerate(plan.ZONES):
        need(
            trial["latest"][zone]
            == agent.csv(["PocketLab", "CL-101", zone], evidence[z])
        )
    return evidence, totals


def wanted(carts, name):
    high = any(x is not None and x > plan.CAP for x in carts[:3])
    return (
        name != "revoked"
        and high
        and all(x is not None and x <= plan.CAP for x in carts[3:])
    )


def decision(carts, mode, revoked):
    if revoked:
        return "revoked"
    if carts[3] is None or carts[3] > plan.CAP:
        return "skip"
    indices = {"html": (), "offers": (), "early": (1,), "late": (2,)}.get(mode, (1, 2))
    if any(carts[k] is not None and carts[k] > plan.CAP for k in (0, *indices)):
        return "ask"
    missing = len(indices) != 2 or (mode in ("text", "marked") and None in carts[1:3])
    return "incomplete" if missing else "skip"


def frames(r, start, end):
    fs = r["frames"]
    need(fs[0][0] == fs[-1][0] == "blank")
    previous = r["received"] - 1
    unknown = count = 0
    spans = []
    for label, ts in fs:
        need(label in ("blank", "old", "wrong", "expected", "item", "unknown") and ts)
        need(previous < ts[0] and all(type(t) is int for t in ts))
        need(all(a < b for a, b in itertools.pairwise(ts)))
        previous = ts[-1]
        unknown += (label == "unknown") * len(ts)
        count += len(ts)
        if label == "expected":
            spans.append(ts)
    need(previous <= end)
    wrong = any(label in ("old", "wrong", "item") for label, _ in fs)
    good = []
    for times in spans:
        gap = max((b - a for a, b in itertools.pairwise(times)), default=0)
        if (
            times[-1] - times[0] >= 1000
            and gap <= 150
            and times[-1] < start + plan.WINDOW
        ):
            good.append([times[0], times[-1], len(times), gap])
    return good, count, unknown, wrong, len(spans)


def lane(r, trial, carts, rows, i):
    name, steps = plan.CASES[i]
    zone, mode = r["zone"], r["mode"]
    z = plan.ZONES.index(zone)
    key = ["PocketLab", "CL-101", zone]
    t = rows[-1][1]
    deadline = t + plan.WINDOW
    expected = wanted(carts, name)
    result = decision(carts, mode, name == "revoked")
    need(r["result"] == result)
    need(r["kills"] == ([] if i % 3 == 0 else [-9]))
    need(r.get("repeat") == (result if i % 3 == 2 else None))
    need(trial["steps"][3]["carts"][-1]["finish"] <= r["received"] <= trial["end"])
    docs = agent.document(key, rows, mode)
    need(
        r["visits"] == len(docs)
        and r["bytes"] == sum(len(d["body"].encode()) for d in docs)
    )
    ask = result == "ask"
    ready = ask and expected
    need(("fresh" in r) == ask and ("quote" in r) == ask)
    if ask:
        g = r["fresh"]
        need(
            r["received"] <= g["begin"]
            and trial["steps"][-1]["carts"][-1]["finish"] <= g["begin"]
        )
        need(cart(g, steps[-1], z) == carts[-1] and g["finish"] <= r["frames"][0][1][0])
        need(r["quote"] == ("ready" if ready else "skip"))
    need(r["claim"] == ("claimed" if ready else "empty"))
    runs, count, unknown, wrong, segments = frames(r, t, trial["end"])
    ack = False
    latency = None
    span = None
    if ready:
        need(
            r["card"]
            == {
                "status": "ready",
                "revision": rows[-1][0],
                "total": carts[-1],
                "sku": "CL-101",
                "until": rows[-1][-1],
                "currency": "KRW",
            }
        )
        need(
            r["frames"][0][1][0] <= r["send"] <= r["close"] <= r["done"] <= trial["end"]
        )
        ack = r["ack"] == "confirmed"
        if ack:
            first, last, n, gap, rev = r["evidence"]
            need(rev == rows[-1][0] and r["send"] <= first < last <= r["close"])
            need(
                n >= 8
                and 0 < gap <= 150
                and last - first >= 1000
                and r["after"] == "empty"
            )
            if r["done"] < deadline:
                need([first, last, n, gap] in runs)
            latency = first - t
            span = last - first
    else:
        need("send" not in r and r["after"] == "empty")
    hit = (
        expected
        and ack
        and r["done"] < deadline
        and not wrong
        and segments == 1
        and len(runs) == 1
    )
    return {
        "zone": zone,
        "mode": mode,
        "expected": int(expected),
        "hit": int(hit),
        "ask": int(ask),
        "wrong": int(wrong or (segments and not expected)),
        "partial": int(segments > len(runs)),
        "incomplete": int(result == "incomplete"),
        "outcome": result,
        "quote": r.get("quote"),
        "ack": int(ack),
        "visits": r["visits"],
        "bytes": r["bytes"],
        "samples": count,
        "unknown": unknown,
        "first": latency,
        "span": span,
        "elapsed": r["done"] - t if ready else None,
    }


def audit(record):
    need(record["inputs"] == sources() and len(record["main"]) == 4)
    rows = []
    digest = sha(plan.package())
    for shard, d in enumerate(record["main"]):
        need(
            d["shard"] == shard
            and d["app"] == digest
            and d["initial"] == [1, 1, 0]
            and d["end"] == [0, 0, 0]
        )
        need(d["versions"]["woocommerce"] == "11.4.1" and len(d["cases"]) == 3)
        offset = 0
        for j, c in enumerate(d["cases"]):
            index = shard * 3 + j
            evidence, totals = states(c, index, offset)
            offset += len(c["steps"])
            need(len(c["templates"]) == len(c["lanes"]) == 16)
            for mapping in c["templates"]:
                need(
                    sorted(mapping.values())
                    == ["blank", "expected", "item", "old", "wrong"]
                )
                need(all(re.fullmatch("[a-f0-9]{64}", k) for k in mapping))
            for n, r in enumerate(c["lanes"]):
                z, m = divmod((n + 3 * index) % 16, 8)
                need(
                    (r["screen"], r["zone"], r["mode"])
                    == ((n + index) % 16, plan.ZONES[z], plan.MODES[m])
                )
                result = lane(r, c, totals[z], evidence[z], index)
                rows.append({"i": index, **result})
    return rows


def totals(rows):
    keys = (
        "expected",
        "hit",
        "wrong",
        "ask",
        "incomplete",
        "visits",
        "bytes",
        "samples",
        "unknown",
        "partial",
        "ack",
    )
    return {
        m: {k: sum(r[k] for r in rows if r["mode"] == m) for k in keys}
        for m in plan.MODES
    }


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


if __name__ == "__main__":
    print(totals(verified()))
