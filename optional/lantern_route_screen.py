"""Verify the four paired desktop replays against all independently sampled totals."""

import json
from collections import Counter

from . import lantern_route_screen_run as run
from .lantern_route_trial import (
    ROOT,
    SAMPLES,
    base,
    canonical,
    exact,
    frames,
    load,
    metrics,
    need,
)

FILE = ROOT / "results/measured/lantern-route-screen.json"
PIN = "d23446aaf751f4782320ff66ccc13f72f9f3b3f0d1a776e4bf42bd0e813df447"


def read():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    record = json.loads(raw)
    need(canonical(record) == raw)
    return record


def blank(samples, start, close):
    last = start
    for a, label, b in samples:
        need(label == "blank" and last <= a <= b and b - last <= 100)
        last = b
    need(last >= close)


def verify(data):
    price = load()
    metrics(price)
    exact(data["sources"], run.sources())
    exact(len(data["templates"]), 4)
    for palette in data["templates"]:
        exact(sorted(palette.values()), sorted([*run.PANELS, "blank"]))
    rows = iter(data["rounds"])
    score = {name: Counter(correct=0, missed=0, wrong=0) for name in run.ARMS}
    first_times = []
    visible = []
    gaps = []
    windows = []
    end = 0
    for group, code in enumerate(run.FOCUS):
        old = None
        last = None
        i = 0
        for r in price["rows"]:
            message = r["public"][1][0]
            raw = r["truth"][SAMPLES.index(code)][1]
            total = int(raw["cart"]["totals"]["total_price"])
            falling = old is not None and total < old
            opportunity = falling and total <= run.CAP < old
            if old is not None and not message["receipts"]:
                need(not falling)
                old = total
                continue
            item = next(rows)
            exact([item["code"], item["seq"]], [code, message["seq"]])
            start, close = item["start"], item["close"]
            need(start >= end)
            exact(close - start, message["expires"] - r["public"][2])
            if i:
                windows.append(close - start)
            end = close if i else start
            exact(sorted(item["arms"]), sorted(run.ARMS))
            for j, name in enumerate(run.ARMS):
                arm = item["arms"][name]
                exact(arm["desktop"], (j - i - group) % 4)
                stamp = arm["sent"]
                need(start <= stamp < close)
                samples = arm["frames"]
                if not i:
                    exact([samples, arm["amount"]], [[], None])
                    continue
                need(samples[-1][0] >= close + 100 and samples[0][2] - start <= 100)
                want = (
                    opportunity
                    if name.endswith("pair")
                    else falling
                    and total <= run.CAP
                    and (last > run.CAP or total == run.CAP)
                )
                exact(arm["amount"], total if want else None)
                if not want:
                    blank(samples, start, close)
                else:
                    key = f"{code}-{total}exact"
                    need(
                        all(
                            label in (key, "blank", "unknown")
                            for a, label, b in samples
                        )
                    )
                    trace = frames(
                        [
                            stamp,
                            [
                                [a, "exact" if label == key else label, b]
                                for a, label, b in samples
                            ],
                        ],
                        start,
                        close,
                    )
                    need(trace["ok"] == 1 and trace["gap"] <= 100)
                    first_times.append(trace["first"] - start)
                    visible.append(trace["visible"])
                    gaps.append(trace["gap"])
                score[name].update(
                    correct=int(want and opportunity),
                    wrong=int(want and not opportunity),
                    missed=int(not want and opportunity),
                )
            if not i or falling:
                last = total
            old = total
            i += 1
        exact(i, 15)
    need(next(rows, None) is None)
    return {
        "screens": score,
        "first_ms": [min(first_times), max(first_times)],
        "visible_ms": [min(visible), max(visible)],
        "max_gap": max(gaps),
        "windows_ms": [min(windows), max(windows)],
    }


if __name__ == "__main__":
    print(json.dumps(verify(read()), indent=2))
