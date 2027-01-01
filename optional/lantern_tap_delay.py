"""Delay and coalescing replay over fixed local shop clocks and seller days."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter
from pathlib import Path
from statistics import median
from unittest.mock import patch

from . import lantern_peak_wake as wake

OUT = wake.OUT.with_name("lantern-tap-delay.json")
PLAN = wake.PLAN.with_name("lantern-tap-delay-plan.ko.md")
PLAN_PIN = "9183e5c4a031532dcf554a7b3bcd4d2c93ecfcffec47aaf47e880816579324b1"
PIN = "7d33001d74ad02a7596a058806317fb17a5c1695df741480af0202fda2affd33"
CLOCKS = {
    "final": "ab5715d0f91af3ef38713958a326b512f91a96d613289017770bede7cb8943c7",
    "drop": "9c1ae0f9b820d0c7ab47d334eebd20bdc97e08ea9096b63e2e417ff23c0f69a0",
}
MS = (0, 250, 1000, 3000, 5000, 10000, 30000)
DAYS = (0, 1, 3, 7)
PHASES = (0, 1, 2, 3, 4)
canonical = wake.panel.prior.canonical


def require(condition):
    if not condition:
        raise ValueError("Inconsistent batch delay evidence")


class Series:
    """Seller retains up to eight end-dated rising maxima, no agent-specific budget."""

    def __init__(self, values, cap, change=None, publish=None):
        self.v = tuple(values)
        self.cap = cap
        require(
            len(self.v) > 1
            and all(type(p) is int and p > 0 for p in values)
            and 0 <= cap < self.v[0]
        )
        self.change = tuple(range(len(values))) if change is None else tuple(change)
        self.pub = self.change if publish is None else tuple(publish)
        require(len(self.change) == len(self.pub) == len(values))
        self.drops = []
        self.entries = set()
        self.ids = [None]
        self.history = [()]
        stack = []
        rising = False
        for i in range(1, len(values)):
            require(
                self.change[i - 1] <= self.pub[i - 1] < self.change[i] <= self.pub[i]
            )
            prev, now = values[i - 1 : i + 1]
            if prev > now:
                self.drops.append(i)
                if rising:
                    stack.append((i - 1, prev))
                    stack = stack[-8:]
            elif now > prev:
                while stack and stack[-1][1] <= now:
                    stack.pop()
            if prev != now:
                rising = now > prev
            self.history.append(tuple(stack))
            if now > cap:
                self.ids.append(None)
            elif self.ids[-1] is None:
                self.entries.add(i)
                self.ids.append(i)
            else:
                self.ids.append(self.ids[-1])

    def batches(self, delay, period, omitted):
        """A scheduled repair may flush earlier. A write in progress settles first."""
        require(delay >= 0 and period >= 0)
        feed = [d for d in self.drops if d not in omitted]
        pos = 0
        stop = self.pub[-1]
        tick = self.pub[0] + period if period else stop + 1
        while True:
            alarm = self.pub[feed[pos]] + delay if pos < len(feed) else stop + 1
            due = min(alarm, tick)
            if due > stop:
                return
            rev = bisect_right(self.change, due) - 1
            at = max(self.pub[rev], due)
            start = pos
            while pos < len(feed) and self.pub[feed[pos]] <= at:
                pos += 1
            yield rev, at, feed[start:pos], tick <= due, at > due
            if period and tick <= at:
                tick += ((at - tick) // period + 1) * period

    def evaluate(self, delay, period=0, phase=0):
        require(phase in PHASES)
        omitted = set(self.drops[phase - 1 :: 4]) if phase else set()
        missed = self.entries & omitted
        out = Counter({key: 0 for key in FIELDS})
        out.update(
            starts=len(self.entries),
            drops=len(self.drops),
            lost=len(omitted),
            lost_starts=len(missed),
        )
        previous = 0
        observed = set()
        for r, at, batch, timer, inflight in self.batches(delay, period, omitted):
            out["checks"] += 1
            out["timer"] += int(timer)
            out["during_write"] += int(inflight)
            out["queued"] += len(batch)
            out["nonempty"] += int(bool(batch))
            out["full_rows"] += r
            out["delta_rows"] += max(0, r - previous - 1)
            out["peak_rows"] += len(self.history[r])
            active = self.ids[r]
            # Counterfactual only. These expired records never yield valid hits.
            out["stale_records"] += sum(
                d in self.entries and d != active for d in batch
            )
            if active is not None:
                out["every"] += 1
                if active in observed:
                    out["duplicates"] += 1
                else:
                    require(active > previous)
                    observed.add(active)
                    out["start_revision"] += int(active == r)
                    out["wait"] += at - self.pub[active]
                    if active in missed:
                        out["lost_recovered"] += 1
                        out["lost_by_timer"] += int(timer)
                        out["lost_wait"] += at - self.pub[active]
                # Only evidence after the previous check can reopen an inside watch.
                direct = self.v[previous] > self.cap
                full = any(self.v[i] > self.cap for i in range(previous, r))
                require(full == (active > previous))
                peak = any(i > previous and p > self.cap for i, p in self.history[r])
                choices = {
                    "current": direct,
                    "adjacent": direct or (r > previous and self.v[r - 1] > self.cap),
                    "last_pair": direct
                    or (bool(batch) and self.v[batch[-1] - 1] > self.cap),
                    "all_pairs": direct or any(self.v[d - 1] > self.cap for d in batch),
                    "peaks": direct or peak,
                    "full": full,
                }
                for key, fire in choices.items():
                    require(not fire or full)
                    out[key] += int(fire)
            previous = r
        unobserved = self.entries - observed
        out["tail_open"] = int(self.ids[-1] in unobserved)
        out["expired"] = len(unobserved) - out["tail_open"]
        out["pending"] = len(self.drops) - len(omitted) - out["queued"]
        return out


FIELDS = [
    "starts",
    "drops",
    "lost",
    "lost_starts",
    "checks",
    "timer",
    "during_write",
    "queued",
    "nonempty",
    "full_rows",
    "delta_rows",
    "peak_rows",
    "stale_records",
    "every",
    "duplicates",
    "start_revision",
    "wait",
    "lost_recovered",
    "lost_by_timer",
    "lost_wait",
    "current",
    "adjacent",
    "last_pair",
    "all_pairs",
    "peaks",
    "full",
    "tail_open",
    "expired",
    "pending",
]


def audit(c):
    require(
        set(c) == set(FIELDS) and all(type(n) is int and n >= 0 for n in c.values())
    )
    require(c["starts"] == c["expired"] + c["tail_open"] + c["full"])
    require(c["every"] == c["full"] + c["duplicates"] <= c["checks"])
    require(c["drops"] == c["lost"] + c["pending"] + c["queued"])
    require(c["current"] <= c["last_pair"] <= c["all_pairs"] <= c["full"])
    require(
        c["current"] <= c["adjacent"] <= c["full"]
        and c["current"] <= c["peaks"] <= c["full"]
    )
    require(c["lost_by_timer"] <= c["lost_recovered"] <= c["lost_starts"] <= c["lost"])
    require(c["start_revision"] <= c["full"] and c["stale_records"] <= c["expired"])
    require(
        c["nonempty"] <= min(c["checks"], c["queued"])
        and c["peak_rows"] <= 8 * c["checks"]
    )


def replay_grid(prices, delays, periods, grid):
    for period in periods:
        for delay in delays:
            for phase in PHASES:
                key = f"{delay}/{period}/{phase}"
                if key not in grid:
                    grid[key] = Counter()
                grid[key].update(prices.evaluate(delay, period, phase))


def clocks():
    output = {}
    refs = None
    for key, digest in CLOCKS.items():
        path = OUT.parent / "measured" / f"lantern-peak-{key}.json"
        raw = path.read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digest)
        visits = json.loads(raw)["case"]["reads"]
        quotes, starts, ends = [], [], []
        for item in visits:
            for row in item["steps"]:
                before, config, changed = row["change"]
                call, stamp, done = row["publish"]
                require(
                    before <= changed <= call <= done
                    and stamp["revision"] == len(quotes) + 1
                )
                after = row["truth"][1]["after"]
                require(
                    after["id"] == 10
                    and after["sku"] == "LOC01"
                    and after["quantity"] == 1
                )
                pair = (config["unit"], config["rule"]["fee"])
                require(
                    pair == (int(after["unit"]), int(after["totals"]["total_shipping"]))
                )
                require(sum(pair) == int(after["totals"]["total_price"]))
                quotes.append(pair)
                starts.append(before)
                ends.append(done)
        require(len(quotes) == 82 and (refs is None or quotes == refs))
        refs = quotes
        series = Series([sum(x) for x in quotes], 100000, starts, ends)
        require(len(series.entries) == 19 and len(series.drops) == 45)
        gaps = [b - a for a, b in zip(ends, starts[1:])]
        grid = {}
        replay_grid(series, MS, (0, 5000, 10000, 30000), grid)
        for item in grid.values():
            audit(item)
        output[key] = {
            "sha256": digest,
            "recorded_visits": len(visits),
            "gap_ms": [min(gaps), median(gaps), max(gaps)],
            "grid": grid,
        }
    return output


def replay(path):
    # Reuse the pinned 21-day selection and verify every upstream aggregate.
    baseline = wake.verify()
    original = wake.Sample.add
    grids = {}

    def collect(sample, code, seller, rows):
        original(sample, code, seller, rows)
        totals = [a + b for a, b, *_ in rows]
        series = Series(totals, totals[0] * 95 // 100)
        replay_grid(series, DAYS, (0, 7), grids.setdefault(sample, {}))

    with patch.object(wake.Sample, "add", collect):
        data = wake.replay(path)
    require(canonical(wake.package(data)) == canonical(baseline))
    require(len(grids) == 2)
    results = {}
    for sample, grid in grids.items():
        (run,) = [run for run, item in data.items() if item["motion"] == sample.motion]
        results[run] = grid
    return results


def package(grids):
    baseline = wake.verify()
    require(
        wake.panel.patrol.digest(PLAN) == PLAN_PIN
        and set(grids) == set(baseline["samples"])
    )
    for run, grid in grids.items():
        motion = baseline["samples"][run]["motion"]
        require(
            set(grid) == {f"{d}/{t}/{p}" for d in DAYS for t in (0, 7) for p in PHASES}
        )
        for key, c in grid.items():
            audit(c)
            delay, period, phase = map(int, key.split("/"))
            require(c["drops"] == motion["drops"] and c["starts"] == motion["entries"])
            if period:
                require(c["tail_open"] == c["pending"] == 0)
            if delay == 0 and phase == 0:
                require(
                    c["all_pairs"] == c["full"] == c["starts"] == c["start_revision"]
                )
                if not period:
                    require(c["checks"] == motion["drops"])
            if delay == 0 and period and phase:
                require(
                    c["checks"]
                    == baseline["samples"][run]["phases"][str(phase)]["combined_checks"]
                )
    return {
        "source": wake.PIN,
        "plan_sha256": PLAN_PIN,
        "credit": {
            **baseline["credit"],
            "changes": "Aggregated waiting times and evidence counts on a daily panel, without item or seller records.",
        },
        "clocks": clocks(),
        "daily": grids,
    }


def verify(path=None):
    require(wake.panel.patrol.digest(OUT) == PIN)
    data = replay(path) if path else json.loads(OUT.read_bytes())["daily"]
    result = package(data)
    require(canonical(result) == OUT.read_bytes())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=wake.panel.patrol.CACHE)
    report = verify(parser.parse_args().replay)
    for key, case in report["clocks"].items():
        print(key, "three seconds", case["grid"]["3000/0/0"])
    for run, grid in report["daily"].items():
        print(run, "three days", grid["3/0/0"])


if __name__ == "__main__":
    main()
