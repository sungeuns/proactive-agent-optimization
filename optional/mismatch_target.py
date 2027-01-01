"""What publication lag can the merchant tolerate in these four timing traces?"""

import argparse
import json

from tools.sale_times import require

from . import mismatch_last, mismatch_live, mismatch_sweep
from . import unsignalled_live as old

OUT = old.OUT.with_name("mismatch-target.json")
TRACES = (old.OUT, old.DELAYED, mismatch_live.OUT, mismatch_last.OUT)


def timing(data):
    zero = data["origin"]
    changes = data["changes"]
    return [
        (
            entry["confirmed"] - zero,
            changes[n + 1]["began"] - zero if n < 7 else 179000,
            entry["published"] - zero,
            entry["actual"]["total"],
        )
        for n, entry in enumerate(changes)
    ]


def evaluate():
    traces = []
    for path in TRACES:
        data = json.loads(path.read_bytes())
        if path in (old.OUT, old.DELAYED):
            old.verify(data, lag=path == old.DELAYED)
        elif path == mismatch_live.OUT:
            mismatch_live.verify(data)
        else:
            mismatch_last.verify(data)
        traces.append(timing(data))
    table = []
    for latency in (500, 1000, 1500, 2000):
        both = []
        for lag in range(61):
            counts = []
            for windows in traces:
                trials = (
                    mismatch_sweep.replay(windows, lag, 30, sec, 4, "line", latency)
                    for sec in range(1, 31)
                )
                counts.append(sum(a * b for a, b, _ in trials))
            both.append(counts)
        first_fail = next(i for i, r in enumerate(both) if min(r) < 27)
        table.append(
            {"latency": latency, "last_contiguous": first_fail - 1, "both": both}
        )
    return {
        "traces": [p.name for p in TRACES],
        "period": 30,
        "budget": 4,
        "target": 27,
        "table": table,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    report = evaluate()
    if parser.parse_args().write:
        OUT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    require(report == json.loads(OUT.read_bytes()))
    for row in report["table"]:
        print(
            row["latency"],
            row["last_contiguous"],
            [(k, row["both"][k]) for k in (0, 3, 7, 8, 10, 15, 20, 30, 60)],
        )
