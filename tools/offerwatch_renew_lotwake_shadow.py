"""Local, one-watch shadow comparison. Aggregate evidence only. No notifications."""

import json
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().with_name("LotWake.pyz")))

from tools import offerwatch_renew_lotwake as w

k = w.keep
parse = k.sync.lot.base.parse


def passed(value, cap):
    if value == "unknown":
        return None
    if value == "blocked":
        return False
    return k.number(value, 1, 5 * w.lot.base.MAX) <= cap


def assess(scope, config, line):
    w.fields(line, {"observations", "html", "checks"})
    (watch,) = config["watches"]
    cap = watch["cap"]
    seller = k.create(scope)
    buyer = k.create(scope, config)
    old = k.create(scope, config)
    obs = line["observations"]
    check = line["checks"]
    forms = line["html"]
    w.check(type(obs) is list and type(check) is list and type(forms) is list)
    w.check(len(obs) == len(check) == 3 and len(forms) == 2)
    labels = [passed(x, cap) for x in check]
    first, current = [passed(x, cap) for x in forms]
    probes = 0
    time = -1
    for idx, row in enumerate(obs):
        frame = w.publish(seller, row)
        w.check(row["observed"] > time)
        time = row["observed"]
        if row["probes"] is not None:
            probes += sum(
                c is not None
                for carts in row["probes"]["carts"].values()
                for c in carts
            )
        if idx != 1:
            msg = {"packet": frame, "now": time, "cancel": []}
            out = w.accept(buyer, msg)
            last = k.accept(old, {**msg, "packet": frame["head"]})
    preds = {
        "html": first is False and current is True,
        "quantity": bool(last["changed"]),
        "history": bool(out["changed"]),
    }
    if None in labels:
        return None, preds, probes, {}
    needed = labels[2] and not (labels[0] and labels[1])
    wrong = {
        "html": preds["html"] and forms[1] != check[2],
        "quantity": preds["quantity"]
        and last["inbox"][watch["id"]]["total"] != check[2],
        "history": preds["history"] and out["inbox"][watch["id"]]["total"] != check[2],
    }
    return needed, preds, probes, wrong


def run(cfg, stream):
    w.fields(cfg, {"shop", "skus", "watches"})
    market = k.identity(cfg["shop"], cfg["skus"], "local1")
    n = eligible = uncertain = probes = wrong = 0
    metrics = {
        key: {"hit": 0, "false": 0, "miss": 0}
        for key in ("html", "quantity", "history")
    }
    while raw := stream.readline(65537):
        w.check(len(raw) <= 65536 and n < 100000)
        truth, preds, count, off = assess(market, cfg, parse(raw))
        n += 1
        probes += count
        if truth is None:
            uncertain += 1
            continue
        eligible += truth
        wrong += off["history"]
        for lane, detected in preds.items():
            match = detected and not off[lane]
            metrics[lane]["hit"] += truth and match
            metrics[lane]["false"] += detected and (not truth or not match)
            metrics[lane]["miss"] += truth and not match
    w.check(n > 0)
    return {
        "episodes": n,
        "unknown": uncertain,
        "eligible": eligible,
        "checks": probes,
        "historyWrongTotal": wrong,
        "results": metrics,
        "external": 0,
    }


if __name__ == "__main__":
    try:
        _, name = sys.argv
        with open(name, "rb") as f:
            cfg = parse(f.read(65537))
        print(json.dumps(run(cfg, sys.stdin.buffer), indent=2))
    except (ValueError, TypeError, OSError, KeyError, RecursionError, OverflowError):
        sys.exit("hold")
