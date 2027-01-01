"""Replay the portable CSV and watcher with every observed pair in the study."""

import json
import sys
from collections import Counter
from datetime import date, timedelta

from tools import offerwatch_renew_dailywatch as tool

from . import catch_renew_dailywatch as study
from .catch_renew_dailywatch_prices import SITE, SOURCE, encode, load, need

OUT = study.OUT.with_name("catch-renew-dailywatch-replay.json")


def csv(year, days, store="Demo", names=("A", "B")):
    start = date(year, 10, 1)
    lines = [tool.HEADER]
    for i, cell in enumerate(days):
        if cell:
            d = start + timedelta(days=i)
            for name, price in zip(names, cell[:2], strict=True):
                lines.append(f"{d},{store},{name},{price}")
    return ("\n".join(lines) + "\n").encode()


def audit(year, days, cap, stats):
    if not any(days):
        stats["noDays"] += 1
        return
    data = tool.parse(csv(year, days))
    for p in study.PERIODS:
        outcome = tool.compare(data, cap, 0, p)
        stats.update({f"{k}{p}": v for k, v in outcome.items()})
    monitor = tool.Monitor(
        {
            "shop": "Demo",
            "skus": ["A", "B"],
            "watches": [{"id": "test", "cap": cap, "fee": 0, "repeat": True}],
        }
    )
    rows = iter(tool.feed(data))
    previous = None
    offset = 0
    pending = False
    for cell in days:
        if not cell:
            previous = None
            stats["tailGap"] += pending
            pending = False
            continue
        a, b = cell[:2]
        total = 2 * a + b
        point = next(rows)
        res = monitor.step(point)
        candidates = []
        if previous:
            offset += 1
            x, y = previous
            before = 2 * x + y
            if before > cap >= total:
                candidates = [{"id": "test", "total": total}]
                pending = True
            if offset % 7 == 0 or total > cap:
                pending = False
            if x != a and y != b:
                stats["bothChanged"] += 1
                for order, mixed in (("Afirst", 2 * a + y), ("Bfirst", 2 * x + b)):
                    stats[order + "FalseLow"] += min(before, total) > cap >= mixed
                    stats[order + "FalseReturn"] += mixed > cap >= max(before, total)
        else:
            offset = 0
        need(
            res
            == {
                "state": "checked" if previous else "baseline",
                "candidates": candidates,
            }
        )
        stats["candidates"] += len(candidates)
        stats[res["state"]] += 1
        previous = (a, b)
    need(next(rows, None) is None)
    stats["tailEnd"] += pending


def run():
    ref = json.loads(study.OUT.read_bytes())
    total = Counter()
    years = {}
    for block in load()["cohorts"]:
        y = block["meta"]["year"]
        stats = Counter()
        for _, reference, _, days in block["pairs"]:
            audit(y, days, reference * 95 // 100, stats)
        answers = ref["year"][str(y)]["cases"]
        for p in study.PERIODS:
            expected = answers[f"every{p}"]
            for key in (
                "days",
                "runs",
                "affordable",
                "checks",
                "opportunities",
                "history",
                "plain",
                "extra",
            ):
                k = {"plain": "html", "extra": "recovered"}.get(key, key)
                need(stats[f"{k}{p}"] == expected[key])
            need(stats[f"missed{p}"] == expected["closed"] + expected["tail"])
            need(stats[f"rows{p}"] == 2 * expected["days"])
        need(stats["candidates"] == stats["opportunities1"])
        need(
            stats["checked"] == stats["checks1"] and stats["baseline"] == stats["runs1"]
        )
        need(stats["tailGap"] + stats["tailEnd"] == answers["every7"]["tail"])
        years[str(y)] = dict(stats)
        total.update(stats)
    return {"source": SOURCE, "url": SITE, "year": years, "all": dict(total)}


if __name__ == "__main__":
    result = run()
    raw = encode(result)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print({k: v for k, v in result["all"].items() if not k[-1].isdigit()})
