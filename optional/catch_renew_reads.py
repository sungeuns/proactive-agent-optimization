"""Offline, read-limited search of an existing monthly index. Never fetch a store."""

import json
from collections import Counter

from . import catch_renew_budget as budget

PLAN = budget.PLAN.with_name("catch-renew-reads-plan.ko.md")
K = (1, 4, 10, 50, 200)
FACTORS = (1, 2, 4, 8, 16, 32, None)


def search(ranked, read, slots, allowance):
    """read(item, month) gives None for a gap, (regular, above_current) otherwise."""
    if (
        type(slots) is not int
        or slots < 0
        or type(allowance) is not int
        or allowance < 0
    ):
        raise ValueError("Invalid budget")
    selected = []
    calls = 0
    for key in ranked:
        if len(selected) == slots or calls == allowance:
            break
        for month in (12, 11, 10):
            if calls == allowance:
                break
            calls += 1
            price = read(key, month)
            if price is None:
                break
            regular, higher = price
            if (
                type(regular) is not bool
                or type(higher) is not bool
                or (higher and not regular)
            ):
                raise ValueError("Invalid price classification")
            if regular:
                if higher:
                    selected.append(key)
                break
    return selected, calls


def trial(queue, slots, factor):
    rows = [budget.Row(*raw) for raw in queue["rows"]]
    order = sorted(range(len(rows)), key=lambda i: budget.order("expiry", rows[i]))
    cap = slots * factor if factor is not None else len(order) * 3

    def read(i, month):
        bit = 1 << (month - 10)
        row = rows[i]
        if row.missing & bit:
            return None
        return bool(row.normal & bit), bool(row.higher & bit)

    chosen, calls = search(order, read, slots, cap)
    all_items, full_cost, _ = budget.backwards(rows, slots, True)
    budget.check(chosen == all_items[: len(chosen)] and calls == min(full_cost, cap))
    hits = sum(rows[i].truth is True for i in chosen)
    unknown = sum(rows[i].truth is None for i in chosen)
    budget.check(hits + unknown == len(chosen))
    return Counter(
        reads=calls,
        hits=hits,
        unknown=unknown,
        identical=int(chosen == all_items),
        missed=sum(rows[i].truth is True for i in all_items[len(chosen) :]),
    )


def results(evidence):
    summary = {}
    for k in K:
        for factor in FACTORS:
            total = Counter()
            for queues in evidence.values():
                for queue in queues:
                    total.update(trial(queue, k, factor))
            summary[f"{k}/{factor or 'open'}"] = dict(total)
    return summary


def run():
    doc = json.loads(budget.FILE.read_bytes())
    prior = budget.verify(doc)
    output = {"plan": budget.lab.digest(PLAN)}
    for key, data, baseline in (
        ("strict", doc["evidence"], prior["stop_gap"]["overall"]),
        (
            "alternate",
            doc["evidence"] | {"univerexport": doc["alternate_only"]},
            doc["alternate"]["stop_gap"],
        ),
    ):
        output[key] = results(data)
        for k in K:
            control = output[key][f"{k}/open"]
            for field in ("reads", "hits", "unknown"):
                budget.check(control[field] == baseline[str(k)][field])
    return output


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
