"""Check missed entries and their first timely displays against fresh guest carts."""

import json
from collections import Counter
from itertools import groupby

from . import lantern_latch_gap as lab
from .lantern_latch_gap import (
    ARMS,
    CAP,
    CASES,
    FOCUS,
    PANELS,
    ROOT,
    SLOT,
    base,
    merchant,
    need,
    route,
    seller,
    sprint,
    wire,
)
from .lantern_latch_trial import (
    blank,
    canonical,
    exact,
    frames,
    load,
    reference,
    state,
    timed,
)

FILE = ROOT / "results/measured/lantern-latch-gap.json"
PIN = "324761818e53239daa90ed68ad9b59a79e5ddfab7d5f96553f5ca2dabfe8e3c0"


def read():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    doc = json.loads(raw)
    exact(raw == canonical(doc), True)
    return doc


def verify(doc):
    exact(doc["sources"], lab.sources())
    prev = load()
    for k in ("activation", "store", "before", "runtime"):
        exact(doc[k], prev[k])
    for k in ("after", "reference_before", "reference_after"):
        exact(doc[k], doc["before"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*PANELS, "blank"]))
    controls = iter(doc["reference"])
    previous = None
    seq = last = count = 0
    score = {key: Counter() for key in ARMS}
    sizes = Counter()
    costs = Counter()
    points = []
    requests = []
    for i, (row, (name, _)) in enumerate(zip(doc["rows"], CASES, strict=True)):
        exact(row["case"], name)
        amounts = []
        packets = []
        for step, cfg in zip(row["steps"], lab.schedule(i), strict=True):
            seq += 1
            edit, full, notice = step["edit"], step["full"], step["notice"]
            exact(timed(edit, last, full[0] + 1)["ids"], [1, 2, 3, 4])
            packet, meta = timed(full, edit[2], edit[0] + 5000)
            exact(packet["seq"], seq)
            exact(packet["state"], state(cfg))
            need(
                full[0]
                <= packet["at"]
                <= full[2]
                < packet["expires"]
                <= meta["until"] * 1000
            )
            need(all(route.number(q) for q in meta["queries"]))
            event = timed(notice, full[2], packet["expires"])
            exact(event, seller.compact(previous, packet, notice[2]))
            previous = packet
            packets.append(packet)
            last = notice[2]
            if seq == 1:
                exact(timed(row["init"], last, last + 2000), {"seq": 1, "active": 1})
                last = row["init"][2]
            if name == "withdraw" and len(packets) == 2:
                exact(timed(row["withdraw"], last, last + 2000), {"withdrawn": 1})
                last = row["withdraw"][2]
            ref = next(controls)
            exact(ref["snapshot"], packet["state"])
            exact(ref["edit"][1]["ids"], [1, 2, 3, 4])
            ceiling = max(r[2] for r in ref["truth"]) + 1
            prices = {
                c: reference(x, cfg, c, ref["edit"][2], ceiling)
                for c, x in zip(lab.lab.SAMPLES, ref["truth"], strict=True)
            }
            count += len(prices)
            amounts.append(prices[FOCUS])
        first_seq = packets[0]["seq"]
        origin = None
        for j, value in enumerate(amounts[1:], 1):
            if value > CAP:
                origin = None
            elif amounts[j - 1] > CAP:
                origin = first_seq + j
        granted = origin is not None and name != "withdraw"
        price = amounts[-1]
        expected = price if granted else None
        changes = [v for v, _ in groupby(amounts)]
        snap = granted and amounts[0] > CAP
        pair = snap or (granted and len(changes) > 1 and changes[-2] > CAP)
        expected_arms = [
            price if snap else None,
            price if pair else None,
            expected,
            expected,
        ]
        exact(reference(row["cart"], cfg, FOCUS, edit[2], row["final"][0] + 1), price)
        exact(
            row["cart"][1]["cart"],
            ref["truth"][lab.lab.SAMPLES.index(FOCUS)][1]["cart"],
        )
        outputs = lab.payload(row["steps"])
        exact(sorted(row["requests"]), sorted(outputs))
        for k, raw in outputs.items():
            start, arrival, sent, end, size, digest, found = row["requests"][k]
            need(
                last <= start <= arrival <= sent <= end and 24 <= sent - arrival <= 100
            )
            exact([size, digest, found], [len(raw), base.digest(raw), origin])
            sizes[k] += size
            requests.append(end - start)
            current = wire.resume.read(raw)
            exact(wire.resume.quote(current, FOCUS, first_seq), (max(amounts), price))
        last = max(x[3] for x in row["requests"].values())
        display = row["display"]
        began = display["start"]
        if origin is not None:
            idx = origin - first_seq
            first_event = row["steps"][idx]["notice"][1]
            exact(
                timed(row["accept"], last, first_event["expires"]),
                {"seq": origin, "status": "stored"},
            )
            checks = timed(row["checks"], row["accept"][2], row["before"][0] + 1)
            sprint.verify_costs(checks, packet["state"], row["checks"][0], 0)
            costs.update(carts=len(checks), calls=sum(len(x["sizes"]) for x in checks))
            need(
                timed(row["before"], row["checks"][2], row["issued"][0] + 1)["agrees"]
                is True
            )
            proof = timed(row["issued"], row["before"][2], row["host"][0] + 1)
            exact(
                proof, merchant.authorize(packets[idx - 1 :], checks, row["issued"][0])
            )
            deadline = proof["expires"]
            checked = proof["checked"]
            need(
                deadline <= first_event["expires"]
                and began < checked + 350
                and began + 715 < deadline
            )
            valid = (
                [
                    {
                        "slot": SLOT,
                        "sku": "LOC01",
                        "sample_krw": price,
                        "start_before_ms": min(deadline, checked + 350),
                        "use_before_ms": deadline,
                    }
                ]
                if granted
                else []
            )
            base_response = {"origin": origin, "seq": seq, "ready": []}
            exact(
                timed(row["host"], row["issued"][2], began + 1),
                base_response | {"ready": valid},
            )
            exact(timed(row["again"], row["host"][2], began + 1), base_response)
            last = row["again"][2]
        else:
            need(
                not {
                    "accept",
                    "checks",
                    "host",
                    "again",
                    "issued",
                    "before",
                }.intersection(row)
            )
            deadline = began + 900
        need(timed(row["final"], last, began + 1)["agrees"] is True)
        exact(sorted(display["arms"]), sorted(ARMS))
        for j, k in enumerate(ARMS):
            arm = display["arms"][k]
            exact(arm["screen"], (j - i) % 4)
            exact(arm["amount"], expected_arms[j])
            samples = arm["samples"]
            at = arm["sent"]
            need(began <= at <= began + 50)
            if arm["amount"] is None:
                blank(samples, at, deadline)
                score[k]["missed" if granted else "silent"] += 1
            else:
                need(granted and checked <= at < checked + 350 and at + 690 < deadline)
                trace = frames(
                    [
                        at,
                        [
                            [a, "exact" if label == str(price) else label, b]
                            for a, label, b in samples
                        ],
                    ],
                    began,
                    deadline,
                )
                need(trace["ok"] == 1 and trace["gap"] <= 100)
                score[k]["delivered"] += 1
                points.append(
                    [
                        k,
                        trace["first"] - at,
                        trace["visible"],
                        deadline - trace["cleared"],
                        trace["first"] - row["steps"][idx]["edit"][1]["done"],
                    ]
                )
            last = max(last, samples[-1][2])
    need(next(controls, None) is None)
    return {
        "states": seq,
        "controls": count,
        "decisions": {k: dict(v) for k, v in score.items()},
        "public_bytes": dict(sizes),
        "request_range": [min(requests), max(requests)],
        "checks": dict(costs),
        "screen_ranges": [
            [min(col), max(col)] for col in list(zip(*points, strict=True))[1:]
        ],
    }


if __name__ == "__main__":
    print(verify(read()))
