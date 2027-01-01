"""How often would each policy wake the reviewer on the same local price trace?"""

import csv
import io
import json
import re
import sys
from pathlib import Path

SIZE = 1048576
DAY = 86400000
MAX_PRICE = 3000000000


def need(ok):
    if not ok:
        raise ValueError("invalid public trace")


def unit(s, top, small=1):
    need(re.fullmatch("0|[1-9][0-9]{0,9}", s) and small <= int(s) <= top)
    return int(s)


def parse(raw):
    need(0 < len(raw) <= SIZE)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    need("\r" not in text)
    reader = csv.reader(io.StringIO(text), strict=True)
    need(next(reader, None) == ["ms", "watched", "other"])
    rows = []
    for t, a, b in reader:
        ms = unit(t, DAY, 0)
        need(len(rows) < 4096 and (ms > rows[-1][0] if rows else ms == 0))
        rows.append(
            (ms, unit(a, MAX_PRICE) if a else None, unit(b, MAX_PRICE) if b else None)
        )
    need(len(rows) > 1 and rows[-1][1:] == rows[-2][1:])
    return rows


def compare(raw, cap, period, lag):
    need(
        all(type(v) is int for v in (cap, period, lag))
        and 1 <= cap <= MAX_PRICE
        and 1 <= period <= DAY
        and 0 <= lag <= DAY
    )
    rows = parse(raw)
    until = rows[-1][0]
    prev = rows[0][1]
    episodes = []
    active = None
    changes = drops = 0
    for t, amount, _ in rows[1:-1]:
        changes += amount != prev
        if active is not None and (amount is None or amount > cap):
            active["end"] = t
            active = None
        if prev is not None and amount is not None and prev > amount:
            drops += 1
            if prev > cap >= amount:
                active = {"start": t, "price": amount, "end": until}
                episodes.append(active)
        prev = amount
    # For all four event rules the first trigger for a valid episode is its start.
    hits = sum(e["start"] + lag < e["end"] for e in episodes)
    periodic = sum(
        ((e["start"] + period - 1) // period) * period + lag < e["end"]
        for e in episodes
    )

    def score(n, h=hits):
        return {"wakes": n, "hits": h, "missed": len(episodes) - h}

    return {
        "cap": cap,
        "period": period,
        "lag": lag,
        "publications": len(rows) - 2,
        "until": until,
        "episodes": episodes,
        "methods": {
            "all": score(len(rows) - 2),
            "watched": score(changes),
            "drop": score(drops),
            "entry": score(len(episodes)),
            "periodic": score((until - 1) // period, periodic),
        },
    }


if __name__ == "__main__":
    try:
        file, cap, period, lag = sys.argv[1:]
        with Path(file).open("rb") as f:
            report = compare(
                f.read(SIZE + 1),
                unit(cap, MAX_PRICE),
                unit(period, DAY),
                unit(lag, DAY, 0),
            )
        print(json.dumps(report, separators=(",", ":")))
    except (ValueError, OSError, csv.Error):
        sys.exit("Check local CSV, budget, interval and delay.")
