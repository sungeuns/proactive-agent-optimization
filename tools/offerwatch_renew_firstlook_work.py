"""Compare measured work in one unit over the same window. No implicit unit prices."""

import json
import sys


def compare(doc):
    if not isinstance(doc, dict):
        raise TypeError
    if set(doc) != {
        "reads",
        "read_cost",
        "runs",
        "run_cost",
        "events",
        "event_cost",
        "extra",
        "common",
        "check_hits",
        "signal_hits",
    }:
        raise ValueError
    if any(type(x) is not int or not 0 <= x <= 10**15 for x in doc.values()):
        raise ValueError
    if not (
        doc["reads"] and doc["read_cost"] and doc["run_cost"] and doc["event_cost"]
    ):
        raise ValueError
    before = doc["reads"] * doc["read_cost"] + doc["common"]
    after = (
        doc["runs"] * doc["run_cost"]
        + doc["events"] * doc["event_cost"]
        + doc["extra"]
        + doc["common"]
    )
    if after <= 0:
        raise ValueError
    margin = doc["signal_hits"] - doc["check_hits"]
    return {
        "check_cost": before,
        "signal_cost": after,
        "net_saved": before - after,
        "headroom_10x": before // 10 - after,
        "headroom_100x": before // 100 - after,
        "hit_margin": margin,
        "cost_10x_and_reach_preserved": before >= 10 * after
        and margin >= 0
        and doc["check_hits"] > 0,
    }


def unique(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError
    return obj


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(4097)
        if len(sys.argv) > 1 or len(raw) > 4096:
            raise ValueError
        print(
            json.dumps(
                compare(json.loads(raw.decode("utf8"), object_pairs_hook=unique))
            )
        )
    except (TypeError, ValueError, RecursionError):
        raise SystemExit("Expected one paired cost record in integer units")
