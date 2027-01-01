"""Apply a merchant's explicit two-unit field to the stricter offer sample."""

import json
from collections import Counter
from datetime import date, timedelta

from tools import offerwatch_renew_dailywatch_bundle as tool

from . import catch_renew_dailywatch_deals as deals
from .catch_renew_dailywatch_prices import load, need


def csv(year, days, offset=0, shop="Demo", skus=("A", "B")):
    start = date(year, 10, 1) + timedelta(days=offset)
    lines = [tool.HEADER]
    for i, cell in enumerate(days):
        if cell is None:
            continue
        a, b, t, u = cell
        if t is None or u != 0 or (t and t <= a):
            continue
        d = start + timedelta(days=i)
        lines.extend(
            [f"{d},{shop},{skus[0]},{a},{t or 2 * a}", f"{d},{shop},{skus[1]},{b},"]
        )
    return ("\n".join(lines) + "\n").encode()


def replay():
    ref = json.loads(deals.OUT.read_bytes())["scenarios"]
    stats = Counter()
    for group in load()["cohorts"]:
        y = group["meta"]["year"]
        sums = Counter()
        for _, base, _, days in group["pairs"]:
            raw = csv(y, days)
            if raw.count(b"\n") == 1:
                sums["empty"] += 1
                continue
            parsed = tool.parse(raw)
            cap = base * 95 // 100
            out = tool.compare(parsed, cap, 0, 7)
            sums.update(out)
            agent = tool.Monitor(
                {
                    "shop": "Demo",
                    "skus": ["A", "B"],
                    "watches": [{"id": "test", "cap": cap, "fee": 0, "repeat": True}],
                }
            )
            prev = None
            start = date(y, 10, 1)
            queue = iter(tool.feed(parsed))
            for i, cell in enumerate(days):
                if (
                    not cell
                    or cell[3] != 0
                    or cell[2] is None
                    or 0 < cell[2] <= cell[0]
                ):
                    prev = None
                    continue
                row = next(queue)
                a, b, t, _ = cell
                total = (t or 2 * a) + b
                need(
                    row["price_minor"] == [a, b]
                    and row["two_minor"] + b == total
                    and row["day"] == (start + timedelta(days=i)).isoformat()
                )
                msg = agent.step(row)
                need(msg["state"] == ("baseline" if not prev else "checked"))
                due = prev and prev[0] > cap >= total
                need(
                    msg["candidates"]
                    == ([{"id": "test", "total": total}] if due else [])
                )
                if due:
                    sums["daily"] += 1
                    sums["sameBoth"] += prev[1:] == (a, b)
                prev = (total, a, b)
            need(next(queue, None) is None)
        for field, key in (
            ("history", "7history"),
            ("html", "7endpoints"),
            ("daily", "1endpoints"),
        ):
            truth = ref["strict" + key]["year"][str(y)]
            need(sums[field] == truth["exact"])
            need(
                all(sums[k] == truth[k] for k in ("days", "opportunities", "sameBoth"))
            )
        stats.update(sums)
    print(dict(stats))
    return stats


if __name__ == "__main__":
    replay()
