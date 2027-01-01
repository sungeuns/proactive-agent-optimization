"""Replay each captured call chain, including the final time gate and resource costs."""

import json
import sys
from collections import defaultdict
from statistics import median

from . import catch_renew_pricecast_host as old
from . import catch_renew_readycast_capture as capture

need = old.need
exact = old.exact
stamps = old.host.stamps
PINS = {
    "first": "9557fb3ccda85150b7d6668f0314938fc547c94cf60feab2cf4fb4a0405e8193",
    "repeat": "bfb61414625e0a24452e500795efea8e56fba9b1a98718fd8928e2e527acbd8f",
}
OUT = capture.ROOT / "results/measured/catch-renew-readycast.json"
ARMS = ("start", "reader", "ledger", "both")
DEADLINES = (100, 250, 500)
BUDGETS = (50, 100, 250, 500, 1000)
OPS = [
    ("read", "ready"),
    ("claim", "owner"),
    ("resolve", "queued"),
    ("read", "ready"),
    ("take", "owner"),
    ("finish", "won"),
    ("read", "ready"),
]


def load(mode):
    raw = capture.path(mode).read_bytes()
    exact(old.lab.digest(raw), PINS[mode])
    doc = json.loads(raw, object_pairs_hook=old.lab.unique)
    need(old.lab.canonical(doc) == raw)
    exact(doc["sources"], capture.sources())
    return doc["trace"]


def result(r, who, expected, price, row, deadline):
    exact(
        set_keys(r),
        sorted(
            ["id", "begin", "end", "events", "result", "repeat", "callback", "emitted"]
        ),
    )
    exact(
        [r["id"], r["result"], r["repeat"]],
        [who, expected, "inactive" if expected == "inactive" else "seen"],
    )
    at = r["begin"]
    stamps(row["filed"], at, r["end"], row["end"])
    if expected != "won":
        exact([r["callback"], r["emitted"], r["events"]], [None, False, []])
        return None
    mcp = ledger = 0
    for (op, begin, end, state), operation in zip(r["events"], OPS, strict=True):
        exact([op, state], list(operation))
        stamps(at, begin, end)
        at = end
        if op == "read":
            mcp += end - begin
        else:
            ledger += end - begin
    callback, total = r["callback"]
    stamps(at, callback, r["end"])
    exact(total, price[who == 4])
    need(total is not None and total <= (100000, 99999, 95000, 90000)[who - 1])
    lag = callback - row["received"]
    exact(r["emitted"], deadline is None or lag < deadline * 1000)
    other = callback - row["filed"] - mcp - ledger
    need(other >= 0)
    return {
        "arrivalToGate": lag,
        "sourceToGate": callback - row["begin"],
        "prepareFrame": row["received"] - row["begin"],
        "decode": row["decoded"] - row["received"],
        "registration": row["filed"] - row["decoded"],
        "mcp": mcp,
        "ledger": ledger,
        "other": other,
        "accepted": int(r["emitted"]),
    }


def set_keys(obj):
    return sorted(obj)


def run(r, arm, deadline, until, previous):
    exact(
        set_keys(r), sorted(["arm", "deadline", "start", "prepared", "memory", "rows"])
    )
    exact([r["arm"], r["deadline"]], [arm, deadline])
    stamps(previous, r["start"], r["prepared"])
    n, kb = r["memory"]
    hot_read = arm in ("reader", "both")
    hot_write = arm in ("ledger", "both")
    exact(n, int(hot_read) + 4 * int(hot_write))
    need(type(kb) is int and (kb > 0 if n else kb == 0))
    if deadline is None:
        prices = old.PRICES
        states = old.events()[0]
    else:
        prices = [(120000, 120000), (89000, 89000)] * 3
        states = [
            [("won" if j % 2 else "quiet" if j else "baseline")] * 4 for j in range(6)
        ]
    edge = r["prepared"]
    prior = None
    vals = []
    prep = edge - r["start"]
    first = set()
    for j, (row, price, wants) in enumerate(
        zip(r["rows"], prices, states, strict=True), 1
    ):
        exact(
            set_keys(row),
            sorted(
                [
                    "revision",
                    "price",
                    "at",
                    "bytes",
                    "begin",
                    "received",
                    "decoded",
                    "filed",
                    "results",
                    "end",
                ]
            ),
        )
        exact([row["revision"], row["price"]], [j, list(price)])
        stamps(
            edge,
            row["begin"],
            row["received"],
            row["decoded"],
            row["filed"],
            row["end"],
        )
        at = row["at"]
        need(type(at) is int and at < until and (prior is None or at > prior[1]))
        current = [j, at, *price]
        expected = old.seller.issue(until, prior, current)[1]
        exact(row["bytes"], len(expected))
        prior = current
        edge = row["end"]
        for who, (rec, state) in enumerate(zip(row["results"], wants, strict=True), 1):
            value = result(rec, who, state, price, row, deadline)
            if value is not None:
                value["firstUse"] = value["arrivalToGate"] + (
                    prep if who not in first else 0
                )
                first.add(who)
                vals.append(value)
    exact(len(vals), 12 if deadline else 16)
    return edge, {
        "startUs": prep,
        "workers": n,
        "pssKiB": kb,
        "samples": vals,
        "frames": len(prices),
        "activeUs": sum(row["end"] - row["received"] for row in r["rows"]),
        "localStarts": n
        + int(not hot_read) * len(prices)
        + int(not hot_write) * 4 * len(vals),
    }


def inspect(data, mode):
    exact(
        {k: v for k, v in data.items() if k not in ("runs", "races", "until")},
        {**old.host.EXPECTED, "sessions": 4, "mode": mode},
    )
    step = -1 if mode == "repeat" else 1
    tasks = [(a, None) for a in ARMS[::step]]
    races = [(a, ms) for ms in DEADLINES[::step] for a in ("start", "both")[::step]]
    edge = 0
    out = {}
    for key, plan in [("runs", tasks), ("races", races)]:
        for r, (arm, deadline) in zip(data[key], plan, strict=True):
            edge, res = run(r, arm, deadline, data["until"], edge)
            out[arm, deadline] = res
    return out


def aggregate(items):
    observations = [v for item in items for v in item["samples"]]
    cols = {
        k: sorted(x[k] for x in observations)
        for k in observations[0]
        if k != "accepted"
    }
    n = len(observations)

    def count(kind):
        return {str(t): sum(x < t * 1000 for x in cols[kind]) for t in BUDGETS}

    return {
        "runs": [{k: v for k, v in item.items() if k != "samples"} for item in items],
        "calls": n,
        "passed": sum(x["accepted"] for x in observations),
        "medianUs": {k: median(c) for k, c in cols.items()},
        "p95Us": {k: c[(n * 95 - 1) // 100] for k, c in cols.items()},
        "sumUs": {k: sum(c) for k, c in cols.items()},
        "arrivalUnderMs": count("arrivalToGate"),
        "sourceUnderMs": count("sourceToGate"),
        "includingFirstUseUnderMs": count("firstUse"),
    }


def compute():
    bins = defaultdict(list)
    for mode in PINS:
        for k, values in inspect(load(mode), mode).items():
            bins[k].append(values)
    return {
        "pins": PINS,
        "main": {arm: aggregate(bins[arm, None]) for arm in ARMS},
        "deadline": {
            str(t): {arm: aggregate(bins[arm, t]) for arm in ("start", "both")}
            for t in DEADLINES
        },
    }


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    exact(json.loads(OUT.read_bytes()), result)
    for k, row in result["main"].items():
        print(k, row["medianUs"], row["arrivalUnderMs"])
    print(
        {
            ms: [v["passed"] for v in group.values()]
            for ms, group in result["deadline"].items()
        }
    )
