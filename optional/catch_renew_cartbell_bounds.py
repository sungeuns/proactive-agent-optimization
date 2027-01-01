"""Sensitivity audit for store write intervals and incompletely sampled desktops."""

from itertools import groupby

from . import catch_renew_cartbell as c


def window(doc):
    sets = []
    for name, group in groupby(doc["rows"], lambda r: r["step"][0]):
        values = list(group)
        start = next(
            r["store"]["after"] for r in values if r["store"]["op"] == "queenLow"
        )
        end = next(
            r for r in values if r["ask"] > start and r["basket"]["cart"] != 100000
        )
        sets.append((name, start, end))
    lab = doc["trial"]["stream"]
    for n, (name, start, item) in enumerate(sets):
        until = sets[n + 1][1] if n + 1 < len(sets) else lab["end"]
        s = item["store"]
        out = []
        for screen in zip(*lab["capture"]["frames"], strict=True):
            frames = [f for f in screen if f[0] >= start and f[1] < until]
            visible = [j for j, (a, b, label) in enumerate(frames) if label == "exact"]
            if not visible:
                out.append(None)
                continue
            first, last = visible[0], visible[-1]
            finish = next(
                (b for _, b, state in frames[last + 1 :] if state == "blank"), None
            )
            c.need(finish is not None)
            upper = max(0, finish - s["before"])
            low = max(0, frames[last][0] - s["after"])
            c.stamps(low, upper)
            out.append(
                (
                    low,
                    upper,
                    frames[first][1] >= s["before"],
                    any(f[2] != "exact" for f in frames[first : last + 1]),
                )
            )
        yield name, item["step"][4], out


def compare(left, right):
    """Permit each clock to take its least favorable endpoint, even if shared."""
    c.need(left and len(left) == len(right))
    for row in [*left, *right]:
        c.need(row is not None)
        low, high, started_late, gap = row
        c.need(not started_late and not gap)
        c.stamps(0, low, high)
    a, b = ([sum(r[j] for r in lane) for j in (0, 1)] for lane in (left, right))
    c.need(b[1] > 0)
    return {
        "count": len(left),
        "postUs": a,
        "advanceUs": b,
        "minimumHundredths": 100 * a[0] // b[1],
        "maximumHundredths": (100 * a[1] + b[0] - 1) // b[0] if b[0] else None,
    }


def audit(source):
    records = []
    for mode in ("first", "repeat"):
        doc = c.load(source, mode)
        c.inspect(doc, source)
        records.extend(window(doc))
    before, after = (0, 1) if source is c.duration else (2, 3)
    result = {}
    for key, subset in (
        ("all", records),
        ("planned", [v for v in records if v[1]]),
        ("surprise", [v for v in records if not v[1]]),
    ):
        cols = list(zip(*(v[2] for v in subset), strict=True))
        result[key] = compare(cols[before], cols[after])
    return result


if __name__ == "__main__":
    for source in (c.capture, c.directed, c.duration):
        print(source.__name__, audit(source))
