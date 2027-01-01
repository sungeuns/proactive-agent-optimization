"""Pair seller disclosures with measured cart replies. No old total may be shown."""

import json
from collections import Counter
from hashlib import sha256

from tools import offerwatch_renew_firstinbox_terms as rules

from . import catch_renew_firstinbox_store as lab

need = lab.need
ROOT = lab.ROOT
OUT = ROOT / "results/catch-renew-firstinbox-terms.json"
PLAN = ROOT / "research/catch-renew-firstinbox-terms-plan.ko.md"
MODES = (
    "all",
    "prior",
    "closest",
    "html",
    "json",
    "lag",
    "skew",
    "lag_fill",
    "skew_fill",
)


def evaluate(store, step, mode, budget):
    old, new = store["frames"][step - 1 : step + 1]
    now = new["public"]["at"]
    prior = {r[0]: lab.quote(r) for r in old["fresh" if step > 1 else "prime"]}
    truth = {r[0]: lab.quote(r) for r in new["fresh"]}
    carts = new["return"]
    watches = []
    for r in carts:
        i = r[0]
        price = new["public"]["prices"][i % 10]
        watches.append(
            {"price": price, "prior": prior[i], "limit": price, "coupon": i >= 10}
        )
    hits = {
        j
        for j, w in enumerate(watches)
        if w["prior"] > w["limit"] >= truth[carts[j][0]]
    }
    order = list(range(len(watches)))
    cost = 0
    size = 0
    if mode in ("prior", "closest"):
        order = [j for j, w in enumerate(watches) if w["prior"] > w["limit"]]
        if mode == "closest":
            order.sort(key=lambda j: watches[j]["prior"] - watches[j]["limit"])
    elif mode != "all":
        kind = "html" if mode == "html" else "json"
        source = old if mode.startswith("lag") else new
        conditions = dict(zip(rules.FIELDS, source["public"]["terms"], strict=True))
        if mode.startswith("skew"):
            conditions["through"] += 60
        body = rules.render(conditions, kind)
        parsed = rules.read(body, kind)
        need(parsed == conditions)
        order = rules.shortlist(parsed, now, watches, fallback=mode.endswith("_fill"))
        cost = 1
        size = len(body.encode())
    result = Counter(
        opportunities=len(hits),
        correct=0,
        wrong=0,
        checks=0,
        errors=0,
        calls=cost,
        extraBytes=size,
    )
    for j in order:
        c = carts[j]
        if result["calls"] == budget:
            break
        result["checks"] += 1
        for reply in c[-1]:
            if result["calls"] == budget:
                break
            result["calls"] += 1
            if reply[-1]:
                result["errors"] += 1
                continue
            w = watches[j]
            if w["prior"] > w["limit"] >= reply[3]:
                if j in hits and reply[3] == truth[c[0]]:
                    result["correct"] += 1
                else:
                    result["wrong"] += 1
            break
    need(result["calls"] <= budget and result["correct"] <= len(hits))
    return result


def replay():
    stores = json.loads(lab.RAW.read_bytes())
    need(len(stores) == 2)
    for store, zone in zip(stores, lab.ZONES, strict=True):
        lab.validate(store, zone)
    sweep = {}
    for limit in range(1, 25):
        rows = {}
        for mode in MODES:
            counts = Counter()
            for store in stores:
                for step in range(1, 8):
                    counts.update(evaluate(store, step, mode, limit))
            need(counts["opportunities"] == 28 and not counts["wrong"])
            rows[mode] = dict(counts)
        need(
            all(
                v == rows["json"][k]
                for k, v in rows["html"].items()
                if k != "extraBytes"
            )
        )
        sweep[str(limit)] = rows
    return {
        "scope": "Paired replay of new transitions. Every match requires an error-free cart read.",
        "inputs": {
            str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (lab.RAW, PLAN)
        },
        "budgets": sweep,
    }


def check():
    data = replay()
    need(json.loads(OUT.read_bytes()) == data)
    return data


if __name__ == "__main__":
    print(json.dumps(check()["budgets"]["6"]))
