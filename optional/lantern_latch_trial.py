"""Verify every charged amount, first-episode decision, duplicate and desktop trace."""

import json
from collections import Counter

from . import lantern_latch_run as run
from . import lantern_sprint_trial as original
from .lantern_latch_run import (
    ARMS,
    CAP,
    CASES,
    FOCUS,
    PANELS,
    ROOT,
    SLOT,
    agent,
    base,
    lab,
    merchant,
    need,
    roster,
    route,
    seller,
    warm,
)
from .lantern_route_screen import blank
from .lantern_route_trial import canonical, exact, frames, reference, state, timed

FILE = ROOT / "results/measured/lantern-latch.json"
PIN = "a7b7a9d0025b7ea9fb7919a28ff60a9f5b4eb60a0ae689f33eeca16884c57aa2"


def load():
    data = FILE.read_bytes()
    exact(base.digest(data), PIN)
    doc = json.loads(data)
    need(canonical(doc) == data)
    return doc


def pixels(row, i, authorized, proof, history, score):
    display = row["display"]
    start = display["start"]
    limit = proof["expires"]
    need(start >= row["final"][2] and start + 715 < limit)
    prices = [r[FOCUS] for r in history]
    need(prices[0] > CAP >= prices[1])
    ok = row["case"] != "withdraw"
    first, current = prices[1], prices[-1]
    valid = ok and all(n <= CAP for n in prices[1:])
    choices = {
        "frozen": first if ok else None,
        "cancel": first if ok and len(prices) == 2 else None,
        "latest": current if ok and current <= CAP else None,
        "continuous": authorized.get(SLOT),
    }
    exact(choices["continuous"], current if valid else None)
    exact(sorted(display["arms"]), sorted(ARMS))
    result = []
    seen = []
    for j, name in enumerate(ARMS):
        arm = display["arms"][name]
        exact(arm["screen"], (j - i) % len(ARMS))
        amount = arm["amount"]
        exact(amount, choices[name])
        sent = arm["sent"]
        need(start <= sent < proof["checked"] + agent.WINDOW and sent + 690 < limit)
        samples = arm["samples"]
        need(samples and samples[-1][0] >= limit + 100 and samples[0][2] - start <= 100)
        if amount is None:
            blank(samples, start, limit)
            category = "miss" if valid else "silent"
        else:
            key = str(amount)
            need(all(label in ("blank", "unknown", key) for a, label, b in samples))
            trace = frames(
                [
                    sent,
                    [
                        [a, "exact" if label == key else label, b]
                        for a, label, b in samples
                    ],
                ],
                start,
                limit,
            )
            need(trace["ok"] == 1 and trace["gap"] <= 100)
            seen.append(
                [trace["first"] - sent, trace["visible"], limit - trace["cleared"]]
            )
            category = (
                "ended" if not valid else "old" if amount != current else "correct"
            )
        score[name].update([category])
        result.append(category)
    return result, seen


def verify(doc):
    exact(doc["sources"], run.sources())
    record = original.load("repeat")["record"]
    for k in ("activation", "store", "before", "after"):
        exact(doc[k], record[k])
    exact(doc["runtime"], warm.versions())
    exact(doc["reference_after"], doc["before"])
    exact(len(doc["templates"]), 4)
    for templates in doc["templates"]:
        exact(sorted(templates.values()), sorted([*PANELS, "blank"]))
    controls = iter(doc["reference"])
    score = {name: Counter() for name in ARMS}
    previous = None
    last = 0
    seen = []
    stats = Counter()
    times = []
    for i, (row, (name, _)) in enumerate(zip(doc["rows"], CASES, strict=True)):
        exact(row["case"], name)
        history = []
        packets = []
        for j, (step, cfg) in enumerate(
            zip(row["edits"], run.schedule(i), strict=True)
        ):
            exact(step["state_index"], j)
            edit, full, notice = step["edit"], step["full"], step["notice"]
            exact(timed(edit, last, edit[2] + 1)["ids"], [1, 2, 3, 4])
            packet, meta = timed(full, edit[2], edit[0] + 5000)
            exact(packet["state"], state(cfg))
            need(
                full[0]
                <= packet["at"]
                <= full[2]
                < packet["expires"]
                <= meta["until"] * 1000
            )
            need(all(route.number(n) for n in meta["queries"]))
            observed = timed(notice, full[2], packet["expires"])
            exact(observed, seller.compact(previous, packet, notice[2]))
            previous = packet
            packets.append(packet)
            last = notice[2]
            ref = next(controls)
            exact(ref["snapshot"], packet["state"])
            exact(ref["edit"][1]["ids"], [1, 2, 3, 4])
            ceiling = max(x[2] for x in ref["truth"]) + 1
            history.append(
                {
                    code: reference(x, cfg, code, ref["edit"][2], ceiling)
                    for code, x in zip(lab.SAMPLES, ref["truth"], strict=True)
                }
            )
            stats.update(states=1, control_carts=len(lab.SAMPLES))
            if i == j == 0:
                exact(
                    timed(row["init"], last, packet["expires"]),
                    {"seq": 1, "active": 96},
                )
                last = row["init"][2]
            if j == 1:
                exact(
                    timed(row["accept"], last, packet["expires"]),
                    {"seq": packet["seq"], "status": "stored"},
                )
                last = row["accept"][2]
        actual = reference(
            row["live_cart"], cfg, FOCUS, edit[2], row["display"]["start"] + 2000
        )
        exact(actual, history[-1][FOCUS])
        exact(
            row["live_cart"][1]["cart"],
            ref["truth"][lab.SAMPLES.index(FOCUS)][1]["cart"],
        )
        deadline = packets[1]["expires"]
        if name == "withdraw":
            exact(timed(row["withdraw"], last, deadline), {"withdrawn": 1})
            last = row["withdraw"][2]
        proofs = timed(row["checks"], last, deadline)
        need(
            row["checks"][0] <= proofs[0]["at"] <= proofs[-1]["end"] <= row["checks"][2]
        )
        run.sprint.verify_costs(proofs, packet["state"], row["checks"][0], 0)
        stats.update(
            rechecks=len(proofs),
            adds=sum(x["adds"] for x in proofs),
            calls=sum(len(x["sizes"]) for x in proofs),
        )
        need(timed(row["before"], row["checks"][2], deadline)["agrees"] is True)
        proof = timed(row["issued"], row["before"][2], deadline)
        exact(proof, merchant.authorize(packets, proofs, row["issued"][0]))
        stats["proof_bytes"] += len(agent.f.encode(proof))
        authorized = []
        for member in roster():
            code, cap, slot = member["code"], member["cap"], member["slot"]
            values = [h[code] for h in history]
            if not values[1] <= cap < values[0]:
                continue
            stats["entered"] += 1
            if name == "withdraw" and slot == SLOT:
                stats["withdrawn"] += 1
                continue
            if not all(price <= cap for price in values[1:]):
                stats["ended"] += 1
                continue
            authorized.append(
                {
                    "slot": slot,
                    "sku": "LOC01",
                    "sample_krw": values[-1],
                    "start_before_ms": min(
                        proof["expires"], proof["checked"] + agent.WINDOW
                    ),
                    "use_before_ms": proof["expires"],
                }
            )
        stats["released"] += len(authorized)
        response = {
            "ready": authorized,
            "origin": packets[1]["seq"],
            "seq": packet["seq"],
        }
        exact(timed(row["host"], row["issued"][2], deadline), response)
        exact(timed(row["second"], row["host"][2], deadline), response | {"ready": []})
        need(timed(row["final"], row["second"][2], deadline)["agrees"] is True)
        hot = {m["slot"]: m["sample_krw"] for m in authorized}
        values, shown = pixels(row, i, hot, proof, history, score)
        seen.extend(shown)
        stamp = row["display"]["start"]
        times.append(
            [
                name,
                values,
                stamp - row["checks"][0],
                stamp - proof["checked"],
                proof["expires"] - stamp,
            ]
        )
        last = max(a["samples"][-1][2] for a in row["display"]["arms"].values())
        need(row["live_cart"][2] <= last)
    need(next(controls, None) is None)
    dirty = doc["unpublished"]
    public, meta = timed(dirty["public"], dirty["initial"][2], dirty["edit"][0] + 1)
    need(last <= dirty["initial"][0])
    exact(public["state"], state(lab.frame(single=3000)))
    exact(dirty["head"], seller.head(public))
    exact(
        timed(dirty["notice"], dirty["public"][2], dirty["edit"][0] + 1),
        seller.compact(previous, public, dirty["notice"][2]),
    )
    need(
        timed(dirty["current"], dirty["edit"][2], public["expires"])["agrees"] is False
    )
    need(
        reference(
            dirty["truth"],
            lab.frame(single=7000),
            FOCUS,
            dirty["current"][2],
            dirty["truth"][2] + 1,
        )
        == 102000
    )
    exact([stats["states"], stats["control_carts"]], [29, 232])
    return {
        "score": {k: dict(v) for k, v in score.items()},
        "stats": dict(stats),
        "times": times,
        "pixels": [[min(col), max(col)] for col in zip(*seen, strict=True)],
    }


if __name__ == "__main__":
    print(verify(load()))
