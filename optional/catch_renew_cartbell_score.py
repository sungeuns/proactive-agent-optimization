"""Bound visible time by complete, correctly decoded observations on one screen."""

from itertools import groupby

NAMES = {
    "reserve": "예고 없는 선점",
    "late": "예고 없는 선점",
    "early": "예고 없는 선점",
    "price": "가격 인상",
    "slowPrice": "가격 인상",
    "freight": "배송비 인상",
    "fastFreight": "배송비 인상",
    "fee": "포장비 추가",
    "slowFee": "포장비 추가",
    "held": "예고 없는 선점",
    "slowHold": "예고 없는 선점",
    "lostStart": "인하 신호 유실",
    "lostEnd": "인상 신호 유실",
    "rename": "상품명 변경 오경보",
    "brief": "짧은 할인",
    "slowBrief": "짧은 할인",
}
CAUSES = {
    "queenHigh": "가격 인상",
    "feeOn": "포장비 1원 추가",
    "freightOn": "배송비 1원 인상",
    "silentHold": "전량 선점",
}


def spans(samples, start, end):
    last = left = seen = None
    segments = []
    for a, b, label in samples:
        if label != "exact" or a < start or b >= end:
            last = left = None
            continue
        if last is None or b - last > 100000:
            left = b
            segments.append(0)
        if seen is None:
            seen = b - start
        last = a
        segments[-1] = max(0, a - left)
    return seen, segments


def score(samples, start, stop, after, until):
    region = [x for x in samples if start <= x[0] and x[1] < until]
    first, _ = spans(region, start, until)
    _, eligible = spans(region, start, stop)
    _, stale = spans(region, after, until)
    last = max(
        (a for a, b, label in region if a >= after and label == "exact"), default=None
    )
    return {
        "first": None if first is None else first // 1000,
        "valid": max(eligible, default=0) // 1000,
        "stale": sum(stale) // 1000,
        "late": None if last is None else (last - after) // 1000,
    }


def cases(doc, run):
    items = []
    for name, group in groupby(doc["rows"], key=lambda row: row["step"][0]):
        block = list(group)
        first = next(x for x in block if x["step"][1] == "queenLow")
        end = next(
            x
            for x in block
            if x["ask"] > first["ask"] and x["basket"]["cart"] != 100000
        )
        items.append((name, first, end))
    lab = doc["trial"]["stream"]
    screens = list(zip(*lab["capture"]["frames"], strict=True))
    out = []
    for j, (name, first, end) in enumerate(items):
        start = first["store"]["after"]
        stop = end["store"]["before"]
        after = end["store"]["after"]
        until = items[j + 1][1]["store"]["after"] if j + 1 < len(items) else lab["end"]
        lag = first["step"][3]
        out.append(
            {
                "run": run,
                "id": j + 1,
                "name": NAMES[name] + " · " + str(lag) + "ms",
                "duration": (stop - start) // 1000,
                "cause": CAUSES[end["step"][1]],
                "lanes": [score(s, start, stop, after, until) for s in screens],
            }
        )
    return out


def totals(rows):
    results = []
    for lane in zip(*(r["lanes"] for r in rows), strict=True):
        results.append(
            {
                "seen": sum(r["first"] is not None for r in lane),
                "timely": sum(r["valid"] >= 500 for r in lane),
                "late": sum(r["late"] is not None for r in lane),
                "ms": sum(r["stale"] for r in lane),
                "valid": sum(r["valid"] for r in lane),
            }
        )
    return results
