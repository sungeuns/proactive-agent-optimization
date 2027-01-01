"""Cross-check suffix summaries against direct search and the pinned one-won counterexample."""

import itertools
import json
from collections import Counter

from tools import offerwatch_renew_firststock_trial as trial

from . import catch_renew_firstfleet_seller as old
from . import catch_renew_firststock as native

public, need = trial.public, trial.need
OUT = native.OUT.with_name("catch-renew-firststock-proof.json")


def brute(rows, index, limit, intent):
    if rows[-1][5] != "in" or sum(rows[-1][2:4]) > limit:
        return None
    history = rows[index:-1]
    high = intent != "restock" and any(
        x[-1] == "in" and x[2] + x[3] > limit for x in history
    )
    restock = intent != "discount" and any(x[-1] == "out" for x in history)
    if high and restock:
        return "both"
    if high:
        return "discount"
    return "restock" if restock else None


def story(states):
    rows = []
    for i, v in enumerate(states, 1):
        if type(v) is int:
            rows.append([i, i, v - 1, 1, 200, "in"])
        else:
            rows.append([i, i, None, None, 200, v])
    return rows


def exhaustive():
    counts = Counter()
    for values in itertools.product(
        [99998, 99999, 100000, 100001, "out", "unknown"], repeat=5
    ):
        rows = story(values)
        h = public.summary(public.publish("S", rows))
        for i, r in enumerate(rows):
            for limit in (99997, 99998, 99999, 100000, 100001):
                for intent in public.INTENT:
                    verdict = public.decide(h, r, limit, intent, 5000)
                    need(verdict == brute(rows, i, limit, intent))
                    counts[verdict or "quiet"] += 1
    need(sum(counts.values()) == 6**5 * 5 * 5 * 3)
    return dict(counts)


def gap():
    data = old.gap_raw()
    old.gap_check(data)
    match = eligible = 0
    page = []
    for i in range(10):
        rows = [step["commit"][i] + ["in"] for step in data["steps"]]
        h = public.publish("INBOX-" + str(i), rows)
        page.append(h)
        proof = public.summary(h)
        for j, r in enumerate(rows[:-1]):
            for threshold in old.gap.BANDS:
                for delta in (-1, 0, 1):
                    limit = threshold + delta
                    reason = public.decide(
                        proof, r, limit, "discount", rows[-1][1] * 1000
                    )
                    need(reason == brute(rows, j, limit, "discount"))
                    match += 1
                    if j == 1 and threshold == old.gap.BANDS[i // 2] and delta == 0:
                        need(bool(reason) == (i % 2 == 0))
                        eligible += int(bool(reason))
    need(match == 9450 and eligible == 5)
    doc = public.catalog_page("trial", page)
    return {
        "checked": match,
        "oldVisible": 0,
        "newVisible": eligible,
        "eligibleInPairs": 5,
        "bodyBytes": {k: len(public.text(doc, k).encode()) for k in ("json", "proof")},
    }


def shapes():
    result = {}
    for name, values in {
        "constant": [100000] * 128,
        "increasing": list(range(100000, 100128)),
        "decreasing": list(range(100127, 99999, -1)),
        "cycle": [100000, "out", "unknown", 100001] * 32,
    }.items():
        h = public.publish("S", story(values))
        summary = public.summary(h)
        n = len(summary["above"])
        need(n == (128 if name == "decreasing" else 1))
        doc = public.catalog_page("trial", [h])
        for mode in ("json", "proof", "html"):
            need(public.parse(public.text(doc, mode), mode)[2] == {"S": summary})
        result[name] = {
            "highs": n,
            "changes": len(h["events"]),
            "bytes": {k: len(public.text(doc, k).encode()) for k in ("json", "proof")},
        }
    return result


def summarize():
    return {"exhaustive": exhaustive(), "gap": gap(), "shapes": shapes()}


def check():
    result = summarize()
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    print(json.dumps(check()))
