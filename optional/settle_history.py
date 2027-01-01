"""Single public response for missed edit signals. Time and transport are hypothetical."""

import argparse
import hashlib
import json
from calendar import monthrange
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
from multiprocessing import get_context

from optional import notice_history as base
from optional import notice_summer as summer

RESULT = base.RESULT.with_name("settle-history.json")
NEW = "2025-07"
PINS = (
    {k: v for k, v in base.PINS.items() if k != "appliances"}
    | {k: summer.PINS[k] for k in summer.PERIODS}
    | {NEW: "703c963b67a395aabf6949341d885513dc5491da292a6dc347aa26e6289b7a07"}
)
OLD = tuple(k for k in PINS if k != NEW)
EXPECTED = "326c4f7d1d22ea29c923a5866383f53da82db86c6ae3010de5d6575ccea1afe0"
ARMS = (
    "shop",
    "category",
    "sku",
    "all_three",
    "fallback4",
    "fallback16",
    "truncate4",
    "truncate16",
    "absent",
    "gap",
)
check = base.require


def body(scope, ids=()):
    """The body is identical for every device at this store and observation."""
    return json.dumps(
        {
            "until": 1800000001500 if scope != "n" else 0,
            "scope": scope,
            "ids": sorted(ids),
        },
        separators=(",", ":"),
    ).encode()


def packets(items, categories):
    """Public category integers come from one pinned, pre-shared codebook."""
    shop = body("s" if items else "n")
    exact = body("i", items) if items else shop
    row = {
        "shop": shop,
        "category": body("c", categories) if items else shop,
        "sku": exact,
    }
    for k in (4, 16):
        row[f"fallback{k}"] = shop if len(items) > k else exact
        row[f"truncate{k}"] = body("i", sorted(items)[:k]) if len(items) > k else exact
    return row


def decisions(count, cat_count, touched, cut4, cut16, any_three, gap):
    return {
        "shop": bool(count),
        "category": bool(cat_count),
        "sku": bool(touched),
        "all_three": any_three,
        "fallback4": count > 4 or bool(touched),
        "fallback16": count > 16 or bool(touched),
        "truncate4": cut4,
        "truncate16": cut16,
        "absent": True,
        "gap": gap or bool(touched),
    }


def cases(c, tri, eligible, limits, future, delta, cat_count):
    width = len(delta)
    all_count = sum(i in delta for i in tri)
    tri_changed = all_count > 0
    for order in permutations(tri):
        j = next(k for k, i in enumerate(order) if i in eligible)
        pick = order[j]
        compare = order[: j + 1]
        altered = [delta[i] for i in compare if i in delta]
        n = len(altered)
        gap = any(i not in future for i in compare)
        wrong = pick in delta or any(
            i in future and future[i] <= limits[i] for i in order[:j]
        )
        state = "bad" if wrong else "gap" if gap else "good"
        c["n"] += 1
        c["any_edits"] += all_count
        c[f"tri_{all_count}_{state}"] += 1
        c[f"marks_{n}_{state}"] += 1
        c[state] += 1
        c["relevant"] += bool(n)
        c["n_gap"] += gap
        c["no_support"] += any(i not in future for i in tri)
        c["single_all"] += width
        c["single_sku"] += n
        c["single_category"] += cat_count
        if not wrong and not gap:
            c["single_valid_all"] += width
            c["single_valid_sku"] += n
            c["single_valid_category"] += cat_count
        first = min(altered, default=1000000)
        arms = decisions(width, cat_count, n, first <= 4, first <= 16, tri_changed, gap)
        for arm, held in arms.items():
            if held:
                c[f"{arm}_{state}"] += 1
                c[f"{arm}_unrelated"] += not n
            elif n:
                c[f"{arm}_missed"] += 1


def analyze(frames, tags):
    catalog = {key: i for i, key in enumerate(sorted(set(tags.values())), 1)}
    code = {i: catalog[tag] for i, tag in tags.items()}
    store = Counter()
    hist = Counter()
    size = Counter()
    c = Counter()
    old = next(frames)
    now = next(frames)
    for future in frames:
        for seller, current in now.items():
            target = future.get(seller, {})
            initial = old.get(seller, {})
            shared = current.keys() & target.keys()
            delta = {
                x: j
                for j, x in enumerate(
                    sorted(i for i in shared if current[i] != target[i]), 1
                )
            }
            width = len(delta)
            hist[width] += 1
            store["item_slots"] += len(current)
            store["comparable"] += len(shared)
            store["changed"] += width
            store["no_overlap"] += not shared
            store["active"] += bool(width)
            store["slots"] += 1
            store["gains"] += len(target) - len(shared)
            store["losses"] += len(current) - len(shared)
            store["unmapped"] += sum(i not in code for i in delta)
            if not initial:
                continue
            caps = {i: p * 9 // 10 for i, p in initial.items() if i in current}
            eligible = {i for i, q in caps.items() if current[i] <= q}
            if not eligible:
                continue
            by_tag = Counter(code.get(i, 0) for i in delta)
            n = c["n"]
            for tri in base.triples(initial, current, tags):
                if eligible.isdisjoint(tri):
                    continue
                cases(c, tri, eligible, caps, target, delta, by_tag[code[tri[0]]])
            watchers = c["n"] - n
            if watchers:
                size["unique"] += 1
                for name, wire in packets(delta, by_tag).items():
                    size[name] += len(wire) * watchers
                    size[name + "_max"] = max(size[name + "_max"], len(wire))
                c["active"] += watchers * bool(width)
                c["over4"] += watchers * (width > 4)
                c["over16"] += watchers * (width > 16)
        old, now = now, future
    return {
        "store": store,
        "hist": {str(k): v for k, v in sorted(hist.items())},
        "size": size,
        "cases": c,
    }


def run(key):
    days = monthrange(*map(int, key.split("-")))[1]
    return analyze(base.lab.daily(key, PINS[key], days), base.lookup()) | {
        "sha256": PINS[key],
        "lookup": base.LOOKUP,
    }


def pools(data, months, section="cases"):
    total = Counter()
    for key in months:
        total.update(data[key][section])
    return total


def row(c, arm):
    held = sum(c.get(arm + "_" + x, 0) for x in ("good", "bad", "gap"))
    return {
        "held": held,
        "valid": c.get(arm + "_good", 0),
        "unrelated": c.get(arm + "_unrelated", 0),
        "missed": c.get(arm + "_missed", 0),
        "unsafe": c["bad"] - c.get(arm + "_bad", 0),
        "unresolved": c["gap"] - c.get(arm + "_gap", 0),
    }


def verify(data):
    check(set(data) == set(PINS))
    reference = (
        json.loads(base.RESULT.read_bytes())
        | json.loads(summer.FILE.read_bytes())["months"]
    )
    for month, d in data.items():
        check(d["sha256"] == PINS[month] and d["lookup"] == base.LOOKUP)
        s, c = map(Counter, (d["store"], d["cases"]))
        check(s["slots"] == sum(d["hist"].values()))
        check(s["changed"] == sum(int(k) * v for k, v in d["hist"].items()))
        check(s["losses"] + s["comparable"] == s["item_slots"])
        check(c["n"] == c["good"] + c["bad"] + c["gap"] and c["n"] % 6 == 0)
        check(c["single_sku"] <= c["single_category"] <= c["single_all"])
        check(c["active"] == row(c, "shop")["held"])
        for outcome in ("good", "bad", "gap"):
            check(sum(c[f"marks_{k}_{outcome}"] for k in range(4)) == c[outcome])
        check(c["any_edits"] >= c["single_sku"])
        check(
            sum(
                c[f"tri_{k}_{outcome}"]
                for k in range(4)
                for outcome in ("good", "bad", "gap")
            )
            == c["n"]
        )
        check(
            sum(
                k * c[f"tri_{k}_{outcome}"]
                for k in range(1, 4)
                for outcome in ("good", "bad", "gap")
            )
            == c["any_edits"]
        )
        check(
            sum(
                k * c[f"marks_{k}_{outcome}"]
                for k in range(1, 4)
                for outcome in ("good", "bad", "gap")
            )
            == c["single_sku"]
        )
        check(c["relevant"] == row(c, "sku")["held"])
        for arm in ARMS:
            out = row(c, arm)
            check(out["held"] - out["unrelated"] + out["missed"] == c["relevant"])
            check(0 <= out["unsafe"] <= out["missed"])
            if not arm.startswith("truncate"):
                check(out["missed"] == 0)
        if month in OLD:
            old = reference[month]
            observed = old["panels"]["triple10"]["all"]
            check(
                (c["n"], c["good"], c["bad"], c["gap"])
                == tuple(observed[x] for x in ("n", "valid", "wrong", "unknown"))
            )
            check(s["changed"] == old["events"]["items"])
            for arm, oldname in (
                ("sku", "higher"),
                ("category", "category"),
                ("shop", "shop"),
            ):
                check(c[arm + "_good"] == observed[oldname + "_valid"])
                check(
                    c["single_" + ("all" if arm == "shop" else arm)]
                    == observed[oldname + "_raw"]
                )


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--save", action="store_true")
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.save or args.replay:
        with ProcessPoolExecutor(2, mp_context=get_context("spawn")) as pool:
            data = dict(zip(PINS, pool.map(run, PINS), strict=True))
        verify(data)
        if args.save:
            RESULT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        else:
            check(data == json.loads(RESULT.read_bytes()))
    else:
        data = json.loads(RESULT.read_bytes())
    verify(data)
    digest = hashlib.sha256(RESULT.read_bytes()).hexdigest()
    if not args.save:
        check(digest == EXPECTED)
    print(digest)
    for keys in (OLD, [NEW]):
        c = pools(data, keys)
        print(keys, c["n"], c["good"], c["bad"], c["gap"])
        for k in ARMS:
            print(k, row(c, k))


if __name__ == "__main__":
    main()
