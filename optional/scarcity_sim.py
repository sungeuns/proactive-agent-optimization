"""Offline coupled, discrete-event opportunities. All data are invented. Time in tenths."""

import argparse
import json
import math
import random
from collections import Counter
from dataclasses import asdict, dataclass, replace
from heapq import heappop, heappush
from pathlib import Path

SEED, REPEATS, BLOCK = 7357201, 1200, 12
OUTPUT = Path(__file__).resolve().parents[1] / "results/scarcity-sim.json"
QUOTE, SHOW, FETCH, RETRY = 7, 3, 5, 20
MODES = ("all", "top", "top2", "timer", "pass", "pass2")


@dataclass(frozen=True)
class Case:
    n: int = 48
    k: int = 3
    end: int = 600
    slot: int = 80
    act: int = 30
    decline: int = 25
    outside: int = 300  # mean time between attempts, zero disables them
    lag: int = 10
    loss: int = 10


BASE = Case()
CASES = {
    "base": BASE,
    "clean": replace(BASE, lag=0, loss=0),
    "late": replace(BASE, lag=80, loss=65),
    "blackout": replace(BASE, loss=100),
    "no_pass": replace(BASE, decline=0),
    "many_pass": replace(BASE, act=5, decline=75),
    "all_act": replace(BASE, act=100, decline=0, outside=0),
    "silent": replace(BASE, act=0, decline=0, outside=0),
    "ample": replace(BASE, k=48, outside=0),
    "crowded": replace(BASE, outside=30),
    "short": replace(BASE, end=100),
    "close": replace(BASE, end=30),
    "fast_slot": replace(BASE, slot=20),
    "slow_slot": replace(BASE, slot=160),
    "one": replace(BASE, k=1, n=240),
    "one_eager": replace(BASE, k=1, n=240, act=100, decline=0, outside=0),
}


@dataclass(frozen=True)
class World:
    people: tuple  # signed delay, positive for an attempt, negative for pass
    ties: tuple
    outside: tuple
    replies: bytes  # seller response availability by arrival time


def sample(case, index):
    """Random streams independent of the policy and shared across sensitivities."""
    n = case.n
    by_source = SEED + 10 * index
    rng = random.Random(by_source)
    people = []
    for _ in range(n):
        u, act, drop = rng.randrange(100), rng.randint(10, 140), rng.randint(10, 50)
        people.append(
            act if u < case.act else -drop if u < case.act + case.decline else 0
        )
    ties = random.Random(by_source + 1).sample(range(n), n)
    arrivals = []
    if case.outside:
        rng = random.Random(by_source + 2)
        t = rng.expovariate(1 / case.outside)
        while math.ceil(t) < case.end:
            arrivals.append(math.ceil(t))
            t += rng.expovariate(1 / case.outside)
    noise = random.Random(by_source + 3).randbytes(case.end * 2)
    replies = bytes(
        int((hi * 256 + lo) * 100 >= 65536 * case.loss)
        for hi, lo in zip(noise[0::2], noise[1::2], strict=True)
    )
    return World(tuple(people), tuple(ties), tuple(arrivals), replies)


# Ties resolve before the read/quote/display at that clock tick.
OUTSIDE, ACT, RELEASE, REFRESH, CHECK, DISPLAY, RETRY_OPEN = range(7)
MEASURES = (
    "won",
    "lead",
    "attempt",
    "late",
    "lost",
    "shown",
    "empty",
    "when",
    "front",
    "back",
    "quotes",
    "rejected",
    "refresh",
    "missing",
    "stale",
    "public",
    "http",
    "unwon",
    "idle_quotes",
    "other",
    "left",
    "past_slot_won",
    "past_slot_lost",
)


def replay(case, w, mode, *, first=None):
    if mode not in MODES:
        raise ValueError(mode)
    k, end, n = case.k, case.end, case.n
    rolling = mode in ("timer", "pass", "pass2")
    width = 2 if mode in ("top2", "pass2") else 1
    limit = n if mode == "all" else k * width
    if first is not None:
        if mode != "top" or not 0 <= first <= n:
            raise ValueError("initial batch")
        limit = first
    busy, charged, q = set(), [], []
    index, pending = 0, False
    m = Counter(dict.fromkeys(MEASURES, 0))
    seen, winners = set(), set()

    def schedule(at, kind, i=-1):
        if at < end:
            heappush(q, (at, kind, w.ties[i] if i >= 0 else -1, i))

    def issue(now):
        nonlocal index
        while index < n and len(busy) < limit and now + QUOTE + SHOW < end:
            busy.add(index)
            schedule(now + QUOTE, CHECK, index)
            index += 1

    def poll(at):
        nonlocal pending
        if (
            not pending
            and rolling
            and len(busy) < limit
            and index < n
            and at + FETCH + QUOTE + SHOW < end
        ):
            pending = True
            m["refresh"] += 1
            schedule(at + FETCH, REFRESH)

    for t in w.outside:
        schedule(t, OUTSIDE)
    issue(0)
    while q:
        t, event, _, i = heappop(q)
        stock = k - len(charged)
        if event in (OUTSIDE, ACT):
            if stock:
                charged.append(t)
                if event == ACT:
                    winners.add(i)
                    m["past_slot_won"] += int(w.people[i] > case.slot)
                    m["lead"] += end - t
                else:
                    m["other"] += 1
            elif event == ACT:
                m["lost"] += 1
                m["past_slot_lost"] += int(w.people[i] > case.slot)
        elif event == RELEASE:
            busy.remove(i)
            poll(t)
        elif event == RETRY_OPEN:
            # An in-flight quote could have reported zero during this backoff.
            pending = False
            poll(t)
        elif event == REFRESH:
            pending = False
            if not limit:
                continue
            if not w.replies[t]:
                m["missing"] += 1
                pending = True
                schedule(t + RETRY, RETRY_OPEN)
                continue
            available = k - sum(ts <= t - case.lag for ts in charged)
            m["stale"] += int(available != stock)
            limit = available * width
            issue(t)
        elif event == CHECK:
            if not stock:
                m["rejected"] += 1
                busy.remove(i)
                # This toy store explicitly confirms zero. Never retry zero.
                limit = 0
            else:
                schedule(t + SHOW, DISPLAY, i)
        else:
            seen.add(i)
            m["empty"] += int(not stock)
            m["when"] += t
            m["front"] += int(i < n // 4)
            m["back"] += int(i >= n - n // 4)
            delay = w.people[i]
            hold = case.slot
            if delay > 0:
                m["attempt"] += 1
                m["late"] += int(t + delay >= end)
                schedule(t + delay, ACT, i)
            elif delay < 0 and mode in ("pass", "pass2"):
                hold = min(hold, -delay)
            if rolling:
                schedule(t + hold, RELEASE, i)

    m.update(
        shown=len(seen),
        won=len(winners),
        quotes=index,
        left=k - len(charged),
        public=1 + m["refresh"],
        http=1 + m["refresh"] + index * 4,
        unwon=len(seen) - len(winners),
        idle_quotes=index - len(winners),
    )
    return m, seen, winners


def budget(checks, n, j, size):
    """Spread an integer budget over a held-out block without observing outcomes."""
    if not (0 <= j < size):
        raise ValueError("invalid split")
    checks = max(0, min(checks, n * size))
    return (j + 1) * checks // size - j * checks // size


def matched(case, w, block, i, size, observed):
    """Post-hoc static comparator. Estimate daily cost in the first half only."""
    if i < size:
        block["training"].update(observed)
        return
    block["pass"].update(observed)
    initial = block["training"]
    for key, checks in (
        ("by_show", initial["shown"]),
        ("by_http", (initial["http"] - size) // 4),
    ):
        first = budget(checks, case.n, i - size, size)
        other, _, _ = replay(case, w, "top", first=first)
        block[key].update(other)


def batch(case, repeats=REPEATS):
    if not repeats or repeats % BLOCK:
        raise ValueError("incomplete repeat block")
    totals = {key: Counter() for key in MODES}
    held = {k: Counter() for k in ("training", "pass", "by_show", "by_http")}
    pairs = {
        a: Counter(ahead=0, behind=0, equal=0, delta_squared=0)
        for a in MODES
        if a != "pass"
    }
    for index in range(repeats):
        if index % BLOCK == 0:
            groups = {key: [set() for _ in range(4)] for key in MODES}
        w = sample(case, index)
        # Identity relabeling is valid only because this population is exchangeable.
        shuffled = random.Random(SEED + index * 10 + 4).sample(range(case.n), case.n)
        scores = {}
        for key in MODES:
            m, seen, won = replay(case, w, key)
            totals[key].update(m)
            scores[key] = m["won"]
            if key == "pass":
                matched(case, w, held, index, repeats // 2, m)
            for offset, people in enumerate((seen, won)):
                groups[key][offset].update(people)
                groups[key][offset + 2].update(shuffled[i] for i in people)
            if index % BLOCK == BLOCK - 1:
                totals[key].update(
                    dict(
                        zip(
                            ("fixed_seen", "fixed_won", "draw_seen", "draw_won"),
                            map(len, groups[key]),
                            strict=True,
                        )
                    )
                )
        for name, count in pairs.items():
            diff = scores["pass"] - scores[name]
            count["ahead" if diff > 0 else "behind" if diff < 0 else "equal"] += 1
            count["delta_squared"] += diff * diff
    return {"case": asdict(case), "arms": totals, "pass_minus": pairs, "held": held}


def measure():
    return {
        "seed": SEED,
        "repeats": REPEATS,
        "block": BLOCK,
        "cases": {name: batch(case) for name, case in CASES.items()},
    }


def verify(report):
    if (report["seed"], report["repeats"], report["block"]) != (SEED, REPEATS, BLOCK):
        raise ValueError("settings")
    if set(report["cases"]) != set(CASES):
        raise ValueError("cases")
    for name, s in CASES.items():
        data = report["cases"][name]
        arms = data["arms"]
        if data["case"] != asdict(s) or set(arms) != set(MODES):
            raise ValueError(name)
        held = data["held"]
        if set(held) != {"training", "pass", "by_show", "by_http"}:
            raise ValueError("matched cohorts")
        if any(
            held["training"][x] + held["pass"][x] != arms["pass"][x] for x in MEASURES
        ):
            raise ValueError("held-out split")
        size = REPEATS // 2
        if (
            held["by_http"]["quotes"]
            != min(size * s.n, (held["training"]["http"] - size) // 4)
            or held["by_show"]["quotes"] != held["training"]["shown"]
        ):
            raise ValueError("calibration")
        for mode, v in {**arms, **{"test_" + k: x for k, x in held.items()}}.items():
            n = REPEATS if mode in MODES else size
            expected = set(MEASURES)
            if mode in MODES:
                expected.update(("fixed_seen", "fixed_won", "draw_seen", "draw_won"))
                for kind in ("fixed", "draw"):
                    if not (
                        v[kind + "_won"] <= v[kind + "_seen"] <= s.n * REPEATS // BLOCK
                    ):
                        raise ValueError("cohort")
            if not (
                set(v) == expected
                and all(type(x) is int and x >= 0 for x in v.values())
                and v["won"] + v["other"] + v["left"] == s.k * n
                and v["won"] + v["late"] + v["lost"] == v["attempt"]
                and v["attempt"] <= v["shown"]
                and v["front"] + v["back"] <= v["shown"]
                and v["missing"] + v["stale"] <= v["refresh"]
                and v["empty"] <= v["unwon"]
                and v["shown"] + v["rejected"] == v["quotes"] <= s.n * n
                and v["won"] + v["unwon"] == v["shown"]
                and v["won"] + v["idle_quotes"] == v["quotes"]
                and v["http"] == v["public"] + 4 * v["quotes"]
                and v["public"] == n + v["refresh"]
                and v["lead"] <= v["won"] * s.end
                and v["past_slot_won"] <= v["won"]
                and v["past_slot_lost"] <= v["lost"]
            ):
                raise ValueError((name, mode))
        if set(data["pass_minus"]) != set(MODES) - {"pass"}:
            raise ValueError("pairs")
        for key, pair in data["pass_minus"].items():
            delta = arms["pass"]["won"] - arms[key]["won"]
            if (
                sum(pair[k] for k in ("ahead", "equal", "behind")) != REPEATS
                or pair["delta_squared"] * REPEATS < delta * delta
                or not pair["ahead"] - s.k * pair["behind"]
                <= delta
                <= s.k * pair["ahead"] - pair["behind"]
                or (key == "all" and pair["ahead"] > 0)
            ):
                raise ValueError((name, key))
        if not s.decline and arms["pass"] != arms["timer"]:
            raise ValueError("pass without declines")
        if s.loss == 100 and arms["pass"]["won"] != arms["top"]["won"]:
            raise ValueError("outage")
    return True


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    report = measure() if args.write else json.loads(OUTPUT.read_text())
    verify(report)
    if args.replay and report != measure():
        raise ValueError("replay mismatch")
    if args.write:
        OUTPUT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n"
        )
    print("verified", len(CASES), "scenarios,", REPEATS, "paired draws per scenario")


if __name__ == "__main__":
    main()
