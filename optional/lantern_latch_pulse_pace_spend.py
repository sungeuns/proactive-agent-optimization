"""Exploratory transfer sensitivity on previously seen single-watch panels.

Run with the two public CSVs present. Choose each uniform read count in
hindsight, under the traffic envelope of four exact-triggered reads.
"""

from collections import Counter

from tools.sale_times import require

from . import lantern_latch_pulse_pace_single as single

f = single.field
COUNTS = range(1, 21)
MODES = ("periodic", "items", "band", "range")


def schedule(ticks, mode, reads):
    if mode == "periodic":
        return [5 + 20 * j // reads for j in range(1, reads + 1)]
    quota = f.pace.Quota(1, 20, reads, "first")
    return [t for t in range(6, 26) if quota.take(t - 5, [ticks[t][2][mode]])]


def measure(doc):
    ledger = {(k, n): Counter() for k in MODES for n in COUNTS}
    for key, (date, sha) in single.PANELS.items():
        source = f.field.d.daily(date, sha, 31)
        _, paths = f.field.panel.cohorts(source, 25)
        i = 0
        for rows in paths.values():
            for start in range(0, len(rows) - 9, 10):
                block = rows[start : start + 10]
                caps = single.limits("single", i, block)
                i += 1
                packet = f.wires(block)
                cases, ticks = f.annotate(block, packet, caps)
                for mode in MODES:
                    frames = () if mode == "periodic" else packet[2][mode].values()
                    traffic = {
                        "signals": sum(bool(x) for x in frames),
                        "hint_bytes": sum(map(len, frames)),
                    }
                    for n in COUNTS:
                        when = schedule(ticks, mode, n)
                        require(len(when) == n)
                        _, row = f.noted(block, caps, cases, ticks, when)
                        ledger[mode, n].update(row)
                        ledger[mode, n].update(traffic)
        require(i == doc["panels"][key]["support"]["groups"])
    for mode in MODES:
        original = single.totals(doc)["arms"][mode]
        for k in ("missed", "found", "bytes", "reads", "signals", "hint_bytes"):
            require(original[k] == ledger[mode, 4][k])
    return ledger


def compare(ledger, overhead):
    def cost(row):
        return (
            row["bytes"]
            + row["hint_bytes"]
            + overhead * (row["reads"] + row["signals"])
        )

    budget = cost(ledger["range", 4])
    rows = {}
    for mode in MODES:
        feasible = []
        for n in COUNTS:
            row = ledger[mode, n]
            if cost(row) <= budget:
                feasible.append((row["missed"], cost(row), n))
        missed, spent, n = min(feasible)
        rows[mode] = {"reads": n, "missed": missed, "bytes": spent}
    return budget, rows


if __name__ == "__main__":
    data = measure(single.read())
    for extra in (0, 64, 256):
        print(extra, compare(data, extra))
