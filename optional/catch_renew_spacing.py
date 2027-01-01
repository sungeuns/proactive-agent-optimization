"""A second, disjoint time window for regular-price sampling without a sale calendar."""

import argparse
import json
from datetime import datetime

from . import catch_renew_calendar as earlier

model, check = earlier.model, earlier.check
FILE = earlier.FILE.with_name("catch-renew-spacing.json")
PLAN = earlier.PLAN.with_name("catch-renew-spacing-plan.ko.md")
INPUTS = earlier.INPUTS.with_name("catch-renew-spacing-inputs.json")
DATA = earlier.DATA.with_name("renew-spacing")
PINS = {
    PLAN: "31929f5c664a3fab71a9005cf825a4748925d2d80d3472b586fad7be18a73d2a",
    INPUTS: "c2a93c6dad7feed3e3df6bc65fbb0f39889d9387880b832042a56e3b35915eaf",
}
RESULT = "88b4984ff53dbd89124179b95173783a0136895626bcbaf7427a958ea6b25c8d"
MONDAYS = [earlier.stamp("2026-10-12T19:00:00Z") + 7 * i * model.DAY for i in range(6)]


def metadata():
    for p, h in PINS.items():
        check(earlier.digest(p) == h)
    scans = json.loads(INPUTS.read_bytes())
    old = earlier.metadata() + json.loads(earlier.source.MANIFEST.read_bytes())["files"]
    check(len(scans) == 66 and len({f["commit"] for f in scans}) == len(scans))
    previous = 0
    for f in scans:
        when = datetime.fromisoformat(f["start"].replace("Z", "+00:00"))
        check(when.strftime("data/%Y-%m/%Y-%m-%d_%H%M.csv") == f["path"])
        a, b = earlier.stamp(f["start"]), earlier.stamp(f["end"])
        check(previous < a < b < a + 7200000)
        check(all(f["end"] < o["start"] or o["end"] < f["start"] for o in old))
        previous = b
    return scans


def windows(files):
    times = [(earlier.stamp(f["start"]), earlier.stamp(f["end"])) for f in files]
    cuts = [next(i for i, (a, _) in enumerate(times) if a >= t) for t in MONDAYS]
    check(cuts[0] == 0 and cuts[-1] == len(files) - 1)
    for i, j in earlier.PAIRS:
        a, b = cuts[i], cuts[j]
        yield a, b, model.spacing(times[a : b + 1], MONDAYS[j], MONDAYS[i])


def replay():
    files = metadata()
    spans = list(windows(files))
    regions, audit = earlier.calculate(files, spans, DATA)
    return {
        "audit": audit,
        "regions": regions,
        "scans": len(files),
        "pairs": [
            {"from_ms": MONDAYS[i], "to_ms": MONDAYS[j], "first": a, "last": b}
            for (i, j), (a, b, _) in zip(earlier.PAIRS, spans, strict=True)
        ],
    }


def report(doc):
    files = metadata()
    regions = doc["regions"]
    check(doc["scans"] == len(files) and sorted(regions) == sorted(earlier.MARKETS))
    check(
        len(doc["pairs"]) == len(earlier.PAIRS)
        and all(len(rows) == len(earlier.PAIRS) for rows in regions.values())
    )
    pairs = []
    for index, ((i, j), (a, b, slots)) in enumerate(
        zip(earlier.PAIRS, windows(files), strict=True)
    ):
        check(
            doc["pairs"][index]
            == {"from_ms": MONDAYS[i], "to_ms": MONDAYS[j], "first": a, "last": b}
        )
        cells = [group[index] for group in regions.values()]
        for cell in cells:
            n = cell["enrolled"]
            check(
                n
                >= cell["complete"]
                >= cell["active"]
                >= cell["eligible"]
                >= cell["same"]
            )
            methods = cell["methods"]
            check(methods.keys() == slots.keys())
            check(
                methods["all"]["hit"] == cell["eligible"]
                and not methods["all"]["outside"]
            )
            for name, row in methods.items():
                check(
                    row["hit"] + row["missed"] == cell["eligible"]
                    and row["same"] <= min(cell["same"], row["hit"])
                )
                check(row["outside"] <= cell["active"] - cell["eligible"])
                check(
                    row["total_reads"] == 2 * n + row["reads"]
                    and row["total_batches"] == row["batches"] + 2 * ((n + 99) // 100)
                )
                length = len(slots[name])
                if name.startswith("stop_"):
                    full = methods[name[5:]]
                    check(
                        (n if length else 0) <= row["reads"] <= full["reads"]
                        and row["batches"] <= full["batches"]
                    )
                else:
                    check(
                        row["reads"] == length * n
                        and row["batches"] == length * ((n + 99) // 100)
                    )
        pairs.append(earlier.combine(cells))
    total = earlier.combine(pairs)
    return {
        "total": total,
        "pairs": pairs,
        "passed": {
            m: earlier.passed(pairs, m)
            for m in total["methods"]
            if m not in ("all", "current", "changed")
        },
    }


def verify():
    check(earlier.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    out = verify()
    if args.replay:
        check(replay() == json.loads(FILE.read_bytes()))
    print(out["total"], out["passed"])
