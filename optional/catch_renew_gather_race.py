"""Verify controlled Woo interleavings, independent guest totals and release checks."""

import json
from collections import Counter
from statistics import median

from . import catch_renew_gather_race_capture as capture
from .catch_renew_shelfstart_woo import (
    HELD,
    IDS,
    SKU,
    VERSIONS,
    check,
    digest,
    same,
)

PIN = "2bdd0253ef6dcd7ba27cf710e48be06d8bbc23a2a25c7898b270841aab873197"
SCENES = ("quiet", "mid", "during", "late", "unmarked", "stopped")
POLICIES = ("always", "cached", "equal", "even", "release", "retry", "scoped")
LIMITS = (250, 500, 1000, 2000)
MS = 1000000


def load():
    raw = capture.OUT.read_bytes()
    check(digest(raw) == PIN, "changed capture")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "changed sources")
    return doc["records"]


def scope(size, stock, reverse):
    skus = (*SKU, *(f"OW-{i:02d}" for i in range(8, size)))
    if stock:
        skus = ("OW-C", *(k for k in skus if k not in ("OW-C", "OW-D")), "OW-D")
    return list(skus[::-1] if reverse else skus)


def states(stock):
    good = [100000, 0]
    bad = [100000, 1] if stock else [100001, 0]
    return [good, bad], [bad, bad], [bad, good]


def between(values):
    check(
        all(type(t) is int and t > 0 for t in values) and values == sorted(values),
        "event order",
    )


def stage(actual, revision, pair):
    same(actual, [actual[0], revision, *pair, actual[-1]], "writer state")
    between([actual[0], actual[-1]])
    return [actual[0], actual[-1]]


def bills(actual, pair):
    for cart, (price, held) in zip(actual, pair, strict=True):
        between([cart["started"], cart["finished"]])
        answer = (
            {"status": 400, "error": HELD}
            if held
            else {
                "status": 201,
                "unit": price - 4000,
                "fee": 0,
                "shipping": 4000,
                "total": price,
            }
        )
        same(
            cart,
            answer | {"started": cart["started"], "finished": cart["finished"]},
            "independent cart",
        )


def sample(doc, keys, pair, v0, v1):
    same(list(doc["rows"]), keys, "product order")
    middle = {k: [100000, 0] for k in keys[1:-1]}
    same(doc["rows"], {keys[0]: pair[0], **middle, keys[-1]: pair[1]}, "buyer read")
    same(
        [doc[k] for k in ("v0", "v1", "cache0", "cache1")],
        [v0, v1, v0, v0],
        "fresh and cached revisions",
    )
    times = [doc[k] for k in ("start", "half", "resume", "end")]
    between(times)
    return times


def validate(case, seq, scene, n, stock, rep):
    keys = scope(n, stock, rep)
    same(
        {k: case[k] for k in ("seq", "scene", "skus", "stock")},
        {"seq": seq, "scene": scene, "skus": keys, "stock": stock},
        "schedule",
    )
    old, part, new = states(stock)
    v = seq * 10
    first = v + int(scene in ("during", "stopped"))
    last = v + 2 if scene == "mid" else first
    final_version = v + {"quiet": 0, "unmarked": 0, "stopped": 1}.get(scene, 2)
    final = {"quiet": old, "stopped": part}.get(scene, new)
    pair = (
        old
        if scene in ("quiet", "late")
        else part
        if scene in ("during", "stopped")
        else [old[0], new[1]]
    )
    sample_times = sample(case["read"], keys, pair, first, last)
    t0, t1, t2 = case["t0"], case["t1"], case["t2"]
    before = stage(case["before"], v, old)
    at_release = stage(case["mark"], final_version, final)
    between([*before, t0, *sample_times, *at_release, t1])
    bills(case["first"], old)
    bills(case["last"], final)
    check(
        max(c["finished"] for c in case["first"])
        <= min(c["started"] for c in case["last"]),
        "fresh carts",
    )
    w = case["written"]
    if scene == "quiet":
        check(w is None, "unexpected write")
    else:
        odd = v if scene == "unmarked" else v + 1
        open_at = stage(w["open"], odd, old)
        first_saved = stage(w["part"], odd, part)
        second_saved = stage(w["both"], odd, final)
        published = stage(w["last"], final_version, final)
        between(
            [
                t0,
                w["begin"],
                *open_at,
                *first_saved,
                *second_saved,
                *published,
                *at_release,
            ]
        )
        if scene in ("mid", "unmarked"):
            between([sample_times[1], *open_at, *published, sample_times[2]])
        elif scene == "during":
            between([*first_saved, *sample_times, *second_saved])
        elif scene == "late":
            between([sample_times[-1], open_at[0]])
        else:
            between([published[-1], sample_times[0]])
    if scene in ("quiet", "unmarked"):
        same([case["retry"], case["second"], t2], [None] * 3, "unnecessary retry")
    else:
        retry = sample(case["retry"], keys, final, final_version, final_version)
        second = stage(case["second"], final_version, final)
        between([t1, *retry, *second, t2])


def checked(records):
    check(len(records) == 2, "two stores")
    steps = [(s, n, h) for n in (8, 64) for h in (False, True) for s in SCENES]
    out = []
    for rep, store in enumerate(records):
        same(store["versions"], VERSIONS, "versions")
        same(store["ids"], IDS, "base")
        ids = store["expanded"]
        same(list(ids), scope(64, False, False), "shelf")
        check(
            len(set(ids.values())) == 64 and all(ids[k] == n for k, n in IDS.items()),
            "unique ids",
        )
        same(store["state"]["counts"], [2, 2, 0], "fixtures")
        same(store["end"], [0, 0, 0], "cleanup")
        rows = list(zip(store["cases"], steps[::-1] if rep else steps, strict=True))
        for i, (case, args) in enumerate(rows, 1):
            validate(case, i, *args, rep)
            out.append(case)
    return out


def release_ok(doc, rev):
    return doc["v0"] == doc["v1"] == rev and rev % 2 == 0


def select(case, policy):
    check(policy in POLICIES, "policy")
    r = case["read"]
    if policy == "always":
        return "read"
    if policy == "cached":
        return "read" if r["cache0"] == r["cache1"] and r["cache0"] % 2 == 0 else None
    if policy == "equal":
        return "read" if r["v0"] == r["v1"] else None
    if policy == "even":
        return "read" if release_ok(r, r["v1"]) else None
    # A declared lack of writer support forces abstention before exposing totals.
    if policy == "scoped" and case["scene"] == "unmarked":
        return None
    if release_ok(r, case["mark"][1]):
        return "read"
    if (
        policy in ("retry", "scoped")
        and case["retry"]
        and release_ok(case["retry"], case["second"][1])
    ):
        return "retry"
    return None


def evaluate(rows, policy, budget_ms=None, *, watched_only=False):
    if watched_only:
        check(policy == "retry", "pair check follows the retry rule")
    # Count batch decisions separately from the two watched SKU decisions.
    counters = Counter(
        requests=len(rows),
        held=0,
        expired=0,
        released=0,
        retried=0,
        torn=0,
        stale=0,
        unfinished=0,
        eligible=0,
        right=0,
        false=0,
    )
    for case in rows:
        keys = [case["skus"][0], case["skus"][-1]]
        truth = {
            k
            for k, c in zip(keys, case["last"], strict=True)
            if c.get("total", 100001) <= 100000
        }
        counters["eligible"] += len(truth)
        choice = select(case, policy)
        if choice is None:
            counters["held"] += 1
            continue
        t = case["t2" if choice == "retry" else "t1"]
        if budget_ms is not None and t - case["t0"] > budget_ms * MS:
            counters["expired"] += 1
            continue
        counters["released"] += 1
        counters["retried"] += int(choice == "retry")
        if watched_only:
            # Exploratory. The final PHP check also read both monitored items.
            # Drop the old rows and score only these two against separate carts.
            values = case["second" if choice == "retry" else "mark"][2:4]
        else:
            values = [case[choice]["rows"][k] for k in keys]
        picks = {
            k
            for k, (total, held) in zip(keys, values, strict=True)
            if total <= 100000 and not held
        }
        counters["torn"] += int(values not in states(case["stock"]))
        if not watched_only:
            counters["stale"] += int(values != case["mark"][2:4])
        counters["unfinished"] += int(case["mark"][1] % 2 != 0)
        counters["right"] += len(picks & truth)
        counters["false"] += len(picks - truth)
    counters["missed"] = counters["eligible"] - counters["right"]
    if watched_only:
        del counters["stale"]  # The release sample cannot validate itself.
    return dict(counters)


def summary(rows):
    first = [r["t1"] - r["t0"] for r in rows]
    extra = [r["t2"] - r["t0"] for r in rows if r["t2"]]
    return {
        "all": {p: evaluate(rows, p) for p in POLICIES},
        "participating": evaluate(
            [r for r in rows if r["scene"] != "unmarked"], "retry"
        ),
        "recordedRetries": len(extra),
        "exploratoryWatchedPair": {
            ms: evaluate(rows, "retry", ms, watched_only=True) for ms in LIMITS
        },
        "budgets": {ms: evaluate(rows, "scoped", ms) for ms in LIMITS},
        "medianMs": [round(median(a) / MS, 1) for a in (first, extra)],
    }


def main():
    print(json.dumps(summary(checked(load())), sort_keys=True))


if __name__ == "__main__":
    main()
