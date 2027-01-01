"""Replay one synthetic seller's shipping changes over loopback HTTP/2 or verify offline."""

import argparse
import json
import random
import subprocess
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/rule-wire.json"
NODE = Path(__file__).with_suffix(".cjs")
TICKS = 24
FOLLOW = REPORT.with_name("rule-wire-order.json")
LARGE = REPORT.with_name("rule-wire-large.json")
BIG_METHODS = ("runs", "blocks")
BIGGER = {
    f"32768-{count}-{layout}-{mode}": (32768, count, mode, layout)
    for count in (8, 64)
    for layout in ("sorted", "random")
    for mode in ("single", "all")
}
EXTRA_METHODS = ("column", "runs", "groups", "blocks")
EXTRA = {
    f"{n}-{count}-{layout}-{mode}": (n, count, mode, layout)
    for n in (1024, 8192)
    for count in (1, 8, 64)
    for layout in (("cycle",) if count == 1 else ("sorted", "cycle", "random"))
    for mode in (("single",) if count == 1 else ("single", "all"))
}
METHODS = ("flat", "table", "split", "affected", "column", "groups")
SPECS = {
    **{f"common{n}": (n, 1, "single") for n in (1, 8, 128, 1024, 8192)},
    "quiet": (1024, 1, "idle"),
    "many": (1024, 8, "single"),
    "each": (1024, 1024, "single"),
    "all": (1024, 1024, "all"),
    "move": (1024, 8, "move"),
    "mix": (1024, 8, "mix"),
    "churn": (1024, 8, "churn"),
    "resume": (1024, 8, "resume"),
    "rare": (1024, 1, "rare"),
}


# Different groups keep distinct minimums. "None" is an unresolved assignment.
def terms(group, phase):
    return [100000 + group, 15000, bool(phase % 2)]


def make(n, count, mode, layout="cycle"):
    generator = random.Random(18640)
    items = [
        [
            f"KR-{i:05}-{generator.getrandbits(24):06X}",
            100000 + (i % 9) * 1250,
            i % count,
        ]
        for i in range(n)
    ]
    if layout != "cycle":
        order = [i % count for i in range(n)]
        if layout == "sorted":
            order.sort()
        else:
            generator.shuffle(order)
        for item, g in zip(items, order, strict=True):
            item[2] = g
    rules = [terms(i, i) for i in range(count)]
    phases = list(range(count))
    ticks = []
    for t in range(1, TICKS + 1):
        edited = []
        changes = ()
        if mode == "all":
            changes = range(count)
        elif mode not in ("move", "idle") and (mode != "rare" or t % 8 == 0):
            changes = ((t - 1) % count,)
        for group in changes:
            phases[group] += 1
            edited.append([group, terms(group, phases[group])])
        # Keep one member of every group pinned, including across ambiguous updates.
        amount = {"move": 16, "mix": 16, "churn": 512, "resume": 16}.get(mode, 0)
        changes = []
        for j, i in enumerate(generator.sample(range(count, n), amount)):
            price = (
                100000 + generator.randrange(9) * 1250
                if mode in ("mix", "churn", "resume")
                else items[i][1]
            )
            group = None if j % 8 == 0 else generator.randrange(count)
            changes.append([i, price, group])
        ticks.append(
            {
                "items": changes,
                "rules": edited,
                "observe": mode != "resume" or t not in (4, 5, 6, 17, 18),
            }
        )
    return {"items": items, "rules": rules, "ticks": ticks}


def snapshots(trace):
    items = trace["items"].copy()
    rules = trace["rules"].copy()
    yield 0, items, rules
    for t, event in enumerate(trace["ticks"], 1):
        items, rules = items.copy(), rules.copy()
        for i, price, group in event["items"]:
            items[i] = [items[i][0], price, group]
        for group, rate in event["rules"]:
            rules[group] = rate
        if event["observe"]:
            yield t, items, rules


def potential(price, group, rules):
    if group is None:
        return None
    minimum, fee, before = rules[group]
    return (
        price - 10000 + (0 if (price if before else price - 10000) >= minimum else fee)
        <= 100000
    )


def expected(trace):
    # This offline comparison deliberately keeps an obsolete SKU→group map.
    init = trace["items"]
    last = None
    stats = dict.fromkeys(
        (
            "reads",
            "products",
            "unknown",
            "stale_map",
            "missed",
            "extra",
            "unsafe_guess",
            "false_known",
            "resets",
            "same",
            "same_items",
            "same_rules",
            "same_rejoin",
        ),
        0,
    )
    for tick, items, rules in snapshots(trace):
        stats["reads"] += 1
        stats["products"] += len(items)
        if last:
            t, old, old_rates = last
            stats["same_items"] += items == old
            stats["same_rules"] += rules == old_rates
            same = items == old and rules == old_rates
            stats["same"] += same
            stats["resets"] += tick > t + 1
            stats["same_rejoin"] += bool(same and tick > t + 1)
        last = (tick, items, rules)
        for i, (_, price, group) in enumerate(items):
            previous = init[i][2]
            stats["unknown"] += group is None
            if previous == group:
                continue
            stats["stale_map"] += 1
            a = potential(price, group, rules)
            b = potential(price, previous, rules)
            stats["missed"] += a is True and b is False
            stats["extra"] += a is False and b is True
            stats["false_known"] += a is None
            stats["unsafe_guess"] += a is None and b is True
    return stats


def check(condition):
    if not condition:
        raise ValueError("Unexpected grouped shipping history or HTTP/2 counters")


def plan(stage):
    return {
        "main": (REPORT, SPECS, METHODS),
        "follow": (FOLLOW, EXTRA, EXTRA_METHODS),
        "large": (LARGE, BIGGER, BIG_METHODS),
    }[stage]


def verify(data, stage="main"):
    _, specs, methods = plan(stage)
    check(data.keys() == {"profiles", "versions"})
    check(data["versions"].keys() == {"node", "nghttp2", "zlib"})
    check(all(isinstance(v, str) and v for v in data["versions"].values()))
    check(data["profiles"].keys() == specs.keys())
    for name, spec in specs.items():
        record = data["profiles"][name]
        ref = expected(make(*spec))
        check(record["work"] == ref)
        check(record["methods"].keys() == set(methods))
        for method, m in record["methods"].items():
            split = method == "split"
            incremental = method in ("affected", "column", "groups", "runs", "blocks")
            check(
                m.keys()
                == {
                    "reads",
                    "products",
                    "unknown",
                    "requests",
                    "empty",
                    "full",
                    "patch",
                    "sent",
                    "received",
                    "setup",
                    "cold",
                    "warm",
                    "body",
                    "warm_body",
                }
            )
            check(all(type(v) is int and v >= 0 for v in m.values()))
            check(all(m[k] == ref[k] for k in ("reads", "products", "unknown")))
            requests = ref["reads"] * (2 if split else 1)
            empty = ref["same_items"] + ref["same_rules"] if split else ref["same"]
            if incremental:
                empty -= ref["same_rejoin"]
            check(m["requests"] == requests and m["empty"] == empty)
            check(m["full"] == (1 + ref["resets"] if incremental else requests - empty))
            check(m["patch"] == requests - empty - m["full"])
            check(
                0 < m["setup"] < m["cold"]
                and m["cold"] + m["warm"] == m["sent"] + m["received"]
            )
            check(m["sent"] > requests * 9 and m["received"] > m["body"] + requests * 9)
            check(0 <= m["warm_body"] < m["body"] and m["warm"] > m["warm_body"])
            check(m["cold"] > m["setup"] + m["body"] - m["warm_body"])
            check((not m["warm_body"]) == (empty == requests - (2 if split else 1)))
    return data


def measure(stage="main"):
    _, specs, _ = plan(stage)
    traces = {name: make(*spec) for name, spec in specs.items()}
    result = subprocess.run(
        ["node", str(NODE), stage],
        input=json.dumps(traces).encode(),
        stdout=subprocess.PIPE,
        timeout=125,
        check=True,
    )
    data = json.loads(result.stdout)
    for name, trace in traces.items():
        data["profiles"][name]["work"] = expected(trace)
    return verify(data, stage)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    args = cli.add_mutually_exclusive_group(required=True)
    args.add_argument("--check", action="store_true")
    args.add_argument("--measure", action="store_true")
    args.add_argument("--save", action="store_true")
    cli.add_argument("--stage", choices=("main", "follow", "large"), default="main")
    opts = cli.parse_args()
    report, specs, methods = plan(opts.stage)
    data = (
        verify(json.loads(report.read_bytes()), opts.stage)
        if opts.check
        else measure(opts.stage)
    )
    if opts.save:
        with report.open("x") as out:
            json.dump(data, out, sort_keys=True, indent=2)
            out.write("\n")
    print(data["versions"], *methods)
    for name in specs:
        record = data["profiles"][name]
        print(
            name,
            " ".join(
                f"{m['cold']}+{m['warm']}"
                for m in [record["methods"][k] for k in methods]
            ),
        )


if __name__ == "__main__":
    main()
