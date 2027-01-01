"""Re-time fixed public WooCommerce groups. Compare causal starts to a hindsight bound."""

import base64
import hashlib
import json
import sys
import zlib
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-pool-timing.json"
INPUTS = {
    "research/catch-pool-timing-plan.ko.md": "a4806cd562b45e79961ff5a470b8e5081e205754cd411f522dab59e262097a19",
    "results/measured/catch-signal-stage.json": "612aeae1bf461bd5c907bdf0e02fad813f64cab9557631bbfa7d56f54736c417",
    "results/measured/catch-batch-shop.json": "a1c55e10607cb6015a62045bfde8915db8ec8f8d86860c91704fa0d45ae2a666",
    "results/measured/catch-notice-shop.json": "39b497e42a824423b46a3117da1c8288a7a7a81999deb79a21d9f2fd1393387a",
}
HOLDS = (0, 25, 50, 100, 200, 400, 600)
SIZES = (1, 5, 10, 25, 50, 100)
INTERVALS = (0, 10, 50, 100, 300, 1000, 2000)
TIMERS = ("guard", "original", "quote")
MS = 1000


def need(ok):
    if not ok:
        raise ValueError("unexpected trace or timing result")


def encoded(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sources():
    docs = []
    for name, expected in INPUTS.items():
        raw = (ROOT / name).read_bytes()
        need(hashlib.sha256(raw).hexdigest() == expected)
        if name.endswith(".json"):
            docs.append(json.loads(raw))
    return docs


class Job(NamedTuple):
    ready: int
    checked: int
    until: int


def window(checked, ready, original, guard, timer):
    need(timer in TIMERS and checked <= ready)
    limit = checked + 1000
    if timer != "quote":
        limit = min(limit, original - 1)
    if timer == "guard":
        limit = min(limit, guard - 4001)
    return Job(ready * MS, checked * MS, limit * MS)


def traces(stage, batch, timer):
    groups = defaultdict(list)
    for name, value in stage["devices"].items():
        group = name.rsplit("-", 1)[0]
        data = json.loads(zlib.decompress(base64.b64decode(value, validate=True)))
        need(len(data["rounds"]) == 12)
        for i, row in enumerate(data["rounds"]):
            wave = groups[(group, i)]
            events = [x for x in row["changes"] if "quote" in x]
            need(len(events) <= 1)
            for record in events:
                q = record["quote"]
                b = record["basket"]
                need(
                    q["status"] == "local_card"
                    and b["sku"] == q["sku"] == "SKU0000"
                    and b["total"] == q["total"] == 99000
                )
                wave.append(
                    window(
                        b["end"],
                        q["issued_ms"],
                        q["start_before_ms"],
                        q["remove_by_ms"],
                        timer,
                    )
                )
    checks = []
    for row in batch["rows"]:
        jobs = []
        for shipment in row["waves"]:
            for event in shipment["reports"]:
                q = event["response"]
                if (
                    q["status"] == "verified"
                    and event["received"] <= row["slot"] + 2500
                ):
                    need(
                        q["sku"] == event["cart"]["sku"]
                        and q["until_ms"] == row["slot"] + 5501
                    )
                    jobs.append(
                        window(
                            event["cart"]["end"],
                            event["received"],
                            row["slot"] + 2501,
                            q["until_ms"],
                            timer,
                        )
                    )
        checks.append(sorted(jobs))
    need(
        len(groups) == 48
        and max(map(len, groups.values())) == 10
        and sum(map(len, groups.values())) == 439
    )
    need(len(checks) == 16 and sum(map(len, checks)) == 573)
    return {k: sorted(v) for k, v in groups.items()}, checks


def times(shop):
    result = {n: [] for n in SIZES}
    for row in shop["rows"]:
        if row["mode"] == "C":
            [call] = row["calls"]
            need(0 < call["elapsed_us"] <= call["host_us"])
            result[row["size"]].append(call["host_us"])
    need(all(len(observations) == 3 for observations in result.values()))
    return {n: sorted(v) for n, v in result.items()}


class Score(NamedTuple):
    hits: int
    calls: int
    joined_late: int = 0
    before_basket: int = 0


def independent(jobs, cost):
    candidates = [job for job in jobs if job.ready <= job.until]
    return Score(
        sum(job.ready + cost <= job.until for job in candidates), len(candidates)
    )


def causal(jobs, cost, mode, reserve=0, minimum=0):
    """One busy lane. Only the simulator sees actual cost until service completes."""
    need(
        cost > 0
        and reserve >= minimum >= 0
        and (mode in ("deadline", "join", "single") or type(mode) is int and mode >= 0)
    )
    queue = sorted(jobs)
    ptr = free = hits = calls = late = early = 0
    pending = []
    while ptr < len(queue) or pending:
        now = free if pending else max(free, queue[ptr].ready)
        while True:
            while ptr < len(queue) and queue[ptr].ready <= now:
                pending.append(queue[ptr])
                ptr += 1
            pending = [job for job in pending if job.until >= now + minimum]
            if not pending or mode in ("join", "single"):
                break
            target = min(j.until for j in pending) - reserve
            if mode != "deadline":
                target = min(target, pending[0].ready + mode * MS)
            if target <= now:
                break
            # Wake on the next arrival or the current alarm, whichever comes first.
            now = min(target, queue[ptr].ready) if ptr < len(queue) else target
        if not pending:
            free = now
            continue
        if mode == "single":
            batch = [pending.pop(0)]
        else:
            batch, pending = pending, []
        calls += 1
        free = now + cost
        hits += sum(free <= job.until for job in batch)
        if mode == "join":
            while ptr < len(queue) and queue[ptr].ready < free:
                job = queue[ptr]
                ptr += 1
                if job.ready <= job.until:
                    late += 1
                    early += int(job.checked > now)
    return Score(hits, calls, late, early)


def bound(jobs, cost):
    """Minimum unrestricted starts meeting every individually feasible interval."""
    calls = hits = 0
    previous = -1
    for job in sorted(jobs, key=lambda j: j.until):
        if job.ready + cost > job.until:
            continue
        hits += 1
        if previous < job.ready:
            previous = job.until - cost
            calls += 1
    return Score(hits, calls)


def serial_bound(jobs, cost):
    """Exact hindsight maximum for one lane; secondary objective is fewer starts.

    Push each start left to the latest release assigned to it, or until the
    previous service ends. Start candidates are releases plus k service times.
    A job covered at the new point but not the preceding one must have arrived
    after the preceding point, because each feasible set is an interval.
    """
    feasible = [j for j in jobs if j.ready + cost <= j.until]
    points = sorted(
        {j.ready + k * cost for j in feasible for k in range(len(feasible))}
    )
    dp = {-cost: (0, 0)}
    for t in points:
        arrivals = [j.ready for j in feasible if j.ready <= t <= j.until - cost]
        if arrivals:
            dp[t] = max(
                (hits + sum(a > old for a in arrivals), neg - 1)
                for old, (hits, neg) in dp.items()
                if old + cost <= t
            )
    hits, neg = max(dp.values())
    return Score(hits, -neg)


def policies(jobs, cost, reserve, small, minimum):
    scores = {"parallel": independent(jobs, cost), "unlimited": bound(jobs, cost)}
    if small:
        scores["serial_best"] = serial_bound(jobs, cost)
    for mode in ("single", "join", "deadline", *HOLDS):
        scores[str(mode)] = causal(jobs, cost, mode, reserve)
    # Post hoc. Different estimated floors and cushions are calibrated on
    # three prior measurements only. They cannot guarantee service time.
    for margin in (0, 100, 300):
        scores["floor+" + str(margin)] = causal(
            jobs, cost, "deadline", reserve + margin * MS, minimum
        )
    scores["early"] = causal(jobs, cost, "deadline", reserve + 100 * MS)
    scores["solo_floor"] = independent(
        [j for j in jobs if j.ready + minimum <= j.until], cost
    )
    for result in scores.values():
        need(0 <= result.hits <= scores["parallel"].hits <= len(jobs))
        need(0 <= result.before_basket <= result.joined_late <= len(jobs) - result.hits)
    if small:
        for key, v in scores.items():
            if key not in ("unlimited", "parallel", "solo_floor"):
                optimum = scores["serial_best"]
                need((v.hits, -v.calls) <= (optimum.hits, -optimum.calls))
    return scores


def aggregate(waves, cost, estimates, small=False):
    rows = [
        policies(wave, cost, max(estimates), small, min(estimates)) for wave in waves
    ]
    return {
        key: [sum(part) for part in zip(*(row[key] for row in rows), strict=True)]
        for key in rows[0]
    }


def run():
    stage, batch, shop = sources()
    durations = times(shop)
    output = {
        "inputs": INPUTS,
        "service_us": durations,
        "columns": ["on_time", "calls", "after_dispatch", "before_basket"],
        "waves": {},
    }
    for timer in TIMERS:
        groups, checks = traces(stage, batch, timer)
        burst = list(groups.values())
        large = durations[100]
        output["waves"][timer] = {
            "stage": {
                n: [aggregate(burst, c, observed, True) for c in observed]
                for n, observed in durations.items()
            },
            "carts": [aggregate(checks, c, large) for c in large],
            "by_method": {
                m: aggregate(
                    [v for k, v in groups.items() if k[0] == m],
                    large[1],
                    large,
                    True,
                )
                for m in sorted({k[0] for k in groups})
            },
            "delay": {
                ms: aggregate(burst, large[1] + ms * MS, large, True)
                for ms in (100, 300, 700)
            },
            "expired": [
                sum(j.until < j.ready for wave in waves for j in wave)
                for waves in (burst, checks)
            ],
        }
    output["spacing"] = {
        ms: aggregate(
            [[Job(i * ms * MS, i * ms * MS, (i * ms + 1000) * MS) for i in range(100)]],
            durations[100][1],
            durations[100],
        )
        for ms in INTERVALS
    }
    return output


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"]))
    replay = run()
    raw = encoded(replay)
    if sys.argv[1:]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(replay["waves"]["guard"]["stage"][100][1])
